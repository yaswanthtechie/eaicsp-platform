"""
Held-out evaluation of the anomaly detectors on unseen patterns (R16-K11), and
a regression gate.

Every detector so far was tuned and evaluated on anomalies planted in one
shape. This module scores sales v1, sales v2, shipment delay and stock
shrinkage on shapes none of them was tuned on (gradual drift, permanent level
shift, intermittent zeros, multi-day ramps, a spike on a festival the calendar
does not know, noisy low-volume series; src/held_out_patterns.py), and reports
for each detector and pattern:

    precision      flagged days (weeks, windows) that belong to a planted event
    recall         planted events with a flag in time (event level, not day level)
    delay          days from the start of the event to its first flag
                   (median over the caught events)
    false alarms   flags that belong to no event, per 1,000 series-days

An event is caught when its first flag falls between its first labelled day and
catch_end (plus the grace days of src/config.py). A flag belongs to an event
when it falls between the event's first day and its last day plus the grace
days; for stock shrinkage a flag is dated the end of its snapshot window, so
it may also come up to one snapshot interval later. A shipment flag whose
carrier or lane had at least 20% slowed shipments that week is also real (a
carrier slowdown slows its lanes), the rule of src/shipment_delay_eval.py.

Time split. Each detector sees only data up to the day it scores. The first
year of the sales data is history, no event starts before HELD_OUT_FIRST_EVENT_DAY,
and check_time_split() re-scores data cut at a day and demands the same answer
for every day up to the cut: a detector that looked at a later day gives a
different one and raises LeakError.

Results are logged to MLflow (experiment HELD_OUT_MLFLOW_EXPERIMENT: params, one
metric per pattern, the dataset hash). The tracking URI comes from
MLFLOW_TRACKING_URI; without it nothing is logged.

Regression gate. gate_failures() compares the results with the floors and
ceilings in src/config.py (EVAL_GATE_*): recall on every pattern, including the
known shape of each detector, must not fall below its floor, and false alarms
must not rise above their ceiling. `pytest -m eval_gate` runs it. The floors
were set once from the first run (a little below what the detector scored);
they stop a change from quietly making detection worse, they are not
targets, and weak results are kept as they are.

Run (from ml-services/anomaly-detection):
    python -m src.held_out_eval                 # evaluate, print, log to MLflow
    python -m src.held_out_eval --gate          # also fail (exit 1) when the gate does
    python -m src.held_out_eval --no-mlflow
"""

import argparse
import logging
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, shipment_delay, shipment_delay_eval, stock_shrinkage
from . import held_out_patterns as patterns
from . import sales_anomaly as sales_v1
from . import sales_anomaly_festival_eval as festival_eval
from . import sales_anomaly_v2 as sales_v2
from .festival_calendar import load_calendar
from .sales_anomaly_tracking import safe_log_run
from .sales_anomaly_tracking import thresholds as sales_thresholds

log = logging.getLogger("held_out_eval")

SERVICE_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = SERVICE_ROOT / "results"

DETECTORS = ("sales_v1", "sales_v2", "shipment_delay", "stock_shrinkage")
PATTERNS = {
    "sales_v1": patterns.SALES_PATTERNS,
    "sales_v2": patterns.SALES_PATTERNS,
    "shipment_delay": patterns.SHIPMENT_PATTERNS,
    "stock_shrinkage": tuple(
        p for p in patterns.SHRINKAGE_PATTERNS if p != "known_one_off"
    ),
}
KNOWN = "known"
SLOWED_SHARE = shipment_delay_eval.SLOWED_SHARE
SHIPMENT_DATASETS = config.HELD_OUT_SHIPMENT_SEEDS

COLUMNS = [
    "detector",
    "pattern",
    "events",
    "found",
    "recall",
    "flags",
    "true_flags",
    "precision",
    "delay_days",
    "false_alarms",
    "series_days",
    "false_alarms_per_1000",
    "dataset_hash",
]


