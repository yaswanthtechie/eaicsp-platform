"""
Festival-aware sales anomaly detection, v2 (R16-K1).

v1 (src/sales_anomaly.py) compares a day with the same weekday of the previous
8 weeks. That flags every normal festival spike, and it lets a festival week
pull the baseline up for the weeks after it. v2 keeps the v1 weekday baseline
and adds two things around it:

    expected(t) = weekday baseline(t) * yearly factor(t) * festival lift(t)

weekday baseline   median of the same weekday over the previous 8 weeks, as in
                   v1, but festival-window days are left out of those values.
yearly factor      last year's level around the same date divided by last
                   year's level one lookback earlier (needs a year of history,
                   series above YEARLY_MIN_LEVEL units a day; otherwise 1).
festival lift      how much a festival day sold above its normal baseline in
                   earlier occurrences of the same festival and offset (median
                   over occurrences, running median over 3 offsets). A festival
                   with no earlier occurrence borrows the pooled lift of all
                   finished windows; with none at all the lift is 1, which is
                   v1 behaviour.

Inside a festival window the scale also carries LIFT_UNCERTAINTY, because the
lift is an estimate. Spikes and drops are then classified exactly as in v1
(src.sales_anomaly.classify), so thresholds and severities mean the same.

No future data: the baseline uses days before t, the yearly factor uses data
at least a year old, and a lift uses only festival windows that ended before t.
Scoring a series cut at day t gives the same rows as scoring the full series.

Why not Prophet or STL: both need a heavy dependency (and a fit over the whole
series, which is easy to get wrong for "only data up to that day"). This model
is plain numpy/pandas, every number in a reason is traceable, and it keeps the
CI image and the vulnerability scan unchanged.
"""

import logging
import warnings

import numpy as np
import pandas as pd

from . import config
from . import explanation as explain_shape
from .festival_calendar import load_calendar
from .sales_anomaly import (
    OUTPUT_COLUMNS,
    _score_series,
    classify,
    explain,
    normalize_columns,
    run_starts,
)

log = logging.getLogger("sales_anomaly_v2")

V2_COLUMNS = [*OUTPUT_COLUMNS, "festival", "festival_lift", "lift_source"]


def _yearly_factor(masked):
    """Last year's seasonal movement between the lookback centre and today."""

    level = (
        pd.Series(masked)
        .rolling(
            config.YEARLY_WINDOW_DAYS,
            center=True,
            min_periods=config.YEARLY_MIN_PERIODS,
        )
        .mean()
    )

    # Both values are at least 354 days old: nothing after day t is used.
    last_year = level.shift(config.YEARLY_LAG_DAYS).to_numpy()
    earlier = level.shift(
        config.YEARLY_LAG_DAYS + config.YEARLY_BASE_SHIFT_DAYS
    ).to_numpy()

    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = last_year / earlier

    usable = np.isfinite(ratio) & (earlier >= config.YEARLY_MIN_LEVEL)

    return np.where(
        usable, np.clip(ratio, config.YEARLY_RATIO_MIN, config.YEARLY_RATIO_MAX), 1.0
    )


def _learn_lifts(occurrence, offset, ratio):
    """
    Per festival occurrence in this series: its smoothed lift by offset.
    Returns {occurrence index: {offset: lift}}.
    """

    lifts = {}

    for k in np.unique(occurrence[occurrence >= 0]):
        pos = np.flatnonzero(occurrence == k)
        by_offset = pd.Series(ratio[pos], index=offset[pos]).sort_index()
        smooth = by_offset.rolling(
            config.LIFT_SMOOTHING_DAYS, center=True, min_periods=1
        ).median()
        lifts[int(k)] = {int(o): float(v) for o, v in smooth.items() if np.isfinite(v)}

    return lifts


def _lift_for_day(calendar, lifts, k, day, day_offset):
    """Return (lift, source) for one festival-window day, from finished windows."""

    item = calendar.occurrences[k]
    finished = [
        i for i in lifts if i != k and calendar.occurrences[i].end < day and lifts[i]
    ]

    same = [
        lifts[i][day_offset]
        for i in finished
        if calendar.occurrences[i].name == item.name and day_offset in lifts[i]
    ]

    if same:
        source, found = "festival", same
    elif finished:
        source = "pooled"
        found = [float(np.median(list(lifts[i].values()))) for i in finished]
    else:
        return 1.0, "none"

    return float(np.clip(np.median(found), config.LIFT_MIN, config.LIFT_MAX)), source


def _score_series_v2(values, dates, calendar):
    """Return a dict of arrays for one daily series (see module docstring)."""

    v = np.asarray(values, dtype=float)
    n = len(v)

    occurrence, offset = calendar.annotate(dates)
    in_window = occurrence >= 0

    # Festival days stay out of every baseline.
    masked = np.where(in_window, np.nan, v)
    base_expected, base_scale, _, count = _score_series(masked)
    yearly = _yearly_factor(masked)

    adjusted = base_expected * yearly

    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(in_window & (adjusted >= 1.0), v / adjusted, np.nan)

    lifts = _learn_lifts(occurrence, offset, ratio)

    lift = np.ones(n)
    source = np.full(n, "", dtype=object)
    festival = np.full(n, "", dtype=object)

    for t in np.flatnonzero(in_window):
        k = int(occurrence[t])
        lift[t], source[t] = _lift_for_day(calendar, lifts, k, dates[t], int(offset[t]))
        festival[t] = calendar.occurrences[k].name

    expected = adjusted * lift
    rate = np.maximum(expected, 1.0)
    noise = np.sqrt(rate + rate**2 / config.DISPERSION_K)
    window_scale = np.sqrt(noise**2 + (config.LIFT_UNCERTAINTY * expected) ** 2)
    scale = np.where(
        in_window,
        np.maximum(window_scale, base_scale * yearly),
        base_scale * yearly,
    )
    scale = np.maximum(scale, 1.0)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        z = (v - expected) / scale

    z[count < config.MIN_WEEKS] = np.nan

    return {
        "expected": expected,
        "scale": scale,
        "z": z,
        "weeks": count,
        "festival": festival,
        "lift": lift,
        "source": source,
        # What the model multiplied: expected = baseline x yearly x lift.
        "baseline": base_expected,
        "yearly": yearly,
    }


