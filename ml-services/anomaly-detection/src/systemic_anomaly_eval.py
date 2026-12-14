"""
Evaluate the systemic pass on synthetic sales with planted events (R16-K6).

Synthetic only: weekday seasonality, small trend, day-level over-dispersion
(gamma noise, as in the seed) on top of Poisson noise, a share of slow sellers,
every SKU sold in every warehouse, SKUs spread over five categories. Two kinds
of events are planted, at fixed days and fixed sizes (design values, not tuned
on results):

  systemic   a warehouse-wide drop (2 days, all SKUs of one warehouse at 0 to
             20% of normal, rows present), a category-wide spike (2 days, one
             category in every warehouse at 2.5 to 4 times normal), a missing day
             (one warehouse sends no rows), a partial feed (one warehouse sends
             rows for 20% of its SKUs) and a day of zeros (one warehouse sends
             all its rows with quantity 0)
  local      single SKU spikes and drops, on days that are not in a systemic
             window; they must NOT be covered

Per planted event the report says how it was classified and how many SKU alerts
(run starts) were suppressed; per seed it counts systemic anomalies that match
no planted event (false systemic) and local anomalies that were covered by
mistake.

Calibration seeds are used to look at the numbers and set the design values;
evaluation seeds are different and are not used for choosing anything.

Run (from ml-services/anomaly-detection):
    python -m src.systemic_anomaly_eval [--out results/systemic_eval.json]
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .sales_anomaly import detect
from .sales_anomaly_eval import DISPERSION, WEEKDAY_FACTOR
from .systemic_anomaly import SystemicSettings, cover, detect_systemic

CALIBRATION_SEEDS = (21, 22, 23)
EVAL_SEEDS = (201, 202, 203, 204, 205)

WAREHOUSES = ["WH-BLR-01", "WH-BOM-01", "WH-DEL-01", "WH-HYD-01"]
CATEGORIES = ["Grocery", "Household", "Electronics", "Apparel", "Office"]
N_SKUS = 60
N_DAYS = 365
SLOW_EVERY = 5  # every fifth SKU is a slow seller (1 to 3 units a day)
START = "2025-01-06"

# Planted systemic events: name, scope, group, direction, first day, days, and the
# classification a correct run gives.
PLANTS = [
    {
        "name": "warehouse-wide drop",
        "scope": "warehouse",
        "group": "WH-BOM-01",
        "direction": "drop",
        "day": 210,
        "days": 2,
        "classification": "business_event",
    },
    {
        "name": "category-wide spike",
        "scope": "category",
        "group": "Electronics",
        "direction": "spike",
        "day": 240,
        "days": 2,
        "classification": "business_event",
    },
    {
        "name": "missing day of data",
        "scope": "warehouse",
        "group": "WH-DEL-01",
        "direction": "drop",
        "day": 270,
        "days": 1,
        "classification": "data_issue",
    },
    {
        "name": "partial feed",
        "scope": "warehouse",
        "group": "WH-HYD-01",
        "direction": "drop",
        "day": 290,
        "days": 1,
        "classification": "data_issue",
    },
    {
        "name": "day of zeros",
        "scope": "warehouse",
        "group": "WH-BLR-01",
        "direction": "drop",
        "day": 310,
        "days": 1,
        "classification": "data_issue",
    },
]

LOCAL_SHARE = 0.5  # share of series that get one local anomaly


def category_of(sku_index):
    return CATEGORIES[sku_index % len(CATEGORIES)]


def categories_map(n_skus=N_SKUS):
    """{sku_id: category} of the synthetic SKUs."""

    return {f"SKU-{i + 1:06d}": category_of(i) for i in range(n_skus)}


def make_data(seed, plants=PLANTS, n_skus=N_SKUS, n_days=N_DAYS, warehouses=None):
    """
    Return (sales frame, planted events, local labels).

    plants: the systemic events to plant (a subset of PLANTS, or an empty list
    for clean data with local anomalies only). Local labels are
    (date, product, warehouse, kind).
    """

    warehouses = list(warehouses or WAREHOUSES)
    rng = np.random.default_rng(seed)
    dates = pd.date_range(START, periods=n_days, freq="D")
    n_wh = len(warehouses)

    qty = np.zeros((n_skus, n_wh, n_days))
    present = np.ones((n_skus, n_wh, n_days), dtype=bool)

    for i in range(n_skus):
        slow = i % SLOW_EVERY == SLOW_EVERY - 1

        for w in range(n_wh):
            base = rng.uniform(1.0, 3.0) if slow else rng.uniform(20, 80)
            trend = rng.uniform(-0.2, 0.3)
            lam = (
                base
                * WEEKDAY_FACTOR[dates.day_of_week.to_numpy()]
                * (1 + trend * np.arange(n_days) / n_days)
                * rng.gamma(DISPERSION, 1 / DISPERSION, size=n_days)
            )
            qty[i, w] = rng.poisson(lam)

    window = np.zeros(n_days, dtype=bool)

    for plant in plants:
        first, length = plant["day"], plant["days"]
        days = slice(first, first + length)
        window[max(first - 3, 0) : first + length + 3] = True
        group = plant["group"]

        if plant["name"] == "warehouse-wide drop":
            w = warehouses.index(group)
            shrink = rng.uniform(0.0, 0.2, size=(n_skus, length))
            qty[:, w, days] = np.round(qty[:, w, days] * shrink)
        elif plant["name"] == "category-wide spike":
            members = [i for i in range(n_skus) if category_of(i) == group]
            lift = rng.uniform(2.5, 4.0, size=(len(members), n_wh, length))
            qty[members, :, days] = np.round(qty[members, :, days] * lift)
        elif plant["name"] == "missing day of data":
            present[:, warehouses.index(group), days] = False
        elif plant["name"] == "partial feed":
            w = warehouses.index(group)
            gone = rng.permutation(n_skus)[: int(0.8 * n_skus)]
            present[gone, w, first] = False
        elif plant["name"] == "day of zeros":
            qty[:, warehouses.index(group), days] = 0

    local = []

    for i in range(n_skus):
        for w in range(n_wh):
            if rng.random() >= LOCAL_SHARE:
                continue

            day = int(rng.integers(100, n_days - 5))

            if window[day] or not present[i, w, day]:
                continue

            slow = i % SLOW_EVERY == SLOW_EVERY - 1

            if rng.random() < 0.5:
                qty[i, w, day] = round(
                    max(qty[i, w, day], 1.0) * rng.uniform(2.5, 4.0)
                ) + (6 if slow else 0)
                kind = "spike"
            else:
                qty[i, w, day] = round(qty[i, w, day] * rng.uniform(0.0, 0.3))
                kind = "drop"

            local.append((dates[day], f"SKU-{i + 1:06d}", warehouses[w], kind))

    frames = []

    for w, warehouse in enumerate(warehouses):
        for i in range(n_skus):
            keep = present[i, w]
            frames.append(
                pd.DataFrame(
                    {
                        "sale_date": dates[keep],
                        "sku_id": f"SKU-{i + 1:06d}",
                        "warehouse": warehouse,
                        "quantity_sold": qty[i, w][keep],
                    }
                )
            )

    sales = pd.concat(frames, ignore_index=True)
    labels = pd.DataFrame(local, columns=["date", "product", "warehouse", "kind"])

    return sales, list(plants), labels


def _plant_days(plant, dates):
    return {dates[plant["day"] + k].date() for k in range(plant["days"])}


def evaluate(seed, plants=PLANTS, settings=None, n_skus=N_SKUS, n_days=N_DAYS):
    """
    Run the SKU-level detector and the systemic pass on one synthetic file.
    Returns a dict: per planted event how it was classified and how many SKU
    alerts it suppressed, plus the false systemic anomalies and the local
    anomalies that were covered by mistake.
    """

    sales, planted, labels = make_data(seed, plants, n_skus, n_days)
    scores, _ = detect(sales)
    categories = categories_map(n_skus)
    systemic = detect_systemic(sales, scores, categories, settings)
    anomalies = scores[scores["is_anomaly"].astype(bool)].reset_index(drop=True)
    covered = pd.Series(cover(anomalies, systemic, categories), dtype=object)
    anomalies = anomalies.assign(covered=covered.notna().to_numpy())
    dates = pd.date_range(START, periods=n_days, freq="D")

    alerts = anomalies[anomalies["run_start"].astype(bool)]
    result = {
        "seed": seed,
        "events": [],
        "sku_alerts_without_systemic": len(alerts),
        "sku_alerts_with_systemic": int((~alerts["covered"]).sum()),
        "systemic_anomalies": len(systemic),
    }

    matched = np.zeros(len(systemic), dtype=bool)

    for plant in planted:
        days = _plant_days(plant, dates)
        group_column = "warehouse" if plant["scope"] == "warehouse" else "category"
        found = systemic[
            (systemic["scope"] == plant["scope"])
            & (systemic[group_column] == plant["group"])
            & (systemic["date"].dt.date.isin(days))
        ]
        matched |= systemic.index.isin(found.index)
        in_group = anomalies["date"].dt.date.isin(days)

        if plant["scope"] == "warehouse":
            in_group &= anomalies["warehouse"] == plant["group"]
        else:
            in_group &= anomalies["product"].map(categories) == plant["group"]

        sku_days = anomalies[in_group]
        run_starts = alerts[alerts.index.isin(sku_days.index)]
        result["events"].append(
            {
                "name": plant["name"],
                "expected": plant["classification"],
                "found_days": int(found["date"].nunique()),
                "planted_days": plant["days"],
                "classified": sorted(set(found["classification"])),
                "direction": sorted(set(found["direction"])),
                "scopes": sorted(set(found["scope"])),
                "sku_anomaly_days": len(sku_days),
                "sku_days_covered": int(sku_days["covered"].sum()),
                "alerts_suppressed": int(run_starts["covered"].sum()),
            }
        )

    # A systemic anomaly of an unplanted day, or of a group the plant did not touch
    # at all, is false. A planted warehouse event may also make its category
    # (or the reverse) fire on the same days, which is a side effect, not a false
    # alarm: only anomalies outside every planted window count.
    windows = set()

    for plant in planted:
        windows |= {
            d + pd.Timedelta(days=k).to_pytimedelta()
            for d in _plant_days(plant, dates)
            for k in (-1, 0, 1)
        }

    false = systemic[~systemic["date"].dt.date.isin(windows)]
    result["false_systemic"] = len(false)
    result["false_systemic_rows"] = (
        false[["scope", "warehouse", "category", "direction", "date", "classification"]]
        .astype(str)
        .to_dict("records")
    )

    if len(labels):
        key = labels.merge(
            anomalies[["date", "product", "warehouse", "covered"]],
            on=["date", "product", "warehouse"],
            how="left",
        )
        result["local_planted"] = len(labels)
        result["local_flagged"] = int(key["covered"].notna().sum())
        result["local_covered_by_mistake"] = int(key["covered"].fillna(False).sum())

    return result


def share_on_clean_data(seed, n_skus=N_SKUS, n_days=N_DAYS):
    """
    The largest flagged share of any warehouse or category on any day of a file
    with local anomalies only (what the threshold has to stay above).
    """

    from .systemic_anomaly import _flag_table

    sales, _, _ = make_data(seed, [], n_skus, n_days)
    scores, _ = detect(sales)
    scored = scores[scores["score"].notna()].copy()
    categories = categories_map(n_skus)
    scored["category"] = scored["product"].map(categories)
    best = {}

    for group in ("warehouse", "category"):
        table = _flag_table(scored, group)
        table = table[table["eligible"] >= SystemicSettings().min_skus]
        best[group] = round(float(table["share"].max()), 3)

    return best


def summarize(results):
    """Per planted event, over all seeds."""

    names = [e["name"] for e in results[0]["events"]]
    rows = []

    for index, name in enumerate(names):
        events = [r["events"][index] for r in results]
        rows.append(
            {
                "event": name,
                "expected_classification": events[0]["expected"],
                "seeds_found": sum(
                    1 for e in events if e["found_days"] == e["planted_days"]
                ),
                "seeds_classified_right": sum(
                    1 for e in events if e["classified"] == [e["expected"]]
                ),
                "seeds": len(events),
                "sku_anomaly_days_covered": sum(e["sku_days_covered"] for e in events),
                "sku_anomaly_days": sum(e["sku_anomaly_days"] for e in events),
                "alerts_suppressed": sum(e["alerts_suppressed"] for e in events),
            }
        )

    return rows


def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=None, help="Write the full results (JSON).")
    args = parser.parse_args(argv)

    settings = SystemicSettings()
    print(
        f"threshold {settings.share_threshold:.2f} of SKUs, "
        f"at least {settings.min_flagged} of {settings.min_skus}; "
        f"{N_SKUS} SKUs x {len(WAREHOUSES)} warehouses x {N_DAYS} days\n"
    )

    print(
        "largest flagged share on files without a systemic event (calibration seeds):"
    )

    for seed in CALIBRATION_SEEDS:
        print(f"  seed {seed}: {share_on_clean_data(seed)}")

    results = [evaluate(seed) for seed in EVAL_SEEDS]

    print(f"\nevaluation seeds {list(EVAL_SEEDS)}, one planted file each:\n")
    summary = summarize(results)

    for row in summary:
        print(
            f"  {row['event']:<22} found {row['seeds_found']}/{row['seeds']}, "
            f"classified {row['expected_classification']} "
            f"{row['seeds_classified_right']}/{row['seeds']}, "
            f"SKU anomaly days covered {row['sku_anomaly_days_covered']}/"
            f"{row['sku_anomaly_days']}, SKU alerts suppressed "
            f"{row['alerts_suppressed']}"
        )

    without = sum(r["sku_alerts_without_systemic"] for r in results)
    with_ = sum(r["sku_alerts_with_systemic"] for r in results)
    false = sum(r["false_systemic"] for r in results)
    local = sum(r.get("local_planted", 0) for r in results)
    flagged = sum(r.get("local_flagged", 0) for r in results)
    mistaken = sum(r.get("local_covered_by_mistake", 0) for r in results)
    print(
        f"\n  SKU alerts: {without} without the systemic pass, {with_} with it "
        f"({without - with_} suppressed)"
        f"\n  false systemic anomalies outside the planted windows: {false}"
        f"\n  local anomalies planted {local}, flagged {flagged}, "
        f"covered by mistake {mistaken}"
    )

    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps({"summary": summary, "runs": results}, indent=2, default=str),
            encoding="utf-8",
        )
        print(f"\nwritten: {args.out}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
