"""
Synthetic sales at client scale (R16-K8), in the client format of
data-platform/seed/samples/sales_daily.csv:

    date,sku_id,warehouse_id,quantity_sold,unit_price

One row per SKU, warehouse and day, with the demand model of the seed
(data-platform/seed/demand.py: class base x SKU scale x warehouse weight x
weekday x month x trend x gamma noise, Poisson quantities), so the series look
like the client's. Everything is synthetic and comes from --seed: the same
call writes the same file. Known anomalies (spikes and drops) are written to
<output>.truth.csv, and a few warehouse feed-gap days are left out of the
file, so the benchmark also covers the "warehouse sent nothing today" rule.

The file is written one day at a time, so 100,000 series x 730 days (73
million rows, about 2.4 GB) needs little memory.

Run (from ml-services/anomaly-detection):
    python -m src.scale_generator --output output/scale/sales_daily.csv \\
        --skus 5000 --warehouses 20 --days 730
"""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd

CLASS_BASE = {"A": 18.0, "B": 6.0, "C": 2.0}
CLASS_SHARE = (("A", 0.2), ("B", 0.3), ("C", 0.5))
WEEKDAY = np.array([1.05, 1.05, 1.00, 1.00, 1.10, 0.95, 0.85])
MONTH = np.array(
    [0.95, 0.95, 1.00, 1.00, 1.00, 0.95, 0.95, 1.00, 1.05, 1.30, 1.40, 1.10]
)
GROWTH = 0.10
CITIES = ("BLR", "HYD", "CCU", "BOM", "DEL", "MAA", "AMD", "PNQ", "JAI", "LKO")
# No spike or drop before this day: the first weeks have no baseline yet.
FIRST_ANOMALY_DAY = 90


def warehouse_ids(count):
    ids = [
        f"WH-{CITIES[i % len(CITIES)]}-{i // len(CITIES) + 1:02d}" for i in range(count)
    ]

    if len(set(ids)) != count or count > 99 * len(CITIES):
        raise ValueError("Too many warehouses for the id pattern WH-XXX-NN.")

    return ids


def sku_ids(count):
    return [f"SKU-{i + 1:06d}" for i in range(count)]


def _plan(rng, n_series, days, anomaly_rate, base):
    """Anomalies: {day: [(series, factor, kind)]} and the truth rows."""

    count = int(n_series * anomaly_rate)
    series = rng.choice(n_series, size=count, replace=False)
    start = rng.integers(
        FIRST_ANOMALY_DAY, max(FIRST_ANOMALY_DAY + 1, days - 3), size=count
    )
    length = rng.integers(1, 4, size=count)
    spike = rng.random(count) < 0.6
    plan = {}
    truth = []

    for s, d, n, up in zip(series, start, length, spike, strict=True):
        # A drop is only a drop worth flagging on a SKU that sells enough.
        kind = "spike" if up or base[s] < 6 else "drop"
        factor = rng.uniform(4.0, 9.0) if kind == "spike" else rng.uniform(0.02, 0.1)

        for day in range(int(d), min(int(d + n), days)):
            plan.setdefault(day, []).append((int(s), float(factor), kind))
            truth.append((int(s), day, kind, float(factor)))

    return plan, truth


