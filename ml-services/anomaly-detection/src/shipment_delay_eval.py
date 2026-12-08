"""
Evaluation of the shipment delay detector on synthetic data with planted
slowdowns (R16-K4). Synthetic only: no client file is used.

The generator makes shipment history in the client format (carriers, origin
cities, destination warehouses, dispatch, planned and actual delivery dates).
Every carrier and lane has its own normal pattern of delays (most shipments on
time, some late by a few days). A planted slowdown adds extra days to every
shipment of one carrier (all its lanes) or one lane (all its carriers) for two
to five weeks, after the detector has had time to learn the normal pattern.

The truth is known per shipment (slowed or not), so:

    caught        a planted slowdown with at least one flag of the same carrier
                  or lane in its weeks, and where at least 20% of the shipments
                  of that week were slowed
    false alarm   a flag on a carrier-week or lane-week where fewer than 20% of
                  the shipments were slowed (a carrier slowdown also slows the
                  lanes it runs on; flags on those are real, not false alarms)

Only carriers and lanes with enough volume to be scored are planted (average
weekly deliveries at least twice the minimum per week): the detector skips the
others on purpose, so they cannot be caught.

Run (from the anomaly-detection folder):
    python -m src.shipment_delay_eval                  # the numbers in the README
    python -m src.shipment_delay_eval --calibrate      # clean data only: false alarms
    python -m src.shipment_delay_eval --seeds 101 102 103 --output output/shipment_delay_eval.csv
"""

import argparse
import logging
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, shipment_delay
from .sales_anomaly_tracking import safe_log_run

log = logging.getLogger("shipment_delay_eval")

SERVICE_ROOT = Path(__file__).resolve().parents[1]
EXPERIMENT = "anomaly-detection-r16-shipment-delay"

# Seeds of the numbers in the README. The thresholds in src/config.py were
# chosen on the CALIBRATION seeds (clean data); the evaluation seeds are
# different, so the reported numbers are not fitted to them.
CALIBRATION_SEEDS = (11, 12, 13, 14, 15)
EVAL_SEEDS = (101, 102, 103, 104, 105)

CARRIERS = (
    "Express Logistics",
    "National Freight",
    "Regional Transport",
    "Swift Cargo",
    "Metro Haulers",
    "Blue Line Carriers",
)
ORIGINS = ("Hyderabad", "Bengaluru", "Chennai", "Pune")
WAREHOUSES = (
    ("DEL-01", "WH-DEL-01"),
    ("MUM-01", "WH-BOM-01"),
    ("CHE-01", "WH-MAA-01"),
    ("KOL-01", "WH-CCU-01"),
    ("HYD-01", "WH-HYD-01"),
)

START = date(2026, 1, 5)  # a Monday
WEEKS = 40
FIRST_PLANT_WEEK = 14
SLOWED_SHARE = 0.20


