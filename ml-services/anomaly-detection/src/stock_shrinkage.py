"""
Stock shrinkage check (R15-K7): flag stock that disappears without a sale.

For each product and warehouse, between two inventory snapshots:

    received  = quantity of purchase orders received after the start snapshot,
                up to and including the end snapshot day
    sold      = units sold on the same days
    expected  = start on-hand + received - sold
    gap       = expected - actual on-hand     (the unexplained drop)

A pair is flagged when the gap is at least SHRINK_MIN_UNITS units AND at least
SHRINK_MIN_PCT of the expected on-hand (both in src/config.py). Severity
(high, medium, low) is set by the same two numbers; the rule is in the README.

Input: the three client-format files (inventory_snapshot.csv with at least two
snapshot dates, sales_history.csv, purchase_order_history.csv). Missing or
invalid data is never guessed: the pair is skipped and the skip is counted.

Each run is logged to MLflow the same way as the sales anomaly runs (see
src/sales_anomaly_tracking.py); without MLFLOW_TRACKING_URI nothing is logged.

With --incidents (R16-K9) the flagged windows become incidents of type
shrinkage next to the sales and shipment ones: one SKU at one warehouse that
loses stock on several snapshots in a row is one incident that opens, updates
and resolves (src/sales_incidents.py), published as anomaly.incident events and
queryable through the API. A flag is dated the end snapshot of its window.
--windows N checks the last N pairs of consecutive snapshot dates of the file
(each uses only the data up to its own end date). The database comes from
ANOMALY_DATABASE_URL; run `alembic upgrade head` first. Re-running the same
file publishes nothing new.

Run from ml-services/anomaly-detection:

    python -m src.stock_shrinkage --inventory inventory.csv \
        --sales sales_history.csv --purchase-orders purchase_order_history.csv
"""

import argparse
import itertools
import logging
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from . import explanation as explain_shape
from .sales_anomaly_tracking import safe_log_run

log = logging.getLogger("stock_shrinkage")

SERVICE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = SERVICE_ROOT / "output" / "stock_shrinkage_flags.csv"

SHRINK_NAMES = (
    "SHRINK_MIN_UNITS",
    "SHRINK_MIN_PCT",
    "SHRINK_MEDIUM_UNITS",
    "SHRINK_MEDIUM_PCT",
    "SHRINK_HIGH_UNITS",
    "SHRINK_HIGH_PCT",
)

# Why a pair was skipped. A pair is counted once, under the first reason that
# applies (this order).
SKIP_REASONS = (
    "missing_start_snapshot",
    "missing_end_snapshot",
    "duplicate_snapshot",
    "invalid_on_hand",
    "bad_sales_row",
    "bad_po_row",
    "no_sales_in_window",
    "negative_expected",
)

KEY = ["product_code", "warehouse_code"]

FLAG_COLUMNS = [
    "product_code",
    "warehouse_code",
    "start_date",
    "end_date",
    "start_on_hand",
    "received",
    "sold",
    "expected",
    "actual",
    "gap",
    "gap_pct",
    "severity",
    "explanation",
]

REQUIRED = {
    "inventory": (
        "snapshot_date",
        "product_code",
        "warehouse_code",
        "quantity_on_hand",
    ),
    "sales": ("sale_date", "product_code", "warehouse_code", "quantity_sold"),
    "purchase orders": (
        "product_code",
        "warehouse_code",
        "received_date",
        "quantity_ordered",
        "po_status",
    ),
}


@dataclass
class Result:
    """What one check found."""

    start: pd.Timestamp
    end: pd.Timestamp
    flags: pd.DataFrame
    checked: int = 0
    above_expected: int = 0
    unattributable_rows: int = 0
    undated_rows: int = 0
    skipped: Counter = field(default_factory=Counter)

    @property
    def skipped_total(self):
        return sum(self.skipped.values())

    def severity_counts(self):
        counts = self.flags["severity"].value_counts()

        return {s: int(counts.get(s, 0)) for s in ("high", "medium", "low")}


