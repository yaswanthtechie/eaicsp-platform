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
                [
                    "2026-01-01",
                    "2026-01-02",
                    "2026-01-03",
                    "2026-01-01",
                    "2026-01-02",
                    "2026-01-03",
                ]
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


def test_rows_after_cutoff_do_not_change_product_class():
    dates = pd.date_range("2026-01-01", periods=4, freq="D")
    rows = []
    for sku, sales in {
        "A": [10, 10, 10, 10],
        "B": [10, 30, 10, 30],
        "C": [100, 100, 100, 100],
        "D": [100, 300, 100, 300],
    }.items():
        rows += [
            {"date": day, "sku_id": sku, "sales": sale}
            for day, sale in zip(dates, sales)
        ]
    frame = pd.DataFrame(rows)

    before, _ = assign_product_classes(frame, "2026-01-04")

    later = pd.DataFrame(
        {"date": pd.Timestamp("2026-01-05"), "sku_id": ["A"], "sales": [5000]}
    )
    after, _ = assign_product_classes(pd.concat([frame, later]), "2026-01-04")

    assert before == after
    assert before["A"] == "low_stable"
    assert before["D"] == "high_variable"

    moved, _ = assign_product_classes(pd.concat([frame, later]), "2026-01-05")
    assert moved["A"] != "low_stable"


def test_zero_sales_skus_are_low_stable():
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(
                ["2026-01-01", "2026-01-02", "2026-01-01", "2026-01-02"]
            ),
            "sku_id": ["ZERO", "ZERO", "ACTIVE", "ACTIVE"],
            "sales": [0, 0, 10, 12],
        }
    )

    classes, _ = assign_product_classes(frame, "2026-01-02")

    assert classes["ZERO"] == "low_stable"
    assert "ACTIVE" in classes


def test_all_zero_sales_skus_are_low_stable():
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-01", "2026-01-02"]),
            "sku_id": ["ZERO", "ZERO"],
            "sales": [0, 0],
        }
    )

    classes, thresholds = assign_product_classes(frame, "2026-01-02")

    assert classes == {"ZERO": "low_stable"}
    assert thresholds == {"volume_median": 0.0, "cv_median": 0.0}


def test_class_weights_sum_to_one():
    weights = calculate_class_weights({"prophet": 5.0, "xgboost": 4.0, "lstm": 6.0})

    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["xgboost"] > weights["prophet"]


def test_perfect_model_receives_weight_instead_of_being_dropped():
    weights = calculate_class_weights({"prophet": 0.0, "xgboost": 5.0, "lstm": 6.0})

    assert weights["prophet"] > 0.999
    assert sum(weights.values()) == pytest.approx(1.0)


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