class LeakError(AssertionError):
    """A detector's answer for a day changed when later data was removed."""


# ---------------------------------------------------------------------
# matching and metrics
# ---------------------------------------------------------------------


def match(events, flags, allow_after=0, explain_after=None):
    """
    Match flags to events. events: dicts with key, start, end, catch_end;
    flags: (key, day) pairs. allow_after is the number of days after an event's
    end (and after its catch_end) a flag still counts. Returns (caught,
    delays, explained): for each event whether it was caught and the days from
    its start to its first flag (None when missed), and for each flag whether
    it belongs to an event.

    A flag belongs to an event from the event's first to its last day plus
    explain_after days (default allow_after). If the event has loss_start and
    loss_end (stock shrinkage) a flag belongs to it from loss_start, because
    stock is lost from the first day of a drift even though the first days are
    not labelled; a flag is dated the end of its snapshot window, so it still
    holds that loss up to explain_after days later.
    """

    allow = pd.Timedelta(days=allow_after)
    explain = allow if explain_after is None else pd.Timedelta(days=explain_after)
    by_key = defaultdict(list)

    for event in events:
        by_key[event["key"]].append(event)

    explained = [
        any(
            e.get("loss_start", e["start"])
            <= day
            <= e.get("loss_end", e["end"]) + explain
            for e in by_key.get(key, ())
        )
        for key, day in flags
    ]

    days_of = defaultdict(list)

    for key, day in flags:
        days_of[key].append(day)

    caught, delays = [], []

    for event in events:
        hits = [
            d
            for d in days_of.get(event["key"], ())
            if event["start"] <= d <= event["catch_end"] + allow
        ]
        caught.append(bool(hits))
        delays.append((min(hits) - event["start"]).days if hits else None)

    return caught, delays, explained


def _row(detector, pattern, caught, delays, explained, series_days, digest):
    events, found = len(caught), int(sum(caught))
    flags, true_flags = len(explained), int(sum(explained))
    found_delays = [d for d in delays if d is not None]

    return {
        "detector": detector,
        "pattern": pattern,
        "events": events,
        "found": found,
        "recall": found / events if events else float("nan"),
        "flags": flags,
        "true_flags": true_flags,
        "precision": true_flags / flags if flags else float("nan"),
        "delay_days": float(np.median(found_delays)) if found_delays else float("nan"),
        "false_alarms": flags - true_flags,
        "series_days": int(series_days),
        "false_alarms_per_1000": (
            1000 * (flags - true_flags) / series_days if series_days else 0.0
        ),
        "dataset_hash": digest,
    }


# ---------------------------------------------------------------------
# detector adapters: data in, scored rows out
# ---------------------------------------------------------------------
# Each score_* function returns a frame with the columns key, day, known_at,
# flag and score: every scored row for sales, the flagged rows for the others.
# known_at is the day by which all the data the row depends on exists.


def score_sales(version, sales, calendar=None, z_spike=None):
    detect = sales_v1.detect if version == "v1" else sales_v2.detect
    kwargs = {"z_spike": z_spike}

    if version == "v2":
        kwargs["calendar"] = calendar

    scores, _ = detect(sales, **kwargs)
    scored = scores[scores["score"].notna()]
    keys = list(zip(scored["product"], scored["warehouse"], strict=True))

    return pd.DataFrame(
        {
            "key": keys,
            "day": scored["date"].to_numpy(),
            "known_at": scored["date"].to_numpy(),
            "flag": scored["is_anomaly"].to_numpy(),
            "score": scored["score"].to_numpy(dtype=float),
        }
    )


def _shipment_keys(flags):
    keys = []

    for row in flags.itertuples():
        if row.scope == "carrier":
            keys.append(("carrier", row.carrier))
        else:
            keys.append(("lane", row.origin_city, row.warehouse))

    return keys


