"""
Cause of a sales drop: stockout-driven or demand-driven (R16-K2).

A sales drop means one of two things: customers stopped buying, or there was
nothing on the shelf. For each DROP anomaly this module reads the on-hand of
the same product and warehouse from the inventory snapshots (the client-format
inventory_snapshot.csv, loaded with the same cleaning as the stock shrinkage
check, src/stock_shrinkage.py) and sets a cause:

    stockout_driven  the on-hand was at or below the floor on any snapshot day
                     of the window (STOCKOUT_ON_HAND_FLOOR, default 0)
    demand_driven    every snapshot day of the window has an on-hand above
                     the floor, so stock was available
    unknown          some day of the window has no usable snapshot and none of
                     the others was at the floor: nothing proves stock was there

The window is the drop day and the STOCKOUT_WINDOW_DAYS days before it
(src/config.py). A snapshot is end-of-day, so with the default of 1 day it
covers the stock the day started with and the stock it ended with.
A stockout seen at the start of the day counts even if the shelf was refilled by
the end of it (the sales fell because the day started empty).
A duplicate or invalid snapshot row is not guessed: that day counts as missing
(duplicates that agree, as in a re-sent file, count once).

An incident (a run of drop days) gets one incident_cause over its days found so
far: stockout_driven if any day was, demand_driven only if every day was,
otherwise unknown. The daily batch publishes an incident the first time it sees
it, so a stockout that starts later cannot change an event already sent; it
shows in the results file only.

Spikes get no cause (empty). The cause and the on-hand values used are stored
with each anomaly result (columns cause, on_hand_min, on_hand_used).

Run (from ml-services/anomaly-detection):
    python -m src.sales_anomaly_cause --sales <sales.csv> --inventory <inventory_snapshot.csv>
"""

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from . import explanation as explain_shape
from .sales_anomaly_versions import detect
from .stock_shrinkage import KEY, _prepare

log = logging.getLogger("sales_anomaly_cause")

STOCKOUT = "stockout_driven"
DEMAND = "demand_driven"
UNKNOWN = "unknown"
CAUSES = (STOCKOUT, DEMAND, UNKNOWN)

CAUSE_COLUMNS = ["cause", "on_hand_min", "on_hand_used"]

# Same aliases as the sales loader, so a canonical seed snapshot (sku_id,
# warehouse_id) loads as well as the client format (product_code, warehouse_code).
COLUMN_ALIASES = {"sku_id": "product_code", "warehouse_id": "warehouse_code"}

SERVICE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = SERVICE_ROOT / "output" / "sales_anomaly_causes.csv"


def load_on_hand(inventory):
    """
    Return {(product, warehouse, day): on-hand} from an inventory snapshot
    frame read as text (dtype=str). The columns are product_code and
    warehouse_code (client format) or sku_id and warehouse_id (seed format).
    Duplicate rows for one day that agree count once (a re-sent file); the value
    is None when they disagree or the quantity is invalid (not guessed). Rows
    without a code or a valid date are left out.
    """

    # Canonical columns win, as in the sales loader: staged rows carry both.
    for alias, name in COLUMN_ALIASES.items():
        if alias in inventory.columns:
            inventory = inventory.drop(columns=[name], errors="ignore").rename(
                columns={alias: name}
            )

    snap = _prepare(inventory, "inventory", "snapshot_date", "quantity_on_hand")
    snap = snap[snap["has_codes"] & snap["day"].notna()]
    on_hand = {}

    for (product, warehouse, day), rows in snap.groupby([*KEY, "day"]):
        qty = rows["qty"]
        usable = bool(qty.notna().all()) and qty.nunique() == 1
        on_hand[(product, warehouse, day)] = int(qty.iloc[0]) if usable else None

    return on_hand


