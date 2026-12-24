"""
Shipment delay anomalies by carrier and lane (R16-K4).

Catches a carrier or a route that suddenly gets slower than its own normal
pattern, before it shows up as late stock.

Input: shipment history in the client format (spec entity shipment_history):
shipment_id, origin_city, carrier_name, dispatch_date, planned_delivery_date,
actual_delivery_date, and the destination warehouse as destination_warehouse_code
(client code, e.g. MUM-01) or warehouse_id (canonical, e.g. WH-BOM-01; staged
rows carry both and the canonical one wins, as for the sales files).

Method (the numbers are in src/config.py, the reasons are in the README):

* delay = actual - planned delivery date in days, never below 0.
* A shipment counts in the week (Monday to Sunday) of its actual delivery, the
  day its delay is known.
* Two kinds of series are scored: each carrier (all its lanes), and each lane
  (origin city to destination warehouse, all carriers).
* For a week, the baseline is the shipments of the 8 weeks before it (only
  earlier weeks), without weeks already flagged for that series. The week is
  flagged when its mean delay is at least 3 standard errors above the baseline
  mean and at least 1 day above it. Severity high / medium / low needs both the
  standard-error score and the extra days of its level.
* A series with fewer than 5 delivered shipments in a week is skipped for that
  week, and so is a week with too little earlier history. Skipped weeks are
  counted, never flagged.
* Shipments without an actual delivery date (still in transit), with an invalid
  date or a missing carrier, origin or warehouse, and repeated shipment ids are
  left out and counted.

Pure logic: no Kafka, no database writes. Reading the staging database is
read-only (SELECT only).
"""

import json
import logging
import math
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd
import sqlalchemy as sa

from . import config
from . import explanation as explain_shape

log = logging.getLogger("shipment_delay")

TYPE = "shipment_delay"
SCOPES = ("carrier", "lane")
SEVERITY_ORDER = ("high", "medium", "low")

STAGING_ENTITY = "shipment_history"
STAGING_QUERY = (
    "SELECT canonical_record FROM client_ingest_staging "
    "WHERE entity_type = :entity ORDER BY id"
)

FLAG_COLUMNS = [
    "scope",
    "carrier",
    "origin_city",
    "warehouse",
    "week_start",
    "shipments",
    "week_delay_days",
    "baseline_delay_days",
    "baseline_shipments",
    "baseline_weeks",
    "excess_days",
    "score",
    "severity",
    "explanation",
]

REQUIRED_COLUMNS = (
    "carrier_name",
    "origin_city",
    "planned_delivery_date",
    "actual_delivery_date",
)

EXCLUSIONS = ("duplicates", "missing_fields", "missing_actual", "bad_dates")

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class ShipmentSettings:
    """The detection numbers (default: src/config.py)."""

    def __init__(self, **overrides):

        names = {
            "baseline_weeks": "SHIPMENT_BASELINE_WEEKS",
            "min_baseline_weeks": "SHIPMENT_MIN_BASELINE_WEEKS",
            "min_baseline_shipments": "SHIPMENT_MIN_BASELINE_SHIPMENTS",
            "min_weekly_shipments": "SHIPMENT_MIN_WEEKLY_SHIPMENTS",
            "sd_floor_days": "SHIPMENT_SD_FLOOR_DAYS",
            "z_low": "SHIPMENT_Z_LOW",
            "min_excess_days": "SHIPMENT_MIN_EXCESS_DAYS",
            "z_medium": "SHIPMENT_Z_MEDIUM",
            "medium_excess_days": "SHIPMENT_MEDIUM_EXCESS_DAYS",
            "z_high": "SHIPMENT_Z_HIGH",
            "high_excess_days": "SHIPMENT_HIGH_EXCESS_DAYS",
        }

        unknown = set(overrides) - set(names)

        if unknown:
            raise TypeError(f"Unknown setting: {sorted(unknown)}")

        for attribute, constant in names.items():
            value = overrides.get(attribute)
            setattr(
                self, attribute, getattr(config, constant) if value is None else value
            )

        if self.baseline_weeks < 1:
            raise ValueError("SHIPMENT_BASELINE_WEEKS must be at least 1.")

        if self.min_baseline_weeks < 1 or self.min_baseline_weeks > self.baseline_weeks:
            raise ValueError(
                "SHIPMENT_MIN_BASELINE_WEEKS must be between 1 and SHIPMENT_BASELINE_WEEKS."
            )

        if self.min_baseline_shipments < 2:
            raise ValueError("SHIPMENT_MIN_BASELINE_SHIPMENTS must be at least 2.")

        if self.min_weekly_shipments < 1:
            raise ValueError("SHIPMENT_MIN_WEEKLY_SHIPMENTS must be at least 1.")

        if self.sd_floor_days <= 0:
            raise ValueError("SHIPMENT_SD_FLOOR_DAYS must be above 0.")

        if not (self.z_low <= self.z_medium <= self.z_high):
            raise ValueError("Z_LOW <= Z_MEDIUM <= Z_HIGH is required.")

        if not (
            self.min_excess_days <= self.medium_excess_days <= self.high_excess_days
        ):
            raise ValueError(
                "MIN_EXCESS_DAYS <= MEDIUM_EXCESS_DAYS <= HIGH_EXCESS_DAYS is required."
            )

    def as_params(self):
        return dict(vars(self))


