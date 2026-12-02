"""
How well are sales drops labelled stockout_driven or demand_driven? (R16-K2)

Synthetic only. 30 series of daily sales over 420 days with a daily inventory
snapshot each. Nine events are planted per series, at least 21 days apart:

    2 planted stockouts   on-hand 0 for 3 days (it was positive the day before),
                          sales fall to 0 to 10% of normal
    2 demand drops        sales fall to 0 to 10% of normal, on-hand is healthy
    1 drop, no snapshot   the same fall, but the snapshot rows of the drop day
                          and the day before are missing
    1 spike               sales x4 to x6 of normal, on-hand is healthy

and three patterns the rule was not built around:

    near_empty            on-hand 1 to 5 units for 3 days (not zero)
    overnight_restock     on-hand 0 the day before, full on the drop day
    late_stockout         a demand drop on day D, then on-hand 0 from D+1 for 2
                          days (the drop continues); the incident should end up
                          stockout_driven

On top of that 2% of all snapshot rows are missing at random, so a few planted
stockouts lose their evidence and are honestly labelled unknown.

Reported: of the planted stockout drops, how many the detector found, and how
many of those were labelled stockout_driven; the same for the other kinds. A
planted drop the sales detector does not flag at all is not labelled (it has no
anomaly to label); that is a sales detector miss, not a cause error.

Run (from ml-services/anomaly-detection): python -m src.sales_anomaly_cause_eval
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .sales_anomaly_cause import (
    DEMAND,
    STOCKOUT,
    UNKNOWN,
    add_incident_cause,
    attach_cause,
    load_on_hand,
)
from .sales_anomaly_tracking import safe_log_run
from .sales_anomaly_versions import detect

EVAL_SEED = 4242
N_SERIES = 30
DAYS = 420
START = "2026-01-01"
WAREHOUSES = ["WH-BLR-01", "WH-BOM-01", "WH-DEL-01", "WH-HYD-01", "WH-MAA-01"]

WEEKDAY_FACTOR = np.array([1.0, 0.95, 0.95, 1.0, 1.1, 1.3, 0.8])
DISPERSION = 8.0
BASE_RANGE = (30, 80)
STOCK_RANGE = (300, 600)

FIRST_EVENT_DAY = 70
MIN_SEPARATION = 21
STOCKOUT_DAYS = 3
DROP_RANGE = (0.0, 0.10)
SPIKE_RANGE = (4.0, 6.0)
SNAPSHOT_GAP_SHARE = 0.02

KINDS = [
    "stockout",
    "stockout",
    "demand",
    "demand",
    "no_snapshot",
    "spike",
    "near_empty",
    "overnight_restock",
    "late_stockout",
]
NEAR_EMPTY_RANGE = (1, 5)
LATE_STOCKOUT_DAYS = 2
# The floor tried on the near-empty pattern (the default floor is 0).
NEAR_EMPTY_FLOOR = 5

project_root = Path(__file__).resolve().parent.parent
results_dir = project_root / "results"


def _event_days(rng):

    days, day = [], FIRST_EVENT_DAY

    for _ in KINDS:
        day += int(rng.integers(MIN_SEPARATION, MIN_SEPARATION + 12))
        days.append(day)

    return days


def make_data(seed=EVAL_SEED):
    """Return (sales frame, inventory frame, planted events frame)."""

    rng = np.random.default_rng(seed)
    dates = pd.date_range(START, periods=DAYS, freq="D")
    sales_rows, stock_rows, planted = [], [], []

    for i in range(N_SERIES):
        product = f"SKU-{i + 1:06d}"
        warehouse = WAREHOUSES[i % len(WAREHOUSES)]
        base = rng.uniform(*BASE_RANGE)
        lam = base * WEEKDAY_FACTOR[dates.day_of_week.to_numpy()]
        lam = lam * rng.gamma(DISPERSION, 1 / DISPERSION, size=DAYS)
        qty = rng.poisson(lam).astype(float)
        on_hand = rng.integers(*STOCK_RANGE, size=DAYS).astype(float)
        missing = rng.random(DAYS) < SNAPSHOT_GAP_SHARE

        for kind, d in zip(rng.permutation(KINDS), _event_days(rng), strict=True):
            if kind == "spike":
                qty[d] = round(lam[d] * rng.uniform(*SPIKE_RANGE))
                truth = ""
            else:
                run = {
                    "stockout": STOCKOUT_DAYS,
                    "near_empty": STOCKOUT_DAYS,
                    "late_stockout": 1 + LATE_STOCKOUT_DAYS,
                }.get(kind, 1)

                for k in range(run):
                    qty[d + k] = round(lam[d + k] * rng.uniform(*DROP_RANGE))

                truth = STOCKOUT

                if kind == "stockout":
                    on_hand[d : d + STOCKOUT_DAYS] = 0
                elif kind == "near_empty":
                    on_hand[d : d + STOCKOUT_DAYS] = rng.integers(
                        NEAR_EMPTY_RANGE[0], NEAR_EMPTY_RANGE[1] + 1, size=STOCKOUT_DAYS
                    )
                elif kind == "overnight_restock":
                    on_hand[d - 1] = 0
                elif kind == "late_stockout":
                    on_hand[d + 1 : d + 1 + LATE_STOCKOUT_DAYS] = 0
                elif kind == "demand":
                    truth = DEMAND
                else:
                    missing[d - 1 : d + 1] = True
                    truth = UNKNOWN

            planted.append((product, warehouse, dates[d], kind, truth))

        sales_rows.append(
            pd.DataFrame(
                {
                    "sale_date": dates,
                    "sku_id": product,
                    "warehouse": warehouse,
                    "quantity_sold": qty,
                }
            )
        )
        stock_rows.append(
            pd.DataFrame(
                {
                    "snapshot_date": dates[~missing].strftime("%Y-%m-%d"),
                    "product_code": product,
                    "warehouse_code": warehouse,
                    "quantity_on_hand": on_hand[~missing].astype(int),
                }
            )
        )

    return (
        pd.concat(sales_rows, ignore_index=True),
        pd.concat(stock_rows, ignore_index=True),
        pd.DataFrame(
            planted, columns=["product", "warehouse", "date", "kind", "truth"]
        ),
    )


def _row(part, sub, label):
    """One report row: the planted events of one kind and how they were labelled."""

    hit = sub[sub["flagged_drop"]]

    return {
        "part": part,
        "planted": len(sub),
        "detected": len(hit),
        "labelled_correctly": int((hit[label] == hit["truth"]).sum()),
        "labelled_stockout_driven": int((hit[label] == STOCKOUT).sum()),
        "labelled_demand_driven": int((hit[label] == DEMAND).sum()),
        "labelled_unknown": int((hit[label] == UNKNOWN).sum()),
    }


def _first_day(planted, labelled):
    """The planted events with what the detector said on the first day of each."""

    found = planted.merge(
        labelled[
            [
                "product",
                "warehouse",
                "date",
                "is_anomaly",
                "direction",
                "cause",
                "incident_cause",
            ]
        ],
        on=["product", "warehouse", "date"],
        how="left",
    )
    found["is_anomaly"] = found["is_anomaly"].fillna(False).astype(bool)
    found["flagged_drop"] = found["is_anomaly"] & (found["direction"] == "drop")
    found["flagged_spike"] = found["is_anomaly"] & (found["direction"] == "spike")

    return found


def report(seed=EVAL_SEED, log_mlflow=False):
    """Return (report frame, planted events with what the detector did)."""

    sales, inventory, planted = make_data(seed)
    scores, _ = detect(sales, version="v1")
    on_hand = load_on_hand(inventory.astype(str).replace("nan", ""))

    default = add_incident_cause(attach_cause(scores, on_hand))
    high_floor = add_incident_cause(
        attach_cause(scores, on_hand, floor=NEAR_EMPTY_FLOOR)
    )
    found = _first_day(planted, default)
    found_high = _first_day(planted, high_floor)

    def of(frame, kind):
        return frame[frame["kind"] == kind]

    rows = [
        _row("stockout_drops", of(found, "stockout"), "incident_cause"),
        _row("demand_drops", of(found, "demand"), "incident_cause"),
        _row("no_snapshot_drops", of(found, "no_snapshot"), "incident_cause"),
        _row("near_empty_drops", of(found, "near_empty"), "incident_cause"),
        _row(
            f"near_empty_drops_floor_{NEAR_EMPTY_FLOOR}",
            of(found_high, "near_empty"),
            "incident_cause",
        ),
        _row(
            "overnight_restock_drops", of(found, "overnight_restock"), "incident_cause"
        ),
        _row(
            "late_stockout_drops_results_file",
            of(found, "late_stockout"),
            "incident_cause",
        ),
    ]

    # Spikes never get a cause. This is a check of that rule, not an accuracy:
    # a non-drop always has an empty cause.
    spikes = of(found, "spike")
    hit = spikes[spikes["flagged_spike"]]
    rows.append(
        {
            "part": "spikes_no_cause_check",
            "planted": len(spikes),
            "detected": len(hit),
            "labelled_correctly": int((hit["incident_cause"] == "").sum()),
            "labelled_stockout_driven": int((hit["incident_cause"] == STOCKOUT).sum()),
            "labelled_demand_driven": int((hit["incident_cause"] == DEMAND).sum()),
            "labelled_unknown": int((hit["incident_cause"] == UNKNOWN).sum()),
        }
    )

    result = pd.DataFrame(rows)
    result["correct_share_of_detected"] = (
        result["labelled_correctly"] / result["detected"].where(result["detected"] > 0)
    ).round(4)
    result.loc[
        result["part"] == "spikes_no_cause_check", "correct_share_of_detected"
    ] = None

    if log_mlflow:
        _log(result, seed)

    return result, found


def _log(result, seed):
    """Log the evaluation as an MLflow run: settings, counts per part and the CSV."""

    metrics = {}

    for _, row in result.iterrows():
        for column in (
            "planted",
            "detected",
            "labelled_correctly",
            "labelled_unknown",
        ):
            metrics[f"{row['part']}_{column}"] = int(row[column])

    safe_log_run(
        "sales-anomaly-cause-eval",
        params={
            "eval_seed": seed,
            "n_series": N_SERIES,
            "days": DAYS,
            "stockout_on_hand_floor": config.STOCKOUT_ON_HAND_FLOOR,
            "stockout_window_days": config.STOCKOUT_WINDOW_DAYS,
            "near_empty_floor_tried": NEAR_EMPTY_FLOOR,
            "snapshot_gap_share": SNAPSHOT_GAP_SHARE,
        },
        metrics=metrics,
        texts={"sales_anomaly_cause_eval.csv": result.to_csv(index=False)},
        tags={"run_kind": "cause_evaluation"},
    )


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=EVAL_SEED)
    args = parser.parse_args(argv)

    results_dir.mkdir(parents=True, exist_ok=True)
    result, _ = report(args.seed, log_mlflow=True)

    print(result.to_string(index=False))
    result.to_csv(results_dir / "sales_anomaly_cause_eval.csv", index=False)
    print("written: results/sales_anomaly_cause_eval.csv")

    row = result[result["part"] == "stockout_drops"].iloc[0]
    print(
        f"\nplanted stockout drops: {row['planted']}  found by the sales "
        f"detector: {row['detected']}  labelled stockout_driven correctly: "
        f"{row['labelled_correctly']}"
    )


if __name__ == "__main__":
    main()
