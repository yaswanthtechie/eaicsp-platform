"""
Synthetic generators of anomaly patterns the detectors were never tuned on (R16-K11).

Every earlier evaluation plants one-day spikes, one-day drops or a constant
slowdown of a few weeks. The generators here plant other shapes:

    gradual_drift        a slow move to a new level over two to three weeks (or
                         weeks, for shipments), then back to normal
    level_shift          a permanent jump to a new level (only its first days are
                         labelled; after that it is the new normal)
    intermittent_zeros   scattered single days of zero sales (zero shrinkage
                         days in between losses, slow weeks in between normal
                         weeks)
    multi_day_ramp       a climb (or fall) to a peak over a few days, then back
    festival_off_calendar  a festival-sized spike on a day the calendar does
                         not know (sales only)
    low_volume_noisy     slow, very noisy sellers (thinned shipments, small
                         stock) with a big event

Pattern shapes live in src/config.py (HELD_OUT_*). Seeds are derived from
HELD_OUT_SEED, the pattern and the dataset number, so the same call always
gives the same data. Synthetic only; no client file is read.

Every dataset comes with its events: the planted episodes with the days (or
weeks) on which a detector may be credited for them.

    start, end   the days of the episode that count as anomalous (the days of
                 a drift before half the move is done are not labelled)
    catch_end    the last day on which a first flag still counts as catching
                 it (for the sales level shift it is the end; for a shipment or
                 shrinkage level shift, which really goes on every week, end is
                 the last week and only the first weeks count for catching it)

The base data of each detector is the data of its existing evaluation
(src/sales_anomaly_festival_eval.py, src/shipment_delay_eval.py), so nothing is
duplicated and the base behaviour is the one the detectors were tuned on.
"""

import hashlib
import math

import numpy as np
import pandas as pd

from . import config, shipment_delay_eval
from . import sales_anomaly_festival_eval as festival_eval
from .festival_calendar import load_calendar

SALES_PATTERNS = tuple(config.HELD_OUT_SALES_PATTERNS)
SHIPMENT_PATTERNS = tuple(config.HELD_OUT_SHIPMENT_PATTERNS)
SHRINKAGE_PATTERNS = tuple(config.HELD_OUT_SHRINK_PATTERNS)

PRODUCT_FORMAT = "SKU-{:06d}"


def _rng(kind, pattern, number):
    """The seeded generator of one dataset (kind, pattern name, dataset number)."""

    names = {
        "sales": SALES_PATTERNS,
        "shipment": SHIPMENT_PATTERNS,
        "shrinkage": SHRINKAGE_PATTERNS,
    }[kind]
    code = {"sales": 1, "shipment": 2, "shrinkage": 3}[kind]

    return np.random.default_rng(
        [config.HELD_OUT_SEED, code, names.index(pattern), number]
    )


def _draw(rng, bounds):
    return float(rng.uniform(*bounds))


def _int_draw(rng, bounds):
    return int(rng.integers(bounds[0], bounds[1] + 1))


def _place(rng, first, last, count, length, separation):
    """
    Up to `count` start positions in [first, last] for episodes `length` long
    (the last day of an episode is start + length - 1 <= last), at least
    `separation` days apart (end to start). Sorted.
    """

    pool = rng.permutation(np.arange(first, last - length + 2))
    chosen = []

    for start in pool:
        start = int(start)

        if all(
            start >= c + length + separation or c >= start + length + separation
            for c in chosen
        ):
            chosen.append(start)

        if len(chosen) == count:
            break

    return sorted(chosen)


def dataset_hash(frames):
    """
    Fingerprint of generated data: the SHA-256 of the text of every frame, in
    order. The same seed gives the same hash on every machine.
    """

    digest = hashlib.sha256()

    for frame in frames:
        # lineterminator: the same text on Windows as on Linux
        text = frame.to_csv(index=False, float_format="%.6g", lineterminator="\n")
        digest.update(text.encode())
        digest.update(b"\x00")

    return digest.hexdigest()[:16]


def _event(key, start, end, pattern, catch_end=None, loss=None):
    """
    loss = (first day, last day) of everything actually planted, when that is
    wider than the labelled days (stock shrinkage: a drift loses stock from its
    first day, so a window with any planted loss is a correct flag).
    """

    event = {
        "key": key,
        "start": pd.Timestamp(start),
        "end": pd.Timestamp(end),
        "catch_end": pd.Timestamp(end if catch_end is None else catch_end),
        "pattern": pattern,
    }

    if loss is not None:
        event["loss_start"] = pd.Timestamp(loss[0])
        event["loss_end"] = pd.Timestamp(loss[1])

    return event