# ---------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------


def read_shipments(path):
    """Read one shipment CSV, or every CSV in a folder, as text."""

    path = Path(path)

    if path.is_dir():
        files = sorted(path.glob("*.csv"))

        if not files:
            raise FileNotFoundError(f"No .csv files in {path}")

        return pd.concat([pd.read_csv(f, dtype=str) for f in files], ignore_index=True)

    return pd.read_csv(path, dtype=str)


def staging_url(environ=None):
    """The client ingest connection URL from the environment; never from code."""

    url = (os.environ if environ is None else environ).get(
        config.CLIENT_INGEST_DATABASE_ENV
    )

    if not url:
        raise RuntimeError(
            f"{config.CLIENT_INGEST_DATABASE_ENV} is not set; see .env.example."
        )

    return url


def read_staging(engine=None):
    """
    The staged shipment rows (client_ingest_staging, entity shipment_history)
    as text columns. Read-only: one SELECT in a read-only transaction; nothing
    is ever written to staging.
    """

    own = engine is None
    engine = engine or sa.create_engine(staging_url(), pool_pre_ping=True)

    try:
        with engine.connect() as conn:
            if conn.dialect.name == "postgresql":
                conn.execute(sa.text("SET TRANSACTION READ ONLY"))

            rows = conn.execute(
                sa.text(STAGING_QUERY),
                {"entity": STAGING_ENTITY},
            ).all()
    finally:
        if own:
            engine.dispose()

    records = []

    for (record,) in rows:
        if isinstance(record, (str, bytes)):
            record = json.loads(record)

        if isinstance(record, dict):
            records.append(
                {k: ("" if v is None else str(v)) for k, v in record.items()}
            )

    return pd.DataFrame(records, dtype=str)


# ---------------------------------------------------------------------
# cleaning
# ---------------------------------------------------------------------


def _text(frame, name):
    if name not in frame.columns:
        return pd.Series("", index=frame.index)

    return frame[name].fillna("").astype(str).str.strip()


def _dates(series):
    """YYYY-MM-DD text as dates; anything else (blank, other format) is NaT."""

    text = series.fillna("").astype(str).str.strip()
    valid = text.map(lambda value: bool(_DATE.fullmatch(value)))

    return pd.to_datetime(text.where(valid), format="%Y-%m-%d", errors="coerce")


