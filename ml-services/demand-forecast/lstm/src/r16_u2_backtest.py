"""R16-U2 per-SKU class-weighted ensemble and chronological conformal backtest."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import yaml
from prophet import Prophet
from torch import nn
from torch.utils.data import DataLoader
from xgboost import XGBRegressor

from src.common import fit_with_early_stopping
from src.config import (
    RANDOM_SEED,
    U2_EPOCHS,
    U2_HORIZON,
    U2_INTERVAL_BUCKETS,
    U2_LOOKBACK,
    U2_MODEL_NAMES,
    U2_PATIENCE,
    U2_PRODUCT_CLASSES,
    U2_PROPHET_YEARLY_SEASONALITY,
    U2_XGB_PARAMS,
)
from src.global_data import load_global_data, read_global_csv
from src.global_model import GlobalDemandLSTM
from src.r16_u2_ensemble import (
    assign_product_classes,
    calculate_class_weights,
    calculate_wape,
    combine_available_forecasts,
    conformal_quantile,
    interval_coverage,
)
from src.rolling_backtest import make_folds

ROOT = Path(__file__).resolve().parents[4]
DATA_PATH = Path(os.getenv(
    "R16_DATA_PATH",
    str(ROOT / "ml-services/demand-forecast/lstm/data/global_sku_demand_synthetic.csv"),
))
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output"
FESTIVAL_CALENDAR = (
    Path(__file__).resolve().parents[3]
    / "anomaly-detection" / "config" / "festival_calendar.yaml"
)

logger = logging.getLogger(__name__)

HORIZON = U2_HORIZON
LOOKBACK = U2_LOOKBACK
SEED = RANDOM_SEED
EPOCHS = U2_EPOCHS
PATIENCE = U2_PATIENCE
MODEL_NAMES = U2_MODEL_NAMES
PRODUCT_CLASSES = U2_PRODUCT_CLASSES


def festival_days():
    if not FESTIVAL_CALENDAR.exists():
        return set()

    content = yaml.safe_load(FESTIVAL_CALENDAR.read_text(encoding="utf-8"))
    days = set()

    for entry in content.get("festivals", []):
        day = pd.Timestamp(str(entry["date"]))
        start = day - pd.Timedelta(days=int(entry.get("before", 0)))
        end = day + pd.Timedelta(days=int(entry.get("after", 0)))
        days.update(pd.date_range(start, end, freq="D"))

    return days


FESTIVAL_DAYS = festival_days()


def get_eligible_skus(frame, origin, test_end):
    eligible = []

    for sku, group in frame.groupby("sku_id"):
        history_count = int((group["date"] <= origin).sum())
        future_count = int(
            ((group["date"] > origin) & (group["date"] <= test_end)).sum()
        )
        if history_count >= LOOKBACK and future_count >= HORIZON:
            eligible.append(str(sku))

    return sorted(eligible)


def prophet_forecast(history, yearly_seasonality=U2_PROPHET_YEARLY_SEASONALITY):
    train = pd.DataFrame({
        "ds": history.index,
        "y": history.to_numpy(dtype=float),
    })
    train["is_holiday"] = (
        train["ds"].dt.normalize().isin(FESTIVAL_DAYS).astype(int)
    )

    model = Prophet(
        weekly_seasonality=True,
        yearly_seasonality=yearly_seasonality,
        daily_seasonality=False,
    )
    model.add_regressor("is_holiday")
    model.fit(train)

    dates = pd.date_range(
        history.index[-1] + pd.Timedelta(days=1),
        periods=HORIZON,
        freq="D",
    )
    future = pd.DataFrame({"ds": dates})
    future["is_holiday"] = (
        future["ds"].dt.normalize().isin(FESTIVAL_DAYS).astype(int)
    )

    return np.maximum(model.predict(future)["yhat"].to_numpy(), 0.0)


def xgb_feature_row(dates, values, next_date):
    past = np.asarray(values, dtype=float)

    if len(past) < 30:
        raise ValueError("XGBoost requires at least 30 history observations.")

    return {
        "lag_1": past[-1],
        "lag_7": past[-7],
        "lag_30": past[-30],
        "rolling_mean_7": float(np.mean(past[-7:])),
        "rolling_mean_30": float(np.mean(past[-30:])),
        "rolling_std_7": float(np.std(past[-7:])),
        "day_of_week": next_date.dayofweek,
        "month": next_date.month,
        "quarter": next_date.quarter,
        "year": next_date.year,
    }


XGB_COLUMNS = [
    "lag_1", "lag_7", "lag_30",
    "rolling_mean_7", "rolling_mean_30", "rolling_std_7",
    "day_of_week", "month", "quarter", "year",
]


def xgb_forecast(history):
    values = list(history.to_numpy(dtype=float))
    dates = list(history.index)

    rows = []
    for index in range(30, len(values)):
        rows.append(xgb_feature_row(dates[:index], values[:index], dates[index]))

    if len(rows) < 30:
        raise ValueError("Insufficient XGBoost training rows.")

    model = XGBRegressor(
        **U2_XGB_PARAMS,
        objective="reg:squarederror",
        random_state=SEED,
        n_jobs=1,
    )
    model.fit(pd.DataFrame(rows)[XGB_COLUMNS], np.asarray(values[30:]))

    predictions = []
    for _ in range(HORIZON):
        next_date = pd.Timestamp(dates[-1]) + pd.Timedelta(days=1)
        row = pd.DataFrame([
            xgb_feature_row(dates, values, next_date)
        ])[XGB_COLUMNS]

        prediction = max(0.0, float(model.predict(row)[0]))
        predictions.append(prediction)
        dates.append(next_date)
        values.append(prediction)

    return np.asarray(predictions, dtype=float)


def seasonal_naive(history):
    last_week = history.to_numpy(dtype=float)[-7:]

    if len(last_week) != 7:
        raise ValueError("Seasonal naive requires seven recent observations.")

    return np.resize(last_week, HORIZON).astype(float)


def train_lstm(data):
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    device = torch.device("cpu")

    train_loader = DataLoader(data.train, batch_size=32, shuffle=True)
    validation_loader = DataLoader(data.validation, batch_size=128)

    model = GlobalDemandLSTM(
        num_skus=data.num_skus,
        num_categories=data.num_categories,
        num_warehouses=data.num_warehouses,
        num_numeric_features=4,
        embedding_dim=8,
        hidden_size=64,
        num_layers=2,
        horizon=HORIZON,
        dropout=0.2,
    ).to(device)

    optimizer = torch.optim.Adam(model.parameters(), lr=0.001)

    def forward_batch(current_model, batch, current_device):
        x, sku, category, warehouse, target = batch
        prediction = current_model(
            x.to(current_device),
            sku.to(current_device),
            category.to(current_device),
            warehouse.to(current_device),
        )
        return prediction, target.to(current_device)

    fit_with_early_stopping(
        model,
        train_loader,
        validation_loader,
        optimizer,
        nn.MSELoss(),
        device,
        epochs=EPOCHS,
        patience=PATIENCE,
        forward_batch=forward_batch,
    )

    return model.eval()


def fixed_origin_lstm_forecast(frame, data, model, sku, origin):
    history = frame.loc[
        (frame["sku_id"] == sku) & (frame["date"] <= origin)
    ].sort_values("date").tail(LOOKBACK)

    if len(history) != LOOKBACK:
        raise ValueError(f"{sku}: insufficient LSTM input history.")

    scaled_sales = data.scaler.transform(history[["sales"]]).ravel()
    dow = history["day_of_week"].to_numpy(dtype=float)

    features = np.column_stack([
        scaled_sales,
        history["promotion"].to_numpy(dtype=float),
        np.sin(2 * np.pi * dow / 7.0),
        np.cos(2 * np.pi * dow / 7.0),
    ]).astype(np.float32)

    category = str(history["category"].iloc[-1])
    warehouse = str(history["warehouse_id"].iloc[-1])

    sku_id = data.sku_mapping.get(str(sku), 0)
    category_id = data.category_mapping.get(category, 0)
    warehouse_id = data.warehouse_mapping.get(warehouse, 0)

    device = torch.device("cpu")

    with torch.no_grad():
        prediction = model(
            torch.tensor(features, dtype=torch.float32).unsqueeze(0).to(device),
            torch.tensor([sku_id], dtype=torch.long).to(device),
            torch.tensor([category_id], dtype=torch.long).to(device),
            torch.tensor([warehouse_id], dtype=torch.long).to(device),
        ).cpu().numpy().reshape(-1, 1)

    return np.maximum(
        data.scaler.inverse_transform(prediction).ravel(), 0.0
    )


def forecast_fold(
    frame,
    fold,
    yearly_seasonality=U2_PROPHET_YEARLY_SEASONALITY,
):
    fold_number, train_end, origin, test_end = fold

    print(
        f"\nFold {fold_number}: train_end={train_end.date()}, "
        f"origin={origin.date()}, test_end={test_end.date()}"
    )

    data = load_global_data(
        DATA_PATH,
        lookback=LOOKBACK,
        horizon=HORIZON,
        train_end=train_end,
        validation_end=origin,
        test_end=test_end,
    )

    eligible = get_eligible_skus(frame, origin, test_end)
    if not eligible:
        raise RuntimeError(f"Fold {fold_number}: no eligible SKUs.")

    classes, thresholds = assign_product_classes(frame, train_end)
    model = train_lstm(data)

    dates = pd.date_range(
        origin + pd.Timedelta(days=1), periods=HORIZON, freq="D"
    )

    rows = []

    for sku in eligible:
        sku_frame = frame.loc[frame["sku_id"] == sku]
        history_frame = sku_frame.loc[
            sku_frame["date"] <= origin
        ].sort_values("date")

        history = (
            history_frame.set_index("date")["sales"]
            .asfreq("D")
        )

        actual_frame = sku_frame.loc[
            (sku_frame["date"] > origin) & (sku_frame["date"] <= test_end)
        ].sort_values("date")

        actual_series = actual_frame.set_index("date")["sales"]
        actual_series = actual_series.reindex(dates)

        if actual_series.isna().any():
            raise ValueError(f"{sku}: missing actual values in forecast horizon.")

        actual = actual_series.to_numpy(dtype=float)

        forecasts = {
            "seasonal_naive": seasonal_naive(history),
        }

        for name, function in (
            (
                "prophet",
                lambda history: prophet_forecast(
                    history,
                    yearly_seasonality=yearly_seasonality,
                ),
            ),
            ("xgboost", xgb_forecast),
        ):
            try:
                forecasts[name] = function(history)
            except Exception as exc:  # noqa: BLE001 - isolate unavailable models; log before fallback.
                logger.warning("%s %s unavailable: %s", sku, name, exc)
                forecasts[name] = None

        try:
            forecasts["lstm"] = fixed_origin_lstm_forecast(
                frame, data, model, sku, origin
            )
        except Exception as exc:  # noqa: BLE001 - isolate unavailable models; log before fallback.
            logger.warning("%s lstm unavailable: %s", sku, exc)
            forecasts["lstm"] = None

        product_class = classes.get(sku)
        if product_class not in PRODUCT_CLASSES:
            raise ValueError(f"{sku}: no valid training-derived product class.")

        for index, day in enumerate(dates):
            row = {
                "fold": fold_number,
                "sku_id": sku,
                "product_class": product_class,
                "date": day.date().isoformat(),
                "horizon_day": index + 1,
                "actual": float(actual[index]),
                "seasonal_naive": float(forecasts["seasonal_naive"][index]),
            }

            for name in MODEL_NAMES:
                prediction = forecasts.get(name)
                row[name] = (
                    float(prediction[index])
                    if prediction is not None
                    and np.isfinite(prediction[index])
                    else np.nan
                )

            rows.append(row)

    return pd.DataFrame(rows), thresholds


def class_model_scores(frame):
    scores = {}

    for product_class in PRODUCT_CLASSES:
        subset = frame.loc[frame["product_class"] == product_class]
        scores[product_class] = {}

        for name in MODEL_NAMES:
            valid = subset[["actual", name]].dropna()
            if not valid.empty:
                scores[product_class][name] = calculate_wape(
                    valid["actual"].to_numpy(),
                    valid[name].to_numpy(),
                )

    return scores


def apply_ensemble(frame, weights):
    result = frame.copy()
    ensembles = []

    for _, row in result.iterrows():
        product_weights = weights[row["product_class"]]
        predictions = {
            name: (
                np.asarray([row[name]], dtype=float)
                if pd.notna(row[name]) else None
            )
            for name in MODEL_NAMES
        }

        ensembles.append(
            float(combine_available_forecasts(
                predictions, product_weights
            )[0])
        )

    result["ensemble"] = ensembles
    return result


def choose_best_single(scores):
    choices = {}

    for product_class in PRODUCT_CLASSES:
        available = scores[product_class]
        if not available:
            raise RuntimeError(
                f"No base model available for {product_class} in weight fold."
            )
        choices[product_class] = sorted(
            available, key=available.get
        )

    return choices


def apply_best_single(frame, choices):
    result = frame.copy()
    selected_predictions = []

    for _, row in result.iterrows():
        prediction = np.nan

        for model_name in choices[row["product_class"]]:
            candidate = row[model_name]
            if pd.notna(candidate) and np.isfinite(float(candidate)):
                prediction = float(candidate)
                break

        selected_predictions.append(prediction)

    result["best_single"] = selected_predictions
    return result

def horizon_bucket(day):
    day = int(day)
    for lower, upper in U2_INTERVAL_BUCKETS:
        if lower <= day <= upper:
            return f"{lower}-{upper}"
    raise ValueError(f"Forecast day {day} is outside configured horizon buckets.")


def calibrate_intervals(frame):
    calibration = {}

    for product_class in PRODUCT_CLASSES:
        class_calibration = {}
        for lower, upper in U2_INTERVAL_BUCKETS:
            subset = frame.loc[
                (frame["product_class"] == product_class)
                & frame["horizon_day"].between(lower, upper)
            ]
            residuals = np.abs(
                subset["actual"].to_numpy(dtype=float)
                - subset["ensemble"].to_numpy(dtype=float)
            )

            if len(residuals) == 0:
                raise RuntimeError(
                    f"No calibration residuals for {product_class}, "
                    f"horizon {lower}-{upper}."
                )

            class_calibration[f"{lower}-{upper}"] = {
                "sample_count": len(residuals),
                "radius_80": conformal_quantile(residuals, 0.80),
                "radius_95": conformal_quantile(residuals, 0.95),
            }
        calibration[product_class] = class_calibration

    return calibration


def add_intervals(frame, calibration):
    result = frame.copy()

    lower80, upper80, lower95, upper95 = [], [], [], []

    for _, row in result.iterrows():
        radii = calibration[row["product_class"]][
            horizon_bucket(row["horizon_day"])
        ]
        point = float(row["ensemble"])

        radius80 = float(radii["radius_80"])
        radius95 = float(radii["radius_95"])

        lower80.append(max(0.0, point - radius80))
        upper80.append(max(0.0, point + radius80))
        lower95.append(max(0.0, point - radius95))
        upper95.append(max(0.0, point + radius95))

    result["lower_80"] = lower80
    result["upper_80"] = upper80
    result["lower_95"] = lower95
    result["upper_95"] = upper95
    return result

def build_summary(frame, best_choices):
    rows = []

    groups = [("overall", frame)]
    groups.extend(
        (product_class, frame.loc[frame["product_class"] == product_class])
        for product_class in PRODUCT_CLASSES
    )

    for label, subset in groups:
        if subset.empty:
            continue

        for model_name in ("ensemble", "best_single", "seasonal_naive"):
            valid = subset[["actual", model_name]].dropna()

            if valid.empty:
                continue

            row = {
                "scope": label,
                "model": model_name,
                "wape": calculate_wape(
                    valid["actual"].to_numpy(dtype=float),
                    valid[model_name].to_numpy(dtype=float),
                ),
                "coverage_80": np.nan,
                "coverage_95": np.nan,
                "observations": len(valid),
            }

            if model_name == "ensemble":
                interval_rows = subset.loc[valid.index]
                row["coverage_80"] = interval_coverage(
                    interval_rows["actual"],
                    interval_rows["lower_80"],
                    interval_rows["upper_80"],
                )
                row["coverage_95"] = interval_coverage(
                    interval_rows["actual"],
                    interval_rows["lower_95"],
                    interval_rows["upper_95"],
                )

            rows.append(row)

    return pd.DataFrame(rows)


def select_prophet_yearly_seasonality(frame, fold1, fold):
    """Choose Prophet yearly seasonality only from Fold 1 WAPE."""
    fold_number, _, origin, _ = fold
    if fold_number != 1:
        raise ValueError("Prophet seasonality must be selected on Fold 1 only.")

    true_frame = fold1.copy()

    for sku, sku_rows in fold1.groupby("sku_id", sort=True):
        history = (
            frame.loc[
                (frame["sku_id"] == sku)
                & (frame["date"] <= origin)
            ]
            .sort_values("date")
            .set_index("date")["sales"]
            .asfreq("D")
        )
        try:
            prediction = prophet_forecast(history, yearly_seasonality=True)
        except Exception as exc:  # noqa: BLE001 - exclude an unavailable candidate from selection.
            logger.warning("%s Prophet yearly-seasonality candidate unavailable: %s", sku, exc)
            prediction = np.full(HORIZON, np.nan)

        true_frame.loc[sku_rows.index, "prophet"] = prediction

    both = fold1["prophet"].notna() & true_frame["prophet"].notna()
    if not both.any():
        raise RuntimeError(
            "No Fold 1 rows have valid Prophet predictions for both seasonality settings."
        )

    false_wape = calculate_wape(
        fold1.loc[both, "actual"].to_numpy(dtype=float),
        fold1.loc[both, "prophet"].to_numpy(dtype=float),
    )
    true_wape = calculate_wape(
        true_frame.loc[both, "actual"].to_numpy(dtype=float),
        true_frame.loc[both, "prophet"].to_numpy(dtype=float),
    )

    if true_wape < false_wape:
        return true_frame, {
            "yearly_seasonality": True,
            "fold_1_wape_false": false_wape,
            "fold_1_wape_true": true_wape,
            "selected_by": "fold_1",
        }

    return fold1.copy(), {
        "yearly_seasonality": False,
        "fold_1_wape_false": false_wape,
        "fold_1_wape_true": true_wape,
        "selected_by": "fold_1",
    }

def run_backtest():
    if not DATA_PATH.exists():
        raise FileNotFoundError(f"Dataset not found: {DATA_PATH}")

    frame = read_global_csv(DATA_PATH)
    folds = make_folds(frame["date"].min(), frame["date"].max())

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Fold 1: derive class-specific model weights.
    fold1, thresholds1 = forecast_fold(frame, folds[0])
    fold1, prophet_selection = select_prophet_yearly_seasonality(
        frame, fold1, folds[0]
    )
    scores = class_model_scores(fold1)
    weights = {
        product_class: calculate_class_weights(scores[product_class])
        for product_class in PRODUCT_CLASSES
    }
    best_choices = choose_best_single(scores)

    # Fold 2: calibrate intervals from chronological ensemble residuals.
    yearly = prophet_selection["yearly_seasonality"]
    fold2, thresholds2 = forecast_fold(
        frame,
        folds[1],
        yearly_seasonality=yearly,
    )
    fold2 = apply_ensemble(fold2, weights)
    calibration = calibrate_intervals(fold2)

    # Fold 3: final untouched evaluation.
    fold3, _thresholds3 = forecast_fold(
        frame,
        folds[2],
        yearly_seasonality=yearly,
    )
    fold3 = apply_ensemble(fold3, weights)
    fold3 = apply_best_single(fold3, best_choices)
    fold3 = add_intervals(fold3, calibration)

    # Persist only U2-specific outputs.
    details = pd.concat([
        fold1,
        fold2,
        fold3,
    ], ignore_index=True, sort=False)
    forecast_model_counts = details.groupby(["fold", "sku_id"])[
        list(MODEL_NAMES)
    ].agg(lambda values: values.notna().any()).sum(axis=1)
    fewer_than_three_models = int((forecast_model_counts < len(MODEL_NAMES)).sum())

    details_path = OUTPUT_DIR / "r16_u2_per_sku_backtest.csv"
    summary_path = OUTPUT_DIR / "r16_u2_backtest_summary.csv"
    weights_path = OUTPUT_DIR / "r16_u2_class_weights.json"
    intervals_path = OUTPUT_DIR / "r16_u2_intervals.json"

    details.to_csv(details_path, index=False)

    summary = build_summary(fold3, best_choices)
    summary.to_csv(summary_path, index=False)

    weights_payload = {
        "method": "inverse_class_specific_wape",
        "weight_source_fold": 1,
        "training_cutoff": str(folds[0][1].date()),
        "prophet_config_selection": prophet_selection,
        "class_thresholds": thresholds1,
        "model_wapes": scores,
        "class_weights": weights,
        "best_single_by_class": best_choices,
        "weight_sum_by_class": {
            key: float(sum(value.values()))
            for key, value in weights.items()
        },
    }
    weights_path.write_text(
        json.dumps(weights_payload, indent=2), encoding="utf-8"
    )

    intervals_payload = {
        "method": "absolute_residual_split_conformal",
        "calibration_fold": 2,
        "calibration_cutoff": str(folds[1][2].date()),
        "class_thresholds": thresholds2,
        "intervals_by_class": calibration,
        "test_fold": 3,
    }
    intervals_path.write_text(
        json.dumps(intervals_payload, indent=2), encoding="utf-8"
    )

    print("\nFold 1 class-specific WAPE:")
    print(json.dumps(scores, indent=2))
    print("\nClass-specific ensemble weights:")
    print(json.dumps(weights, indent=2))
    print("\nBest single model by class:")
    print(json.dumps(best_choices, indent=2))
    print("\nFold 2 conformal calibration:")
    print(json.dumps(calibration, indent=2))
    print("\nFold 3 final evaluation:")
    print(summary.to_string(index=False))

    print("\nSaved U2 artifacts:")
    for path in (details_path, summary_path, weights_path, intervals_path):
        print(path)
    print(
        f"\nSKU forecasts with fewer than three available models: "
        f"{fewer_than_three_models}"
    )


if __name__ == "__main__":
    run_backtest()
