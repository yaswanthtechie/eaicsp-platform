"""Category- and warehouse-aware daily cold-start forecasting."""

import logging

import numpy as np
import pandas as pd

from .rolling_backtest_config import COLD_START_SCALE_MIN_WEEKS

LOGGER = logging.getLogger(__name__)


def forecast_category_warehouse_cold_start(
    sales: pd.DataFrame,
    sku_metadata: pd.DataFrame,
    sku_id: str,
    warehouse_id: str,
    cutoff,
    horizon_days: int = 28,
    min_history_weeks: int = 12,
    scale_min_weeks: float = COLD_START_SCALE_MIN_WEEKS,
) -> pd.DataFrame:
    """Forecast a short-history SKU from category/warehouse weekday patterns.

    Only sales on or before cutoff are used. The target SKU is excluded
    from peer-pattern construction and is used only for optional scaling.
    """
    required_sales = {"date", "sku_id", "warehouse_id", "quantity_sold"}
    required_metadata = {"sku_id", "category"}

    if not required_sales.issubset(sales.columns):
        raise ValueError(f"Sales must contain {sorted(required_sales)}.")
    if not required_metadata.issubset(sku_metadata.columns):
        raise ValueError(f"SKU metadata must contain {sorted(required_metadata)}.")
    if horizon_days < 1 or min_history_weeks < 1:
        raise ValueError("Horizon and minimum history weeks must be positive.")

    cutoff = pd.Timestamp(cutoff)
    history = sales.copy()
    history["date"] = pd.to_datetime(history["date"])
    history["quantity_sold"] = pd.to_numeric(history["quantity_sold"], errors="raise")
    history = history[history["date"] <= cutoff].copy()

    if history.empty:
        raise ValueError("No sales history exists on or before cutoff.")
    if (history["quantity_sold"] < 0).any():
        raise ValueError("Sales quantities must be nonnegative.")

    metadata = sku_metadata[["sku_id", "category"]].drop_duplicates("sku_id")
    target_metadata = metadata[metadata["sku_id"].astype(str) == str(sku_id)]
    category = (
        target_metadata["category"].iloc[0] if not target_metadata.empty else None
    )
    if pd.isna(category) or not category:
        category = None

    warehouse_history = history[
        history["warehouse_id"].astype(str) == str(warehouse_id)
    ]
    if warehouse_history.empty:
        raise ValueError(f"No history for warehouse {warehouse_id}.")

    peer_history = warehouse_history[
        warehouse_history["sku_id"].astype(str) != str(sku_id)
    ].merge(metadata, on="sku_id", how="left")

    used_category_fallback = category is None

    if category is None:
        LOGGER.warning(
            "Missing category for SKU %s; falling back to warehouse average.",
            sku_id,
        )
    else:
        peer_history = peer_history[
            peer_history["category"].astype(str) == str(category)
        ]

    if peer_history.empty:
        LOGGER.warning(
            "No category peers for SKU %s in warehouse %s; "
            "falling back to warehouse average.",
            sku_id,
            warehouse_id,
        )
        used_category_fallback = True
        peer_history = warehouse_history[
            warehouse_history["sku_id"].astype(str) != str(sku_id)
        ]

    if peer_history.empty:
        raise ValueError("No peer sales available for cold-start forecasting.")

    peer_pattern = (
        peer_history.assign(weekday=peer_history["date"].dt.dayofweek)
        .groupby("weekday")["quantity_sold"]
        .mean()
    )

    warehouse_pattern = (
        warehouse_history.assign(weekday=warehouse_history["date"].dt.dayofweek)
        .groupby("weekday")["quantity_sold"]
        .mean()
    )

    # Fill any weekday absent from the category peers using warehouse values.
    peer_pattern = peer_pattern.reindex(range(7))
    peer_pattern = peer_pattern.fillna(warehouse_pattern.reindex(range(7)))
    overall_peer_mean = float(peer_history["quantity_sold"].mean())
    peer_pattern = peer_pattern.fillna(overall_peer_mean)

    target_history = warehouse_history[
        warehouse_history["sku_id"].astype(str) == str(sku_id)
    ]
    target_history = target_history.sort_values("date")
    target_weeks = (
        target_history["date"].dt.normalize().nunique() / 7
        if not target_history.empty
        else 0.0
    )

    if target_weeks >= min_history_weeks:
        raise ValueError(
            f"SKU {sku_id} has {target_weeks:.1f} weeks of history; "
            f"cold-start forecasting requires fewer than "
            f"{min_history_weeks} weeks."
        )

    peer_mean = float(peer_pattern.mean())
    target_mean = (
        float(target_history["quantity_sold"].mean())
        if not target_history.empty
        else 0.0
    )
    scale = (
        target_mean / peer_mean
        if target_weeks >= scale_min_weeks and target_mean > 0 and peer_mean > 0
        else 1.0
    )

    future_dates = pd.date_range(
        start=cutoff + pd.Timedelta(days=1),
        periods=horizon_days,
        freq="D",
    )
    predictions = [
        max(0.0, float(peer_pattern.loc[date.dayofweek]) * scale)
        for date in future_dates
    ]

    return pd.DataFrame(
        {
            "date": future_dates,
            "sku_id": str(sku_id),
            "warehouse_id": str(warehouse_id),
            "prediction": np.asarray(predictions, dtype=float),
            "category": category,
            "history_weeks": float(target_weeks),
            "used_category_fallback": used_category_fallback,
            "scale": float(scale),
        }
    )