def prepare_shipments(raw):
    """
    Clean shipment rows read as text. Returns (shipments, excluded):

    shipments has carrier, origin_city, warehouse, actual (date), week_start
    (the Monday of the actual delivery week) and delay_days.
    excluded counts the rows left out, each row once, for the first reason:
    duplicates (a shipment_id seen again; the last row wins), missing_fields
    (no carrier, origin or warehouse), missing_actual (no actual delivery date:
    still in transit) and bad_dates (an invalid date, or delivered before it
    was dispatched), plus rows_read and rows_used.
    """

    missing = [c for c in REQUIRED_COLUMNS if c not in raw.columns]

    if (
        "warehouse_id" not in raw.columns
        and "destination_warehouse_code" not in raw.columns
    ):
        missing.append("destination_warehouse_code")

    if missing:
        raise ValueError(f"Shipment file is missing columns: {', '.join(missing)}")

    frame = pd.DataFrame(
        {
            "shipment_id": _text(raw, "shipment_id"),
            "carrier": _text(raw, "carrier_name"),
            "origin_city": _text(raw, "origin_city"),
        }
    )

    # Canonical columns win: staged rows carry both a client code and an id.
    canonical = _text(raw, "warehouse_id")
    frame["warehouse"] = canonical.where(
        canonical != "", _text(raw, "destination_warehouse_code")
    )
    frame["dispatch"] = (
        _dates(raw["dispatch_date"]) if "dispatch_date" in raw else pd.NaT
    )
    frame["planned"] = _dates(raw["planned_delivery_date"])
    frame["actual"] = _dates(raw["actual_delivery_date"])
    frame["actual_blank"] = _text(raw, "actual_delivery_date") == ""

    excluded = dict.fromkeys(EXCLUSIONS, 0)
    excluded["rows_read"] = len(frame)

    # A re-sent shipment counts once; the last row is the newest.
    has_id = frame["shipment_id"] != ""
    duplicate = has_id & frame.duplicated("shipment_id", keep="last")
    excluded["duplicates"] = int(duplicate.sum())
    frame = frame[~duplicate]

    no_fields = (
        (frame["carrier"] == "")
        | (frame["origin_city"] == "")
        | (frame["warehouse"] == "")
    )
    excluded["missing_fields"] = int(no_fields.sum())
    frame = frame[~no_fields]

    no_actual = frame["actual_blank"]
    excluded["missing_actual"] = int(no_actual.sum())
    frame = frame[~no_actual]

    bad = (
        frame["planned"].isna()
        | frame["actual"].isna()
        | (frame["dispatch"].notna() & (frame["actual"] < frame["dispatch"]))
    )
    excluded["bad_dates"] = int(bad.sum())
    frame = frame[~bad].copy()

    frame["delay_days"] = (
        (frame["actual"] - frame["planned"]).dt.days.clip(lower=0).astype(float)
    )
    frame["week_start"] = frame["actual"] - pd.to_timedelta(
        frame["actual"].dt.weekday, unit="D"
    )
    excluded["rows_used"] = len(frame)

    return (
        frame[
            [
                "carrier",
                "origin_city",
                "warehouse",
                "actual",
                "week_start",
                "delay_days",
            ]
        ].reset_index(drop=True),
        excluded,
    )


# ---------------------------------------------------------------------
# detection
# ---------------------------------------------------------------------


def severity_for(score, excess, settings):
    """high, medium or low; the score AND the extra days must reach the level."""

    if score >= settings.z_high and excess >= settings.high_excess_days:
        return "high"

    if score >= settings.z_medium and excess >= settings.medium_excess_days:
        return "medium"

    return "low"


def _score_series(by_week, settings, counts):
    """
    Score the weeks of one carrier or lane in time order. by_week maps a week
    start (Timestamp) to the array of that week's delays. Returns the flagged
    weeks as dicts; counts is updated in place.
    """

    flagged_weeks = set()
    found = []
    one_week = pd.Timedelta(days=7)

    for week in sorted(by_week):
        delays = by_week[week]

        if len(delays) < settings.min_weekly_shipments:
            counts["skipped_low_volume"] += 1
            continue

        # Only earlier weeks, and not the ones already flagged for this series.
        used = [
            w
            for w in (
                week - one_week * k for k in range(1, settings.baseline_weeks + 1)
            )
            if w in by_week and w not in flagged_weeks
        ]
        base = np.concatenate([by_week[w] for w in used]) if used else np.array([])

        if (
            len(used) < settings.min_baseline_weeks
            or len(base) < settings.min_baseline_shipments
        ):
            counts["skipped_no_baseline"] += 1
            continue

        counts["weeks_scored"] += 1

        baseline = float(base.mean())
        spread = max(float(base.std(ddof=1)), settings.sd_floor_days)
        mean = float(delays.mean())
        excess = mean - baseline
        score = excess / (spread / math.sqrt(len(delays)))

        if score >= settings.z_low and excess >= settings.min_excess_days:
            flagged_weeks.add(week)
            found.append(
                {
                    "week_start": week,
                    "shipments": len(delays),
                    "week_delay_days": round(mean, 3),
                    "baseline_delay_days": round(baseline, 3),
                    "baseline_shipments": len(base),
                    "baseline_weeks": len(used),
                    "excess_days": round(excess, 3),
                    "score": round(score, 3),
                    "severity": severity_for(score, excess, settings),
                }
            )

    return found


