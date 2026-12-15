import pandas as pd

from src.cold_start_backtest import KEEP_WEEKS, run_cold_start_backtest, summarise


def _fixture():
    dates = pd.date_range("2025-01-01", periods=200, freq="D")
    rows = []
    for sku, warehouse, category, level in [
        ("SKU-A", "WH-1", "Grocery", 10),
        ("SKU-B", "WH-1", "Grocery", 12),
        ("SKU-C", "WH-1", "Home", 40),
        ("SKU-D", "WH-1", "Home", 44),
    ]:
        for day in dates:
            rows.append(
                {
                    "date": day,
                    "sku_id": sku,
                    "warehouse_id": warehouse,
                    "quantity_sold": level + day.dayofweek,
                    "category": category,
                }
            )
    frame = pd.DataFrame(rows)
    sales = frame[["date", "sku_id", "warehouse_id", "quantity_sold"]]
    metadata = frame[["sku_id", "category"]].drop_duplicates("sku_id")
    return sales, metadata


def test_both_methods_score_every_sku():
    sales, metadata = _fixture()
    results = run_cold_start_backtest(sales, metadata)

    skus = set(sales["sku_id"])
    for keep_weeks in KEEP_WEEKS:
        scenario = results[results["kept_weeks"] == keep_weeks]
        assert set(scenario["sku_id"]) == skus
        assert scenario["cold_start_wape"].notna().all()
        assert scenario["warehouse_avg_wape"].notna().all()


def test_category_method_beats_warehouse_average_when_categories_differ():
    # Grocery sells ~10, Home ~40: the warehouse average (~25) is wrong for
    # both, the category pattern is close. The backtest must show that.
    sales, metadata = _fixture()
    summary = summarise(run_cold_start_backtest(sales, metadata))

    assert (summary["cold_start_wape"] < summary["warehouse_avg_wape"]).all()
