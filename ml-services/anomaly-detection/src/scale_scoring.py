"""
Scoring one shard of series from its saved state plus the new days (R16-K8).

The result is the same as scoring the whole history in one go
(src/sales_anomaly.detect or src/sales_anomaly_v2.detect), because a day's score
only uses days before it:

  v1  needs the 56 days before a day for the baseline, and the flags of the
      7 days before the first new day for the incident start; the state keeps
      SCALE_CONTEXT_DAYS = 63 days per series. The context plus the new days
      go through the same _score_series / classify / run_starts / explain as
      the full run, and only the rows of the new days are kept.
  v2  needs the yearly factor and the festival lifts learned from all earlier
      windows, so its state is the whole history of the series; the new days
      are scored with all of it (exact, but not cheaper than a full run).

A series with fewer than MIN_SERIES_DAYS days of data is not scored yet; it
keeps all it has and, on the load in which it gets long enough, all its days
are scored, as a full run would.

score_shard() is the function the worker processes run. It reads and writes
files only, so a shard that finished is never scored again on a resume.
"""

import logging
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .sales_anomaly import (
    _score_series,
    classify,
    explain,
    explanations,
    run_starts,
)
from .scale_state import load_shard, peak_rss_mb, save_arrays, write_json_atomic

log = logging.getLogger(__name__)

# One staged row: a series of this run, a day (days since 1970-01-01), a quantity.
ROW_DTYPE = np.dtype([("sid", "<u4"), ("day", "<i4"), ("qty", "<f8")])

ANOMALY_FIELDS = (
    "product",
    "warehouse",
    "day",
    "quantity",
    "expected",
    "scale",
    "score",
    "severity",
    "direction",
    "run_start",
    "reason",
    "explanation",
)


def day_number(timestamp):
    """Days since 1970-01-01 of a date."""

    return int((pd.Timestamp(timestamp).normalize() - pd.Timestamp(0)).days)


def day_dates(days):
    """DatetimeIndex of day numbers."""

    return pd.to_datetime(np.asarray(days, dtype="int64"), unit="D")


def _score(values, tail_start, version, calendar, emit_from=0):
    """
    expected, scale, z, direction, severity, run_start, reasons and explanations
    (JSON text, R16-K10) for a series.
    """

    if version == "v1":
        expected, scale, z, weeks = _score_series(values)
        direction, severity = classify(values, expected, z)
        starts = run_starts(direction)
        flagged = np.flatnonzero(direction != "")
        reasons = np.full(len(values), "", dtype=object)
        why = np.full(len(values), "", dtype=object)

        fresh = flagged[flagged >= emit_from]  # only the new days get a JSON

        if len(flagged):
            reasons[flagged] = explain(
                values[flagged],
                expected[flagged],
                z[flagged],
                direction[flagged],
                weeks[flagged],
            )

        if len(fresh):
            why[fresh] = explanations(
                values[fresh],
                expected[fresh],
                scale[fresh],
                z[fresh],
                direction[fresh],
                severity[fresh],
                weeks[fresh],
            )

        return expected, scale, z, direction, severity, starts, reasons, why

    from .sales_anomaly_v2 import _explain_v2, _explanations_v2, _score_series_v2

    dates = day_dates(tail_start + np.arange(len(values)))
    result = _score_series_v2(values, dates, calendar)
    direction, severity = classify(values, result["expected"], result["z"])
    reasons = _explain_v2(values, result, direction)
    fresh = np.where(np.arange(len(direction)) >= emit_from, direction, "")

    return (
        result["expected"],
        result["scale"],
        result["z"],
        direction,
        severity,
        run_starts(direction),
        reasons,
        _explanations_v2(values, result, fresh, severity),
    )


def advance_series(prev, rows, warehouse, version, calendar):
    """
    Add the new days to one series and score them.

    prev is (tail, tail_start, n_days, eligible) or None for a series not seen
    before. rows is (days, quantities) of the new load, or None. warehouse is
    {"base", "end", "reported"}: the days of this load, and the sorted day
    numbers on which the warehouse sent any row. Returns (state, emitted) with
    state = (tail, tail_start, n_days, eligible) and emitted = (days,
    quantity, expected, scale, score, direction, severity, run_start, reason,
    explanation, scored_days) for the flagged new days.
    """

    if prev is None:
        tail = np.array([], dtype=np.float64)
        n_days = 0
        eligible = False
        new_start = int(rows[0].min())
        tail_start = new_start
    else:
        tail, tail_start, n_days, eligible = prev
        new_start = tail_start + len(tail)

    new_end = warehouse["end"]
    n_new = new_end - new_start + 1

    if n_new <= 0:
        return prev, None

    new = np.zeros(n_new)
    seen = np.zeros(n_new, dtype=bool)

    if rows is not None:
        position = rows[0].astype(np.int64) - new_start

        if len(np.unique(position)) == len(position):
            new[position] = rows[1]
        else:
            # Two rows of one day: summed as the full detector does (pandas).
            total = pd.Series(rows[1]).groupby(position).sum()
            new[total.index.to_numpy()] = total.to_numpy()

        seen[position] = True

    new[~seen] = np.nan
    reported = warehouse["reported_flags"][
        new_start - warehouse["base"] : new_end - warehouse["base"] + 1
    ]
    new[~seen & reported] = 0.0

    values = np.concatenate([tail, new])
    n_days = int(n_days + seen.sum())

    if n_days < config.MIN_SERIES_DAYS:
        return (values, tail_start, n_days, False), None

    emit_from = len(tail) if eligible else 0
    expected, scale, z, direction, severity, starts, reasons, why = _score(
        values, tail_start, version, calendar, emit_from
    )
    flagged = np.flatnonzero(direction != "")
    flagged = flagged[flagged >= emit_from]
    scored_days = int(np.isfinite(z[emit_from:]).sum())

    emitted = (
        tail_start + flagged,
        values[flagged],
        expected[flagged],
        scale[flagged],
        z[flagged],
        severity[flagged],
        direction[flagged],
        starts[flagged],
        reasons[flagged],
        why[flagged],
        scored_days,
    )

    if version == "v1" and len(values) > config.SCALE_CONTEXT_DAYS:
        cut = len(values) - config.SCALE_CONTEXT_DAYS
        values = values[cut:]
        tail_start += cut

    return (values, tail_start, n_days, True), emitted


