"""Backtest the category/warehouse cold-start method on existing SKUs.

For each cutoff and each SKU, the SKU's own history is hidden except for the
last `keep_weeks` weeks before the cutoff. The SKU is then forecast with
`forecast_category_warehouse_cold_start` and with a plain warehouse average,
and both are scored against the SKU's real sales after the cutoff.

Only data on or before the cutoff is used for either forecast.

Run from ml-services/demand-forecast/prophet:
    python -m src.cold_start_backtest
"""

import logging
import os
from pathlib import Path

import numpy as np
import pandas as pd

from .category_warehouse_cold_start import forecast_category_warehouse_cold_start
from .rolling_backtest_baselines import calculate_forecast_metrics
from .rolling_backtest_config import (
    COLD_START_MIN_HISTORY_WEEKS,
    COLD_START_SCALE_MIN_WEEKS,
    ROLLING_BACKTEST_FOLDS,
    ROLLING_BACKTEST_HORIZON_DAYS,
    ROLLING_BACKTEST_STEP_DAYS,
)

LOGGER = logging.getLogger(__name__)

PROPHET_DIR = Path(__file__).resolve().parents[1]
DATA_PATH = Path(
    os.getenv(
        "COLD_START_DATA_PATH",
        str(PROPHET_DIR.parent / "lstm" / "data" / "global_sku_demand_synthetic.csv"),
    )
)
OUTPUT_PATH = PROPHET_DIR / "reports" / "cold_start_backtest.csv"
WAREHOUSE_AVG_WINDOW_DAYS = int(os.getenv("COLD_START_WAREHOUSE_AVG_DAYS", "28"))
# 0 weeks = brand-new product (no scaling); SCALE_MIN_WEEKS = scaling switched on.
KEEP_WEEKS = (0, COLD_START_SCALE_MIN_WEEKS)