def _explain_v2(quantity, result, direction):

    reasons = explain(
        quantity, result["expected"], result["z"], direction, result["weeks"]
    )

    for i in np.flatnonzero(direction != ""):
        if result["festival"][i]:
            how = {
                "festival": "learned from earlier years",
                "pooled": "pooled from other festivals",
                "none": "no earlier festival to learn from, lift 1",
            }[result["source"][i]]
            reasons[i] = (
                f"{reasons[i]}; {result['festival'][i]} window, "
                f"festival lift x{result['lift'][i]:.2f} ({how})"
            )

    return reasons


def _explanations_v2(quantity, result, direction, severity, z_spike=None):
    """The structured explanation per day (src/explanation.py, JSON text)."""

    out = np.full(len(direction), "", dtype=object)

    for i in np.flatnonzero(direction != ""):
        out[i] = explain_shape.dumps(
            explain_shape.sales_day(
                direction=str(direction[i]),
                quantity=quantity[i],
                expected=result["expected"][i],
                scale=result["scale"][i],
                z=result["z"][i],
                weeks=result["weeks"][i],
                severity=str(severity[i]),
                z_spike=z_spike,
                festival=str(result["festival"][i]),
                festival_lift=result["lift"][i],
                lift_source=str(result["source"][i]),
                baseline=result["baseline"][i],
                yearly=result["yearly"][i],
            )
        )

    return out


def detect(df, fill_missing_as_zero=True, z_spike=None, calendar=None):
    """
    Score every product/warehouse series with the festival-aware model.

    Same input, same (scores, skipped) return, same rules for short series and
    feed gaps as src.sales_anomaly.detect. scores has the v1 columns plus
    festival (name, empty outside windows), festival_lift and lift_source
    ("festival", "pooled", "none").
    """

    calendar = load_calendar() if calendar is None else calendar
    data = normalize_columns(df)

    warehouse_days = {
        warehouse: pd.DatetimeIndex(days)
        for warehouse, days in data.groupby("warehouse")["date"].unique().items()
    }

    frames = []
    skipped = []

    for (product, warehouse), group in data.groupby(
        ["product", "warehouse"], sort=True
    ):
        days_of_data = group["date"].nunique()

        if days_of_data < config.MIN_SERIES_DAYS:
            log.warning(
                "Skipping %s / %s: %d days of data, need at least %d (8 weeks).",
                product,
                warehouse,
                days_of_data,
                config.MIN_SERIES_DAYS,
            )
            skipped.append((product, warehouse, days_of_data))
            continue

        reported = warehouse_days[warehouse]
        daily = group.groupby("date")["quantity"].sum()
        span = pd.date_range(daily.index.min(), reported.max(), freq="D")
        daily = daily.reindex(span)

        if fill_missing_as_zero:
            no_sale = daily.isna().to_numpy() & span.isin(reported)
            daily.iloc[no_sale] = 0.0

        quantity = daily.to_numpy()
        result = _score_series_v2(quantity, span, calendar)
        direction, severity = classify(
            quantity, result["expected"], result["z"], z_spike
        )

        frames.append(
            pd.DataFrame(
                {
                    "product": product,
                    "warehouse": warehouse,
                    "date": span,
                    "quantity": quantity,
                    "expected": result["expected"],
                    "scale": result["scale"],
                    "score": result["z"],
                    "is_anomaly": direction != "",
                    "severity": severity,
                    "direction": direction,
                    "run_start": run_starts(direction),
                    "reason": _explain_v2(quantity, result, direction),
                    "explanation": _explanations_v2(
                        quantity, result, direction, severity, z_spike
                    ),
                    "festival": result["festival"],
                    "festival_lift": result["lift"],
                    "lift_source": result["source"],
                }
            )
        )

    if not frames:
        empty = pd.DataFrame(columns=V2_COLUMNS)
        empty["is_anomaly"] = empty["is_anomaly"].astype(bool)
        empty["run_start"] = empty["run_start"].astype(bool)
        return empty, skipped

    return pd.concat(frames, ignore_index=True)[V2_COLUMNS], skipped


def tracking_params(calendar=None):
    """The v2 settings for an MLflow run (calendar summary and every v2 constant)."""

    calendar = load_calendar() if calendar is None else calendar

    names = (
        "YEARLY_LAG_DAYS",
        "YEARLY_BASE_SHIFT_DAYS",
        "YEARLY_WINDOW_DAYS",
        "YEARLY_MIN_PERIODS",
        "YEARLY_MIN_LEVEL",
        "YEARLY_RATIO_MIN",
        "YEARLY_RATIO_MAX",
        "LIFT_SMOOTHING_DAYS",
        "LIFT_MIN",
        "LIFT_MAX",
        "LIFT_UNCERTAINTY",
    )

    return {
        **{name.lower(): getattr(config, name) for name in names},
        "festival_calendar": calendar.fingerprint(),
        "festival_calendar_file": config.FESTIVAL_CALENDAR_PATH.name,
        "festival_extra_calendars": len(config.FESTIVAL_EXTRA_CALENDARS),
    }
