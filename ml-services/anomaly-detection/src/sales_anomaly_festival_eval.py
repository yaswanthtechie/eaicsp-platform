"""
Compare v1 and v2 of the sales anomaly detector on synthetic festival sales (R16-K1).

Synthetic only. Three years of daily sales (2024 is history, 2025 and 2026 are
scored) for 40 series: weekday pattern, small trend, a yearly swing, day-level
over-dispersion (gamma, as in the seed) and a share of slow sellers. Every
festival window of the calendar lifts sales: a peak on the festival date that
fades to the edges of the window, a different strength per festival, a
different strength per series and a year-to-year wobble. On top of that, real
anomalies are injected (8 per series, spikes x3.5 to x6 and drops to x0 to
x0.15 of that day's expected sales, at least 14 days apart), 3 of them inside
festival windows and 5 outside. Seeds and magnitudes are fixed design values,
chosen before the results were looked at, not tuned on them.

Reported for each version on the same scored days (day level):
precision, recall (overall, inside and outside festival windows), and false
alarms: flagged days with no injected anomaly, inside and outside windows.

Each version is logged to MLflow as its own run (see src/sales_anomaly_tracking.py);
the tracking URI comes from MLFLOW_TRACKING_URI, without it nothing is logged.

Run (from ml-services/anomaly-detection): python -m src.sales_anomaly_festival_eval
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from eval_framework import precision_recall

from .festival_calendar import load_calendar
from .sales_anomaly_tracking import date_range, safe_log_run, severity_counts
from .sales_anomaly_versions import detect, tracking_params

EVAL_SEED = 9901
N_SERIES = 40
START = "2024-01-01"
END = "2026-12-31"
SCORED_FROM = "2025-01-01"

SLOW_SHARE = 0.25
DISPERSION = 8.0
YEARLY_SWING = 0.2
ANOMALIES_OUTSIDE = 5
ANOMALIES_INSIDE = 3
MIN_SEPARATION = 14
FIRST_ANOMALY_DAY = "2025-02-01"
LAST_ANOMALY_DAY = "2026-12-15"

SPIKE_RANGE = (3.5, 6.0)
DROP_RANGE = (0.0, 0.15)
SLOW_SPIKE_BUMP = 6

# Peak sales lift on the festival date, by festival. Design values.
PEAK_LIFT = {
    "Diwali": 2.4,
    "Dussehra": 1.7,
    "Christmas": 1.7,
    "Holi": 1.6,
    "Ganesh Chaturthi": 1.6,
    "Eid al-Fitr": 1.5,
    "Raksha Bandhan": 1.4,
    "Republic Day": 1.3,
    "Independence Day": 1.3,
}
DEFAULT_PEAK = 1.5
SERIES_AFFINITY = (0.8, 1.3)
YEAR_WOBBLE = 0.1

# v2 may lose at most this many recall points against v1 (the R16-K1 rule).
MAX_RECALL_LOSS = 0.05

WAREHOUSES = [
    "WH-BLR-01",
    "WH-BOM-01",
    "WH-CCU-01",
    "WH-DEL-01",
    "WH-HYD-01",
    "WH-MAA-01",
]
WEEKDAY_FACTOR = np.array([1.0, 0.95, 0.95, 1.0, 1.1, 1.3, 0.8])

project_root = Path(__file__).resolve().parent.parent
results_dir = project_root / "results"


def festival_lift(calendar, dates, rng, affinity):
    """Lift for every date: the festival peak fades linearly to the window edges."""

    lift = np.ones(len(dates))

    for item in calendar.occurrences:
        peak = PEAK_LIFT.get(item.name, DEFAULT_PEAK)
        strength = 1 + (peak - 1) * affinity * rng.lognormal(0, YEAR_WOBBLE)
        days = (dates - item.day).days.to_numpy()
        inside = (days >= -item.before) & (days <= item.after)
        width = np.where(days < 0, item.before + 1, item.after + 1)
        shape = np.where(inside, 1 - np.abs(days) / width, 0.0)
        lift = np.maximum(lift, 1 + (strength - 1) * shape)

    return lift


def _anomaly_days(rng, dates, in_window):

    first = int(dates.get_loc(pd.Timestamp(FIRST_ANOMALY_DAY)))
    last = int(dates.get_loc(pd.Timestamp(LAST_ANOMALY_DAY)))
    chosen = []

    for count, inside in ((ANOMALIES_INSIDE, True), (ANOMALIES_OUTSIDE, False)):
        pool = np.array(
            [d for d in range(first, last + 1) if bool(in_window[d]) == inside]
        )

        for day in rng.permutation(pool):
            if all(abs(int(day) - c) >= MIN_SEPARATION for c in chosen):
                chosen.append(int(day))
                count -= 1

            if count == 0:
                break

    return sorted(chosen)


def make_data(seed=EVAL_SEED, calendar=None, with_events=True):
    """Return (sales frame, labels frame with date, product, warehouse, kind, inside)."""

    calendar = load_calendar() if calendar is None else calendar
    rng = np.random.default_rng(seed)
    dates = pd.date_range(START, END, freq="D")
    n = len(dates)
    window, _ = calendar.annotate(dates)
    in_window = window >= 0
    yearly = 1 + YEARLY_SWING * np.sin(
        2 * np.pi * dates.day_of_year.to_numpy() / 365.25
    )

    rows, labels = [], []
    n_slow = int(N_SERIES * SLOW_SHARE)

    for i in range(N_SERIES):
        product = f"SKU-{i + 1:06d}"
        warehouse = WAREHOUSES[i % len(WAREHOUSES)]
        slow = i < n_slow
        base = rng.uniform(0.5, 3.0) if slow else rng.uniform(20, 80)
        trend = rng.uniform(-0.1, 0.2)
        affinity = rng.uniform(*SERIES_AFFINITY)

        lam = (
            base
            * WEEKDAY_FACTOR[dates.day_of_week.to_numpy()]
            * yearly
            * (1 + trend * np.arange(n) / n)
            * festival_lift(calendar, dates, rng, affinity)
        )
        lam = lam * rng.gamma(DISPERSION, 1 / DISPERSION, size=n)
        qty = rng.poisson(lam).astype(float)

        if with_events:
            for day in _anomaly_days(rng, dates, in_window):
                if rng.random() < 0.5:
                    bump = SLOW_SPIKE_BUMP if slow else 0
                    qty[day] = (
                        round(max(lam[day], 1.0) * rng.uniform(*SPIKE_RANGE)) + bump
                    )
                    kind = "spike"
                else:
                    qty[day] = round(lam[day] * rng.uniform(*DROP_RANGE))
                    kind = "drop"

                labels.append((dates[day], product, warehouse, kind))

        rows.append(
            pd.DataFrame(
                {
                    "sale_date": dates,
                    "sku_id": product,
                    "warehouse": warehouse,
                    "quantity_sold": qty,
                }
            )
        )

    label_frame = pd.DataFrame(labels, columns=["date", "product", "warehouse", "kind"])

    return pd.concat(rows, ignore_index=True), label_frame


def _tag_windows(scores, calendar):

    window, _ = calendar.annotate(scores["date"])
    scores = scores.copy()
    scores["in_window"] = window >= 0

    return scores


def evaluate(version, sales, labels, calendar):
    """Score with one version; return its scored days with the injected labels."""

    scores, _ = detect(sales, version=version)
    scores = _tag_windows(scores, calendar)
    scores = scores[
        scores["score"].notna() & (scores["date"] >= pd.Timestamp(SCORED_FROM))
    ].merge(labels, on=["date", "product", "warehouse"], how="left")

    scores["real"] = scores["kind"].notna()

    return scores


def summarise(version, scored):

    y_true = scored["real"].astype(int).to_numpy()
    y_pred = scored["is_anomaly"].astype(int).to_numpy()
    overall = precision_recall(y_true, y_pred)

    rows = [{"version": version, "part": "overall", **overall}]

    for name, mask in (
        ("recall_inside_festival_window", scored["in_window"]),
        ("recall_outside_festival_window", ~scored["in_window"]),
    ):
        sub = scored[mask & scored["real"]]
        rows.append(
            {
                "version": version,
                "part": name,
                "events": len(sub),
                "found": int(sub["is_anomaly"].sum()),
                "recall": float(sub["is_anomaly"].mean()) if len(sub) else None,
            }
        )

    for name, mask in (
        ("false_alarms_inside_festival_window", scored["in_window"]),
        ("false_alarms_outside_festival_window", ~scored["in_window"]),
    ):
        sub = scored[mask & ~scored["real"]]
        rows.append(
            {
                "version": version,
                "part": name,
                "scored_days": len(sub),
                "flagged_days": int(sub["is_anomaly"].sum()),
                "flagged_per_1000_days": round(1000 * sub["is_anomaly"].mean(), 2),
            }
        )

    return rows


def report(log_mlflow=True, seed=EVAL_SEED):
    """Run v1 and v2 on the same synthetic set. Returns (report frame, per-version scored days)."""

    calendar = load_calendar()
    sales, labels = make_data(seed, calendar)

    scored = {v: evaluate(v, sales, labels, calendar) for v in ("v1", "v2")}

    # Same days for both: a day only counts when both versions scored it.
    keys = ["product", "warehouse", "date"]
    common = scored["v1"][keys].merge(scored["v2"][keys], on=keys)

    scored = {
        version: frame.merge(common, on=keys) for version, frame in scored.items()
    }

    rows = []

    for version, frame in scored.items():
        rows.extend(summarise(version, frame))

    result = pd.DataFrame(rows)

    if log_mlflow:
        start, end = date_range(sales["sale_date"])

        for version, frame in scored.items():
            part = result[result["version"] == version].set_index("part")
            flagged = frame[frame["is_anomaly"]]

            safe_log_run(
                f"sales-anomaly-festival-eval-{version}",
                params={
                    **tracking_params(version),
                    "eval_seed": seed,
                    "n_series": N_SERIES,
                    "scored_from": SCORED_FROM,
                    "anomalies_inside_windows": ANOMALIES_INSIDE,
                    "anomalies_outside_windows": ANOMALIES_OUTSIDE,
                },
                data_start=start,
                data_end=end,
                severities=severity_counts(flagged),
                metrics={
                    "precision": part.loc["overall", "precision"],
                    "recall": part.loc["overall", "recall"],
                    "f1": part.loc["overall", "f1"],
                    "recall_inside_window": part.loc[
                        "recall_inside_festival_window", "recall"
                    ],
                    "recall_outside_window": part.loc[
                        "recall_outside_festival_window", "recall"
                    ],
                    "false_alarms_inside_window": part.loc[
                        "false_alarms_inside_festival_window", "flagged_days"
                    ],
                    "false_alarms_inside_window_per_1000": part.loc[
                        "false_alarms_inside_festival_window", "flagged_per_1000_days"
                    ],
                },
                tags={"run_kind": "festival_evaluation", "detector_version": version},
            )

    return result, scored


def verdict(result):
    """Plain-text comparison of v2 with v1 against the R16-K1 rule."""

    def pick(version, part, column):
        row = result[(result["version"] == version) & (result["part"] == part)]
        return float(row[column].iloc[0])

    fa1 = pick("v1", "false_alarms_inside_festival_window", "flagged_days")
    fa2 = pick("v2", "false_alarms_inside_festival_window", "flagged_days")
    r1 = pick("v1", "overall", "recall")
    r2 = pick("v2", "overall", "recall")
    loss = r1 - r2

    return {
        "festival_false_alarms_v1": fa1,
        "festival_false_alarms_v2": fa2,
        "recall_v1": r1,
        "recall_v2": r2,
        "recall_loss_points": 100 * loss,
        "fewer_festival_false_alarms": fa2 < fa1,
        "recall_loss_within_limit": loss <= MAX_RECALL_LOSS,
    }


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=EVAL_SEED)
    args = parser.parse_args(argv)

    results_dir.mkdir(parents=True, exist_ok=True)
    result, _ = report(seed=args.seed)

    print(result.to_string(index=False))
    result.to_csv(results_dir / "sales_anomaly_festival_eval.csv", index=False)
    print("written: results/sales_anomaly_festival_eval.csv\n")

    for name, value in verdict(result).items():
        print(f"{name}: {value}")


if __name__ == "__main__":
    main()
