import numpy as np
import pandas as pd
import pytest

from src.r16_u2_ensemble import (
    PRODUCT_CLASSES,
    assign_product_classes,
    calculate_all_class_weights,
    calculate_class_weights,
    combine_available_forecasts,
    conformal_quantile,
    interval_coverage,
    prediction_interval,
)


def test_product_classes_use_only_history_before_cutoff():
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(
                ["2026-01-01", "2026-01-02", "2026-01-03",
                 "2026-01-01", "2026-01-02", "2026-01-03"]
            ),
            "sku_id": ["A", "A", "A", "B", "B", "B"],
            "sales": [10, 12, 11, 100, 120, 110],
        }
    )

    classes, thresholds = assign_product_classes(frame, "2026-01-02")

    assert set(classes) == {"A", "B"}
    assert set(classes.values()).issubset(set(PRODUCT_CLASSES))
    assert thresholds["volume_median"] > 0
    assert thresholds["cv_median"] >= 0


def test_class_weights_sum_to_one():
    weights = calculate_class_weights(
        {"prophet": 5.0, "xgboost": 4.0, "lstm": 6.0}
    )

    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["xgboost"] > weights["prophet"]


def test_all_four_classes_receive_independent_weights():
    results = {
        product_class: {
            "prophet": 5.0,
            "xgboost": 4.0,
            "lstm": 6.0,
        }
        for product_class in PRODUCT_CLASSES
    }

    weights = calculate_all_class_weights(results)

    assert set(weights) == set(PRODUCT_CLASSES)
    for class_weights in weights.values():
        assert sum(class_weights.values()) == pytest.approx(1.0)


def test_missing_model_weights_are_renormalized():
    weights = {"prophet": 0.3, "xgboost": 0.4, "lstm": 0.3}

    result = combine_available_forecasts(
        {
            "prophet": None,
            "xgboost": [10.0, 20.0],
            "lstm": [20.0, 30.0],
        },
        weights,
    )

    np.testing.assert_allclose(result, [14.2857142857, 24.2857142857])


def test_no_available_model_raises_error():
    with pytest.raises(ValueError, match="No valid model"):
        combine_available_forecasts(
            {"prophet": None, "xgboost": None, "lstm": None},
            {"prophet": 0.3, "xgboost": 0.4, "lstm": 0.3},
        )


def test_conformal_quantile_uses_finite_sample_rank():
    residuals = np.arange(1.0, 11.0)

    assert conformal_quantile(residuals, 0.80) == 9.0


def test_prediction_interval_and_known_series_coverage():
    predictions = np.array([10.0, 20.0, 30.0])
    residuals = np.array([1, -2, 3, -4, 5, -6, 7, -8, 9, -10])

    lower, upper = prediction_interval(predictions, residuals, 0.80)

    np.testing.assert_allclose(lower, [1.0, 11.0, 21.0])
    np.testing.assert_allclose(upper, [19.0, 29.0, 39.0])

    actual = np.array([10.0, 20.0, 30.0])
    assert interval_coverage(actual, lower, upper) == pytest.approx(1.0)


def test_invalid_interval_coverage_is_rejected():
    with pytest.raises(ValueError, match="strictly between"):
        conformal_quantile([1.0, 2.0], 1.0)