# ---------------------------------------------------------------------
# sales
# ---------------------------------------------------------------------


def _half_move(profile):
    """First and last index where the move is at least half of its peak."""

    move = np.abs(np.asarray(profile) - 1.0)
    labelled = np.flatnonzero(move >= 0.5 * move.max())

    return int(labelled[0]), int(labelled[-1])


def _ramp(move, start, target, length):
    """Move linearly from 1 to target over `length` days from start."""

    for k in range(length):
        move[start + k] = 1 + (target - 1) * (k + 1) / length


def sales_dataset(pattern, number=0, calendar=None, plant=True):
    """
    (sales frame, events) for one sales pattern. The sales frame has sale_date,
    sku_id, warehouse and quantity_sold (three years of daily series, the first
    year is history); events is a list of dicts (see the module text) keyed
    (product, warehouse). With plant=False the same series and the same events
    are drawn but nothing is planted: the baseline of what a detector flags on
    those days by chance (see held_out_eval.background_rates).
    """

    spec = config.HELD_OUT_SALES_PATTERNS[pattern]
    calendar = load_calendar() if calendar is None else calendar
    rng = _rng("sales", pattern, number)
    dates = pd.date_range(config.HELD_OUT_SALES_START, config.HELD_OUT_SALES_END)
    n = len(dates)
    first = int(dates.get_loc(pd.Timestamp(config.HELD_OUT_FIRST_EVENT_DAY)))
    last = int(dates.get_loc(pd.Timestamp(config.HELD_OUT_LAST_EVENT_DAY)))
    window, _ = calendar.annotate(dates)
    yearly = 1 + festival_eval.YEARLY_SWING * np.sin(
        2 * np.pi * dates.day_of_year.to_numpy() / 365.25
    )
    separation = config.HELD_OUT_MIN_SEPARATION_DAYS
    low = pattern == "low_volume_noisy"
    dispersion = spec["dispersion"] if low else festival_eval.DISPERSION

    rows, events = [], []

    for i in range(config.HELD_OUT_SALES_SERIES):
        product = PRODUCT_FORMAT.format(i + 1)
        warehouse = festival_eval.WAREHOUSES[i % len(festival_eval.WAREHOUSES)]
        key = (product, warehouse)
        base = _draw(rng, spec["base"] if low else config.HELD_OUT_SALES_BASE)
        trend = rng.uniform(-0.1, 0.2)
        affinity = rng.uniform(*festival_eval.SERIES_AFFINITY)

        lam = (
            base
            * festival_eval.WEEKDAY_FACTOR[dates.day_of_week.to_numpy()]
            * yearly
            * (1 + trend * np.arange(n) / n)
            * festival_eval.festival_lift(calendar, dates, rng, affinity)
        )
        lam = lam * rng.gamma(dispersion, 1 / dispersion, size=n)
        move = np.ones(n)
        zeros = []

        if pattern == "gradual_drift":
            for start in _place(rng, first, last, spec["episodes"], 21, separation):
                length = _int_draw(rng, spec["days"])
                target = (
                    _draw(rng, spec["up"])
                    if rng.random() < 0.5
                    else _draw(rng, spec["down"])
                )
                _ramp(move, start, target, length)
                a, b = _half_move(move[start : start + length])
                events.append(_event(key, dates[start + a], dates[start + b], pattern))

        elif pattern == "level_shift":
            (start,) = _place(rng, first, last - 60, 1, spec["label_days"], separation)
            target = (
                _draw(rng, spec["up"])
                if rng.random() < 0.5
                else _draw(rng, spec["down"])
            )
            move[start:] = target
            # Only the first label_days are anomalous. After that the new level
            # is the normal one, so a later flag is a false alarm.
            last_day = dates[start + spec["label_days"] - 1]
            events.append(_event(key, dates[start], last_day, pattern))

        elif pattern == "intermittent_zeros":
            for start in _place(
                rng, first, last, spec["episodes"], spec["span"], separation
            ):
                days = []
                wanted = _int_draw(rng, spec["zero_days"])

                for day in rng.permutation(spec["span"]):
                    if all(abs(int(day) - d) >= spec["min_gap"] for d in days):
                        days.append(int(day))

                    if len(days) == wanted:
                        break

                for day in sorted(days):
                    zeros.append(start + day)
                    events.append(
                        _event(key, dates[start + day], dates[start + day], pattern)
                    )

        elif pattern == "multi_day_ramp":
            for start in _place(rng, first, last, spec["episodes"], 10, separation):
                length = _int_draw(rng, spec["ramp_days"])
                target = (
                    _draw(rng, spec["up"])
                    if rng.random() < 0.5
                    else _draw(rng, spec["down"])
                )
                _ramp(move, start, target, length)

                for k in range(1, length):
                    move[start + length + k - 1] = (
                        1 + (target - 1) * (length - k) / length
                    )

                a, b = _half_move(move[start : start + 2 * length - 1])
                events.append(_event(key, dates[start + a], dates[start + b], pattern))

        elif pattern == "festival_off_calendar":
            ok = np.flatnonzero((window[:-1] < 0) & (window[1:] < 0))
            ok = ok[(ok >= first) & (ok <= last)]
            chosen = []

            for day in rng.permutation(ok):
                if all(abs(int(day) - c) >= separation for c in chosen):
                    chosen.append(int(day))

                if len(chosen) == spec["episodes"]:
                    break

            for day in sorted(chosen):
                move[day] = _draw(rng, spec["spike"])
                move[day + 1] = _draw(rng, spec["rebound"])
                events.append(_event(key, dates[day], dates[day], pattern))

        elif pattern == "low_volume_noisy":
            for day in _place(rng, first, last, spec["episodes"], 1, separation):
                move[day] = _draw(rng, spec["spike"])
                events.append(_event(key, dates[day], dates[day], pattern))

        if not plant:
            move, zeros = np.ones(n), []

        qty = rng.poisson(lam * move).astype(float)

        for day in zeros:
            qty[day] = 0.0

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

    return pd.concat(rows, ignore_index=True), events