def shrink_settings():
    """The thresholds in force, from src/config.py."""

    return {name.lower(): getattr(config, name) for name in SHRINK_NAMES}


def severity(gap, gap_pct):
    """high, medium or low. A level needs both its units and its share."""

    if gap >= config.SHRINK_HIGH_UNITS and gap_pct >= config.SHRINK_HIGH_PCT:
        return "high"

    if gap >= config.SHRINK_MEDIUM_UNITS and gap_pct >= config.SHRINK_MEDIUM_PCT:
        return "medium"

    return "low"


def is_flagged(gap, gap_pct):
    return gap >= config.SHRINK_MIN_UNITS and gap_pct >= config.SHRINK_MIN_PCT


def _prepare(df, name, date_col, qty_col):
    """Text columns to clean codes, a date (NaT if invalid) and a quantity (NaN if invalid)."""

    missing = [c for c in REQUIRED[name] if c not in df.columns]

    if missing:
        raise ValueError(f"The {name} file has no column {', '.join(missing)}")

    out = pd.DataFrame(index=df.index)

    for column in KEY:
        out[column] = df[column].fillna("").astype(str).str.strip()

    out["has_codes"] = (out[KEY[0]] != "") & (out[KEY[1]] != "")
    out["day"] = pd.to_datetime(
        df[date_col].fillna("").astype(str).str.strip(),
        format="%Y-%m-%d",
        errors="coerce",
    )

    number = pd.to_numeric(
        df[qty_col].fillna("").astype(str).str.strip(), errors="coerce"
    )
    valid = (
        number.notna()
        & np.isfinite(number)
        & (number >= 0)
        & (number == number.round())
    )
    out["qty"] = number.where(valid)

    return out


def _window_totals(rows, start, end):
    """
    Sum the quantity per product and warehouse over (start, end].

    Returns (totals, bad_keys, unattributable, undated): bad_keys are pairs with
    a row in the window whose quantity is invalid; unattributable counts rows in
    the window with no product or warehouse; undated counts rows with no valid
    date, which cannot be placed in any window.
    """

    undated = int(rows["day"].isna().sum())
    relevant = rows[(rows["day"] > start) & (rows["day"] <= end)]
    unattributable = int((~relevant["has_codes"]).sum())
    relevant = relevant[relevant["has_codes"]]

    bad = relevant[relevant["qty"].isna()]
    bad_keys = set(zip(bad[KEY[0]], bad[KEY[1]], strict=True))

    good = relevant[relevant["qty"].notna()]
    totals = good.groupby(KEY)["qty"].sum()

    return totals, bad_keys, unattributable, undated