def make_shipments(seed, weeks=WEEKS, plants=0):
    """
    Return (rows, planted). rows is the shipment history as text columns (the
    client format plus warehouse_id and a slowed flag kept apart as `slowed`);
    planted is a list of dicts: scope, carrier / origin_city / warehouse,
    start and end week (Monday dates) and extra_days.
    """

    rng = np.random.default_rng(seed)

    # Which carriers serve which lanes, and how busy each pair is.
    lanes = [(o, w) for o in ORIGINS for w in WAREHOUSES]
    served = {}

    for carrier in CARRIERS:
        chosen = rng.choice(len(lanes), size=9, replace=False)

        for index in chosen:
            served[(carrier, lanes[index])] = float(rng.choice([0.6, 1.5, 3.0, 5.0]))

    p_late = {c: float(rng.uniform(0.15, 0.45)) for c in CARRIERS}
    lane_factor = {lane: float(rng.uniform(0.8, 1.3)) for lane in lanes}
    mean_extra = {c: float(rng.uniform(1.0, 2.5)) for c in CARRIERS}

    # Planted slowdowns on busy carriers and lanes only.
    weekly = {}

    for (carrier, lane), rate in served.items():
        weekly[("carrier", carrier)] = weekly.get(("carrier", carrier), 0.0) + rate
        weekly[("lane", lane)] = weekly.get(("lane", lane), 0.0) + rate

    busy = sorted(
        key
        for key, rate in weekly.items()
        if rate >= 2 * config.SHIPMENT_MIN_WEEKLY_SHIPMENTS
    )
    planted = []

    if plants:
        order = rng.permutation(len(busy))

        for slot, index in enumerate(order[:plants]):
            scope, entity = busy[index]
            start = FIRST_PLANT_WEEK + int(
                rng.integers(0, max(1, weeks - FIRST_PLANT_WEEK - 6))
            )
            length = int(rng.integers(2, 6))
            planted.append(
                {
                    "scope": scope,
                    "carrier": entity if scope == "carrier" else None,
                    "origin_city": entity[0] if scope == "lane" else None,
                    "warehouse": entity[1][1] if scope == "lane" else None,
                    "start": START + timedelta(weeks=start),
                    "end": START + timedelta(weeks=min(start + length - 1, weeks - 1)),
                    "extra_days": int(rng.integers(1, 7)),
                    "_key": (scope, entity),
                }
            )

    rows = []
    number = 700000

    for week in range(weeks):
        monday = START + timedelta(weeks=week)

        for (carrier, lane), rate in served.items():
            for _ in range(int(rng.poisson(rate))):
                number += 1
                delay = 0

                if rng.random() < min(0.9, p_late[carrier] * lane_factor[lane]):
                    delay = 1 + int(rng.poisson(mean_extra[carrier]))

                slowed = False

                for plant in planted:
                    scope, entity = plant["_key"]
                    hit = (scope == "carrier" and entity == carrier) or (
                        scope == "lane" and entity == lane
                    )

                    if hit and plant["start"] <= monday <= plant["end"]:
                        delay += plant["extra_days"]
                        slowed = True

                actual = monday + timedelta(days=int(rng.integers(0, 7)))
                planned = actual - timedelta(days=delay)
                dispatch = planned - timedelta(days=int(rng.integers(2, 9)))
                rows.append(
                    {
                        "shipment_id": f"SH-{number}",
                        "origin_city": lane[0],
                        "destination_warehouse_code": lane[1][0],
                        "warehouse_id": lane[1][1],
                        "carrier_name": carrier,
                        "dispatch_date": dispatch.isoformat(),
                        "planned_delivery_date": planned.isoformat(),
                        "actual_delivery_date": actual.isoformat(),
                        "slowed": "1" if slowed else "0",
                    }
                )

    for plant in planted:
        del plant["_key"]

    return pd.DataFrame(rows, dtype=str), planted


def evaluate(seed, plants=6, settings=None):
    """
    Plant slowdowns, detect, and score the flags against the truth. Returns a
    dict: seed, planted, caught, missed, flags, false_alarms,
    scored_weeks, false_alarms_per_1000, mean_delay_weeks (weeks from the start
    of a caught slowdown to its first flag).
    """

    rows, planted = make_shipments(seed, plants=plants)
    slowed = rows.set_index("shipment_id")["slowed"].astype(int)

    shipments, _ = shipment_delay.prepare_shipments(rows)
    flags, counts = shipment_delay.detect_delays(shipments, settings)

    # No row of this synthetic data is dropped by prepare_shipments, so the
    # truth lines up with the cleaned rows by position.
    shipments["slowed"] = slowed.loc[rows["shipment_id"]].to_numpy()

    share = {}

    for scope, keys in (
        ("carrier", ["carrier"]),
        ("lane", ["origin_city", "warehouse"]),
    ):
        grouped = shipments.groupby([*keys, "week_start"])["slowed"].mean()

        for key, value in grouped.items():
            share[(scope, *key)] = float(value)

    def entity(row):
        if row["scope"] == "carrier":
            return ("carrier", row["carrier"], row["week_start"])

        return ("lane", row["origin_city"], row["warehouse"], row["week_start"])

    explained = []

    for _, row in flags.iterrows():
        explained.append(share.get(entity(row), 0.0) >= SLOWED_SHARE)

    flags = flags.assign(explained=explained)

    caught, delays = 0, []

    for plant in planted:
        mask = (flags["scope"] == plant["scope"]) & flags["explained"]
        mask &= (flags["week_start"] >= pd.Timestamp(plant["start"])) & (
            flags["week_start"] <= pd.Timestamp(plant["end"])
        )

        if plant["scope"] == "carrier":
            mask &= flags["carrier"] == plant["carrier"]
        else:
            mask &= (flags["origin_city"] == plant["origin_city"]) & (
                flags["warehouse"] == plant["warehouse"]
            )

        hit = flags[mask]

        if len(hit):
            caught += 1
            delays.append((hit["week_start"].min().date() - plant["start"]).days / 7)

    false_alarms = int((~flags["explained"]).sum()) if len(flags) else 0
    scored = counts["weeks_scored"]

    return {
        "seed": seed,
        "planted": len(planted),
        "caught": caught,
        "missed": len(planted) - caught,
        "flags": len(flags),
        "false_alarms": false_alarms,
        "scored_weeks": scored,
        "false_alarms_per_1000": 1000 * false_alarms / scored if scored else 0.0,
        "mean_delay_weeks": float(np.mean(delays)) if delays else float("nan"),
        "flags_frame": flags,
    }