# ---------------------------------------------------------------------
# shipment delay
# ---------------------------------------------------------------------


def _week_profile(pattern, spec, rng, weeks):
    """
    {week offset: extra days} of one planted shipment episode, and
    (events as (first week, last week, catch week) offsets relative to the start).
    """

    peak = _int_draw(rng, spec["peak"])

    if pattern == "gradual_drift":
        steps = spec["weeks"]
        extra = {k: peak * (k + 1) / steps for k in range(steps)}
        labelled = [k for k, v in extra.items() if v >= 0.5 * peak]

        return extra, [(min(labelled), max(labelled), max(labelled))]

    if pattern == "level_shift":
        extra = {k: float(peak) for k in range(weeks)}
        label = spec["label_weeks"] - 1

        return extra, [(0, weeks - 1, label)]

    if pattern == "intermittent_zeros":
        slow = [2 * k for k in range(spec["slow_weeks"])]

        return {k: float(peak) for k in slow}, [(k, k, k) for k in slow]

    if pattern == "multi_day_ramp":
        steps = spec["weeks"]
        half = (steps + 1) // 2
        extra = {k: peak * (min(k + 1, steps - k) / half) for k in range(steps)}
        labelled = [k for k, v in extra.items() if v >= 0.5 * peak]

        return extra, [(min(labelled), max(labelled), max(labelled))]

    steps = spec["weeks"]  # low_volume_noisy

    return {k: float(peak) for k in range(steps)}, [(0, steps - 1, steps - 1)]