def score_shipments(rows, settings=None):
    """The flagged carrier and lane weeks of a shipment history (text columns)."""

    shipments, _ = shipment_delay.prepare_shipments(rows)
    flags, counts = shipment_delay.detect_delays(shipments, settings)
    week = pd.to_datetime(flags["week_start"])

    return (
        pd.DataFrame(
            {
                "key": _shipment_keys(flags),
                "day": week.to_numpy(),
                "known_at": (week + pd.Timedelta(days=6)).to_numpy(),
                "flag": True,
                "score": flags["score"].to_numpy(dtype=float),
            }
        ),
        counts["weeks_scored"],
        shipments,
    )


def score_shrinkage(inventory, sales, orders):
    """The flagged snapshot windows of the data, and how many pairs were checked."""

    frames, checked = [], 0

    for start, end in stock_shrinkage.snapshot_windows(inventory, len(inventory)):
        result = stock_shrinkage.check(inventory, sales, orders, start, end)
        checked += result.checked
        frames.append(result.flags)

    flags = pd.concat(frames, ignore_index=True)
    day = pd.to_datetime(flags["end_date"])

    return (
        pd.DataFrame(
            {
                "key": list(
                    zip(flags["product_code"], flags["warehouse_code"], strict=True)
                ),
                "day": day.to_numpy(),
                "known_at": day.to_numpy(),
                "flag": True,
                "score": flags["gap"].to_numpy(dtype=float),
            }
        ),
        checked,
    )


# ---------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------


def _flag_pairs(scored):
    flagged = scored[scored["flag"]]

    return list(zip(flagged["key"], pd.to_datetime(flagged["day"]), strict=True))


def evaluate_sales(version, pattern, calendar=None, z_spike=None, plant=True):
    calendar = load_calendar() if calendar is None else calendar
    sales, events = patterns.sales_dataset(pattern, 0, calendar, plant)
    scored = score_sales(version, sales, calendar, z_spike)
    scored = scored[scored["day"] >= pd.Timestamp(config.HELD_OUT_SCORED_FROM)]
    caught, delays, explained = match(
        events, _flag_pairs(scored), config.HELD_OUT_GRACE_DAYS
    )

    return _row(
        f"sales_{version}",
        pattern,
        caught,
        delays,
        explained,
        len(scored),
        patterns.dataset_hash([sales]),
    )


def _slowed_share(shipments, truth):
    share = {}

    for scope, keys in (
        ("carrier", ["carrier"]),
        ("lane", ["origin_city", "warehouse"]),
    ):
        grouped = shipments.assign(slowed=truth).groupby([*keys, "week_start"])[
            "slowed"
        ]

        for key, value in grouped.mean().items():
            share[(scope, *key)] = float(value)

    return share


def evaluate_shipments(pattern, settings=None):
    all_events, all_flags, explained_extra = [], [], []
    series_days, frames = 0, []

    for number in range(SHIPMENT_DATASETS):
        rows, events = patterns.shipment_dataset(pattern, number)
        scored, weeks, shipments = score_shipments(rows, settings)
        truth = rows["slowed"].astype(int).to_numpy()

        if len(truth) != len(shipments):
            raise ValueError("The generated shipments must all be usable.")

        share = _slowed_share(shipments, truth)
        # Datasets are told apart by tagging the keys, so events of one cannot
        # match flags of another.
        tag = (pattern, number)
        all_events += [{**e, "key": (tag, *e["key"])} for e in events]

        for key, day in _flag_pairs(scored):
            all_flags.append(((tag, *key), day))
            explained_extra.append(
                share.get((*key, pd.Timestamp(day)), 0.0) >= SLOWED_SHARE
            )

        series_days += 7 * weeks
        frames.append(rows)

    caught, delays, explained = match(all_events, all_flags, 0)
    explained = [a or b for a, b in zip(explained, explained_extra, strict=True)]

    return _row(
        "shipment_delay",
        pattern,
        caught,
        delays,
        explained,
        series_days,
        patterns.dataset_hash(frames),
    )