def _group_rows(path, keys_path):
    """The staged rows of a shard as {(product, warehouse): (days, quantities)}."""

    if not Path(path).exists():
        return {}

    rows = np.fromfile(path, dtype=ROW_DTYPE)

    if not rows.size:
        return {}

    names = {}

    with open(keys_path, encoding="utf-8") as handle:
        for line in handle:
            sid, product, warehouse = line.rstrip("\n").split("\t")
            names[int(sid)] = (product, warehouse)

    rows = rows[np.lexsort((rows["day"], rows["sid"]))]
    sids, starts = np.unique(rows["sid"], return_index=True)
    ends = np.append(starts[1:], len(rows))

    return {
        names[int(sid)]: (rows["day"][a:b], rows["qty"][a:b])
        for sid, a, b in zip(sids, starts, ends, strict=True)
    }


def _warehouse_flags(warehouses):
    """Add reported_flags (one bool per day of the load) to each warehouse."""

    out = {}

    for name, info in warehouses.items():
        flags = np.zeros(info["end"] - info["base"] + 1, dtype=bool)
        flags[np.asarray(info["reported"], dtype=np.int64) - info["base"]] = True
        out[name] = {**info, "reported_flags": flags}

    return out


def score_shard(task):
    """
    Score one shard and write its new state, its anomalies and its stats.

    The stats file is written last: a shard with a stats file is finished.
    task: shard, version, prev_state (path or None), stage_rows, stage_keys,
    out_state, out_anomalies, out_stats, warehouses.
    """

    started = time.perf_counter()
    version = task["version"]
    prev = load_shard(task["prev_state"])
    staged = _group_rows(task["stage_rows"], task["stage_keys"])
    warehouses = _warehouse_flags(task["warehouses"])

    calendar = None

    if version == "v2":
        from .festival_calendar import load_calendar

        calendar = load_calendar()

    before = {
        (str(sku), str(wh)): i
        for i, (sku, wh) in enumerate(zip(prev["sku"], prev["wh"], strict=True))
    }
    keys = sorted(set(before) | set(staged))

    names_sku, names_wh = [], []
    tail_start, n_days, eligible, lengths, chunks = [], [], [], [], []
    emitted = {name: [] for name in ANOMALY_FIELDS}
    stats = {
        "series": 0,
        "not_long_enough": 0,
        "days_scored": 0,
        "anomalies": 0,
        "rows": 0,
    }

    for key in keys:
        sku, wh = key
        rows = staged.get(key)
        old = None

        if key in before:
            i = before[key]
            a, b = prev["offsets"][i], prev["offsets"][i + 1]
            old = (
                prev["values"][a:b],
                int(prev["tail_start"][i]),
                int(prev["n_days"][i]),
                bool(prev["eligible"][i]),
            )

        state, found = old, None

        # A warehouse with no new rows has no new days: its series are kept.
        if wh in warehouses:
            state, found = advance_series(old, rows, warehouses[wh], version, calendar)

        values, start, count, ok = state
        names_sku.append(sku)
        names_wh.append(wh)
        tail_start.append(start)
        n_days.append(count)
        eligible.append(ok)
        lengths.append(len(values))
        chunks.append(values)
        stats["series"] += 1
        stats["not_long_enough"] += 0 if ok else 1

        if rows is not None:
            stats["rows"] += len(rows[0])

        if found is None:
            continue

        stats["days_scored"] += found[10]
        stats["anomalies"] += len(found[0])
        count_found = len(found[0])
        emitted["product"].append(np.full(count_found, sku))
        emitted["warehouse"].append(np.full(count_found, wh))

        for name, column in zip(ANOMALY_FIELDS[2:], found[:10], strict=True):
            emitted[name].append(np.asarray(column))

    save_arrays(
        task["out_state"],
        {
            "sku": np.array(names_sku, dtype="U"),
            "wh": np.array(names_wh, dtype="U"),
            "tail_start": np.array(tail_start, dtype=np.int32),
            "n_days": np.array(n_days, dtype=np.int32),
            "eligible": np.array(eligible, dtype=bool),
            "offsets": np.concatenate([[0], np.cumsum(lengths)]).astype(np.int64),
            "values": np.concatenate(chunks) if chunks else np.array([]),
        },
    )

    out = {}

    for name in ANOMALY_FIELDS:
        parts = emitted[name]
        out[name] = np.concatenate(parts) if parts else np.array([])

    out["reason"] = out["reason"].astype("U")
    out["explanation"] = out["explanation"].astype("U")
    save_arrays(task["out_anomalies"], out)

    stats["seconds"] = round(time.perf_counter() - started, 3)
    stats["peak_rss_mb"] = peak_rss_mb()
    write_json_atomic(task["out_stats"], stats)

    return stats
