import numpy as np
import pandas as pd

from src import r16_u2_backtest as backtest


def test_prophet_seasonality_selection_compares_same_valid_rows(monkeypatch):
    origin = pd.Timestamp("2026-07-08")
    forecast_dates = pd.date_range(origin + pd.Timedelta(days=1), periods=28)
    history_dates = pd.date_range(end=origin, periods=45)
    frame = pd.concat(
        [
            pd.DataFrame(
                {
                    "date": history_dates,
                    "sku_id": sku,
                    "sales": 10.0 if sku == "A" else 20.0,
                }
            )
            for sku in ("A", "B")
        ],
        ignore_index=True,
    )
    fold1 = pd.concat(
        [
            pd.DataFrame(
                {
                    "sku_id": sku,
                    "date": forecast_dates,
                    "actual": 5.0 if sku == "A" else 10.0,
                    "prophet": 10.0,
                }
            )
            for sku in ("A", "B")
        ],
        ignore_index=True,
    )

    def fake_prophet(history, yearly_seasonality):
        if yearly_seasonality and history.iloc[0] == 20.0:
            raise RuntimeError("yearly fit failed")
        return np.full(backtest.HORIZON, 5.0)

    monkeypatch.setattr(backtest, "prophet_forecast", fake_prophet)

    selected, result = backtest.select_prophet_yearly_seasonality(
        frame,
        fold1,
        (1, origin - pd.Timedelta(days=28), origin, origin + pd.Timedelta(days=28)),
    )

    assert result["yearly_seasonality"] is True
    assert result["fold_1_wape_false"] == 100.0
    assert result["fold_1_wape_true"] == 0.0
    assert selected.loc[selected["sku_id"] == "B", "prophet"].isna().all()


def test_interval_calibration_uses_horizon_buckets():
    rows = []
    for product_class in backtest.PRODUCT_CLASSES:
        for horizon_day, residual in ((1, 1.0), (8, 2.0), (15, 3.0)):
            rows.append(
                {
                    "product_class": product_class,
                    "horizon_day": horizon_day,
                    "actual": residual,
                    "ensemble": 0.0,
                }
            )
    calibration = backtest.calibrate_intervals(pd.DataFrame(rows))

    assert calibration["low_stable"]["1-7"]["radius_80"] == 1.0
    assert calibration["low_stable"]["8-14"]["radius_80"] == 2.0
    assert calibration["low_stable"]["15-28"]["radius_80"] == 3.0

    predictions = pd.DataFrame(
        {
            "product_class": ["low_stable"] * 3,
            "horizon_day": [1, 8, 15],
            "ensemble": [10.0] * 3,
        }
    )
    intervals = backtest.add_intervals(predictions, calibration)
    assert intervals["lower_80"].tolist() == [9.0, 8.0, 7.0]