def evaluate_shrinkage(pattern):
    inventory, sales, orders, events = patterns.shrinkage_dataset(pattern, 0)
    scored, checked = score_shrinkage(inventory, sales, orders)
    # a flag is dated the end of its snapshot window: it holds a loss from up to
    # one interval earlier (no grace days: the stock is counted, not rebounding)
    allow = config.HELD_OUT_SNAPSHOT_DAYS - 1
    caught, delays, explained = match(events, _flag_pairs(scored), allow)

    return _row(
        "stock_shrinkage",
        pattern,
        caught,
        delays,
        explained,
        checked * config.HELD_OUT_SNAPSHOT_DAYS,
        patterns.dataset_hash([inventory, sales, orders]),
    )


def evaluate_detector(detector, names=None, overrides=None):
    """
    The rows of one detector, one per pattern. overrides is for tests of the
    gate: {"z_spike": value} for the sales detectors, {"settings":
    ShipmentSettings} for shipment delay.
    """

    overrides = overrides or {}
    names = PATTERNS[detector] if names is None else names
    rows = []

    if detector in ("sales_v1", "sales_v2"):
        calendar = load_calendar()

        for name in names:
            rows.append(
                evaluate_sales(detector[-2:], name, calendar, overrides.get("z_spike"))
            )
    elif detector == "shipment_delay":
        rows = [evaluate_shipments(n, overrides.get("settings")) for n in names]
    elif detector == "stock_shrinkage":
        rows = [evaluate_shrinkage(n) for n in names]
    else:
        raise ValueError(f"Unknown detector {detector}.")

    return pd.DataFrame(rows, columns=COLUMNS)


def known_results():
    """
    The known shape of every detector, from its existing evaluation: planted
    spikes and drops in festival-calendar sales (sales v1 and v2,
    src/sales_anomaly_festival_eval.py, day level), planted carrier and lane
    slowdowns (src/shipment_delay_eval.py, event level) and the one-off loss of
    stock shrinkage (event level, pattern known_one_off).
    """

    rows = []
    festival, _ = festival_eval.report(log_mlflow=False)

    for version in ("v1", "v2"):
        part = festival[festival["version"] == version].set_index("part")
        flagged = part.loc[
            [
                "false_alarms_inside_festival_window",
                "false_alarms_outside_festival_window",
            ]
        ]
        days = float(flagged["scored_days"].sum())
        rows.append(
            {
                "detector": f"sales_{version}",
                "pattern": KNOWN,
                "recall": float(part.loc["overall", "recall"]),
                "precision": float(part.loc["overall", "precision"]),
                "false_alarms_per_1000": 1000
                * float(flagged["flagged_days"].sum())
                / days,
            }
        )

    results = [
        shipment_delay_eval.evaluate(seed) for seed in shipment_delay_eval.EVAL_SEEDS
    ]
    planted = sum(r["planted"] for r in results)
    weeks = sum(r["scored_weeks"] for r in results)
    rows.append(
        {
            "detector": "shipment_delay",
            "pattern": KNOWN,
            "recall": sum(r["caught"] for r in results) / planted,
            "precision": float("nan"),
            "false_alarms_per_1000": 1000
            * sum(r["false_alarms"] for r in results)
            / (7 * weeks),
        }
    )

    one_off = evaluate_shrinkage("known_one_off")
    rows.append(
        {
            "detector": "stock_shrinkage",
            "pattern": KNOWN,
            "recall": one_off["recall"],
            "precision": one_off["precision"],
            "false_alarms_per_1000": one_off["false_alarms_per_1000"],
        }
    )

    return pd.DataFrame(rows)


def evaluate_all(detectors=DETECTORS):
    """Every held-out pattern of every detector, one frame (COLUMNS)."""

    return pd.concat([evaluate_detector(d) for d in detectors], ignore_index=True)