def load_sales(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read sales and the category column (read only)."""
    frame = pd.read_csv(path, parse_dates=["date"])
    sales = frame.rename(columns={"sales": "quantity_sold"})[
        ["date", "sku_id", "warehouse_id", "quantity_sold"]
    ]
    metadata = frame[["sku_id", "category"]].drop_duplicates("sku_id")
    return sales, metadata


def make_cutoffs(sales: pd.DataFrame) -> list[pd.Timestamp]:
    """Same fold layout as the rolling backtest: last fold ends on the last date."""
    last = sales["date"].max()
    return [
        last
        - pd.Timedelta(days=ROLLING_BACKTEST_HORIZON_DAYS)
        - pd.Timedelta(days=ROLLING_BACKTEST_STEP_DAYS * k)
        for k in reversed(range(ROLLING_BACKTEST_FOLDS))
    ]


def warehouse_average_forecast(
    sales: pd.DataFrame, sku_id: str, warehouse_id: str, cutoff: pd.Timestamp
) -> np.ndarray:
    """Flat forecast: mean daily sales per peer SKU in the warehouse, pre-cutoff."""
    window_start = cutoff - pd.Timedelta(days=WAREHOUSE_AVG_WINDOW_DAYS)
    peers = sales[
        (sales["warehouse_id"] == warehouse_id)
        & (sales["sku_id"] != sku_id)
        & (sales["date"] > window_start)
        & (sales["date"] <= cutoff)
    ]
    if peers.empty:
        raise ValueError(f"No peer sales in {warehouse_id} before {cutoff.date()}.")
    level = float(peers.groupby("sku_id")["quantity_sold"].mean().mean())
    return np.full(ROLLING_BACKTEST_HORIZON_DAYS, level, dtype=float)


def run_cold_start_backtest(
    sales: pd.DataFrame, metadata: pd.DataFrame
) -> pd.DataFrame:
    rows = []
    for fold, cutoff in enumerate(make_cutoffs(sales), start=1):
        horizon_end = cutoff + pd.Timedelta(days=ROLLING_BACKTEST_HORIZON_DAYS)
        for (sku_id, warehouse_id), group in sales.groupby(["sku_id", "warehouse_id"]):
            actual = (
                group[(group["date"] > cutoff) & (group["date"] <= horizon_end)]
                .set_index("date")["quantity_sold"]
                .reindex(pd.date_range(cutoff + pd.Timedelta(days=1), horizon_end))
                .fillna(0.0)
            )
            if actual.sum() == 0:
                LOGGER.warning("Skipping %s fold %s: no actual sales.", sku_id, fold)
                continue

            baseline = warehouse_average_forecast(sales, sku_id, warehouse_id, cutoff)
            base_metrics = calculate_forecast_metrics(actual, pd.Series(baseline))

            for keep_weeks in KEEP_WEEKS:
                keep_from = cutoff - pd.Timedelta(weeks=int(keep_weeks))
                is_target = sales["sku_id"] == sku_id
                visible = sales[~is_target | (sales["date"] > keep_from)]

                cold = forecast_category_warehouse_cold_start(
                    visible,
                    metadata,
                    sku_id,
                    warehouse_id,
                    cutoff,
                    horizon_days=ROLLING_BACKTEST_HORIZON_DAYS,
                    min_history_weeks=COLD_START_MIN_HISTORY_WEEKS,
                )
                cold_metrics = calculate_forecast_metrics(actual, cold["prediction"])

                rows.append(
                    {
                        "fold": fold,
                        "cutoff": cutoff.date().isoformat(),
                        "sku_id": sku_id,
                        "warehouse_id": warehouse_id,
                        "category": cold["category"].iloc[0],
                        "kept_weeks": keep_weeks,
                        "used_category_fallback": bool(
                            cold["used_category_fallback"].iloc[0]
                        ),
                        "scale": float(cold["scale"].iloc[0]),
                        "actual_total": float(actual.sum()),
                        "cold_start_wape": cold_metrics["wape"],
                        "cold_start_bias": cold_metrics["bias"],
                        "warehouse_avg_wape": base_metrics["wape"],
                        "warehouse_avg_bias": base_metrics["bias"],
                    }
                )
    return pd.DataFrame(rows)


def summarise(results: pd.DataFrame) -> pd.DataFrame:
    """Pooled WAPE (weighted by actual sales) per kept-weeks scenario."""

    def pooled(frame: pd.DataFrame, column: str) -> float:
        return float(np.average(frame[column], weights=frame["actual_total"]))

    summary = []
    for keep_weeks, frame in results.groupby("kept_weeks"):
        summary.append(
            {
                "kept_weeks": keep_weeks,
                "cases": len(frame),
                "category_fallbacks": int(frame["used_category_fallback"].sum()),
                "cold_start_wape": pooled(frame, "cold_start_wape"),
                "warehouse_avg_wape": pooled(frame, "warehouse_avg_wape"),
                "cold_start_wins": int(
                    (frame["cold_start_wape"] < frame["warehouse_avg_wape"]).sum()
                ),
            }
        )
    return pd.DataFrame(summary)


def log_to_mlflow(results: pd.DataFrame, summary: pd.DataFrame) -> None:
    import mlflow

    tracking_uri = os.environ["MLFLOW_TRACKING_URI"]  # fail loudly if missing
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment("r16_cold_start_backtest")
    with mlflow.start_run(run_name="cold_start_backtest"):
        mlflow.log_params(
            {
                "folds": ROLLING_BACKTEST_FOLDS,
                "horizon_days": ROLLING_BACKTEST_HORIZON_DAYS,
                "min_history_weeks": COLD_START_MIN_HISTORY_WEEKS,
                "scale_min_weeks": COLD_START_SCALE_MIN_WEEKS,
                "warehouse_avg_window_days": WAREHOUSE_AVG_WINDOW_DAYS,
            }
        )
        for row in summary.itertuples():
            mlflow.log_metric(f"cold_start_wape_k{row.kept_weeks}", row.cold_start_wape)
            mlflow.log_metric(
                f"warehouse_avg_wape_k{row.kept_weeks}", row.warehouse_avg_wape
            )
        mlflow.log_artifact(str(OUTPUT_PATH))


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    sales, metadata = load_sales(DATA_PATH)
    results = run_cold_start_backtest(sales, metadata)
    summary = summarise(results)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(OUTPUT_PATH, index=False)
    log_to_mlflow(results, summary)
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
