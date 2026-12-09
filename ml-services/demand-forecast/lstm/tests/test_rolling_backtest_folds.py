import itertools

import pandas as pd

from src import rolling_backtest


def test_make_folds_prevents_future_leakage_and_overlap(monkeypatch):
    monkeypatch.setattr(rolling_backtest, "FOLDS", 3)
    monkeypatch.setattr(rolling_backtest, "HORIZON", 28)
    monkeypatch.setattr(rolling_backtest, "STEP", 28)
    monkeypatch.setattr(rolling_backtest, "MIN_TRAIN_DAYS", 365)

    first_date = pd.Timestamp("2025-01-01")
    last_date = pd.Timestamp("2026-09-30")

    folds = rolling_backtest.make_folds(first_date, last_date)

    assert len(folds) == 3

    forecast_windows = []

    for fold_number, train_end, origin, test_end in folds:
        forecast_start = origin + pd.Timedelta(days=1)

        # Training data must end before forecasting begins.
        assert train_end < forecast_start, (
            f"Fold {fold_number}: training data overlaps forecast window."
        )

        forecast_windows.append((forecast_start, test_end))

    # Forecast windows must not overlap between consecutive folds.
    for previous, current in itertools.pairwise(forecast_windows):
        assert previous[1] < current[0], "Forecast windows overlap between folds."

    # Final forecast window must end on the dataset's last date.
    assert folds[-1][3] == last_date