def detector_totals(results):
    """Per detector: events, found, recall (event weighted) and false alarms per 1,000."""

    out = {}

    for detector, part in results.groupby("detector", sort=False):
        events = int(part["events"].sum())
        days = int(part["series_days"].sum())
        out[detector] = {
            "events": events,
            "found": int(part["found"].sum()),
            "recall": float(part["found"].sum() / events) if events else float("nan"),
            "false_alarms_per_1000": (
                1000 * float(part["false_alarms"].sum()) / days if days else 0.0
            ),
        }

    return out


# ---------------------------------------------------------------------
# time split
# ---------------------------------------------------------------------


def check_time_split(score, truncate, data, cuts):
    """
    Demand that no day was scored with later data. score(data) returns the
    frame of the score_* functions; truncate(data, cut) removes every row dated
    after cut. For every cut the rows known by then must be the same, in key,
    day, flag and score, as those of the full data; otherwise LeakError.
    Returns the number of rows compared.
    """

    full = score(data)
    compared = 0

    for cut in cuts:
        cut = pd.Timestamp(cut)
        part = score(truncate(data, cut))
        want = full[full["known_at"] <= cut]
        got = part[part["known_at"] <= cut]
        joined = want.merge(
            got,
            on=["key", "day"],
            how="outer",
            suffixes=("_full", "_cut"),
            indicator=True,
        )
        same = (
            (joined["_merge"] == "both")
            & (joined["flag_full"] == joined["flag_cut"])
            & np.isclose(
                joined["score_full"].astype(float),
                joined["score_cut"].astype(float),
                equal_nan=True,
            )
        )

        if not same.all():
            bad = joined[~same].iloc[0]
            raise LeakError(
                f"Scores up to {cut.date()} changed when later data was removed "
                f"({int((~same).sum())} rows, for example {bad['key']} on {bad['day']})."
            )

        compared += len(joined)

    return compared


def time_split_checks():
    """Run the split check once per detector on a small dataset. Returns {detector: rows compared}."""

    calendar = load_calendar()
    out = {}

    sales, _ = patterns.sales_dataset("multi_day_ramp", 0, calendar)
    keep = sorted(sales["sku_id"].unique())[:6]
    sales = sales[sales["sku_id"].isin(keep)]
    cuts = ["2025-06-30", "2026-03-31", "2026-09-30"]

    for version in ("v1", "v2"):
        out[f"sales_{version}"] = check_time_split(
            lambda d, v=version: score_sales(v, d, calendar),
            lambda d, c: d[d["sale_date"] <= c],
            sales,
            cuts,
        )

    rows, _ = patterns.shipment_dataset("level_shift", 0)
    first = pd.Timestamp(shipment_delay_eval.START)
    sundays = [first + pd.Timedelta(days=7 * w - 1) for w in (30, 38, 46)]
    out["shipment_delay"] = check_time_split(
        lambda d: score_shipments(d)[0],
        lambda d, c: d[pd.to_datetime(d["actual_delivery_date"]) <= c],
        rows,
        sundays,
    )

    inventory, sales, orders, _ = patterns.shrinkage_dataset("multi_day_ramp", 0)
    days = sorted(pd.to_datetime(inventory["snapshot_date"]).unique())
    out["stock_shrinkage"] = check_time_split(
        lambda d: score_shrinkage(*d)[0],
        lambda d, c: (
            d[0][pd.to_datetime(d[0]["snapshot_date"]) <= c],
            d[1][pd.to_datetime(d[1]["sale_date"]) <= c],
            d[2][pd.to_datetime(d[2]["received_date"]) <= c],
        ),
        (inventory, sales, orders),
        [days[i] for i in (14, 24, 34)],
    )

    return out


# ---------------------------------------------------------------------
# regression gate
# ---------------------------------------------------------------------


