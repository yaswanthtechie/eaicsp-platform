"""Daily baseline forecasts and metrics for rolling-origin backtesting."""

import numpy as np
import pandas as pd


def seasonal_naive_forecast(
    history: pd.Series,
    horizon: int,
    season_length: int = 7,
) -> np.ndarray:
    """Repeat the most recent seasonal cycle (default: previous 7 days)."""
    if horizon < 1:
        raise ValueError("horizon must be positive.")
    if season_length < 1:
        raise ValueError("season_length must be positive.")
    if len(history) < season_length:
        raise ValueError("Insufficient history for seasonal naive forecast.")

    values = np.asarray(history, dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("History must contain only finite values.")

    return np.resize(values[-season_length:], horizon)


def moving_average_forecast(
    history: pd.Series,
    horizon: int,
    window: int = 7,
) -> np.ndarray:
    """Forecast using the latest rolling-window average."""
    if horizon < 1:
        raise ValueError("horizon must be positive.")
    if window < 1:
        raise ValueError("window must be positive.")
    if len(history) < window:
        raise ValueError("Insufficient history for moving average forecast.")

    values = np.asarray(history, dtype=float)
    if not np.isfinite(values).all():
        raise ValueError("History must contain only finite values.")

    return np.full(horizon, float(np.mean(values[-window:])), dtype=float)


def calculate_forecast_metrics(
    actual: pd.Series,
    predicted: pd.Series,
) -> dict[str, float | int]:
    """Calculate WAPE, MAPE and bias; MAPE skips zero-actual observations."""
    actual_values = np.asarray(actual, dtype=float)
    predicted_values = np.asarray(predicted, dtype=float)

    if actual_values.ndim != 1 or predicted_values.ndim != 1:
        raise ValueError("Actual and predicted values must be one-dimensional.")
    if len(actual_values) != len(predicted_values) or len(actual_values) == 0:
        raise ValueError("Actual and predicted values must have equal nonzero length.")
    if not np.isfinite(actual_values).all() or not np.isfinite(predicted_values).all():
        raise ValueError("Actual and predicted values must be finite.")
    if (actual_values < 0).any() or (predicted_values < 0).any():
        raise ValueError("Demand values must be nonnegative.")

    errors = predicted_values - actual_values
    actual_sum = float(np.sum(actual_values))
    nonzero_mask = actual_values != 0

    wape = (
        float(np.sum(np.abs(errors)) / actual_sum * 100)
        if actual_sum > 0
        else float("nan")
    )
    mape = (
        float(np.mean(np.abs(errors[nonzero_mask] / actual_values[nonzero_mask])) * 100)
        if nonzero_mask.any()
        else float("nan")
    )

    return {
        "wape": wape,
        "mape": mape,
        "bias": float(np.mean(errors)),
        "mape_observations": int(nonzero_mask.sum()),
        "zero_actual_days_skipped": int((~nonzero_mask).sum()),
    }
