"""Round 16 unified rolling-origin backtest runner."""

from __future__ import annotations

import importlib.util
import os
from functools import lru_cache
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd
import torch
import yaml
from prophet import Prophet
from torch import nn
from torch.utils.data import DataLoader
from xgboost import XGBRegressor

PROPHET_SRC = Path(__file__).resolve().parents[2] / "prophet" / "src"


def load_shared_module(module_name: str):
    module_path = PROPHET_SRC / f"{module_name}.py"
    spec = importlib.util.spec_from_file_location(
        f"r16_shared_{module_name}", module_path
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load shared module: {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_baselines = load_shared_module("rolling_backtest_baselines")
_config = load_shared_module("rolling_backtest_config")

calculate_forecast_metrics = _baselines.calculate_forecast_metrics
moving_average_forecast = _baselines.moving_average_forecast
seasonal_naive_forecast = _baselines.seasonal_naive_forecast

R16_LOOKBACK = _config.R16_LOOKBACK
R16_LSTM_EPOCHS = _config.R16_LSTM_EPOCHS
R16_LSTM_PATIENCE = _config.R16_LSTM_PATIENCE
ROLLING_BACKTEST_FOLDS = _config.ROLLING_BACKTEST_FOLDS
ROLLING_BACKTEST_HORIZON_DAYS = _config.ROLLING_BACKTEST_HORIZON_DAYS
ROLLING_BACKTEST_MIN_TRAIN_DAYS = _config.ROLLING_BACKTEST_MIN_TRAIN_DAYS
ROLLING_BACKTEST_SEED = _config.ROLLING_BACKTEST_SEED
ROLLING_BACKTEST_STEP_DAYS = _config.ROLLING_BACKTEST_STEP_DAYS


from src.common import fit_with_early_stopping
from src.global_data import load_global_data
from src.global_model import GlobalDemandLSTM
from src.r16_mlflow import configure_mlflow

ROOT = Path(__file__).resolve().parents[4]
DATA_PATH = Path(
    os.getenv(
        "R16_DATA_PATH",
        str(
            ROOT
            / "ml-services/demand-forecast/lstm/data/global_sku_demand_synthetic.csv"
        ),
    )
)
OUTPUT_PATH = Path(__file__).resolve().parents[1] / "output" / "r16_backtest.csv"

FOLDS = ROLLING_BACKTEST_FOLDS
HORIZON = ROLLING_BACKTEST_HORIZON_DAYS
STEP = ROLLING_BACKTEST_STEP_DAYS
MIN_TRAIN_DAYS = ROLLING_BACKTEST_MIN_TRAIN_DAYS
LOOKBACK = R16_LOOKBACK
EPOCHS = R16_LSTM_EPOCHS
PATIENCE = R16_LSTM_PATIENCE
SEED = ROLLING_BACKTEST_SEED
EXPERIMENT = "R16_Unified_Rolling_Backtest"


def make_folds(first_date, last_date):
    first_date = pd.Timestamp(first_date).normalize()
    last_date = pd.Timestamp(last_date).normalize()
    folds = []

    for index in range(FOLDS):
        origin = last_date - pd.Timedelta(days=HORIZON + (FOLDS - 1 - index) * STEP)
        train_end = origin - pd.Timedelta(days=HORIZON)
        test_end = origin + pd.Timedelta(days=HORIZON)

        available_train_days = (train_end - first_date).days + 1
        if available_train_days < MIN_TRAIN_DAYS:
            raise ValueError(
                f"Fold {index + 1} has only {available_train_days} "
                f"training days; requires {MIN_TRAIN_DAYS}."
            )

        folds.append((index + 1, train_end, origin, test_end))

    return folds


def daily_series(frame, sku_ids, cutoff):
    selected = frame[frame["sku_id"].isin(sku_ids) & (frame["date"] <= cutoff)]
    return (
        selected.groupby("date")["sales"].sum().sort_index().asfreq("D", fill_value=0.0)
    )


FESTIVAL_CALENDAR = (
    Path(__file__).resolve().parents[3]
    / "anomaly-detection"
    / "config"
    / "festival_calendar.yaml"
)


@lru_cache(maxsize=1)
def festival_days() -> frozenset[pd.Timestamp]:
    """Every day inside a festival window from #399 (read only)."""
    entries = yaml.safe_load(FESTIVAL_CALENDAR.read_text(encoding="utf-8"))["festivals"]

    days: set[pd.Timestamp] = set()

    for entry in entries:
        day = pd.Timestamp(str(entry["date"]))
        start = day - pd.Timedelta(days=int(entry.get("before", 0)))
        end = day + pd.Timedelta(days=int(entry.get("after", 0)))
        days.update(pd.date_range(start, end, freq="D"))

    return frozenset(days)


def prophet_forecast(history, horizon):
    train = pd.DataFrame({"ds": history.index, "y": history.to_numpy(dtype=float)})
    train["is_holiday"] = train["ds"].dt.normalize().isin(festival_days()).astype(int)
    model = Prophet(
        weekly_seasonality=True,
        yearly_seasonality=True,
        daily_seasonality=False,
    )
    model.add_regressor("is_holiday")
    model.fit(train)

    future_dates = pd.date_range(
        history.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D"
    )
    future = pd.DataFrame({"ds": future_dates})
    future["is_holiday"] = future["ds"].dt.normalize().isin(festival_days()).astype(int)
    return np.maximum(model.predict(future)["yhat"].to_numpy(), 0.0)


def xgb_features(dates, values):
    rows = []
    for index, day in enumerate(dates):
        if index < 30:
            continue
        past = values[:index]
        rows.append(
            {
                "date": day,
                "lag_1": past[-1],
                "lag_7": past[-7],
                "lag_30": past[-30],
                "rolling_mean_7": float(np.mean(past[-7:])),
                "rolling_mean_30": float(np.mean(past[-30:])),
                "rolling_std_7": float(np.std(past[-7:])),
                "day_of_week": day.dayofweek,
                "month": day.month,
                "quarter": day.quarter,
                "year": day.year,
            }
        )
    return pd.DataFrame(rows)


def xgb_forecast(history, horizon):
    values = list(np.asarray(history, dtype=float))
    dates = list(pd.date_range(history.index[0], history.index[-1], freq="D"))
    features = xgb_features(dates, values)
    target = np.asarray(values[30:], dtype=float)

    if len(features) != len(target) or len(target) < 30:
        raise ValueError("Insufficient history for XGBoost training.")

    columns = [
        "lag_1",
        "lag_7",
        "lag_30",
        "rolling_mean_7",
        "rolling_mean_30",
        "rolling_std_7",
        "day_of_week",
        "month",
        "quarter",
        "year",
    ]
    model = XGBRegressor(
        n_estimators=250,
        max_depth=4,
        learning_rate=0.04,
        subsample=0.9,
        colsample_bytree=0.9,
        objective="reg:squarederror",
        random_state=SEED,
        n_jobs=1,
    )
    model.fit(features[columns], target)

    predictions = []
    for _ in range(horizon):
        next_day = dates[-1] + pd.Timedelta(days=1)
        row = xgb_features(dates + [next_day], values + [0.0]).iloc[[-1]][columns]
        prediction = max(0.0, float(model.predict(row)[0]))
        predictions.append(prediction)
        dates.append(next_day)
        values.append(prediction)
    return np.asarray(predictions)


def lstm_forecast(csv_path, fold_data, eligible_skus):
    data = fold_data[0]
    eligible = {str(sku) for sku in eligible_skus}
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    train_loader = DataLoader(data.train, batch_size=32, shuffle=True)
    validation_loader = DataLoader(data.validation, batch_size=128, shuffle=False)
    test_loader = DataLoader(data.test, batch_size=128, shuffle=False)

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

    model.eval()
    sku_date_totals = {}
    sku_date_counts = {}

    with torch.no_grad():
        for batch_index, batch in enumerate(test_loader):
            x, sku, category, warehouse, _ = batch
            prediction = (
                model(
                    x.to(device),
                    sku.to(device),
                    category.to(device),
                    warehouse.to(device),
                )
                .cpu()
                .numpy()
            )

            prediction = data.scaler.inverse_transform(
                prediction.reshape(-1, 1)
            ).reshape(prediction.shape)

            start_index = batch_index * test_loader.batch_size

            for row_index, dates in enumerate(
                data.test_target_dates[start_index : start_index + len(prediction)]
            ):
                sku_id = str(data.test_sku_ids[start_index + row_index])
                if sku_id not in eligible:
                    continue

                for day_index, day in enumerate(dates):
                    key = (sku_id, pd.Timestamp(day).normalize())
                    sku_date_totals[key] = sku_date_totals.get(key, 0.0) + max(
                        0.0, float(prediction[row_index, day_index])
                    )
                    sku_date_counts[key] = sku_date_counts.get(key, 0) + 1

    missing = eligible - {sku for sku, _ in sku_date_totals}
    if missing:
        raise RuntimeError(f"LSTM has no forecast for SKUs: {sorted(missing)}")

    forecast_by_date = {}
    for (sku_id, day), total in sku_date_totals.items():
        forecast_by_date[day] = (
            forecast_by_date.get(day, 0.0) + total / sku_date_counts[(sku_id, day)]
        )

    return (
        pd.Series(forecast_by_date).sort_index(),
        None,
        sorted(set(data.test_sku_ids)),
    )


def run_backtest():
    if FOLDS < 3 or HORIZON < 1 or STEP < 1:
        raise ValueError("Configure at least 3 folds and positive horizon/step.")

    configure_mlflow(EXPERIMENT)
    frame = pd.read_csv(DATA_PATH, parse_dates=["date"])
    frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
    all_folds = make_folds(frame["date"].min(), frame["date"].max())
    results = []

    for fold_number, train_end, origin, test_end in all_folds:
        print(
            f"Fold {fold_number}: train_end={train_end.date()}, "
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

        eligible_skus = []
        for sku, group in frame.groupby("sku_id"):
            history_days = group.loc[group["date"] <= origin, "date"].nunique()
            future_days = group.loc[
                (group["date"] > origin) & (group["date"] <= test_end), "date"
            ].nunique()
            if history_days >= LOOKBACK and future_days >= HORIZON:
                eligible_skus.append(sku)
        eligible_skus = sorted(eligible_skus)

        history = daily_series(frame, eligible_skus, origin)
        actual = daily_series(frame[frame["date"] > origin], eligible_skus, test_end)
        actual = actual.reindex(
            pd.date_range(origin + pd.Timedelta(days=1), test_end, freq="D"),
            fill_value=0.0,
        )

        lstm_prediction, _, _ = lstm_forecast(
            DATA_PATH, (data, train_end, origin, test_end), eligible_skus
        )
        forecast_dates = pd.date_range(
            origin + pd.Timedelta(days=1), test_end, freq="D"
        )

        if not lstm_prediction.index.equals(forecast_dates):
            raise RuntimeError("LSTM forecast dates do not match fold horizon.")

        actual = actual.reindex(forecast_dates, fill_value=0.0)

        forecasts = {
            "seasonal_naive": seasonal_naive_forecast(history, HORIZON),
            "moving_average": moving_average_forecast(history, HORIZON),
            "prophet": prophet_forecast(history, HORIZON),
            "xgboost": xgb_forecast(history, HORIZON),
            "lstm": lstm_prediction.reindex(forecast_dates).to_numpy(),
        }

        for model_name, prediction in forecasts.items():
            score = calculate_forecast_metrics(
                actual, pd.Series(prediction, index=actual.index)
            )
            row = {
                "fold": fold_number,
                "model": model_name,
                "train_end": train_end.date().isoformat(),
                "forecast_start": forecast_dates[0].date().isoformat(),
                "forecast_end": forecast_dates[-1].date().isoformat(),
                **score,
            }
            results.append(row)
            with mlflow.start_run(
                run_name=f"R16_{model_name}_fold_{fold_number}",
            ):
                mlflow.log_params(
                    {
                        "fold": fold_number,
                        "model": model_name,
                        "horizon_days": HORIZON,
                        "train_end": str(train_end.date()),
                        "forecast_start": str(forecast_dates[0].date()),
                        "forecast_end": str(forecast_dates[-1].date()),
                        "eligible_skus": len(eligible_skus),
                    }
                )
                mlflow.log_metrics(
                    {
                        key: float(value)
                        for key, value in score.items()
                        if np.isfinite(value)
                    }
                )

    result_frame = pd.DataFrame(results)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    result_frame.to_csv(OUTPUT_PATH, index=False)

    with mlflow.start_run(run_name="R16_backtest_summary"):
        mlflow.log_params(
            {
                "folds": FOLDS,
                "horizon_days": HORIZON,
                "step_days": STEP,
                "minimum_train_days": MIN_TRAIN_DAYS,
                "seed": SEED,
                "eligible_models": "seasonal_naive,moving_average,prophet,xgboost,lstm",
                "mape_policy": "Skip zero-actual days",
            }
        )
        mlflow.log_artifact(str(OUTPUT_PATH))
    print("\nPer-fold metrics:")
    print(result_frame.to_string(index=False))

    fold_wape = result_frame.pivot(index="fold", columns="model", values="wape")
    baseline_wape = fold_wape["seasonal_naive"]
    print("\nFold-by-fold WAPE comparison against seasonal naive:")
    for model_name in fold_wape.columns:
        if model_name in {"seasonal_naive", "moving_average"}:
            continue
        beats_all_folds = bool((fold_wape[model_name] < baseline_wape).all())
        verdict = (
            "BEATS ON ALL FOLDS" if beats_all_folds else "DOES NOT BEAT ON ALL FOLDS"
        )
        print(f"{model_name}: {verdict}")
        for fold_number in fold_wape.index:
            print(
                f"  Fold {fold_number}: {fold_wape.loc[fold_number, model_name]:.3f}% "
                f"vs {baseline_wape.loc[fold_number]:.3f}%"
            )

    print(f"\nSaved results: {OUTPUT_PATH}")


if __name__ == "__main__":
    run_backtest()