def cause_of_drop(on_hand, product, warehouse, day, floor=None, window=None):
    """Return (cause, minimum on-hand or None, 'date=qty;...' of the values used)."""

    floor = config.STOCKOUT_ON_HAND_FLOOR if floor is None else floor
    window = config.STOCKOUT_WINDOW_DAYS if window is None else window

    day = pd.Timestamp(day).normalize()
    days = [day - pd.Timedelta(days=k) for k in range(window, -1, -1)]
    found = {
        d: on_hand[(str(product), str(warehouse), d)]
        for d in days
        if on_hand.get((str(product), str(warehouse), d)) is not None
    }

    used = ";".join(f"{d:%Y-%m-%d}={v}" for d, v in found.items())
    lowest = min(found.values()) if found else None

    if lowest is not None and lowest <= floor:
        return STOCKOUT, lowest, used

    if len(found) == len(days):
        return DEMAND, lowest, used

    return UNKNOWN, lowest, used


def attach_cause(scores, on_hand, floor=None, window=None):
    """
    Return a copy of scores with the columns cause, on_hand_min and
    on_hand_used. Only DROP anomalies get a cause; every other row keeps an
    empty cause, so spikes never have one. The cause is also put into the
    day's explanation (context and summary; a stockout becomes the top factor).
    """

    out = scores.copy()
    out["cause"] = ""
    out["on_hand_min"] = np.nan
    out["on_hand_used"] = ""

    drops = out.index[out["is_anomaly"].astype(bool) & (out["direction"] == "drop")]

    for i in drops:
        row = out.loc[i]
        cause, lowest, used = cause_of_drop(
            on_hand, row["product"], row["warehouse"], row["date"], floor, window
        )
        out.loc[i, "cause"] = cause
        out.loc[i, "on_hand_min"] = np.nan if lowest is None else float(lowest)
        out.loc[i, "on_hand_used"] = used

        # The explanation says it too (R16-K10).
        if "explanation" in out.columns and out.at[i, "explanation"]:
            out.at[i, "explanation"] = explain_shape.with_cause(
                out.at[i, "explanation"],
                cause,
                lowest,
                config.STOCKOUT_ON_HAND_FLOOR if floor is None else floor,
                config.STOCKOUT_WINDOW_DAYS if window is None else window,
            )

    return out


def incident_cause(causes):
    """
    One cause for a whole incident: stockout_driven if any day was, demand_driven
    only if every day was, otherwise unknown. Empty when no day has a cause.
    """

    present = [c for c in causes if c]

    if not present:
        return ""

    if STOCKOUT in present:
        return STOCKOUT

    if all(c == DEMAND for c in present):
        return DEMAND

    return UNKNOWN


def add_incident_cause(scores):
    """
    Return a copy of scores (after attach_cause) with an incident_cause column:
    every day of a drop incident gets incident_cause() over the days of that
    incident found so far. Spikes and normal days keep it empty.
    """

    out = scores.copy()
    out["incident_cause"] = ""

    drops = out[out["is_anomaly"].astype(bool) & (out["direction"] == "drop")]

    if drops.empty:
        return out

    drops = drops.sort_values(["product", "warehouse", "date"])
    incident = drops.groupby(["product", "warehouse"])["run_start"].transform(
        lambda starts: starts.astype(bool).cumsum()
    )
    combined = drops.groupby(["product", "warehouse", incident])["cause"].transform(
        incident_cause
    )
    out.loc[combined.index, "incident_cause"] = combined

    return out


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sales", required=True, help="sales_history.csv")
    parser.add_argument("--inventory", required=True, help="inventory_snapshot.csv")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO)

    try:
        sales = pd.read_csv(args.sales, dtype=str)
        on_hand = load_on_hand(pd.read_csv(args.inventory, dtype=str))
        scores, _ = detect(sales)
        result = add_incident_cause(attach_cause(scores, on_hand))
        drops = result[
            result["is_anomaly"].astype(bool) & (result["direction"] == "drop")
        ]

        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        drops.to_csv(args.out, index=False)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    counts = drops["cause"].value_counts()
    print(
        f"sales drops: {len(drops)}  "
        + "  ".join(f"{c}: {int(counts.get(c, 0))}" for c in CAUSES)
        + f"  -> {args.out}"
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
