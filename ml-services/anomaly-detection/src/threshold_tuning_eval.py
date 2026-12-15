"""
Synthetic check of the threshold tuning, with a time-based holdout (R16-K7).

    python -m src.threshold_tuning_eval [--seed 7] [--skus 120]

Builds flat sales series with one anomaly day each, spread over the last 20
days, and labels them: false alarms just above the default spike threshold,
true issues well above it. The thresholds are tuned on the labels of the first
half of those days only; precision is then measured on the later half, which
the tuning never saw. Synthetic data only.
"""

import argparse
from datetime import timedelta

import numpy as np
import pandas as pd

from . import config
from .sales_anomaly import detect
from .threshold_tuning import apply_thresholds, tune

START = pd.Timestamp("2026-01-05")
DAYS = 120
FIRST_ANOMALY_DAY = 100


def quantity_for(z):
    return round(100 + z * np.sqrt(100 + 100**2 / config.DISPERSION_K))


def build(seed, skus):
    rng = np.random.default_rng(seed)
    rows, labels = [], {}

    for n in range(skus):
        false_alarm = n % 2 == 0
        z = rng.uniform(5.05, 5.6) if false_alarm else rng.uniform(5.8, 6.9)
        day = FIRST_ANOMALY_DAY + int(rng.integers(0, 20))
        sku = f"SKU-{n + 1:06d}"
        labels[sku] = "false_alarm" if false_alarm else "true_issue"

        for d in range(DAYS):
            rows.append(
                {
                    "sale_date": (START + timedelta(days=d)).date().isoformat(),
                    "sku_id": sku,
                    "warehouse_id": "WH-BLR-01",
                    "quantity_sold": str(quantity_for(z) if d == day else 100),
                }
            )

    return pd.DataFrame(rows), labels


def precision(scores, labels, skus):
    flagged = scores[scores["is_anomaly"].astype(bool) & scores["product"].isin(skus)]
    kept = [labels[p] for p in flagged["product"]]

    return kept.count("true_issue") / len(kept) if kept else float("nan")


def run(seed=7, skus=120):
    sales, names = build(seed, skus)
    scores, _ = detect(sales)
    flagged = scores[scores["is_anomaly"].astype(bool)]
    days = sorted(flagged["date"].unique())
    cutoff = days[len(days) // 2]
    train = {
        p
        for p, d in zip(flagged["product"], flagged["date"], strict=True)
        if d < cutoff
    }
    test = set(flagged["product"]) - train
    labels = [
        {
            "anomaly_id": r.product,
            "day": r.date.date(),
            "incident_type": r.direction,
            "sku_id": r.product,
            "warehouse_id": r.warehouse,
            "label": names[r.product],
        }
        for r in flagged.itertuples()
        if r.product in train
    ]
    classes = dict.fromkeys(names, "Cleaning")
    result = tune(
        labels, scores, classes, detector_version="v1", class_column="category"
    )
    tuned = apply_thresholds(scores, result, classes)

    return {
        "z_spike": result["classes"].get("Cleaning", {}).get("z_spike"),
        "labels_used": len(train),
        "alerts_before": len(flagged),
        "alerts_after": int(tuned["is_anomaly"].sum()),
        "train_precision": (
            precision(scores, names, train),
            precision(tuned, names, train),
        ),
        "holdout_precision": (
            precision(scores, names, test),
            precision(tuned, names, test),
        ),
        "holdout_true_issues_kept": (
            sum(
                names[p] == "true_issue"
                for p in test
                if p in set(tuned.loc[tuned["is_anomaly"].astype(bool), "product"])
            ),
            sum(names[p] == "true_issue" for p in test),
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--skus", type=int, default=120)
    args = parser.parse_args(argv)
    out = run(args.seed, args.skus)

    print(f"tuned z_spike: {config.Z_SPIKE} -> {out['z_spike']}")
    print(f"labels used for tuning (first half of the days): {out['labels_used']}")
    print(f"alerts: {out['alerts_before']} -> {out['alerts_after']}")
    print(
        "precision on the tuning days:  {:.2f} -> {:.2f}".format(
            *out["train_precision"]
        )
    )
    print(
        "precision on the later days:   {:.2f} -> {:.2f}".format(
            *out["holdout_precision"]
        )
    )
    kept, total = out["holdout_true_issues_kept"]
    print(f"true issues still flagged on the later days: {kept} of {total}")


if __name__ == "__main__":
    main()