def generate(
    output,
    skus=5000,
    warehouses=20,
    days=730,
    start="2024-01-01",
    seed=2024,
    anomaly_rate=0.02,
    feed_gaps=2,
    tail_days=0,
):
    """
    Write the client-format CSV; returns {"rows", "series", "seconds", ...}.

    With tail_days the last days go to a second file, <output stem>_tail.csv
    (the "new week" of an incremental run); output then holds the days before.
    """

    began = time.perf_counter()
    rng = np.random.default_rng(seed)
    n_series = skus * warehouses
    wh_names = warehouse_ids(warehouses)
    sku_names = np.array(sku_ids(skus), dtype=object)

    classes = rng.choice(
        list(CLASS_BASE), size=skus, p=[share for _, share in CLASS_SHARE]
    )
    sku_base = np.array([CLASS_BASE[c] for c in classes]) * rng.lognormal(
        0.0, 0.4, skus
    )
    wh_weight = rng.lognormal(0.0, 0.3, warehouses)
    wh_weight /= wh_weight.mean()
    price = np.round(rng.uniform(20.0, 900.0, skus), 2)

    # Series order: SKU-major, so rows come out sorted by SKU then warehouse.
    base = (sku_base[:, None] * wh_weight[None, :]).ravel()
    sku_col = np.repeat(sku_names, warehouses)
    wh_col = np.tile(np.array(wh_names, dtype=object), skus)
    price_col = np.repeat(price, warehouses)

    plan, truth = _plan(rng, n_series, days, anomaly_rate, base)
    gaps = {
        (int(w), int(d))
        for w in range(warehouses)
        for d in rng.integers(FIRST_ANOMALY_DAY, days, size=feed_gaps)
    }

    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    first = pd.Timestamp(start)
    rows = 0
    header = "date,sku_id,warehouse_id,quantity_sold,unit_price\n"
    tail_path = out.with_name(out.stem + "_tail.csv")
    tail = open(tail_path, "w", encoding="utf-8", newline="") if tail_days else None  # noqa: SIM115

    with open(out, "w", encoding="utf-8", newline="") as main_handle:
        main_handle.write(header)

        if tail is not None:
            tail.write(header)

        for d in range(days):
            handle = tail if tail is not None and d >= days - tail_days else main_handle
            day = first + pd.Timedelta(days=d)
            trend = 1.0 + GROWTH * d / max(days - 1, 1)
            lam = base * WEEKDAY[day.weekday()] * MONTH[day.month - 1] * trend
            lam = lam * rng.gamma(8.0, 1.0 / 8.0, n_series)

            for s, factor, _ in plan.get(d, ()):
                lam[s] *= factor

            quantity = rng.poisson(lam)
            keep = np.ones(n_series, dtype=bool)

            for w in range(warehouses):
                if (w, d) in gaps:
                    keep[w::warehouses] = False

            frame = pd.DataFrame(
                {
                    "date": day.strftime("%Y-%m-%d"),
                    "sku_id": sku_col[keep],
                    "warehouse_id": wh_col[keep],
                    "quantity_sold": quantity[keep],
                    "unit_price": price_col[keep],
                }
            )
            frame.to_csv(handle, header=False, index=False, float_format="%.2f")
            rows += len(frame)

    if tail is not None:
        tail.close()

    truth_frame = pd.DataFrame(
        [
            {
                "sku_id": sku_col[s],
                "warehouse_id": wh_col[s],
                "date": (first + pd.Timedelta(days=d)).strftime("%Y-%m-%d"),
                "kind": kind,
                "factor": round(factor, 3),
            }
            for s, d, kind, factor in truth
        ]
    )
    truth_frame.to_csv(str(out) + ".truth.csv", index=False)

    return {
        "rows": rows,
        "series": n_series,
        "days": days,
        "bytes": out.stat().st_size,
        "tail_file": str(tail_path) if tail_days else None,
        "injected_anomaly_days": len(truth),
        "feed_gap_days": len(gaps),
        "seconds": round(time.perf_counter() - began, 1),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--skus", type=int, default=5000)
    parser.add_argument("--warehouses", type=int, default=20)
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--seed", type=int, default=2024)
    parser.add_argument("--anomaly-rate", type=float, default=0.02)
    parser.add_argument("--feed-gaps", type=int, default=2)
    parser.add_argument(
        "--tail-days",
        type=int,
        default=0,
        help="Write the last N days to <output>_tail.csv (a new week to load).",
    )
    args = parser.parse_args(argv)

    for name in ("skus", "warehouses", "days"):
        if getattr(args, name) < 1:
            parser.error(f"--{name} must be at least 1")

    print(
        generate(
            args.output,
            args.skus,
            args.warehouses,
            args.days,
            args.start,
            args.seed,
            args.anomaly_rate,
            args.feed_gaps,
            args.tail_days,
        )
    )


if __name__ == "__main__":
    main()