def check(inventory, sales, orders, start, end):
    """
    Check every product and warehouse between the snapshots dated start and end.

    inventory, sales and orders are DataFrames read as text (dtype=str).
    """

    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()

    if not start < end:
        raise ValueError(
            "The start snapshot date must be before the end snapshot date."
        )

    snap = _prepare(inventory, "inventory", "snapshot_date", "quantity_on_hand")

    # A window date with no snapshot at all is a wrong date, not a clean run.
    snapshot_days = set(snap.loc[snap["has_codes"], "day"].dropna())
    no_snapshot = [d.date().isoformat() for d in (start, end) if d not in snapshot_days]

    if no_snapshot:
        raise ValueError(
            f"The inventory file has no snapshot on {', '.join(no_snapshot)}."
        )

    sold_rows = _prepare(sales, "sales", "sale_date", "quantity_sold")
    po_rows = _prepare(orders, "purchase orders", "received_date", "quantity_ordered")

    # Only received orders move stock. Open and cancelled ones are ignored,
    # whatever their dates.
    status = orders["po_status"].fillna("").astype(str).str.strip().str.lower()
    po_rows = po_rows[status == "received"]

    result = Result(start=start, end=end, flags=pd.DataFrame(columns=FLAG_COLUMNS))

    sold, bad_sales, lost, undated = _window_totals(sold_rows, start, end)
    result.unattributable_rows += lost
    result.undated_rows += undated
    received, bad_pos, lost, undated = _window_totals(po_rows, start, end)
    result.unattributable_rows += lost
    result.undated_rows += undated

    result.unattributable_rows += int(
        (~snap["has_codes"] & snap["day"].isin([start, end])).sum()
    )
    snap = snap[snap["has_codes"] & snap["day"].isin([start, end])]
    sides = {}

    for label, day in (("start", start), ("end", end)):
        rows = snap[snap["day"] == day]
        sides[label] = {
            "count": rows.groupby(KEY).size().to_dict(),
            "qty": rows.drop_duplicates(KEY, keep=False)
            .set_index(KEY)["qty"]
            .to_dict(),
        }

    keys = sorted(set(sides["start"]["count"]) | set(sides["end"]["count"]))
    flagged = []

    for key in keys:
        in_start = sides["start"]["count"].get(key, 0)
        in_end = sides["end"]["count"].get(key, 0)

        if in_start == 0:
            reason = "missing_start_snapshot"
        elif in_end == 0:
            reason = "missing_end_snapshot"
        elif in_start > 1 or in_end > 1:
            reason = "duplicate_snapshot"
        elif pd.isna(sides["start"]["qty"][key]) or pd.isna(sides["end"]["qty"][key]):
            reason = "invalid_on_hand"
        elif key in bad_sales:
            reason = "bad_sales_row"
        elif key in bad_pos:
            reason = "bad_po_row"
        elif key not in sold.index:
            reason = "no_sales_in_window"
        else:
            reason = None

        if reason is not None:
            result.skipped[reason] += 1
            continue

        start_on_hand = int(sides["start"]["qty"][key])
        actual = int(sides["end"]["qty"][key])
        units_received = int(received.get(key, 0))
        units_sold = int(sold[key])
        expected = start_on_hand + units_received - units_sold

        if expected < 0:
            # More was sold than was ever there: a data problem.
            result.skipped["negative_expected"] += 1
            continue

        gap = expected - actual
        gap_pct = gap / expected if expected > 0 else 0.0

        result.checked += 1

        if gap < 0:
            result.above_expected += 1

        if is_flagged(gap, gap_pct):
            row = {
                "product_code": key[0],
                "warehouse_code": key[1],
                "start_date": start.date().isoformat(),
                "end_date": end.date().isoformat(),
                "start_on_hand": start_on_hand,
                "received": units_received,
                "sold": units_sold,
                "expected": expected,
                "actual": actual,
                "gap": gap,
                "gap_pct": round(gap_pct, 4),
                "severity": severity(gap, gap_pct),
            }
            flagged.append(
                {
                    **row,
                    # Why it fired (R16-K10), from the numbers above.
                    "explanation": explain_shape.dumps(
                        explain_shape.shrinkage_window(row)
                    ),
                }
            )

    if flagged:
        result.flags = (
            pd.DataFrame(flagged, columns=FLAG_COLUMNS)
            .sort_values(
                ["gap", "product_code", "warehouse_code"], ascending=[False, True, True]
            )
            .reset_index(drop=True)
        )

    if result.unattributable_rows:
        log.warning(
            "%d inventory, sales or purchase order rows in the window have no "
            "product or warehouse code and could not be matched to a pair.",
            result.unattributable_rows,
        )

    if result.undated_rows:
        log.warning(
            "%d sales or purchase order rows have no valid date and were not "
            "counted in any window.",
            result.undated_rows,
        )

    for reason in SKIP_REASONS:
        if result.skipped[reason]:
            log.warning("Skipped %d pairs: %s.", result.skipped[reason], reason)

    return result


