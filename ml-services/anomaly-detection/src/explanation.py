"""
A short, structured reason for every anomaly (R16-K10).

A planner who sees an alert must know why it fired without opening a notebook.
Every detector (sales v1 and v2, shipment delay, stock shrinkage, systemic)
fills the same shape for each anomaly it flags:

    expected        what the detector expected (a number)
    observed        what it saw (a number)
    deviation       {"value", "unit"}: unit "z" (z-score) or "pct" (percent
                    above (+) or below (-) the expected value)
    threshold_used  {"metric", "value"}: the limit that was crossed
    context         what the detector used: scalars only (festival window,
                    cause split, baseline, settings)
    top_factors     [{"name", "contribution"}], ranked, contributions are
                    shares from 0 to 1 that add up to at most 1
    summary         one line of plain English

The detectors already compute the baseline, the scale and the score; the
builders below only put those numbers into the shape, they never recompute a
detection. They are pure functions: the same numbers give the same explanation
(keys are sorted and numbers are rounded when it is written as JSON).

The summary only uses numbers and the dates and warehouse ids the event already
carries. It never names a carrier, a city, a category or any other client text;
the event has those as their own fields.

In a results frame the explanation is a JSON string in the column
"explanation" ("" on days that are not anomalies); in the database and in the
events it is an object.
"""

import json
import math
import numbers
import re
from collections.abc import Mapping

from . import config

KEYS = (
    "expected",
    "observed",
    "deviation",
    "threshold_used",
    "context",
    "top_factors",
    "summary",
)
UNITS = ("z", "pct")

MAX_FACTORS = 5
SUMMARY_MAX_LENGTH = 240
NAME_MAX_LENGTH = 64
TEXT_MAX_LENGTH = 64
_WAREHOUSE = re.compile(r"WH-[A-Z]{3}-[0-9]{2}")


def _number(name, value):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a number.")  # noqa: TRY004 - ValueError, as the event builders

    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite.")

    return round(float(value), 4)


def _name(name, value):
    if not isinstance(value, str) or not value or len(value) > NAME_MAX_LENGTH:
        raise ValueError(f"{name} must be a text of 1 to {NAME_MAX_LENGTH} characters.")

    return value


def _scalar(key, value):
    """A context value: text (short), a finite number, a boolean or None."""

    if value is None or isinstance(value, bool):
        return value

    if isinstance(value, numbers.Integral):
        return int(value)

    if isinstance(value, numbers.Real):
        return _number(f"context.{key}", value)

    if isinstance(value, str) and len(value) <= TEXT_MAX_LENGTH:
        return value

    raise ValueError(
        f"context.{key} must be a short text, a number, a boolean or null."
    )


def _line(text):
    text = " ".join(str(text).split())

    if not text or len(text) > SUMMARY_MAX_LENGTH:
        raise ValueError(f"summary must be 1 to {SUMMARY_MAX_LENGTH} characters.")

    return text


def ranked(weights):
    """
    top_factors from {name: weight}: weights are normalised to shares, zero ones
    dropped, the biggest first (ties by name), at most MAX_FACTORS. Always the
    same list for the same weights.
    """

    clean = {}

    for name, weight in weights.items():
        weight = float(weight)

        if not math.isfinite(weight) or weight < 0:
            raise ValueError("A factor weight must be a finite number, 0 or more.")

        if weight > 0:
            clean[_name("factor name", name)] = weight

    total = sum(clean.values())

    if total <= 0:
        return []

    items = [(name, round(w / total, 4)) for name, w in clean.items()]
    items.sort(key=lambda item: (-item[1], item[0]))

    return [
        {"name": name, "contribution": share}
        for name, share in items[:MAX_FACTORS]
        if share > 0
    ]


def build(
    *,
    expected,
    observed,
    deviation,
    unit,
    threshold_metric,
    threshold_value,
    context,
    top_factors,
    summary,
):
    """Return a validated explanation (a plain dict, ready for JSON)."""

    return validate(
        {
            "expected": expected,
            "observed": observed,
            "deviation": {"value": deviation, "unit": unit},
            "threshold_used": {"metric": threshold_metric, "value": threshold_value},
            "context": dict(context),
            "top_factors": list(top_factors),
            "summary": summary,
        }
    )


