import numpy as np
import pandas as pd
import pytest

from src.rolling_backtest_baselines import (
    calculate_forecast_metrics,
    moving_average_forecast,
    seasonal_naive_forecast,
)


def test_seasonal_naive_repeats_previous_week():
    history = pd.Series(range(10, 150, 10))
    result = seasonal_naive_forecast(history, horizon=10)

    np.testing.assert_array_equal(
        result,
        [80, 90, 100, 110, 120, 130, 140, 80, 90, 100],
    )


def test_moving_average_uses_latest_window():
    history = pd.Series(range(10, 150, 10))
    result = moving_average_forecast(history, horizon=3, window=7)

    np.testing.assert_array_equal(result, [110, 110, 110])


def test_metrics_known_values_and_zero_actual_handling():
    result = calculate_forecast_metrics(
        pd.Series([10, 0, 20, 30]),
        pd.Series([12, 5, 18, 36]),
    )

    assert result["wape"] == pytest.approx(25.0)
    assert result["mape"] == pytest.approx(16.6666667)
    assert result["bias"] == pytest.approx(2.75)
    assert result["mape_observations"] == 3
    assert result["zero_actual_days_skipped"] == 1


def test_seasonal_naive_rejects_insufficient_history():
    with pytest.raises(ValueError, match="Insufficient history"):
        seasonal_naive_forecast(pd.Series([1, 2, 3]), horizon=7)


def test_moving_average_rejects_insufficient_history():
    with pytest.raises(ValueError, match="Insufficient history"):
        moving_average_forecast(pd.Series([1, 2, 3]), horizon=2, window=7)


def test_metrics_reject_negative_demand():
    with pytest.raises(ValueError, match="nonnegative"):
        calculate_forecast_metrics(pd.Series([10, -1]), pd.Series([9, 2]))