def detect_delays(shipments, settings=None):
    """
    Flag the weeks where a carrier or a lane is unusually slow.

    shipments: the frame from prepare_shipments(). Returns (flags, counts):
    flags has FLAG_COLUMNS, one row per flagged carrier-week or lane-week with
    its numbers (baseline delay, this week's delay, shipment count and the
    score); counts has weeks_scored, skipped_low_volume and skipped_no_baseline
    (series-weeks) and flagged by scope.
    """

    settings = settings or ShipmentSettings()
    counts = {"weeks_scored": 0, "skipped_low_volume": 0, "skipped_no_baseline": 0}
    rows = []

    for scope, keys in (
        ("carrier", ["carrier"]),
        ("lane", ["origin_city", "warehouse"]),
    ):
        for key, group in shipments.groupby(keys, sort=True):
            key = key if isinstance(key, tuple) else (key,)
            by_week = {
                week: part["delay_days"].to_numpy()
                for week, part in group.groupby("week_start")
            }

            for found in _score_series(by_week, settings, counts):
                rows.append(
                    {
                        "scope": scope,
                        "carrier": key[0] if scope == "carrier" else None,
                        "origin_city": key[0] if scope == "lane" else None,
                        "warehouse": key[1] if scope == "lane" else None,
                        **found,
                        # Why it fired (R16-K10), from the numbers above.
                        "explanation": explain_shape.dumps(
                            explain_shape.shipment_week(
                                {"scope": scope, **found}, settings
                            )
                        ),
                    }
                )

    flags = pd.DataFrame(rows, columns=FLAG_COLUMNS)

    if len(flags):
        flags = flags.sort_values(
            ["week_start", "scope", "carrier", "origin_city", "warehouse"],
            na_position="last",
        ).reset_index(drop=True)

    counts["flagged"] = {
        scope: int((flags["scope"] == scope).sum()) if len(flags) else 0
        for scope in SCOPES
    }

    return flags, counts


def severity_counts(flags):
    """Flagged weeks by severity, every severity present."""

    counts = dict.fromkeys(SEVERITY_ORDER, 0)

    if len(flags):
        for severity, count in flags["severity"].value_counts().items():
            counts[severity] = int(count)

    return counts


def analyse(raw, settings=None):
    """
    Clean the rows, detect, and return (flags, summary). The summary has the
    exclusion counts (duplicates, missing_fields, missing_actual, bad_dates,
    rows_read, rows_used), the scoring counts, severity_counts, data_start,
    data_end and as_of (the last delivery date, used to resolve incidents).
    """

    shipments, excluded = prepare_shipments(raw)
    flags, counts = detect_delays(shipments, settings)

    if len(shipments):
        data_start = shipments["actual"].min().date().isoformat()
        as_of = shipments["actual"].max()
        data_end = as_of.date().isoformat()
    else:
        data_start = data_end = as_of = None

    return flags, {
        **excluded,
        **counts,
        "severity_counts": severity_counts(flags),
        "data_start": data_start,
        "data_end": data_end,
        "as_of": as_of,
    }


def incident_anomalies(flags):
    """
    The flagged weeks as the rows the incident tracker takes (type
    shipment_delay): carrier, origin_city and warehouse (empty where the scope
    does not have them), date (the Monday of the week), severity, direction.
    """

    frame = flags[
        [
            "carrier",
            "origin_city",
            "warehouse",
            "week_start",
            "severity",
            "explanation",
        ]
    ].copy()
    frame = frame.rename(columns={"week_start": "date"})
    frame["direction"] = TYPE

    return frame.reset_index(drop=True)
