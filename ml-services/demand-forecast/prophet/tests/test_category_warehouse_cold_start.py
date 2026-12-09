import pandas as pd
import pytest

from src.category_warehouse_cold_start import (
    forecast_category_warehouse_cold_start,
)


@pytest.fixture
def sample_data():
    dates = pd.date_range("2026-01-01", periods=70, freq="D")
    rows = []

    for sku, category, multiplier in [
        ("SKU001", "Stationery", 10),
        ("SKU002", "Stationery", 20),
        ("SKU003", "Cleaning", 50),
        ("SKU004", "Cleaning", 60),
    ]:
        for date in dates:
            rows.append(
                {
                    "date": date,
                    "sku_id": sku,
                    "warehouse_id": "WH001",
                    "quantity_sold": multiplier + date.dayofweek,
                }
            )

    sales = pd.DataFrame(rows)
    metadata = pd.DataFrame(
        {
            "sku_id": ["SKU001", "SKU002", "SKU003", "SKU004", "NEW"],
            "category": [
                "Stationery",
                "Stationery",
                "Cleaning",
                "Cleaning",
                "Stationery",
            ],
        }
    )
    return sales, metadata


def test_category_warehouse_forecast(sample_data):
    sales, metadata = sample_data
    result = forecast_category_warehouse_cold_start(
        sales, metadata, "NEW", "WH001", "2026-03-11", horizon_days=7
    )

    assert len(result) == 7
    assert result["prediction"].ge(0).all()
    assert result["category"].eq("Stationery").all()
    assert result["used_category_fallback"].eq(False).all()


def test_missing_category_falls_back_to_warehouse(sample_data, caplog):
    sales, metadata = sample_data
    metadata.loc[metadata["sku_id"] == "NEW", "category"] = None

    result = forecast_category_warehouse_cold_start(
        sales, metadata, "NEW", "WH001", "2026-03-11", horizon_days=7
    )

    assert result["used_category_fallback"].all()
    assert "falling back to warehouse average" in caplog.text


def test_future_sales_do_not_change_forecast(sample_data):
    sales, metadata = sample_data
    cutoff = pd.Timestamp("2026-03-01")

    first = forecast_category_warehouse_cold_start(
        sales, metadata, "NEW", "WH001", cutoff, horizon_days=7
    )

    future_rows = sales.copy()
    future_rows.loc[future_rows["date"] > cutoff, "quantity_sold"] = 999999

    second = forecast_category_warehouse_cold_start(
        future_rows, metadata, "NEW", "WH001", cutoff, horizon_days=7
    )

    assert first["prediction"].tolist() == second["prediction"].tolist()


def test_target_sku_is_excluded_from_peer_pattern(sample_data):
    sales, metadata = sample_data
    cutoff = pd.Timestamp("2026-03-01")

    first = forecast_category_warehouse_cold_start(
        sales, metadata, "NEW", "WH001", cutoff, horizon_days=7
    )

    target_rows = sales["sku_id"] == "NEW"
    sales.loc[target_rows, "quantity_sold"] = 500000

    second = forecast_category_warehouse_cold_start(
        sales, metadata, "NEW", "WH001", cutoff, horizon_days=7
    )

    assert first["prediction"].tolist() == second["prediction"].tolist()


def test_missing_warehouse_history_raises(sample_data):
    sales, metadata = sample_data

    with pytest.raises(ValueError, match="No history for warehouse"):
        forecast_category_warehouse_cold_start(
            sales, metadata, "NEW", "UNKNOWN", "2026-03-11"
        )


def test_sufficient_history_rejects_cold_start(sample_data):
    sales, metadata = sample_data

    target_dates = pd.date_range("2026-01-01", periods=84, freq="D")
    target_rows = pd.DataFrame(
        {
            "date": target_dates,
            "sku_id": "NEW",
            "warehouse_id": "WH001",
            "quantity_sold": 15,
        }
    )
    sales = pd.concat([sales, target_rows], ignore_index=True)

    with pytest.raises(ValueError, match="cold-start forecasting requires"):
        forecast_category_warehouse_cold_start(
            sales,
            metadata,
            "NEW",
            "WH001",
            "2026-03-25",
            horizon_days=7,
            min_history_weeks=12,
        )


def test_hidden_history_cold_start_backtest(sample_data):
    sales, metadata = sample_data
    target_sku = "SKU001"
    cutoff = pd.Timestamp("2026-03-01")
    horizon = 7

    # Keep the true future actuals separately for evaluation.
    actual = sales[
        (sales["sku_id"] == target_sku)
        & (sales["date"] > cutoff)
        & (sales["date"] <= cutoff + pd.Timedelta(days=horizon))
    ].sort_values("date")

    # Hide all target SKU history from the forecasting input.
    hidden_sales = sales[
        (sales["sku_id"] != target_sku) & (sales["date"] <= cutoff)
    ].copy()

    forecast = forecast_category_warehouse_cold_start(
        hidden_sales,
        metadata,
        target_sku,
        "WH001",
        cutoff,
        horizon_days=horizon,
    )

    assert len(forecast) == horizon
    assert len(actual) == horizon
    assert forecast["prediction"].ge(0).all()

    actual_values = actual["quantity_sold"].to_numpy(dtype=float)
    predicted_values = forecast["prediction"].to_numpy(dtype=float)

    wape = abs(predicted_values - actual_values).sum() / abs(actual_values).sum() * 100

    assert pd.notna(wape)
    assert wape >= 0
    print(f"\nHidden-history cold-start WAPE: {wape:.2f}%")


def test_scaling_disabled_below_minimum_history(sample_data):
    sales, metadata = sample_data
    cutoff = pd.Timestamp("2026-01-14")

    target_rows = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=14, freq="D"),
            "sku_id": "NEW",
            "warehouse_id": "WH001",
            "quantity_sold": 30.0,
        }
    )
    sales = pd.concat([sales, target_rows], ignore_index=True)

    result = forecast_category_warehouse_cold_start(
        sales, metadata, "NEW", "WH001", cutoff, horizon_days=7
    )

    assert result["history_weeks"].iloc[0] == 2.0
    assert result["scale"].eq(1.0).all()


def test_scaling_enabled_at_minimum_history(sample_data):
    sales, metadata = sample_data
    cutoff = pd.Timestamp("2026-01-21")

    target_rows = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=21, freq="D"),
            "sku_id": "NEW",
            "warehouse_id": "WH001",
            "quantity_sold": 30.0,
        }
    )
    sales = pd.concat([sales, target_rows], ignore_index=True)

    peer_sales = sales[
        sales["sku_id"].isin(["SKU001", "SKU002"])
        & (sales["warehouse_id"] == "WH001")
        & (sales["date"] <= cutoff)
    ].copy()

    peer_pattern = (
        peer_sales.groupby(peer_sales["date"].dt.dayofweek)["quantity_sold"]
        .mean()
        .reindex(range(7))
    )
    expected_scale = 30.0 / float(peer_pattern.mean())

    result = forecast_category_warehouse_cold_start(
        sales, metadata, "NEW", "WH001", cutoff, horizon_days=7
    )

    assert result["history_weeks"].iloc[0] == 3.0
    assert result["scale"].iloc[0] == pytest.approx(expected_scale)
    assert result["scale"].iloc[0] != 1.0