def shipment_dataset(pattern, number=0):
    """
    (rows, events) for one shipment pattern: the shipment history as text
    columns (see shipment_delay_eval.make_shipments) with a `slowed` flag per
    shipment, and the events keyed ("carrier", name) or
    ("lane", origin_city, warehouse_id) with Monday dates.
    """

    spec = config.HELD_OUT_SHIPMENT_PATTERNS[pattern]
    rng = _rng("shipment", pattern, number)
    weeks = config.HELD_OUT_SHIPMENT_WEEKS
    base_seed = int(rng.integers(0, 2**31 - 1))
    rows, _ = shipment_delay_eval.make_shipments(base_seed, weeks=weeks, plants=0)

    if "keep" in spec:
        rows = rows[rng.random(len(rows)) < spec["keep"]].reset_index(drop=True)

    start0 = pd.Timestamp(shipment_delay_eval.START)
    actual = pd.to_datetime(rows["actual_delivery_date"])
    week_index = ((actual - start0).dt.days // 7).to_numpy()

    carriers = rows["carrier_name"].to_numpy()
    lanes = list(zip(rows["origin_city"], rows["warehouse_id"], strict=True))
    lane_text = np.array([f"{o}|{w}" for o, w in lanes])

    volume = {}

    for scope, labels in (("carrier", carriers), ("lane", lane_text)):
        counts = pd.Series(labels).value_counts() / weeks

        for name, per_week in counts.items():
            volume[(scope, name)] = float(per_week)

    if "keep" in spec:
        pool = sorted(volume, key=lambda k: (-volume[k], k))[
            : 2 * config.HELD_OUT_SHIPMENT_ENTITIES
        ]
    else:
        pool = sorted(
            k
            for k, v in volume.items()
            if v >= 2 * config.SHIPMENT_MIN_WEEKLY_SHIPMENTS
        )

    order = rng.permutation(len(pool))
    entities = [pool[i] for i in order[: config.HELD_OUT_SHIPMENT_ENTITIES]]
    extra_days = np.zeros(len(rows), dtype=int)
    slowed = np.zeros(len(rows), dtype=int)
    events = []
    first = config.HELD_OUT_SHIPMENT_FIRST_WEEK

    span_of = {
        "gradual_drift": spec.get("weeks", 0),
        "multi_day_ramp": spec.get("weeks", 0),
        "intermittent_zeros": 2 * spec.get("slow_weeks", 0),
        "low_volume_noisy": spec.get("weeks", 0),
        "level_shift": 8,
    }[pattern]

    for scope, name in entities:
        hit = (carriers if scope == "carrier" else lane_text) == name
        start = int(rng.integers(first, weeks - span_of - 1))
        offsets, labelled = _week_profile(pattern, spec, rng, weeks - start)

        for offset, days in offsets.items():
            days = round(days)

            if days < 1:
                continue

            mask = hit & (week_index == start + offset)
            extra_days[mask] += days
            slowed[mask] = 1

        if scope == "carrier":
            key = ("carrier", name)
        else:
            origin, warehouse = name.split("|")
            key = ("lane", origin, warehouse)

        for a, b, catch in labelled:
            events.append(
                _event(
                    key,
                    start0 + pd.Timedelta(weeks=start + a),
                    start0 + pd.Timedelta(weeks=start + b),
                    pattern,
                    catch_end=start0 + pd.Timedelta(weeks=start + catch),
                )
            )

    shift = pd.to_timedelta(extra_days, unit="D")
    rows = rows.copy()

    for column in ("planned_delivery_date", "dispatch_date"):
        shifted = pd.to_datetime(rows[column]) - shift
        rows[column] = shifted.dt.strftime("%Y-%m-%d")

    rows["slowed"] = slowed.astype(str)

    return rows, events


# ---------------------------------------------------------------------
# stock shrinkage
# ---------------------------------------------------------------------

SHRINK_START = pd.Timestamp("2026-01-05")


def _loss_plan(pattern, spec, rng, days):
    """
    (share of stock lost per day, events as (first labelled day, last labelled
    day, catch day, first day with a loss, last day with a loss))
    for one series.
    """

    share = np.zeros(days)
    first, last = config.HELD_OUT_SHRINK_FIRST_DAY, days - 1
    gap = config.HELD_OUT_MIN_SEPARATION_DAYS
    events = []

    if pattern == "known_one_off":
        for start in _place(rng, first, last, spec["episodes"], 1, gap):
            share[start] = _draw(rng, spec["share"])
            events.append((start, start, start, start, start))

    elif pattern == "gradual_drift":
        for start in _place(rng, first, last, spec["episodes"], 21, gap):
            length = _int_draw(rng, spec["days"])
            peak = _draw(rng, spec["peak"])

            for k in range(length):
                share[start + k] = peak * (k + 1) / length

            a, b = _half_move(share[start : start + length] + 1.0)
            events.append((start + a, start + b, start + b, start, start + length - 1))

    elif pattern == "level_shift":
        (start,) = _place(rng, first, last - 60, 1, spec["label_days"], gap)
        share[start:] = _draw(rng, spec["share"])
        events.append(
            (start, days - 1, start + spec["label_days"] - 1, start, days - 1)
        )

    elif pattern == "intermittent_zeros":
        for start in _place(rng, first, last, spec["episodes"], spec["span"], gap):
            count = _int_draw(rng, spec["loss_days"])
            chosen = sorted(
                int(d) for d in rng.choice(spec["span"], size=count, replace=False)
            )

            for day in chosen:
                share[start + day] = _draw(rng, spec["share"])
                events.append(
                    (start + day, start + day, start + day, start + day, start + day)
                )

    elif pattern == "multi_day_ramp":
        for start in _place(rng, first, last, spec["episodes"], 10, gap):
            length = _int_draw(rng, spec["ramp_days"])
            peak = _draw(rng, spec["peak"])
            profile = [peak * (k + 1) / length for k in range(length)] + [
                peak * (length - k) / length for k in range(1, length)
            ]
            share[start : start + len(profile)] = profile
            a, b = _half_move(np.array(profile) + 1.0)
            events.append(
                (start + a, start + b, start + b, start, start + len(profile) - 1)
            )

    else:  # low_volume_noisy
        for start in _place(rng, first, last, spec["episodes"], 1, gap):
            share[start] = _draw(rng, spec["share"])
            events.append((start, start, start, start, start))

    return share, events


def shrinkage_dataset(pattern, number=0):
    """
    (inventory, sales, orders, events) for one shrinkage pattern, as text
    columns in the client format (see src/stock_shrinkage.py). Stock goes down
    with sales, up with received orders, and by the planted losses; a snapshot
    is taken every HELD_OUT_SNAPSHOT_DAYS days. Events are keyed
    (product, warehouse) with the days of the planted losses.
    """

    spec = config.HELD_OUT_SHRINK_PATTERNS[pattern]
    rng = _rng("shrinkage", pattern, number)
    days = config.HELD_OUT_SHRINK_DAYS
    snap_every = config.HELD_OUT_SNAPSHOT_DAYS
    low = pattern == "low_volume_noisy"
    inventory, sales, orders, events = [], [], [], []

    for i in range(config.HELD_OUT_SHRINK_SERIES):
        product = PRODUCT_FORMAT.format(i + 1)
        warehouse = festival_eval.WAREHOUSES[i % len(festival_eval.WAREHOUSES)]
        key = (product, warehouse)
        demand = _draw(rng, spec["demand"] if low else config.HELD_OUT_SHRINK_DEMAND)
        stock = (
            _int_draw(rng, spec["stock"])
            if low
            else _int_draw(rng, config.HELD_OUT_SHRINK_START_STOCK)
        )
        reorder = math.ceil(demand * 7) + 5
        batch = math.ceil(demand * 28) + 20
        share, plan = _loss_plan(pattern, spec, rng, days)
        arriving = 0

        for day in range(days):
            date = (SHRINK_START + pd.Timedelta(days=day)).strftime("%Y-%m-%d")

            if arriving:
                stock += arriving
                orders.append((product, warehouse, date, arriving, "received"))
                arriving = 0

            sold = min(int(rng.poisson(demand)), stock)
            stock -= sold

            if sold:
                sales.append((date, product, warehouse, sold))

            loss = int(share[day] * stock)
            loss += min(
                int(rng.poisson(config.HELD_OUT_SHRINK_NATURAL_LOSS)), stock - loss
            )
            stock -= loss

            if stock <= reorder:
                arriving = batch

            if day % snap_every == 0:
                inventory.append((date, product, warehouse, stock))

        for a, b, catch, first_loss, last_loss in plan:
            events.append(
                _event(
                    key,
                    SHRINK_START + pd.Timedelta(days=a),
                    SHRINK_START + pd.Timedelta(days=b),
                    pattern,
                    catch_end=SHRINK_START + pd.Timedelta(days=catch),
                    loss=(
                        SHRINK_START + pd.Timedelta(days=first_loss),
                        SHRINK_START + pd.Timedelta(days=last_loss),
                    ),
                )
            )

    def frame(rows, columns):
        return pd.DataFrame(rows, columns=columns).astype(str)

    return (
        frame(
            inventory,
            ["snapshot_date", "product_code", "warehouse_code", "quantity_on_hand"],
        ),
        frame(sales, ["sale_date", "product_code", "warehouse_code", "quantity_sold"]),
        frame(
            orders,
            [
                "product_code",
                "warehouse_code",
                "received_date",
                "quantity_ordered",
                "po_status",
            ],
        ),
        events,
    )