def gate_failures(results, known, min_recall=None, max_false_alarms=None):
    """
    Compare results (evaluate_all) and known (known_results) with the floors
    and ceilings of src/config.py. Returns a list of plain sentences, empty
    when the gate passes. A pattern with no floor is a failure too: a new
    pattern must get its floor on purpose.
    """

    min_recall = config.EVAL_GATE_MIN_RECALL if min_recall is None else min_recall
    max_false_alarms = (
        config.EVAL_GATE_MAX_FALSE_ALARMS
        if max_false_alarms is None
        else max_false_alarms
    )
    failures = []

    def recall_of(frame):
        return {(r.detector, r.pattern): r.recall for r in frame.itertuples()}

    seen = {**recall_of(results), **recall_of(known)}

    for (detector, pattern), recall in sorted(seen.items()):
        floor = min_recall.get(detector, {}).get(pattern)

        if floor is None:
            failures.append(f"{detector} / {pattern}: no recall floor in config.")
        elif not recall >= floor:
            failures.append(
                f"{detector} / {pattern}: recall {recall:.2f} is below the floor {floor:.2f}."
            )

    totals = detector_totals(results)

    for detector, total in totals.items():
        ceiling = max_false_alarms.get(detector, {}).get("held_out")

        if ceiling is None:
            failures.append(f"{detector} / held_out: no false alarm ceiling in config.")
        elif total["false_alarms_per_1000"] > ceiling:
            failures.append(
                f"{detector} / held_out: {total['false_alarms_per_1000']:.1f} false alarms "
                f"per 1,000 series-days is above the ceiling {ceiling:.1f}."
            )

    for row in known.itertuples():
        ceiling = max_false_alarms.get(row.detector, {}).get(KNOWN)

        if ceiling is None:
            failures.append(
                f"{row.detector} / known: no false alarm ceiling in config."
            )
        elif row.false_alarms_per_1000 > ceiling:
            failures.append(
                f"{row.detector} / known: {row.false_alarms_per_1000:.1f} false alarms "
                f"per 1,000 series-days is above the ceiling {ceiling:.1f}."
            )

    return failures


# ---------------------------------------------------------------------
# MLflow and output
# ---------------------------------------------------------------------


def _finite(value):
    return value is not None and not (isinstance(value, float) and math.isnan(value))


def detector_thresholds(detector):
    """The numbers a detector decides with, so a run says why its metrics differ."""

    if detector.startswith("sales"):
        # the thresholds the sales runs register (src/sales_anomaly_tracking.py) ...
        values = {k.upper(): v for k, v in sales_thresholds().items()}

        if detector == "sales_v2":  # ... and the festival and yearly settings of v2
            for name in dir(config):
                if name.startswith(("LIFT_", "YEARLY_")):
                    values[name] = getattr(config, name)

        return values

    if detector == "shipment_delay":
        return dict(vars(shipment_delay.ShipmentSettings()))

    return {
        "SHRINK_MIN_UNITS": config.SHRINK_MIN_UNITS,
        "SHRINK_MIN_PCT": config.SHRINK_MIN_PCT,
    }


def background_rates():
    """
    What the sales detectors flag by chance. For every sales pattern the same
    series and the same event days are drawn with nothing planted. Returns one
    row per detector and pattern: the events a flag lands on anyway (luck_found,
    luck_recall: compare with the recall of the real run) and flags per 1,000
    series-days (all of them are false alarms there).
    """

    calendar = load_calendar()
    rows = []

    for version in ("v1", "v2"):
        for name in patterns.SALES_PATTERNS:
            row = evaluate_sales(version, name, calendar, plant=False)
            rows.append(
                {
                    "detector": row["detector"],
                    "pattern": name,
                    "events": row["events"],
                    "luck_found": row["found"],
                    "luck_recall": row["recall"],
                    "flags_per_1000": 1000 * row["flags"] / row["series_days"],
                }
            )

    return pd.DataFrame(rows)