def summarise(results):
    """Totals over several seeds."""

    planted = sum(r["planted"] for r in results)
    caught = sum(r["caught"] for r in results)
    false_alarms = sum(r["false_alarms"] for r in results)
    scored = sum(r["scored_weeks"] for r in results)
    delays = [
        r["mean_delay_weeks"]
        for r in results
        if r["mean_delay_weeks"] == r["mean_delay_weeks"]
    ]

    return {
        "seeds": len(results),
        "planted": planted,
        "caught": caught,
        "recall": caught / planted if planted else float("nan"),
        "flags": sum(r["flags"] for r in results),
        "false_alarms": false_alarms,
        "scored_weeks": scored,
        "false_alarms_per_1000": 1000 * false_alarms / scored if scored else 0.0,
        "mean_delay_weeks": float(np.mean(delays)) if delays else float("nan"),
    }


def _log_to_mlflow(summary, results, calibrate):
    """Log the evaluation to MLflow. Never raises."""

    flags = pd.concat([r["flags_frame"] for r in results], ignore_index=True)
    severities = shipment_delay.severity_counts(flags)

    safe_log_run(
        "shipment-delay-calibration" if calibrate else "shipment-delay-eval",
        experiment=EXPERIMENT,
        sales_params=False,
        params={
            **shipment_delay.ShipmentSettings().as_params(),
            "seeds": ",".join(str(r["seed"]) for r in results),
            "plants_per_seed": 0 if calibrate else results[0]["planted"],
        },
        severities=severities,
        metrics={
            "planted": summary["planted"],
            "caught": summary["caught"],
            "recall": summary["recall"],
            "false_alarms": summary["false_alarms"],
            "scored_weeks": summary["scored_weeks"],
            "false_alarms_per_1000": summary["false_alarms_per_1000"],
            "mean_delay_weeks": summary["mean_delay_weeks"],
        },
        tags={"run_kind": "evaluation", "detector": "shipment_delay"},
    )


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=None)
    parser.add_argument(
        "--plants", type=int, default=6, help="Slowdowns planted per seed."
    )
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Clean data (nothing planted) on the calibration seeds: every flag is a false alarm.",
    )
    parser.add_argument(
        "--output", default=None, help="Write the per-seed table to this CSV."
    )
    parser.add_argument("--no-mlflow", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO)

    seeds = args.seeds or (CALIBRATION_SEEDS if args.calibrate else EVAL_SEEDS)
    plants = 0 if args.calibrate else args.plants
    results = [evaluate(seed, plants=plants) for seed in seeds]
    summary = summarise(results)

    table = pd.DataFrame(
        [{k: v for k, v in r.items() if k != "flags_frame"} for r in results]
    )
    print(table.to_string(index=False, float_format=lambda v: f"{v:.2f}"))
    print()

    if args.calibrate:
        print(
            f"clean data, {summary['seeds']} seeds: {summary['false_alarms']} false "
            f"alarms in {summary['scored_weeks']} scored weeks "
            f"({summary['false_alarms_per_1000']:.2f} per 1000)"
        )
    else:
        print(
            f"{summary['seeds']} seeds, {summary['planted']} planted slowdowns: "
            f"caught {summary['caught']} (recall {summary['recall']:.3f}), "
            f"missed {summary['planted'] - summary['caught']}, "
            f"{summary['false_alarms']} false alarms in {summary['scored_weeks']} scored "
            f"weeks ({summary['false_alarms_per_1000']:.2f} per 1000), "
            f"first flag {summary['mean_delay_weeks']:.2f} weeks after the start on average"
        )

    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(args.output, index=False)

    if not args.no_mlflow:
        _log_to_mlflow(summary, results, args.calibrate)


if __name__ == "__main__":
    main()