def validate(value):
    """
    Return the explanation cleaned (numbers rounded), or raise ValueError. It
    must have exactly the keys in KEYS.
    """

    if not isinstance(value, Mapping):
        raise ValueError("An explanation must be an object.")  # noqa: TRY004

    if set(value) != set(KEYS):
        raise ValueError(f"An explanation must have exactly the keys {KEYS}.")

    deviation, threshold = value["deviation"], value["threshold_used"]

    if not isinstance(deviation, Mapping) or set(deviation) != {"value", "unit"}:
        raise ValueError("deviation must have value and unit.")

    if deviation["unit"] not in UNITS:
        raise ValueError(f"deviation.unit must be one of {UNITS}.")

    if not isinstance(threshold, Mapping) or set(threshold) != {"metric", "value"}:
        raise ValueError("threshold_used must have metric and value.")

    if not isinstance(value["context"], Mapping) or not value["context"]:
        raise ValueError("context must be a non-empty object.")

    factors = value["top_factors"]

    if not isinstance(factors, list) or len(factors) > MAX_FACTORS:
        raise ValueError(f"top_factors must be a list of at most {MAX_FACTORS}.")

    cleaned = []

    for factor in factors:
        if not isinstance(factor, Mapping) or set(factor) != {"name", "contribution"}:
            raise ValueError("A factor must have name and contribution.")

        share = _number("contribution", factor["contribution"])

        if not 0 <= share <= 1:
            raise ValueError("A contribution must be from 0 to 1.")

        cleaned.append(
            {"name": _name("factor name", factor["name"]), "contribution": share}
        )

    if sum(f["contribution"] for f in cleaned) > 1.001:
        raise ValueError("The contributions must add up to at most 1.")

    order = [(-f["contribution"], f["name"]) for f in cleaned]

    if order != sorted(order):
        raise ValueError("top_factors must be ranked, the biggest contribution first.")

    return {
        "expected": _number("expected", value["expected"]),
        "observed": _number("observed", value["observed"]),
        "deviation": {
            "value": _number("deviation.value", deviation["value"]),
            "unit": deviation["unit"],
        },
        "threshold_used": {
            "metric": _name("threshold_used.metric", threshold["metric"]),
            "value": _number("threshold_used.value", threshold["value"]),
        },
        "context": {
            _name("context key", str(k)): _scalar(str(k), v)
            for k, v in sorted(value["context"].items())
        },
        "top_factors": cleaned,
        "summary": _line(value["summary"]),
    }