def log_to_mlflow(results, known, split):
    """One MLflow run per detector. Returns the number of runs logged."""

    logged = 0
    totals = detector_totals(results)
    overall = patterns.dataset_hash([results[["detector", "pattern", "dataset_hash"]]])

    for detector, part in results.groupby("detector", sort=False):
        metrics = {
            "held_out_recall": totals[detector]["recall"],
            "held_out_false_alarms_per_1000": totals[detector]["false_alarms_per_1000"],
        }

        for row in part.itertuples():
            for name in ("recall", "precision", "delay_days", "false_alarms_per_1000"):
                value = getattr(row, name)

                if _finite(value):
                    metrics[f"{name}_{row.pattern}"] = float(value)

        for row in known[known["detector"] == detector].itertuples():
            metrics["known_recall"] = float(row.recall)
            metrics["known_false_alarms_per_1000"] = float(row.false_alarms_per_1000)

        run = safe_log_run(
            f"held-out-eval-{detector}",
            experiment=config.HELD_OUT_MLFLOW_EXPERIMENT,
            sales_params=False,
            params={
                "detector": detector,
                "held_out_seed": config.HELD_OUT_SEED,
                "patterns": ",".join(part["pattern"]),
                "grace_days": config.HELD_OUT_GRACE_DAYS,
                "dataset_hash": patterns.dataset_hash(
                    [part[["pattern", "dataset_hash"]]]
                ),
                "dataset_hash_all": overall,
                "time_split_rows_checked": split.get(detector),
                **{
                    f"threshold_{k}": v
                    for k, v in detector_thresholds(detector).items()
                },
            },
            data_start=config.HELD_OUT_SALES_START
            if detector.startswith("sales")
            else None,
            data_end=config.HELD_OUT_SALES_END
            if detector.startswith("sales")
            else None,
            metrics=metrics,
            tags={"run_kind": "held_out_evaluation", "detector": detector},
        )
        logged += run is not None

    return logged


def markdown_table(results):
    """The results as a Markdown table (for the README and the PR)."""

    lines = [
        "| Detector | Pattern | Events | Found | Recall | Precision | Delay (days) | False alarms per 1,000 series-days |",
        "|---|---|---|---|---|---|---|---|",
    ]

    def num(value, fmt):
        return "-" if not _finite(value) else format(value, fmt)

    for r in results.itertuples():
        lines.append(
            f"| {r.detector} | {r.pattern} | {r.events} | {r.found} | "
            f"{num(r.recall, '.2f')} | {num(r.precision, '.2f')} | "
            f"{num(r.delay_days, '.1f')} | {r.false_alarms_per_1000:.1f} |"
        )

    return "\n".join(lines)


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-mlflow", action="store_true", help="Do not log to MLflow."
    )
    parser.add_argument(
        "--background",
        action="store_true",
        help="Also print what the sales detectors flag with nothing planted.",
    )
    parser.add_argument(
        "--gate", action="store_true", help="Exit 1 when the regression gate fails."
    )
    args = parser.parse_args(argv)

    split = time_split_checks()
    print(
        "time split check passed:",
        ", ".join(f"{k} ({v} rows)" for k, v in split.items()),
    )

    results = evaluate_all()
    known = known_results()

    print(
        results.drop(columns="dataset_hash").to_string(index=False, float_format="%.3f")
    )
    print("\nknown shapes (existing evaluations):")
    print(known.to_string(index=False, float_format="%.3f"))
    print("\ntotals:", detector_totals(results))

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    results.to_csv(RESULTS_DIR / "held_out_eval.csv", index=False)
    known.to_csv(RESULTS_DIR / "held_out_eval_known.csv", index=False)
    print("written: results/held_out_eval.csv, results/held_out_eval_known.csv")

    if args.background:
        print("\nsales flags with nothing planted (same series and event days):")
        print(background_rates().to_string(index=False, float_format="%.2f"))

    if not args.no_mlflow:
        print("MLflow runs logged:", log_to_mlflow(results, known, split))

    if args.gate:
        failures = gate_failures(results, known)

        for failure in failures:
            print("GATE:", failure, file=sys.stderr)

        if failures:
            raise SystemExit(1)

        print("regression gate: passed")


if __name__ == "__main__":
    main()