def latest_snapshot_dates(inventory):
    """The two most recent snapshot dates in the file, (start, end)."""

    if "snapshot_date" not in inventory.columns:
        raise ValueError("The inventory file has no column snapshot_date")

    days = pd.to_datetime(
        inventory["snapshot_date"].fillna("").astype(str).str.strip(),
        format="%Y-%m-%d",
        errors="coerce",
    ).dropna()
    days = sorted(days.unique())

    if len(days) < 2:
        raise ValueError(
            "The inventory file needs at least two snapshot dates; "
            f"it has {len(days)}. Pass --start and --end if the dates are in "
            "different files."
        )

    return pd.Timestamp(days[-2]), pd.Timestamp(days[-1])


def snapshot_windows(inventory, count=1):
    """The last `count` pairs of consecutive snapshot dates, oldest first."""

    if count < 1:
        raise ValueError("The number of windows must be at least 1.")

    if "snapshot_date" not in inventory.columns:
        raise ValueError("The inventory file has no column snapshot_date")

    days = pd.to_datetime(
        inventory["snapshot_date"].fillna("").astype(str).str.strip(),
        format="%Y-%m-%d",
        errors="coerce",
    ).dropna()
    days = sorted(days.unique())

    if len(days) < 2:
        raise ValueError(
            "The inventory file needs at least two snapshot dates; "
            f"it has {len(days)}. Pass --start and --end if the dates are in "
            "different files."
        )

    pairs = [(pd.Timestamp(a), pd.Timestamp(b)) for a, b in itertools.pairwise(days)]

    return pairs[-count:]


def merge_results(results):
    """One Result for several windows: the flags together, the counts added."""

    merged = Result(
        start=results[0].start,
        end=results[-1].end,
        flags=pd.concat([r.flags for r in results], ignore_index=True)
        if any(len(r.flags) for r in results)
        else pd.DataFrame(columns=FLAG_COLUMNS),
    )

    for r in results:
        merged.checked += r.checked
        merged.above_expected += r.above_expected
        merged.unattributable_rows += r.unattributable_rows
        merged.skipped.update(r.skipped)

    # The same undated rows are met in every window: count them once.
    merged.undated_rows = max(r.undated_rows for r in results)

    return merged


def check_windows(inventory, sales, orders, count=1):
    """check() for the last `count` snapshot windows, as one Result."""

    return merge_results(
        [
            check(inventory, sales, orders, a, b)
            for a, b in snapshot_windows(inventory, count)
        ]
    )


def incident_anomalies(flags):
    """
    The flagged windows as anomaly days for the incident tables
    (src/sales_incidents.py, family shrinkage): dated the end snapshot.
    """

    return pd.DataFrame(
        {
            "product": flags["product_code"],
            "warehouse": flags["warehouse_code"],
            "date": pd.to_datetime(flags["end_date"]),
            "severity": flags["severity"],
            "gap": flags["gap"],
            "gap_pct": flags["gap_pct"],
            "expected": flags["expected"],
            "actual": flags["actual"],
            "explanation": flags["explanation"],
        }
    )


def track_incidents(
    result,
    engine,
    publisher=None,
    last_days=None,
    dry_run=False,
):
    """
    Group the flags of a run into shrinkage incidents and send their events.

    Also when nothing is flagged: quiet incidents must resolve (as of the end
    snapshot). Returns the summary of sales_incidents.track().
    """

    from . import sales_incidents

    return sales_incidents.track(
        engine,
        incident_anomalies(result.flags),
        result.end,
        publisher=publisher,
        last_days=last_days,
        dry_run=dry_run,
        settings=sales_incidents.shrinkage_settings(),
        family=sales_incidents.SHRINKAGE,
        require_explanation=True,
    )