def dumps(explanation):
    """The explanation as JSON text, always the same text for the same content."""

    return json.dumps(
        validate(explanation), sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def loads(value):
    """
    A validated explanation from JSON text or an object, or None when there is
    none (None, NaN, <NA> or an empty string). Raises ValueError when there is
    something that is not a valid explanation.
    """

    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None

    if isinstance(value, str):
        text = value.strip()

        if text in ("", "<NA>", "nan", "NaN", "None"):
            return None

        try:
            value = json.loads(text)
        except ValueError as error:
            raise ValueError("The explanation is not valid JSON.") from error

    # pandas NA and other missing markers have no truth value we can use.
    if not isinstance(value, Mapping):
        if getattr(value, "__class__", None).__name__ == "NAType":
            return None

        raise ValueError("An explanation must be an object.")

    return validate(value)


def stored(value):
    """What the database holds for an explanation: a dict, or None for none."""

    return loads(value)


# ---------------------------------------------------------------------
# sales (v1 and v2)
# ---------------------------------------------------------------------


def _pct(quantity, expected):
    return 100.0 * (float(quantity) / float(expected) - 1.0)


def _sign(value):
    return f"+{value:.1f}" if value >= 0 else f"{value:.1f}"


def sales_day(
    *,
    direction,
    quantity,
    expected,
    scale,
    z,
    weeks,
    severity,
    z_spike=None,
    festival=None,
    festival_lift=None,
    lift_source=None,
    baseline=None,
    yearly=None,
):
    """
    The explanation of one flagged sales day (a spike or a drop) from the
    numbers the detector already holds. v1 has no festival arguments; v2 passes
    the festival name ("" outside a window), its lift and where it came from,
    the weekday baseline and the yearly factor (expected = baseline x yearly x
    lift).
    """

    v2 = baseline is not None
    quantity, expected = float(quantity), float(expected)
    weeks = int(weeks)
    festival = " ".join(str(festival).split())[:40] if festival else ""
    in_window = bool(festival)

    context = {
        "detector": "sales_v2" if v2 else "sales_v1",
        "direction": direction,
        "severity": severity,
        "baseline": "same_weekday_median",
        "baseline_weeks": weeks,
        "scale": round(float(scale), 4),
        "z_score": round(float(z), 4),
        "threshold_source": "default" if z_spike is None else "custom",
    }

    if direction == "spike":
        limit = config.Z_SPIKE if z_spike is None else z_spike
        deviation, unit = float(z), "z"
        metric, level = "z_score", float(limit)
    else:
        deviation, unit = _pct(quantity, expected), "pct"
        metric, level = "share_of_expected", float(config.DROP_LOW)
        context["drop_min_expected"] = float(config.DROP_MIN_EXPECTED)

    factors = {"vs_same_weekday_median": 1.0}
    festival_text = ""

    if v2:
        context.update(
            {
                "festival": festival if in_window else None,
                "festival_lift": round(float(festival_lift), 4),
                "lift_source": lift_source or "none",
                "yearly_factor": round(float(yearly), 4),
                "baseline_expected": round(float(baseline), 4),
            }
        )

        if in_window:
            how = {
                "festival": "learned from earlier years",
                "pooled": "pooled from other festivals",
                "none": "no earlier festival to learn from",
            }.get(lift_source, "estimated")
            festival_text = (
                f" It is inside the {festival} window (festival lift "
                f"x{float(festival_lift):.2f}, {how})."
            )

        factors = _sales_v2_factors(quantity, baseline, yearly, festival_lift, expected)

    if direction == "spike":
        summary = (
            f"Sales spike: sold {quantity:.0f} vs about {expected:.0f} expected "
            f"(z {_sign(float(z))}, same weekday median of the last {weeks} weeks)."
        )
    else:
        summary = (
            f"Sales drop: sold {quantity:.0f} vs about {expected:.0f} expected "
            f"({_sign(deviation)}%, same weekday median of the last {weeks} weeks)."
        )

    if len(summary + festival_text) > SUMMARY_MAX_LENGTH:
        festival_text = ""  # the festival stays in context

    return build(
        expected=expected,
        observed=quantity,
        deviation=deviation,
        unit=unit,
        threshold_metric=metric,
        threshold_value=level,
        context=context,
        top_factors=ranked(factors),
        summary=summary + festival_text,
    )


def _sales_v2_factors(quantity, baseline, yearly, lift, expected):
    """
    How the move from the plain weekday baseline to what was seen splits over
    the parts of the v2 model, in log space (log(seen / baseline) = log(yearly)
    + log(festival lift) + log(seen / expected)): the size of each part, as a
    share of the sum of the sizes. An empty or zero part is left out.
    """

    def part(numerator, denominator):
        if numerator <= 0 or denominator <= 0:
            return 0.0

        return abs(math.log(numerator / denominator))

    parts = {
        "festival_lift": abs(math.log(float(lift))) if lift > 0 else 0.0,
        "yearly_trend": abs(math.log(float(yearly))) if yearly > 0 else 0.0,
        "vs_model_expectation": part(quantity, expected),
    }

    return parts if any(parts.values()) else {"vs_model_expectation": 1.0}


def with_threshold(value, metric_value, source):
    """
    The explanation (JSON text or dict) with another threshold, for a product
    class whose tuned threshold is stricter than the default (R16-K7): the day
    was flagged under it. Returns JSON text.
    """

    data = dict(loads(value))
    data["threshold_used"] = {**data["threshold_used"], "value": metric_value}
    data["context"] = {**data["context"], "threshold_source": source}

    return dumps(data)


def with_cause(value, cause, on_hand_min, floor, window_days):
    """
    A sales drop explanation with its cause (src/sales_anomaly_cause.py):
    stockout_driven, demand_driven or unknown, and the lowest on-hand seen in
    the window. A stockout also becomes the top factor, because the stock, not
    the demand, explains the drop. Returns JSON text.
    """

    data = dict(loads(value))
    context = {**data["context"], "cause": cause, "stockout_window_days": window_days}
    summary = data["summary"]

    if on_hand_min is not None:
        context["on_hand_min"] = float(on_hand_min)
        context["stockout_floor"] = float(floor)

    if cause == "stockout_driven":
        extra = f" Stockout driven: on hand fell to {float(on_hand_min):.0f}."
        data["top_factors"] = [{"name": "stockout", "contribution": 1.0}]
    elif cause == "demand_driven":
        extra = f" Demand driven: stock was there (low {float(on_hand_min):.0f})."
    else:
        extra = " Cause unknown: stock data is missing."

    # The cause line is short, but a long festival summary must never crash a
    # run: when the line does not fit, the cause stays in context only.
    if len(" ".join((summary + extra).split())) <= SUMMARY_MAX_LENGTH:
        summary += extra

    data["context"] = context
    data["summary"] = _line(summary)

    return dumps(data)


# ---------------------------------------------------------------------
# shipment delay
# ---------------------------------------------------------------------


def shipment_week(flag, settings):
    """
    The explanation of one flagged carrier or lane week. flag is a row of
    src.shipment_delay.detect_delays() (week_delay_days, baseline_delay_days,
    excess_days, score, shipments, baseline_weeks, baseline_shipments, scope,
    severity); settings the ShipmentSettings used.
    """

    scope = str(flag["scope"])
    mean, base = float(flag["week_delay_days"]), float(flag["baseline_delay_days"])
    excess = float(flag["excess_days"])
    shipments = int(flag["shipments"])
    baseline_weeks = int(flag["baseline_weeks"])
    where = "this lane" if scope == "lane" else "this carrier"

    return build(
        expected=base,
        observed=mean,
        deviation=float(flag["score"]),
        unit="z",
        threshold_metric="z_score",
        threshold_value=float(settings.z_low),
        context={
            "detector": "shipment_delay",
            "scope": scope,
            "severity": str(flag["severity"]),
            "shipments": shipments,
            "baseline_weeks": baseline_weeks,
            "baseline_shipments": int(flag["baseline_shipments"]),
            "excess_days": excess,
            "min_excess_days": float(settings.min_excess_days),
            "baseline": "mean_delay_of_earlier_weeks",
        },
        top_factors=ranked({"week_delay_vs_baseline": 1.0}),
        summary=(
            f"Shipment delay: deliveries took {mean:.1f} days late on average "
            f"vs {base:.1f} expected (+{excess:.1f} days, z {float(flag['score']):.1f}) "
            f"over {shipments} shipments; {where} is slower than in the "
            f"previous {baseline_weeks} weeks."
        ),
    )


# ---------------------------------------------------------------------
# stock shrinkage
# ---------------------------------------------------------------------


def shrinkage_window(flag):
    """
    The explanation of one flagged shrinkage window. flag is a row of
    src.stock_shrinkage.check().flags (start_on_hand, received, sold, expected,
    actual, gap, gap_pct, severity, start_date, end_date).
    """

    expected, actual = float(flag["expected"]), float(flag["actual"])
    gap, pct = float(flag["gap"]), float(flag["gap_pct"])

    return build(
        expected=expected,
        observed=actual,
        deviation=-100.0 * pct,
        unit="pct",
        threshold_metric="gap_pct",
        threshold_value=float(config.SHRINK_MIN_PCT),
        context={
            "detector": "stock_shrinkage",
            "severity": str(flag["severity"]),
            "start_date": str(flag["start_date"])[:10],
            "end_date": str(flag["end_date"])[:10],
            "start_on_hand": float(flag["start_on_hand"]),
            "received": float(flag["received"]),
            "sold": float(flag["sold"]),
            "gap_units": gap,
            "min_units": float(config.SHRINK_MIN_UNITS),
        },
        top_factors=ranked({"unaccounted_stock_loss": 1.0}),
        summary=(
            f"Stock shrinkage: on-hand should have been {expected:.0f} "
            f"(start {float(flag['start_on_hand']):.0f} + received "
            f"{float(flag['received']):.0f} - sold {float(flag['sold']):.0f}) "
            f"but {actual:.0f} were counted: {gap:.0f} units ({100 * pct:.1f}%) "
            "are unaccounted for."
        ),
    )


# ---------------------------------------------------------------------
# systemic
# ---------------------------------------------------------------------


def systemic_day(
    *,
    scope,
    warehouse,
    direction,
    classification,
    severity,
    flagged,
    eligible,
    share,
    impact,
    rows,
    rows_expected,
    judged,
    settings,
    missing,
):
    """
    The explanation of one systemic day (a warehouse or a category moving
    together, or a feed problem). The numbers are those the detector holds for
    the day (the flagged SKUs, the row counts and the share of rows lost).
    The category name is not used in the text: the event carries it.
    """

    # Client text never reaches the summary: only a well formed id is named.
    known = bool(warehouse) and _WAREHOUSE.fullmatch(str(warehouse))
    where = (
        f"warehouse {warehouse}"
        if scope == "warehouse" and known
        else ("a warehouse" if scope == "warehouse" else "a product category")
    )
    feed = classification == "data_issue"
    sign = -1.0 if direction == "drop" else 1.0
    have_rows = judged and rows_expected is not None and rows_expected > 0

    if feed and have_rows:
        expected, observed = float(rows_expected), float(rows)
        deviation = _pct(observed, expected)
        threshold = ("rows_vs_expected", float(settings.rows_drop_ratio))
        text = (
            f"Systemic {direction}: {where} sent {rows} rows vs about "
            f"{expected:.0f} expected ({_sign(deviation)}%)"
        )
    elif feed:
        expected, observed = 0.0, float(rows)
        deviation = -100.0 if rows == 0 else sign * 100.0 * float(share)
        threshold = ("rows_vs_expected", float(settings.rows_drop_ratio))
        text = f"Systemic {direction}: {where} sent {rows} rows today"
    else:
        expected, observed = 0.0, float(flagged)
        deviation = sign * 100.0 * float(share)
        threshold = ("share_of_skus", float(settings.share_threshold))
        text = (
            f"Systemic {direction}: {flagged} of {eligible} SKUs in {where} "
            f"moved together ({100 * float(share):.0f}%)"
        )

    verdict = (
        "looks like a data problem."
        if feed
        else "sales are present and moved together: a business event."
    )
    weights = {"skus_moved": float(share) if eligible else 0.0, "rows_missing": missing}

    if not any(weights.values()):
        weights = {"skus_moved": 1.0}

    return build(
        expected=expected,
        observed=observed,
        deviation=deviation,
        unit="pct",
        threshold_metric=threshold[0],
        threshold_value=threshold[1],
        context={
            "detector": "systemic",
            "scope": scope,
            "direction": direction,
            "classification": classification,
            "severity": severity,
            "skus_flagged": int(flagged),
            "skus_eligible": int(eligible),
            "share": round(float(share), 4),
            "impact": round(float(impact), 4),
            "rows_today": int(rows),
            "rows_expected": (
                round(float(rows_expected), 2) if rows_expected is not None else None
            ),
        },
        top_factors=ranked(weights),
        summary=f"{text}; {verdict}",
    )
