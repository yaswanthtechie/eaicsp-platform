"""R16-U2 class-weighted ensemble and conformal interval utilities."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd

from src.config import U2_MODEL_NAMES, U2_PRODUCT_CLASSES

MODEL_NAMES = U2_MODEL_NAMES
PRODUCT_CLASSES = U2_PRODUCT_CLASSES


def assign_product_classes(
    frame: pd.DataFrame,
    cutoff: str | pd.Timestamp,
) -> tuple[dict[str, str], dict[str, float]]:
    """Assign SKU classes using sales history up to the supplied cutoff."""

    required = {"date", "sku_id", "sales"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")

    data = frame.copy()
    data["date"] = pd.to_datetime(data["date"])
    data["sales"] = pd.to_numeric(data["sales"], errors="raise")

    if data["sales"].isna().any() or (data["sales"] < 0).any():
        raise ValueError("Sales must be non-null and non-negative.")

    data = data.loc[data["date"] <= pd.Timestamp(cutoff)]

    if data.empty:
        raise ValueError("No training history exists before the cutoff.")

    stats = data.groupby("sku_id")["sales"].agg(["mean", "std", "count"])
    zero_skus = stats.index[stats["mean"] == 0]
    stats = stats.loc[stats["mean"] > 0].copy()

    if stats.empty:
        return (
            {str(sku): "low_stable" for sku in zero_skus},
            {"volume_median": 0.0, "cv_median": 0.0},
        )

    stats["cv"] = stats["std"].fillna(0.0) / stats["mean"]
    volume_threshold = float(stats["mean"].median())
    cv_threshold = float(stats["cv"].median())

    classes = {}
    for sku, row in stats.iterrows():
        volume = "high" if row["mean"] >= volume_threshold else "low"
        variability = "variable" if row["cv"] >= cv_threshold else "stable"
        classes[str(sku)] = f"{volume}_{variability}"
    for sku in zero_skus:
        classes[str(sku)] = "low_stable"

    thresholds = {
        "volume_median": volume_threshold,
        "cv_median": cv_threshold,
    }
    return classes, thresholds


def calculate_class_weights(
    model_wapes: Mapping[str, float],
) -> dict[str, float]:
    """Convert model WAPEs into normalized inverse-error weights."""

    valid = {}
    for model, wape in model_wapes.items():
        if model not in MODEL_NAMES:
            continue
        value = max(float(wape), 1e-6)
        if math.isfinite(value) and value > 0:
            valid[model] = 1.0 / value

    if not valid:
        raise ValueError("At least one model needs a positive finite WAPE.")

    total = sum(valid.values())
    return {model: score / total for model, score in valid.items()}


def calculate_all_class_weights(
    class_model_wapes: Mapping[str, Mapping[str, float]],
) -> dict[str, dict[str, float]]:
    """Calculate normalized model weights independently for each product class."""

    result = {}
    for product_class in PRODUCT_CLASSES:
        if product_class not in class_model_wapes:
            raise ValueError(f"Missing WAPE results for {product_class}.")
        result[product_class] = calculate_class_weights(
            class_model_wapes[product_class]
        )
    return result


def combine_available_forecasts(
    forecasts: Mapping[str, Sequence[float] | np.ndarray | None],
    weights: Mapping[str, float],
) -> np.ndarray:
    """Combine successful forecasts and renormalize their available weights."""

    available = {}
    for model, prediction in forecasts.items():
        weight = float(weights.get(model, 0.0))
        if prediction is None or not math.isfinite(weight) or weight <= 0:
            continue

        values = np.asarray(prediction, dtype=float)
        if values.ndim != 1 or not np.isfinite(values).all():
            continue

        available[model] = (values, weight)

    if not available:
        raise ValueError("No valid model forecast is available.")

    lengths = {len(values) for values, _ in available.values()}
    if len(lengths) != 1:
        raise ValueError("Available forecasts must have equal lengths.")

    total_weight = sum(weight for _, weight in available.values())
    combined = sum(
        values * (weight / total_weight)
        for values, weight in available.values()
    )
    return np.maximum(combined, 0.0)


def conformal_quantile(
    calibration_residuals: Sequence[float] | np.ndarray,
    coverage: float,
) -> float:
    """Return the finite-sample split-conformal absolute residual quantile."""

    residuals = np.asarray(calibration_residuals, dtype=float)

    if residuals.ndim != 1 or len(residuals) == 0:
        raise ValueError("Calibration residuals must be a non-empty 1D array.")
    if not np.isfinite(residuals).all():
        raise ValueError("Calibration residuals must be finite.")
    if not 0 < coverage < 1:
        raise ValueError("Coverage must be strictly between 0 and 1.")

    scores = np.sort(np.abs(residuals))
    rank = min(len(scores), math.ceil((len(scores) + 1) * coverage))
    return float(scores[rank - 1])


def prediction_interval(
    predictions: Sequence[float] | np.ndarray,
    calibration_residuals: Sequence[float] | np.ndarray,
    coverage: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Build non-negative symmetric conformal prediction intervals."""

    point = np.asarray(predictions, dtype=float)
    if point.ndim != 1 or not np.isfinite(point).all():
        raise ValueError("Predictions must be a finite 1D array.")

    radius = conformal_quantile(calibration_residuals, coverage)
    lower = np.maximum(0.0, point - radius)
    upper = np.maximum(lower, point + radius)
    return lower, upper


def interval_coverage(
    actual: Sequence[float] | np.ndarray,
    lower: Sequence[float] | np.ndarray,
    upper: Sequence[float] | np.ndarray,
) -> float:
    """Calculate empirical prediction interval coverage."""

    y = np.asarray(actual, dtype=float)
    lo = np.asarray(lower, dtype=float)
    hi = np.asarray(upper, dtype=float)

    if y.ndim != 1 or y.shape != lo.shape or y.shape != hi.shape:
        raise ValueError("Actual, lower and upper arrays must have equal 1D shapes.")
    if len(y) == 0 or not (
        np.isfinite(y).all()
        and np.isfinite(lo).all()
        and np.isfinite(hi).all()
    ):
        raise ValueError("Interval inputs must be non-empty and finite.")
    if np.any(lo > hi):
        raise ValueError("Lower bounds cannot exceed upper bounds.")

    return float(np.mean((y >= lo) & (y <= hi)))


def calculate_wape(
    actual: Sequence[float] | np.ndarray,
    predicted: Sequence[float] | np.ndarray,
) -> float:
    """Calculate WAPE as a percentage."""

    y = np.asarray(actual, dtype=float)
    p = np.asarray(predicted, dtype=float)

    if y.ndim != 1 or y.shape != p.shape or len(y) == 0:
        raise ValueError("Actual and predicted arrays must have equal non-empty shapes.")
    if not np.isfinite(y).all() or not np.isfinite(p).all():
        raise ValueError("Actual and predicted values must be finite.")

    denominator = float(np.abs(y).sum())
    if denominator == 0:
        raise ValueError("WAPE is undefined when all actual values are zero.")

    return float(np.abs(y - p).sum() / denominator * 100.0)