def incident_line(tracking, dry_run, error=None):
    """The part of the run line about incidents (empty without --incidents)."""

    if error is not None:
        return f"  incidents: FAILED ({error})"

    if tracking is None:
        return ""

    return (
        f"  incidents: {tracking['opened']} opened, {tracking['updated']} updated, "
        f"{tracking['resolved']} resolved, "
        f"{tracking['suppressed_by_cooldown']} held by cooldown, "
        f"{tracking['skipped_ids']} not usable as incidents, "
        f"{'would send' if dry_run else 'sent'} "
        f"{tracking['events_created'] if dry_run else tracking['events_sent']} events"
    )


def summary_line(result):
    counts = result.severity_counts()
    skipped = ", ".join(f"{k} {v}" for k, v in result.skipped.items()) or "none"

    return (
        f"window: {result.start.date()} to {result.end.date()}  "
        f"checked: {result.checked}  "
        f"flagged: {len(result.flags)} "
        f"(high {counts['high']}, medium {counts['medium']}, low {counts['low']})  "
        f"above expected: {result.above_expected}  "
        f"skipped: {result.skipped_total} ({skipped})  "
        f"unmatched rows: {result.unattributable_rows}  "
        f"undated rows: {result.undated_rows}"
    )


def log_to_mlflow(result, files, tracking=None):
    """Log this run to MLflow. Never raises."""

    metrics = {
        "pairs_checked": result.checked,
        "pairs_skipped": result.skipped_total,
        "above_expected": result.above_expected,
        "unmatched_rows": result.unattributable_rows,
        "undated_rows": result.undated_rows,
        "units_unexplained": int(result.flags["gap"].sum()) if len(result.flags) else 0,
    }

    for reason in SKIP_REASONS:
        metrics[f"skipped_{reason}"] = result.skipped.get(reason, 0)

    if tracking is not None:
        metrics.update(
            {
                "incidents_opened": tracking["opened"],
                "incidents_updated": tracking["updated"],
                "incidents_resolved": tracking["resolved"],
                "incident_suppressed_by_cooldown": tracking["suppressed_by_cooldown"],
                "incident_skipped_ids": tracking["skipped_ids"],
                "incident_events_sent": tracking["events_sent"],
            }
        )

    return safe_log_run(
        "stock-shrinkage",
        params={**shrink_settings(), **files},
        data_start=result.start.date().isoformat(),
        data_end=result.end.date().isoformat(),
        severities=result.severity_counts(),
        metrics=metrics,
        texts={"flags.csv": result.flags.to_csv(index=False)},
        tags={"run_kind": "shrinkage"},
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--inventory", required=True, help="inventory_snapshot.csv")
    parser.add_argument("--sales", required=True, help="sales_history.csv")
    parser.add_argument(
        "--purchase-orders", required=True, help="purchase_order_history.csv"
    )
    parser.add_argument(
        "--start", help="start snapshot date (default: second latest in the file)"
    )
    parser.add_argument("--end", help="end snapshot date (default: latest in the file)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="flags CSV to write")
    parser.add_argument(
        "--windows",
        type=int,
        default=1,
        help="Check the last N pairs of consecutive snapshot dates (default 1: "
        "the latest). Not with --start and --end.",
    )
    parser.add_argument(
        "--incidents",
        action="store_true",
        help="Also group the flags into shrinkage incidents (open, updated, "
        "resolved), kept in Postgres, and publish one anomaly.incident event "
        "per state change. Needs ANOMALY_DATABASE_URL and `alembic upgrade head`.",
    )
    parser.add_argument(
        "--last-days",
        type=int,
        default=None,
        help="Only send incident events for flags from the last N days up to the "
        "latest snapshot; older ones are recorded as skipped. Needed on the "
        "first --incidents run.",
    )
    parser.add_argument(
        "--publish-all",
        action="store_true",
        help="First --incidents run only: send the whole history on purpose.",
    )
    parser.add_argument(
        "--incident-events-log",
        default=None,
        help="Write the anomaly.incident events to this JSON-lines file as well "
        "(or instead of Kafka with --no-kafka).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-kafka", action="store_true")
    args = parser.parse_args(argv)

    if bool(args.start) != bool(args.end):
        parser.error("--start and --end go together: pass both or neither.")

    if args.windows < 1:
        parser.error("--windows must be at least 1")

    if args.windows > 1 and args.start:
        parser.error("--windows cannot be used with --start and --end.")

    if args.last_days is not None and args.last_days < 1:
        parser.error("--last-days must be at least 1")

    if args.last_days is not None and args.publish_all:
        parser.error("Use either --last-days or --publish-all, not both.")

    if (args.last_days is not None or args.publish_all) and not args.incidents:
        parser.error("--last-days and --publish-all are for --incidents runs.")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    incident_engine = None
    publishers = []

    if args.incidents:
        from sqlalchemy.exc import SQLAlchemyError

        from . import sales_incident_store, sales_incidents
        from .sales_anomaly_batch import (
            JsonlEventLog,
            KafkaSalesEventPublisher,
        )
        from .sales_incident_events import EVENT_TYPE as INCIDENT_EVENT_TYPE

        try:
            incident_engine = sales_incident_store.make_engine()

            with incident_engine.connect() as conn:
                empty = sales_incident_store.is_empty(
                    conn, sales_incidents.FAMILY_TYPES[sales_incidents.SHRINKAGE]
                )
        except sales_incident_store.IncidentDatabaseNotConfigured as error:
            parser.error(str(error))
        except SQLAlchemyError as error:
            parser.error(
                "Cannot use the incident tables (is the database up and "
                f"`alembic upgrade head` done?): {error.__class__.__name__}"
            )

        if (
            empty
            and args.last_days is None
            and not args.publish_all
            and not args.dry_run
        ):
            parser.error(
                "There is no shrinkage incident yet, so this would send the "
                "whole history as incident events. Pass --last-days N "
                "(recommended) or --publish-all."
            )

        if not args.dry_run:
            if not args.no_kafka:
                publishers.append(
                    KafkaSalesEventPublisher(
                        os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                        INCIDENT_EVENT_TYPE,
                    )
                )

            if args.incident_events_log:
                publishers.append(JsonlEventLog(args.incident_events_log))

            if not publishers:
                parser.error(
                    "Nothing to publish incident events to: drop --no-kafka or "
                    "set --incident-events-log."
                )

    tracking = None
    tracking_error = None

    try:
        inventory = pd.read_csv(args.inventory, dtype=str)
        sales = pd.read_csv(args.sales, dtype=str)
        orders = pd.read_csv(args.purchase_orders, dtype=str)

        if args.start and args.end:
            result = check(
                inventory,
                sales,
                orders,
                pd.Timestamp(args.start),
                pd.Timestamp(args.end),
            )
        else:
            result = check_windows(inventory, sales, orders, args.windows)

        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        result.flags.to_csv(out, index=False)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)

        return 2

    if incident_engine is not None:
        # Also when nothing is flagged: quiet incidents must resolve. A failure
        # here is reported and gives exit code 1; the flags file is already written.
        try:
            from .sales_anomaly_batch import FanOutPublisher

            tracking = track_incidents(
                result,
                incident_engine,
                publisher=FanOutPublisher(publishers),
                last_days=args.last_days,
                dry_run=args.dry_run,
            )
        except Exception as error:
            log.exception("Incident tracking failed.")
            tracking_error = type(error).__name__
        finally:
            for publisher in publishers:
                publisher.close()

            incident_engine.dispose()

    if not args.dry_run:
        log_to_mlflow(
            result,
            {
                "inventory": Path(args.inventory).name,
                "sales": Path(args.sales).name,
                "purchase_orders": Path(args.purchase_orders).name,
            },
            tracking,
        )

    print(summary_line(result) + incident_line(tracking, args.dry_run, tracking_error))
    print(f"flags written to {out}")

    return 1 if tracking_error else 0


if __name__ == "__main__":
    sys.exit(main())
