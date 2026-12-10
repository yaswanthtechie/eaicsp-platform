Demand Forecasting Service
Project Overview

This project implements a production-oriented demand forecasting system using a hybrid ensemble of:

Prophet
XGBoost
Ensemble forecasting
Prediction intervals
Hierarchical reconciliation
External regressors
Forecast accuracy monitoring
Scenario forecasting
Automated retraining with guardrails
MLflow experiment tracking
BentoML model serving

The project progressively evolves through five milestones.

Complete System Architecture

                     DATA
                       â”‚
                       â–¼
                Data Validation
                       â”‚
                       â–¼
               Feature Engineering
                       â”‚
          â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”´â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
          â–¼                         â–¼
      Prophet                    XGBoost
          â”‚                         â”‚
          â”‚                  Lag Features
          â”‚                  Rolling Features
          â”‚                         â”‚
          â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                       â–¼
                    Ensemble
                       â”‚
                       â–¼
             Prediction Intervals
                       â”‚
                       â–¼
          Hierarchical Forecasting
                       â”‚
                       â–¼
           SKU â†’ Category â†’ Region
                       â”‚
                       â–¼
                Reconciliation
                       â”‚
          â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”´â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
          â–¼                         â–¼
       MLflow                    BentoML
      Tracking                    API
                       â”‚
                       â–¼
              Accuracy Monitoring
                       â”‚
                       â–¼
              Scenario Forecasting
                       â”‚
                       â–¼
           Automated Retraining
                       â”‚
                       â–¼
              Guardrail Promotion
Technology Stack
Technology	Purpose
Python	Core programming language
Prophet	Time series forecasting
XGBoost	Machine learning forecasting
Pandas	Data processing
NumPy	Numerical operations
Scikit-learn	Model evaluation
MLflow	Experiment tracking
BentoML	Model serving
Pytest	Testing

Dataset

The project uses retail sales data containing monthly sales observations.

Example:

date	quantity_sold
1992-01-01	146376
1992-02-01	147079
1992-03-01	159336

Dataset statistics:

Total Rows: 293
Training Rows: 276
Testing Rows: 17

The dataset frequency is monthly.

Frequency: MS
Project Structure
prophet/
â”‚
â”œâ”€â”€ src/
â”‚   â”œâ”€â”€ __init__.py
â”‚   â”œâ”€â”€ accuracy_monitor.py
â”‚   â”œâ”€â”€ automated_retraining.py
â”‚   â”œâ”€â”€ bentoml_service.py
â”‚   â”œâ”€â”€ data.py
â”‚   â”œâ”€â”€ demo_accuracy_monitor.py
â”‚   â”œâ”€â”€ demo_hierarchy.py
â”‚   â”œâ”€â”€ ensemble.py
â”‚   â”œâ”€â”€ evaluate.py
â”‚   â”œâ”€â”€ external_regressors.py
â”‚   â”œâ”€â”€ feature_importance.py
â”‚   â”œâ”€â”€ hierarchy.py
â”‚   â”œâ”€â”€ inference.py
â”‚   â”œâ”€â”€ main.py
â”‚   â”œâ”€â”€ mlflow_utils.py
â”‚   â”œâ”€â”€ predict.py
â”‚   â”œâ”€â”€ scenario_forecasting.py
â”‚   â”œâ”€â”€ seasonal_naive.py
â”‚   â”œâ”€â”€ sku_forecast.py
â”‚   â”œâ”€â”€ train_prophet.py
â”‚   â””â”€â”€ train_xgboost.py
â”‚
â”œâ”€â”€ models/
â”‚   â””â”€â”€ promoted/
â”‚       â”œâ”€â”€ prophet_model.json
â”‚       â”œâ”€â”€ xgb_model.pkl
â”‚       â”œâ”€â”€ ensemble_weights.json
â”‚       â””â”€â”€ model_metadata.json
â”‚
â”œâ”€â”€ output/
â”‚   â”œâ”€â”€ forecast.png
â”‚   â””â”€â”€ prophet_model.json
â”‚
â”œâ”€â”€ tests/
â”‚
â”œâ”€â”€ mlruns/
â”œâ”€â”€ mlflow.db
â”œâ”€â”€ README.md
â””â”€â”€ requirements.txt




### Seasonal-Naive Baseline

A seasonal-naive baseline was evaluated on the same held-out test
period as the forecasting models.

The seasonal-naive model predicts each month using the corresponding
month from the previous year.

- Seasonal-Naive MAPE: **3.06%**

This baseline provides a reference point for evaluating whether the
Prophet, XGBoost, and ensemble models provide improvement over a
simple seasonal forecasting approach.
### Evaluation Winner vs Production Model

The ensemble grid search identifies the best-performing candidate
on the current evaluation/validation data. This candidate is not
automatically used for serving.

The candidate is first compared against the currently promoted
production model using the R5 promotion guardrails:

- MAPE is the primary promotion metric.
- RMSE is used as a tie-breaker when MAPE values are effectively equal.
- The candidate is promoted only when it passes the promotion criteria.

Therefore, the grid-search winner and the production serving weights
may differ.

For the current evaluation:

- Best grid-search candidate: Prophet 0.3 / XGBoost 0.7
- Promoted production bundle: Prophet 0.7 / XGBoost 0.3

The serving pipeline intentionally loads the promoted production
weights rather than directly using the latest grid-search winner.



Milestone 1 â€“ Production Forecasting Pipeline
Objective

Build a complete production-shaped forecasting pipeline instead of a simple:

Dataset
   â†“
Model
   â†“
Prediction

The system should support validation, multiple models, ensemble forecasting, uncertainty estimation, hierarchy reconciliation, model promotion, API serving, and experiment tracking.

Milestone 1 Flow
Raw Retail Data
        â†“
Data Validation
        â†“
Feature Engineering
        â†“
Prophet Training
        +
XGBoost Training
        â†“
Model Evaluation
        â†“
Ensemble Forecasting
        â†“
Prediction Intervals
        â†“
SKU â†’ Category â†’ Region
        â†“
Bottom-Up Reconciliation
        â†“
Promoted Models
        â†“
BentoML API
        â†“
MLflow Tracking
1. Data Validation

The dataset is validated before model training.

Checks include:

Required columns
Missing values
Duplicate dates
Negative sales values
Empty datasets
Date sorting

Example:

required_columns = ["date", "quantity_sold"]

Validation ensures invalid data does not enter the forecasting pipeline.

2. Prophet Model

Prophet is used to learn:

Long-term trends
Yearly seasonality
Time-series patterns

Training module:

src/train_prophet.py

Example configuration:

Prophet(
    yearly_seasonality=True,
    weekly_seasonality=True,
    daily_seasonality=False
)
3. XGBoost Model

XGBoost uses engineered time-series features.

Training module:

src/train_xgboost.py

Features include:

lag_1
lag_7
lag_30

rolling_mean_7
rolling_mean_30
rolling_std_7

day_of_week
month
quarter
year

Example concept:

Previous Sales
      +
Rolling Average
      +
Season Information
      â†“
XGBoost
      â†“
Forecast
4. Ensemble Forecasting

Prophet and XGBoost predictions are combined.

Formula:

Final Forecast

=
(Prophet Prediction Ã— Prophet Weight)

+

(XGBoost Prediction Ã— XGBoost Weight)

Example:

Prophet Prediction = 100

XGBoost Prediction = 120

Prophet Weight = 0.3

XGBoost Weight = 0.7

Final forecast:

(100 Ã— 0.3) + (120 Ã— 0.7)

The ensemble reduces dependence on a single model.

5. Model Evaluation

Models are evaluated using:

MAPE

Mean Absolute Percentage Error.

Measures percentage forecasting error.

RMSE

Root Mean Squared Error.

Penalizes large prediction errors.

Example evaluation:

Prophet RMSE : 18135.57
XGBoost RMSE : 13903.20
Best Ensemble RMSE : 12309.01

The ensemble outperformed both individual models.

6. Ensemble Weight Search

The system evaluates multiple combinations.

0.0 / 1.0
0.1 / 0.9
0.2 / 0.8
0.3 / 0.7
0.4 / 0.6
0.5 / 0.5
0.6 / 0.4
0.7 / 0.3
0.8 / 0.2
0.9 / 0.1
1.0 / 0.0

Example current evaluation result:

Best Ensemble Weights

Prophet Weight: 0.3
XGBoost Weight: 0.7

Best evaluation:

MAPE: 2.45%
RMSE: 12309.01
7. Prediction Intervals

The system provides uncertainty ranges.

Example:

{
    "date": "2026-01-01",
    "predicted": 1000,
    "lower": 900,
    "upper": 1100
}

Meaning:

Expected Forecast: 1000

Possible Lower Range: 900
Possible Upper Range: 1100

This is more useful than providing only a single prediction.

8. Hierarchical Forecasting

The hierarchy is:

SKU
 â†“
Category
 â†“
Region

Example:

SKU A = 100
SKU B = 200

Category = 300

Multiple categories aggregate into a region.

Category A = 300
Category B = 500

Region = 800
9. Bottom-Up Reconciliation

The system verifies:

Sum of SKU Forecasts
        =
Category Forecast

And:

Sum of Category Forecasts
        =
Region Forecast

Flow:

SKU Forecast
    â†“
Bottom-Up Aggregation
    â†“
Category Forecast
    â†“
Bottom-Up Aggregation
    â†“
Region Forecast
    â†“
Reconciliation Verification

Implementation:

src/hierarchy.py
src/demo_hierarchy.py
10. Promoted Model Bundle

Production models are stored in:

models/promoted/

Files:

prophet_model.json
xgb_model.pkl
ensemble_weights.json
model_metadata.json

The inference system loads promoted models rather than temporary training models.

Flow:

Promoted Prophet
       +
Promoted XGBoost
       +
Promoted Ensemble Weights
       â†“
Production Forecast
11. BentoML API

BentoML exposes the forecasting system as an API.

Implementation:

src/bentoml_service.py

Example request:

{
    "sku_id": "SKU001",
    "warehouse_id": "WH001",
    "horizon_months": 6
}

Flow:

Client Request
       â†“
BentoML
       â†“
predict.py
       â†“
Load Promoted Models
       â†“
Prophet + XGBoost
       â†“
Ensemble
       â†“
Prediction Interval
       â†“
API Response

Example response:

{
    "forecast": [
        {
            "date": "2026-01-01",
            "predicted": 383919,
            "lower": 379000,
            "upper": 388000
        }
    ]
}
Important Note

The API currently accepts:

sku_id
warehouse_id

However, the current dataset is aggregate-level retail data and does not contain real SKU-level or warehouse-level observations.

Therefore, these fields are currently API interface placeholders and are not used for true SKU-specific forecasting.



Milestone 1 Conclusion

Milestone 1 implements the complete production forecasting architecture.

Retail Data
    â†“
Data Validation
    â†“
Prophet
    +
XGBoost Feature Engineering
    â†“
Prophet + XGBoost Ensemble
    â†“
Prediction Intervals
    â†“
SKU â†’ Category â†’ Region Reconciliation
    â†“
Promoted Model Bundle
    â†“
BentoML API
    â†“
MLflow Tracking

Status:

Milestone 1: COMPLETED



Milestone 2 â€“ External Regressors
Objective

Improve forecasting by incorporating external factors.

External features added:

is_holiday
promotion
weather_index
Milestone 2 Flow
Historical Sales
       +
External Factors
       â†“
Feature Engineering
       â†“
Prophet + Regressors
       +
XGBoost + Regressors
       â†“
Ensemble Forecast
1. Holiday Feature
is_holiday

Represents whether a date is associated with a holiday period.

Example:

Normal Month â†’ 0
Holiday Month â†’ 1
2. Promotion Feature
promotion

Represents promotional activity.

Example dataset:

Date	Sales	Promotion
1992-01	146376	0
1992-02	147079	0
1992-03	159336	1
1992-04	163669	0
1992-06	168663	1

Meaning:

0 = No promotion
1 = Promotion active

The promotion feature allows the model to learn whether sales tend to change during promotional periods.

3. Weather Index

A mock weather index was added.

weather_index

This demonstrates how external weather data can be integrated into the forecasting system.

Prophet External Regressors

Prophet receives:

model.add_regressor("is_holiday")
model.add_regressor("promotion")
model.add_regressor("weather_index")

Training output:

External regressors added to Prophet:

- is_holiday
- promotion
- weather_index
XGBoost External Features

The same external information can be included in feature engineering.

This allows XGBoost to combine:

Lag Features
+
Rolling Statistics
+
Calendar Features
+
External Regressors
Accuracy Comparison

The purpose was to compare:

Without External Regressors
            VS
With External Regressors

Metrics:

MAPE
RMSE
Result

The external regressors were successfully integrated into Prophet and XGBoost.

However, on the current dataset, the regressors did not improve forecast accuracy.

Recorded conclusion:

The current mock external regressors did not improve Prophet accuracy.

Previous comparison:

The ensemble RMSE increased from 11400.81 to 12309.01.

Therefore, no artificial improvement claim is made.

Milestone 2 Conclusion

External regressors were technically integrated successfully.

Holiday Feature        âœ“
Promotion Feature      âœ“
Weather Index          âœ“
Prophet Integration    âœ“
XGBoost Integration    âœ“
Accuracy Comparison    âœ“

The current dataset did not show accuracy improvement.

Milestone 2 â€“ External Regressors:
External regressors (is_holiday, promotion, and weather_index)
were implemented and evaluated. They did not improve forecasting
accuracy on the current dataset, so the promoted R5 production
Prophet model intentionally does not use external regressors.

The serving pipeline remains compatible with regressor-enabled
Prophet models.




Milestone 3 â€“ Forecast Accuracy Monitoring
Objective

Monitor forecast quality after predictions are generated.

The requirement is:

Track predicted values against actual values
as actual sales arrive.
Milestone 3 Flow
Forecast Generated
       â†“
Predicted Values Stored
       â†“
Actual Sales Arrive
       â†“
Predicted vs Actual Comparison
       â†“
Error Calculation
       â†“
Rolling MAPE
       â†“
Threshold Check
       â†“
Alert Generation
Monitoring Metrics

The monitoring system calculates:

MAPE
RMSE
Rolling MAPE
Predicted vs Actual

Example:

Date	Predicted	Actual
Jan	1000	1100
Feb	1200	1150

The system calculates the difference between prediction and actual sales.

Rolling MAPE

Rolling MAPE helps detect whether forecasting performance is degrading over time.

Example:

Overall MAPE: 2.45%
Latest Rolling MAPE: 1.72%
Alert System

The monitoring system checks forecast quality against a threshold.

Example output:

========== ALERT STATUS ==========

HEALTHY: Forecast accuracy is within the acceptable threshold.

If accuracy degrades beyond the configured threshold, an alert can be generated.

Current Monitoring Status

Implemented:

âœ“ Predicted vs Actual comparison
âœ“ MAPE calculation
âœ“ RMSE calculation
âœ“ Rolling MAPE
âœ“ Accuracy degradation detection
âœ“ Alert generation
âœ“ Demo execution

Implementation files:

src/accuracy_monitor.py
src/demo_accuracy_monitor.py
Milestone 3 Conclusion

The monitoring module simulates the production lifecycle where actual values arrive after predictions.

Forecast
   â†“
Actual Data Arrival
   â†“
Error Measurement
   â†“
Rolling Accuracy Monitoring
   â†“
Alert

Status:

Milestone 3: COMPLETED
Milestone 4 â€“ Scenario Forecasting
Objective

Allow users to simulate future business conditions and observe how forecasts change.

Instead of only asking:

What will sales be?

Scenario forecasting allows:

What will sales be if promotion happens?

or:

What happens if external conditions change?
Scenario Conditions

Scenario conditions are manually modified future assumptions.

Example:

Baseline:
promotion = 0

Scenario:

promotion = 1

The model generates forecasts for both conditions.

Baseline Forecast

Baseline means:

Normal expected future conditions.

Example:

promotion = 0

The model predicts sales without additional promotional changes.

Promotion Scenario

Example:

promotion = 1

The scenario forecasting system changes the promotion value for the selected future date.

The model then predicts again.

Scenario Forecasting Flow
Future Dates
      â”‚
      â”œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
      â–¼               â–¼
Baseline Conditions   Scenario Conditions
      â”‚               â”‚
      â–¼               â–¼
Baseline Forecast     Scenario Forecast
      â”‚               â”‚
      â””â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”˜
              â–¼
       Compare Forecasts
              â–¼
      Difference Analysis
Example Output
========== BASELINE VS PROMOTION SCENARIO ==========

Example:

Date	Baseline	Scenario	Difference
2015-01	421945	        421945	                0
2015-12	516108	        526534	                10425
Why December Changed

The scenario configuration selected December for the promotion simulation.

For that future date:

Baseline:
promotion = normal value

Scenario:

promotion = increased scenario value

The model therefore produced a different prediction.

Example:

Baseline Forecast: 516108.85

Scenario Forecast: 526534.15

Difference: 10425.30

Percentage change:

2.02%
Scenario Summary

Example execution:

Baseline Forecast Total: 7786164.21

Scenario Forecast Total: 7796589.51

Forecast Difference: 10425.30
Important Clarification

The scenario forecast is not the actual dataset value.

There are three different values:

Actual Dataset Value

The real historical sales recorded in the dataset.

Example:

Actual sales = 386935
Baseline Forecast

The model's normal prediction.

Example:

421945.77
Scenario Forecast

The prediction after modifying future scenario conditions.

Example:

526534.15

So:

Actual Value
     â‰ 
Baseline Forecast
     â‰ 
Scenario Forecast
Milestone 4 Implementation

File:

src/scenario_forecasting.py

The module:

Creates baseline future conditions
          â†“
Creates modified scenario conditions
          â†“
Runs forecasting for both
          â†“
Compares results
          â†“
Calculates forecast difference
Milestone 4 Conclusion

Scenario forecasting enables business users to ask:

What if a promotion happens?

and compare:

Normal Forecast
        VS
Promotion Forecast


Scenario promotion sizes are illustrative and should not be interpreted as precise business uplift estimates, because the promotion signal is fixed to recurring months and overlaps with seasonal patterns.

Status:

Milestone 4: COMPLETED
Milestone 5 â€“ Automated Retraining with Guardrails
Objective

Automatically retrain forecasting models using new historical data.

However, retraining alone is not enough.

A newly trained model should only replace the production model if it performs better on held-out validation data.

The system follows:

Retrain
   â†“
Validate
   â†“
Compare With Current Production Model
   â†“
Promote Only If Better
Why Guardrails Are Required

Without guardrails:

New Data
   â†“
Retrain
   â†“
Automatically Replace Production Model

This is risky.

The new model may perform worse.

With guardrails:

New Data
   â†“
Retrain Candidate
   â†“
Evaluate on Held-Out Validation Data
   â†“
Compare With Production Model
   â†“
Better?
   â”‚
 â”Œâ”€â”´â”€â”€â”€â”€â”€â”€â”
Yes       No
 â”‚         â”‚
Promote   Reject
Sliding Window Retraining

The system uses:

WINDOW_MONTHS = 120

VALIDATION_MONTHS = 12

Meaning:

120 Months
Training Data
       +
12 Months
Validation Data

Total:

132 Months
Sliding Window Concept

Example:

|--------------------------|------------|
       Training              Validation
       120 months            12 months

### Why the Promoted Model Has No External Regressors

The promoted production bundle (`models/promoted/prophet_model.json`) is the R5
model, trained without external regressors. This is deliberate.

Milestone 2 evaluated holidays, promotions and a mock weather index and found
they did **not** improve accuracy ensemble RMSE rose from 11,400.81 to
12,309.01 when they were added. Rather than promote a model that scored worse
on held-out data purely to demonstrate the feature, the R5 model was kept in
production.

Consequence for readers of the code: `predict.py` builds the regressor columns
on the future frame and passes them to Prophet, which silently ignores columns
it was not trained on. The regressor code path is exercised by the training
pipeline and by the fallback model in `output/`, not by the promoted model.

If a future retrain shows regressors genuinely helping, promoting that model is
the only change required  the serving code already supplies the columns.



Next retraining cycle:

       Window moves forward
              â†“

|--------------------------|------------|
       Training              Validation
       120 months            12 months

Only the latest available historical window is used.

Important Guardrail

The promotion decision is made using:

Held-Out Validation Data

Not training data.

This prevents a model from being promoted simply because it fits the training data well.

Automated Retraining Frequency

Current configuration:

RETRAIN_FREQUENCY = "YS"

Meaning:

Yearly Retraining

The simulation performs yearly retraining cycles across historical data.

R5 Retraining Flow
Historical Data
       â†“
Select Latest Sliding Window
       â†“
120 Month Training Window
       +
12 Month Validation Window
       â†“
Train Prophet
       +
Train XGBoost
       â†“
Generate Validation Predictions
       â†“
Ensemble Weight Grid Search
       â†“
Select Best Candidate
       â†“
Compare With Production Baseline
       â†“
Promote / Reject
       â†“
Log Everything in MLflow
Ensemble Weight Auto-Tuning

Milestone 5 evaluates 11 combinations.

Prophet    XGBoost

0.0        1.0
0.1        0.9
0.2        0.8
0.3        0.7
0.4        0.6
0.5        0.5
0.6        0.4
0.7        0.3
0.8        0.2
0.9        0.1
1.0        0.0

Configuration:

WEIGHT_GRID = [
    (0.0, 1.0),
    (0.1, 0.9),
    (0.2, 0.8),
    (0.3, 0.7),
    (0.4, 0.6),
    (0.5, 0.5),
    (0.6, 0.4),
    (0.7, 0.3),
    (0.8, 0.2),
    (0.9, 0.1),
    (1.0, 0.0),
]
Weight Selection

Each combination is evaluated on validation data.

Metrics:

Validation MAPE
Validation RMSE

Selection priority:

1. Lower MAPE
2. Lower RMSE if MAPE is tied
Grid Search Flow
Prophet Prediction
        +
XGBoost Prediction
        â”‚
        â–¼
  11 Weight Combinations
        â”‚
        â–¼
Validation Evaluation
        â”‚
        â–¼
MAPE + RMSE Comparison
        â”‚
        â–¼
Best Weight Selected
MLflow Logging

Every retraining cycle is logged in MLflow.

Experiment:

R5_Automated_Retraining

Parent runs:

yearly_retrain_2003
yearly_retrain_2004
yearly_retrain_2005
...

Each grid search combination is logged as a nested run.

MLflow Logged Parameters

Example:

retrain_frequency
grid_combinations
selected_prophet_weight
selected_xgb_weight
training_start
training_end
validation_start
validation_end

Example:

retrain_frequency: yearly

grid_combinations: 11

selected_prophet_weight: 0.8

selected_xgb_weight: 0.2
MLflow Tags

The system logs promotion status.

Example promoted run:

promotion_status: promoted

grid_search_status: winner_selected

Example rejected run:

promotion_status: rejected

grid_search_status: winner_rejected
Example MLflow Evidence

A successful retraining run showed:

Run Name:

yearly_retrain_2003

Parameters:

retrain_frequency: yearly

grid_combinations: 11

selected_prophet_weight: 0.8

selected_xgb_weight: 0.2

Training range:

1992-02-01
to
2002-01-01

Validation range:

2002-02-01
to
2003-01-01

Promotion status:

promoted

Grid search status:

winner_selected

This provides evidence that the automated retraining pipeline executed successfully.

Promotion Decision

The production guardrail function:

is_better_model(
    new_mape,
    new_rmse,
    old_mape,
    old_rmse
)

Decision logic:

If no production model exists
        â†“
Promote first candidate

Otherwise:

New MAPE < Old MAPE
        â†“
Promote

If MAPE is tied:

New RMSE < Old RMSE
        â†“
Promote

Otherwise:

Reject
Promotion Logic
Candidate Model
       â”‚
       â–¼
Validation MAPE / RMSE
       â”‚
       â–¼
Current Production MAPE / RMSE
       â”‚
       â–¼
Is Candidate Better?
       â”‚
   â”Œâ”€â”€â”€â”´â”€â”€â”€â”€â”
   â”‚        â”‚
  YES       NO
   â”‚        â”‚
Promote    Reject
Promoted Model Storage

When a candidate wins, the following files are updated:

models/promoted/

prophet_model.json

xgb_model.pkl

ensemble_weights.json

model_metadata.json
Model Metadata

Example:

{
    "model_version": "R5",
    "status": "promoted",
    "mape": 1.1935,
    "rmse": 6062.6163,
    "prophet_weight": 0.8,
    "xgb_weight": 0.2
}
Retraining Simulation Result

Final simulation output:

========================================
R5 RETRAINING SIMULATION COMPLETE
========================================

Promoted cycles: 3

Rejected cycles: 11

Best MAPE: 1.1935%

Best RMSE: 6062.6163

Promoted model directory:
models/promoted

This demonstrates that the promotion guardrail is working.

Meaning of the Result
Total Retraining Cycles = 14

Out of these:

3 models were better than the current production model

Therefore:

PROMOTED = 3

And:

11 models were not better

Therefore:

REJECTED = 11

This proves the system does not automatically replace the production model every time retraining happens.

Why This Is Important

Bad automated retraining:

Retrain Every Year
       â†“
Always Replace Model

Current implementation:

Retrain Every Year
       â†“
Evaluate on Validation Data
       â†“
Compare With Incumbent
       â†“
Only Promote If Better

This is the main guardrail implemented in Milestone 5.

Milestone 5 Components

Implemented:

âœ“ Sliding-window retraining
âœ“ 120-month training window
âœ“ 12-month held-out validation window
âœ“ Yearly retraining simulation
âœ“ Prophet retraining
âœ“ XGBoost retraining
âœ“ Training-only residual calculation
âœ“ Ensemble weight grid search
âœ“ 11 weight combinations
âœ“ Validation-based winner selection
âœ“ Incumbent model comparison
âœ“ Auto-promotion
âœ“ Model rejection
âœ“ Promoted model storage
âœ“ MLflow parent runs
âœ“ MLflow nested grid-search runs
âœ“ Promotion status logging
âœ“ Grid search artifact logging
âœ“ Multiple retraining cycles demonstrated
Milestone 5 Conclusion

The automated retraining system successfully implements production guardrails.

New Historical Data
       â†“
Sliding Window
       â†“
Candidate Model Training
       â†“
Held-Out Validation
       â†“
Grid Search
       â†“
Best Candidate
       â†“
Compare With Incumbent
       â”‚
   â”Œâ”€â”€â”€â”´â”€â”€â”€â”€â”€â”€â”
   â–¼          â–¼
PROMOTE      REJECT

Most importantly:

The model is never promoted based on training accuracy.

Promotion decisions are made using held-out validation data.

Status:

Milestone 5: COMPLETED
Final Milestone Status
Milestone	Feature	Status
Milestone 1	Production Forecasting Pipeline	Completed
Milestone 2	External Regressors	Completed
Milestone 3	Forecast Accuracy Monitoring	Completed
Milestone 4	Scenario Forecasting	Completed
Milestone 5	Automated Retraining with Guardrails	Completed
Complete Final Pipeline
                         RETAIL DATA
                             â”‚
                             â–¼
                      DATA VALIDATION
                             â”‚
                             â–¼
                     FEATURE ENGINEERING
                             â”‚
                â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”´â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
                â–¼                         â–¼
             PROPHET                   XGBOOST
                â”‚                         â”‚
                â”‚                         â”‚
                â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
                             â–¼
                         ENSEMBLE
                             â”‚
                             â–¼
                  PREDICTION INTERVALS
                             â”‚
                             â–¼
                 HIERARCHICAL FORECASTING
                             â”‚
                             â–¼
                   SKU â†’ CATEGORY â†’ REGION
                             â”‚
                             â–¼
                      RECONCILIATION
                             â”‚
                             â–¼
                      MODEL PROMOTION
                             â”‚
                             â–¼
                        BENTOML API
                             â”‚
                             â–¼
                     MLFLOW TRACKING
                             â”‚
                             â–¼
                  FORECAST ACCURACY MONITORING
                             â”‚
                             â–¼
                     SCENARIO FORECASTING
                             â”‚
                             â–¼
                    AUTOMATED RETRAINING
                             â”‚
                             â–¼
                  VALIDATION-BASED GUARDRAILS
                             â”‚
                  â”Œâ”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”´â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
                  â–¼                     â–¼
               PROMOTE                REJECT
Running the Main Pipeline
python -m src.main
Running Automated Retraining
python -m src.automated_retraining
Running Tests
python -m pytest -q
MLflow UI

Start MLflow:

mlflow ui

Open:

http://127.0.0.1:5000

Experiment:

R5_Automated_Retraining
Final Project Outcome

The project evolved from a basic forecasting model into a production-oriented demand forecasting system.

Initial architecture:

Dataset
   â†“
Model
   â†“
Prediction

Final architecture:

Dataset
   â†“
Validation
   â†“
Feature Engineering
   â†“
Prophet + XGBoost
   â†“
Ensemble Optimization
   â†“
Prediction Intervals
   â†“
Hierarchical Reconciliation
   â†“
Promoted Model Storage
   â†“
API Serving
   â†“
MLflow Tracking
   â†“
Accuracy Monitoring
   â†“
Scenario Forecasting
   â†“
Automated Retraining
   â†“
Validation Guardrails

## Round 9-11, Multi horizon forecasting (Track A, Milestone 1)

**Status:** Milestone 1 in progress. M2 through M5 not started.

### What it does
One 90-day daily forecast (0.7 x Prophet + 0.3 x XGBoost, weights from
`models/promoted/ensemble_weights.json`) is summed into 1/7/30/90-day totals.
Because every horizon comes from the same daily path, they cannot contradict each other.

### Run
    python -m src.prepare_m5_daily        # rebuild data/m5_daily_sales.csv (needs data/raw/)
    python -m src.train_multi_horizon     # backtest + train + MLflow + interval calibration
    python -m src.multi_horizon           # forecast

### Output (per horizon)
predicted total, 80% empirical interval (from rolling-origin backtest errors),
top drivers (Prophet components + XGBoost SHAP contributions).
### Accuracy (out-of-sample rolling-origin backtest)

24 cutoffs, one every 30 days, from 2014-03-06 to 2016-01-25 (anchored at the
end of the data, so the most recent year is included). At each cutoff, fresh
Prophet and XGBoost models are trained only on data before it, then forecast
90 days recursively. Every backtest total is saved in
`models/multi_horizon/backtest_results.csv`, and the run is logged to MLflow
(experiment `demand_forecast_multi_horizon`).

| Horizon | MAPE | Bias | 80% interval (multiplier) | Backtest coverage |
|---|---:|---:|---|---:|
| 1-day  | 8.49% | +1.47% | 0.892 - 1.129 | 75% |
| 7-day  | 5.15% | +4.78% | 1.000 - 1.110 | 75% |
| 30-day | 2.74% | +1.57% | 0.971 - 1.047 | 75% |
| 90-day | 2.84% | +2.44% | 0.989 - 1.060 | 75% |

- MAPE = mean(|actual - predicted| / actual). Error shrinks as the horizon
  grows because daily ups and downs cancel out in totals.
- Bias is positive at every horizon, indicating under-forecasting on average.
  The largest positive bias is on the 7-day horizon (+4.78%).
  The 7-day under-forecast is so consistent that its interval barely goes
  below the prediction.
- The interval is the 10th-90th percentile of each horizon's own backtest
  error. Coverage is 75% rather than 80% because there are only 24 backtests;
  it is measured on the same errors used for calibration, so treat it as a
  sanity check.

  ## Round 9-11, Milestone 2: External Regressor Ablation Study

**Status:** M1 done. M2 done with this PR. M3,M4 completed doc. M5 Full test coverage completed

### Question

Do the Round 6-8 external regressors (`is_holiday`, `promotion`, `weather_index`) make the Prophet forecast more accurate?

### Method

* **Rolling-origin backtest:** 5 cutoffs from June 2011 to June 2015, each forecasting the next 12 months using a model trained only on data before the cutoff. This gives **60 scored months** across the study.
* **Experiments:** all regressors (baseline); each regressor removed individually; and no regressors at all (plain Prophet).
* **Noise band:** the baseline was re-run using 5 different random draws of `weather_index`. Baseline MAPE varied by approximately **0.05 percentage points** due to the random feature alone. Therefore, an ablation effect must exceed the full **Â±0.05pp noise band** to be considered measurable in this study.
* **Unrounded metrics:** MAPE and RMSE were kept unrounded during calculations so small differences were not lost or changed by rounding.
* **MLflow:** every experiment is logged under the `demand_forecast_regressor_ablation` experiment.
* **Artifacts:** results are saved to `models/regressor_ablation/ablation_results.csv` and `models/regressor_ablation/noise_band.csv`.

### Results

Mean metrics across the 5 rolling-origin cutoffs:

| Configuration                     |      MAPE | Change vs baseline | Verdict          |
| --------------------------------- | --------: | -----------------: | ---------------- |
| Baseline, all regressors          |     4.51% |                  â€” | Reference        |
| Remove `is_holiday`               |     4.52% |            +0.01pp | Within noise     |
| Remove `promotion`                |     4.46% |            -0.04pp | Within noise     |
| Remove `weather_index`            |     4.55% |            +0.04pp | Within noise     |
| **No regressors (plain Prophet)** | **4.48%** |        **-0.03pp** | **Within noise** |

### Conclusion

**None of the three regressors has a measurable effect on accuracy in this study.**

Removing any individual regressor, or removing all three regressors, changed MAPE by less than the Â±0.05pp noise band. Therefore, this experiment does **not provide sufficient evidence that any of the three external regressors adds independent predictive value** over plain Prophet on this dataset.

The result is consistent with the current construction of the regressors:

* `is_holiday` is derived from the month: November and December are marked as `1`.
* `promotion` is also derived from the month: March, June, September and December are marked as `1`.
* Because the dataset is monthly, these calendar-derived signals overlap with information already represented by Prophet's yearly seasonality.
* `weather_index` is generated using `rng.uniform` and is therefore a synthetic random placeholder rather than real weather information.

### Recommendation

* **`weather_index`:** do not treat the current synthetic random feature as evidence of useful production information. Replace it with real weather data before using weather as a production regressor.
* **`is_holiday` and `promotion`:** keep them optional rather than claiming that they improve accuracy. Their current versions do not show a measurable benefit in this ablation.
* Re-run the ablation when real promotion information and/or real weather data are available. Those real external signals can then be evaluated using the same rolling-origin methodology.

### Limitations

* The dataset contains monthly aggregate observations only.
* The study uses 5 rolling-origin cutoffs and 12-month forecast horizons, giving 60 scored months.
* The noise band is estimated from 5 random `weather_index` draws; additional draws could provide a more stable estimate of random variation.
* At prediction time, the study uses the available future regressor values. This is appropriate for deterministic calendar features, but real weather would require weather forecasts rather than observed future weather.
* The study establishes the measured result for the current dataset, feature definitions and evaluation setup; it does not establish causality or prove that these regressors can never help with a different dataset or real external data.

### Verification

* `python -m src.regressor_ablation` completed successfully.
* `python -m pytest -q` â†’ **83 passed**.



Milestone 1 â€” Prediction Interval Calibration

Objective

Validate whether the model's prediction intervals actually contain the expected percentage of future observations.

The pipeline evaluates:

80% prediction intervals

95% prediction intervals

Held-out time windows

Interval coverage

Pinball loss

Conformal calibration

Problem

A model can have a good point forecast while producing unreliable prediction intervals.

For example, if a model claims a 95% prediction interval but only 81% of actual values fall inside that interval, the interval is under-covering.

Therefore, interval quality must be measured separately from point-forecast accuracy.

Approach

The forecasting pipeline uses time-ordered rolling-origin backtesting.

The data is never randomly shuffled because this is a time-series forecasting problem.

The evaluation process is:

Historical Data


  â†“

Rolling-Origin Backtesting


  â†“

Calibration Windows

  â†“


Held-Out Evaluation Windows


  â†“


Measure Interval Coverage

  â†“


Conformal Calibration

  â†“


Measure Coverage Again

  â†“


Compare Before vs After

Conformal Calibration

Split conformal calibration is applied using a time-ordered calibration window.

The nonconformity score is based on the relative prediction error:

score = |actual - prediction| / |prediction|

The calibration scores are used to calculate a conformal radius.

The calibrated interval is then constructed around the point forecast.

Evaluation

The pipeline evaluates multiple forecasting horizons:

1 day

7 days

30 days

90 days

For each horizon the system tracks:

MAPE

Prediction interval coverage

Conformal coverage before calibration

Conformal coverage after calibration

Pinball loss

Calibration radius

Held-out evaluation uses 6 evaluation cutoffs per horizon.

Because coverage is measured over only 6 held-out windows, the observed coverage can move in steps of approximately 16.7 percentage points. Therefore, the measured coverage should be interpreted together with the number of evaluation windows rather than as an exact estimate of long-run coverage.

Conformal Evaluation on Held-out Windows

| Horizon | Target | Before Coverage | After Coverage | Before Pinball | After Pinball | Conformal Radius |
| ------- | -----: | --------------: | -------------: | -------------: | ------------: | ---------------: |
| 1 day   |    80% |           16.7% |          66.7% |        2155.29 |        953.62 |           0.1305 |
| 1 day   |    95% |           33.3% |          83.3% |        1247.04 |        322.61 |           0.1927 |
| 7 day   |    80% |           33.3% |         100.0% |        4193.96 |       2347.49 |           0.0880 |
| 7 day   |    95% |           50.0% |         100.0% |        2513.62 |        972.14 |           0.1458 |
| 30 day  |    80% |           66.7% |          83.3% |        5093.10 |       5401.73 |           0.0458 |
| 30 day  |    95% |           83.3% |         100.0% |        1303.74 |       1641.85 |           0.0572 |
| 90 day  |    80% |          100.0% |         100.0% |       12283.36 |      20235.82 |           0.0590 |
| 90 day  |    95% |          100.0% |         100.0% |        3615.27 |       5807.12 |           0.0678 |

The conformal calibration substantially improves interval coverage for the shorter horizons. The 7-day horizon reaches 100% coverage for both targets, while the 30-day horizon reaches 83.3% for the 80% target and 100% for the 95% target.

For the 90-day horizon, coverage was already 100% before calibration. Conformal calibration therefore does not improve coverage for this horizon and increases pinball loss because the interval becomes wider.

Calibration Metrics

1 day:
MAPE = 7.29%
bias = +6.61%
interval = [0.9828, 1.1560]
calibration coverage = 75%

7 day:
MAPE = 5.32%
bias = +5.73%
interval = [1.0000, 1.0932]
calibration coverage = 81%

30 day:
MAPE = 2.35%
bias = +1.00%
interval = [0.9715, 1.0458]
calibration coverage = 75%

90 day:
MAPE = 2.43%
bias = +1.78%
interval = [0.9882, 1.0599]
calibration coverage = 75%

Result

Milestone 1 implementation and test coverage were completed successfully.

The implementation includes:

src/conformal.py

tests/test_conformal.py

tests/test_conformal_calibration.py

The conformal calibration and interval evaluation logic is integrated into the multi-horizon forecasting evaluation pipeline.

Milestone 2 â€” Intermittent Demand Forecasting

Objective

Identify SKUs with intermittent or lumpy demand and route them to an appropriate forecasting method.

Traditional forecasting models can perform poorly when demand contains many zero-demand periods.

Demand Classification

Two metrics are used:

ADI â€” Average Demand Interval

ADI measures how frequently non-zero demand occurs.

ADI = Number of observations / Number of non-zero observations

CVÂ² â€” Squared Coefficient of Variation

CVÂ² measures the variability of non-zero demand.

CVÂ² = (standard deviation / mean)Â²

The classification thresholds are:

ADI threshold = 1.32

CVÂ² threshold = 0.49

The demand types are classified using ADI and CVÂ²:


            CVÂ²

             |
      Erratic|   Lumpy
             |


ADI > 1.32 ------+------
|
Smooth | Intermittent
|

Croston Forecasting

Croston forecasting is used for intermittent demand because it separately estimates:

demand size

demand interval

The forecast is based on the estimated demand size divided by the estimated interval between non-zero demands.

Evaluation Metric

MAPE is not appropriate for intermittent demand because actual demand can be zero.

Therefore, the pipeline uses:

MASE

Mean Absolute Scaled Error compares the model error against a naive forecasting scale.

Lower MASE indicates lower scaled forecast error.

Automatic Routing

The pipeline evaluates Croston against a naive baseline.

The routing decision is based on validation MASE:

if Croston MASE <= Naive MASE:


select Croston


else:


select Naive


The selected model is then evaluated on the held-out test window using test MASE.

This prevents the system from assuming that Croston must always win for every intermittent/lumpy SKU.

Validation Dataset

Because the available real hierarchy dataset contains no zero-demand observations, an intermittent-demand sample dataset was created for validation:

data/intermittent_demand_sample.csv

It contains examples representing:

Smooth demand

Intermittent demand

Erratic demand

Lumpy demand

Example Result

sku_id   classification   ADI   CVÂ²       Croston MASE   Naive MASE   Selected   Selected Test MASE

SKU002   intermittent     3.0   0.055556   0.758170       1.470588     Croston    0.867556

SKU004   intermittent     6.0   0.000000   10.625000      10.416667     Naive      1.481481

Interpretation

For SKU002:

Croston validation MASE = 0.7582

Naive validation MASE   = 1.4706

Croston has lower validation MASE, so Croston is selected.

Selected Croston test MASE = 0.8676.

For SKU004:

Croston validation MASE = 10.6250

Naive validation MASE   = 10.4167

Naive has lower validation MASE, so Naive is selected.

Selected Naive test MASE = 1.4815.

The routing decision is therefore based on validation performance, while the final selected model performance is reported on the held-out test window.

This demonstrates that the routing logic is evaluation-driven rather than hard-coded.

Implementation

src/intermittent_demand.py

tests/test_intermittent_demand.py

data/intermittent_demand_sample.csv

The intermittent-demand pipeline supports:

ADI calculation

CVÂ² calculation

Demand classification

Croston forecasting

MASE calculation

Chronological train/validation/test splitting

Croston vs naive evaluation

Automatic model routing

Milestone 3 â€” Cold-Start Forecasting

Objective

Forecast demand for a new SKU when the SKU itself has little or no historical demand.

Instead of relying on the target SKU's own history, the system uses similar existing SKUs.

Similarity Strategy

The available hierarchy dataset contains:

SKU

Category

Region

Quantity sold

The repository does not currently contain reliable SKU-level:

price

price band

warehouse metadata

Therefore, the current cold-start similarity strategy uses:

Category + Region

Price and warehouse similarity are not fabricated because the required source data is not available.

Cold-Start Evaluation

The evaluation simulates a genuinely new SKU using existing SKUs.

For each existing SKU:

Full SKU History

```
   â†“
```

Hide Last 3 Periods


   â†“


Pretend SKU Is New


   â†“


Find Similar Existing SKUs


   â†“


Use only peer history before the hidden window


   â†“


Forecast Hidden Periods


   â†“


Compare With Actual Hidden Demand

The target SKU is excluded from the reference pool to prevent data leakage.

Peer SKU demand from the hidden future window is also excluded from the reference data. This ensures the cold-start forecast only uses information that would have been available when the target SKU was treated as new.

Similar SKU Forecast

The primary fallback is:

Category + Region average

If no matching category+region SKU exists, the implementation can fall back to:

Category average

Baseline

The cold-start forecast is compared against a simpler:

Category-average baseline

This is important because the similarity method should demonstrate value over a simple baseline rather than being evaluated in isolation.

Evaluation Metrics

The current cold-start evaluation reports:

MAE

RMSE

Real Dataset Evaluation

The evaluation was performed using:

data/hierarchy_sales.csv

with:

hidden_periods = 3

Result:

Eligible SKUs: 100

All 100 SKUs had usable reference data.

Forecast Source

category_region    100

All 100 eligible SKUs were evaluated using the category+region similarity pool.

Average MAE

Cold-start category+region MAE : 139.013889
Category-average baseline MAE  : 126.413060

SKU-level comparison

Cold-start better           : 44 / 100 SKUs
Category baseline better    : 56 / 100 SKUs

Honest Result

The current category+region similarity strategy does not outperform the category-average baseline overall.

The results show:

Category + Region MAE = 139.01
Category Baseline MAE = 126.41

Although the similarity method performs better for 44 SKUs, the category baseline performs better for 56 SKUs.

Therefore, the current implementation is treated as a validated cold-start baseline rather than claiming an overall improvement that the evaluation does not support.

Implementation

src/cold_start.py

tests/test_cold_start.py

data/hierarchy_sales.csv

The implementation supports:

Similar SKU discovery

Category + region matching

Category fallback

Hidden-history evaluation

MAE

RMSE

SKU-level evaluation

Forecast-source tracking

### Verification

python -m pytest -q

152 passed

python -m src.train_multi_horizon

python -m src.intermittent_demand

python -m src.cold_start

## Round 14: Business Backtest â€” Does a Better Forecast Save Money?

### The question

Forecast accuracy metrics such as MAE and MAPE do not directly tell us how much inventory a business needs. This backtest evaluates the operational impact of demand forecasts by comparing the stock required to achieve a target fill rate, inventory held, and estimated holding-cost savings.

### How the replay works

The simulation replays historical demand day by day:

1. **Orders arrive:** Previously placed replenishment orders that have reached their arrival date are received.
2. **Today's order is decided:** The inventory policy uses the forecast available from the previous day, rather than future information, to determine the replenishment quantity.
3. **Demand is served:** Actual demand is served from available inventory, and unmet demand is recorded as lost sales.
4. **The process repeats:** Inventory and replenishment decisions are updated as the replay advances through the historical series.

The order-up-to level is based on forecast demand over the supplier lead time, adjusted by the empirical 95th percentile of past actual-to-forecast demand ratios. The ratio uses past observations only, making this an empirical prediction-interval adjustment rather than a fixed safety-stock multiplier.

Models are refitted every 7 days. Ensemble weights are selected walk-forward using historical forecast performance, without using the evaluation period to select weights.

### Assumptions

- Target fill rate: **98%**.
- Default supplier lead time: **7 days**; 3-day and 14-day lead times are also tested.
- Assumed unit value: **10**. The dataset does not contain actual product prices.
- Annual inventory holding-cost rate: **20%** of assumed inventory value.
- Lost-sales margin assumption: **3 per unmet unit**.
- Ensemble and baseline approaches are evaluated using the same fill-rate target when comparing inventory requirements.

These are simulation assumptions, not measured company costs or actual product prices.

### Volume tiers and limitations

The aggregate, fast-, medium-, and slow-moving tiers are **thinned copies of one aggregate demand series, not real individual SKUs**. They provide a sensitivity analysis across different demand volumes and should not be interpreted as evidence that the model performs identically across real products.

### Results

The regenerated results below are from `reports/business_value/summary.md`. Stock saved compares the ensemble with the best naive baseline at the same fill-rate target.

| Volume tier | Stock needed: ensemble | Best naive (stock) | Stock saved | Holding cost saved over 1,108 days | Verdict |
|---|---:|---|---:|---:|---|
| Aggregate (~34,000/day) | 12,561.8 | 28-day average (16,953.8) | **26%** | 26,665 | The ensemble pays off |
| Fast movers (~200/day) | 84.6 | 28-day average (106.0) | **20%** | 130 | The ensemble pays off |
| Medium movers (~30/day) | 25.3 | 28-day average (28.1) | 10% | 17 | Forecasting helps, but the ensemble adds nothing over Prophet alone |
| Slow movers (~5/day) | 13.5 | 28-day average (15.5) | 13% | 12 | Forecasting helps, but the ensemble adds nothing over Prophet alone |

## In plain English

- Aggregate (~34,000/day): the fixed 50/50 blend requires about 3.3% less inventory than the tuned-weight ensemble in the regenerated robustness results.
- Fast movers (~200/day): the fixed 50/50 blend requires about 3.2% less inventory on average than the tuned-weight ensemble across three seeds; results vary by seed.
- Medium movers (~30/day): tuned ensemble and 50/50 blend are nearly tied; both require slightly less inventory than Prophet on average in the regenerated robustness results.
- Slow movers (~5/day): the tuned ensemble requires slightly less inventory than Prophet on average, while the fixed 50/50 blend requires more.

These are simulated volume tiers created by binomial thinning of one aggregate series, not real individual SKUs. Differences across three seeds are small in some tiers, so treat them as directional evidence rather than proof of universal superiority.
### How to interpret the results

- Compare inventory requirements at the **same fill rate**. A forecast that requires less stock at a fixed fill-rate target is more inventory-efficient under the simulation assumptions.
- Stockout days at a fixed safety setting can make a better forecast appear worse because different approaches may achieve different fill rates. Those stockout-day counts are not directly comparable unless the fill-rate target is also controlled.
- Holding-cost savings are estimates based on the assumed unit value and annual holding-cost rate. They are not actual financial savings.
- The aggregate and volume-tier results are based on one demand series. Validation on real SKU-level demand and actual product costs is required before drawing operational conclusions.

### Re-running and validating the backtest

From `ml-services/demand-forecast/prophet/`, the following commands were used to validate the changes and inspect the generated report:

```powershell
python -m pytest tests/test_inventory_sim.py -q
python -m pytest -m "not integration" -q
Get-Content .\reports\business_value\summary.md
```

The latest reported non-integration test run completed with **169 passed, 191 warnings** in 197.98 seconds.

The generated summary is written to `reports/business_value/summary.md` and should be regenerated from the latest backtest CSVs and `assumptions.json`, rather than edited manually. The commands above validate the tests and inspect the summary; they do not, by themselves, regenerate the experiment outputs. Use the actual experiment-generation commands from the project workflow when rerunning the backtest.


## Authentication

The Demand Forecast API uses Platform API-key verification to authorize requests.

### Forecast Endpoint

The forecast endpoint requires the `X-API-Key` header.

- Only an active API key belonging to the **Inventory service** is authorized.
- Missing or invalid API keys return `401 Unauthorized`.
- Valid API keys belonging to other services return `403 Forbidden`.
- If the Platform authentication service is unavailable, the endpoint returns `503 Service Unavailable`.

Example:

```bash
curl -X GET "http://localhost:3000/api/v1/demand/forecast/SKU-000123?warehouse_id=WH-BLR-01&horizon=2" \
  -H "X-API-Key: YOUR_INVENTORY_API_KEY"
```

### Platform URL Configuration

Configure `PLATFORM_SERVICE_URL` in the Forecast service's `.env` file.

Local development:

```env
PLATFORM_SERVICE_URL=http://127.0.0.1:8005
```

Docker environment:

```env
PLATFORM_SERVICE_URL=http://platform:8005
```

The Forecast service uses this URL to verify API keys with the Platform authentication endpoint:

```text
/api/v1/auth/service-verify
```

### Public Health Endpoints

The following endpoints do not require an API key:

- `/health`
- `/ready`

### Service Metrics

The `/service_metrics` endpoint is currently accessible without an API key. It exposes operational information such as the model version and request counts, not forecast input or output data.

This is an intentional decision for the current implementation. Review access requirements before exposing this endpoint publicly.


## MLflow production model serving (R15-A9)

The service loads the model registered as `MLFLOW_MODEL_NAME` (`demand_forecast`) through the MLflow alias `MLFLOW_MODEL_ALIAS` (`production`). Set `MLFLOW_TRACKING_URI`, `MLFLOW_MODEL_NAME`, `MLFLOW_MODEL_ALIAS` and `MLFLOW_MODEL_CACHE_DIR` in `.env` (see `.env.example`). `MLFLOW_TRACKING_URI` has no default; the service fails at start if it is unset.

Every model loaded from MLflow is also saved in `MLFLOW_MODEL_CACHE_DIR`. If MLflow is unreachable at start, the service serves the cached model, logs a warning, and `/health` and `/model/readyz` report `degraded`. If MLflow is unreachable and there is no cache, the service does not start.

### How to promote a model

1. Register the new model version under `demand_forecast` (the training pipeline does this) and note its version number.

2. Point the `production` alias at it:

   ```bash
   python -c "from mlflow import MlflowClient; MlflowClient('http://localhost:5000').set_registered_model_alias('demand_forecast', 'production', '<version>')"
   ```

3. Reload the running service with a service API key:

   ```bash
   curl -s -X POST -H "X-API-Key: $FORECAST_API_KEY" http://localhost:8007/admin/reload-model
   ```

   The response shows the loaded version: `{"status": "reloaded", "model_name": "demand_forecast", "model_version": "<version>"}`. A `503` means the alias could not be loaded and the previous model keeps serving.

4. Check a forecast response:

   ```bash
   curl -s -H "X-API-Key: $FORECAST_API_KEY" "http://localhost:8007/api/v1/demand/forecast/SKU-000123?warehouse_id=WH-BLR-01&horizon=3"
   ```

   `model_version` must show the new version.

To roll back, point the alias at the previous version and call reload again.

---

# Round 16 - Unified Rolling-Origin Backtesting & Cold-Start Forecasting

## 1. Objective

Evaluate Seasonal Naive, Moving Average, Prophet, XGBoost, and LSTM using a unified rolling-origin backtesting framework. Evaluate category-aware cold-start forecasting for products with limited sales history.

## 2. Rolling-Origin Backtest

- Three chronological evaluation folds.
- Forecast horizon: 28 days per fold.
- Training data is restricted to dates before each forecast period.
- Every fold evaluates the same five forecasting approaches.
- Results are saved to `ml-services/demand-forecast/lstm/output/r16_backtest.csv`.

| Fold | Training cutoff | Forecast period |
|---|---|---|
| 1 | 2026-06-10 | 2026-07-09 to 2026-08-05 |
| 2 | 2026-07-08 | 2026-08-06 to 2026-09-02 |
| 3 | 2026-08-05 | 2026-09-03 to 2026-09-30 |

## 3. Evaluation Metrics

| Metric | Definition |
|---|---|
| WAPE | Sum of absolute errors divided by sum of absolute actual demand, expressed as a percentage |
| MAPE | Mean absolute percentage error; zero-actual days are excluded |
| Bias | Mean of predicted demand minus actual demand |

MAPE reports the number of valid observations and the number of zero-actual days skipped.

## 4. Verified Backtest Results

WAPE by fold:

| Model | Fold 1 | Fold 2 | Fold 3 | Average WAPE |
|---|---:|---:|---:|---:|
| Seasonal Naive | 4.443% | 6.736% | 6.288% | 5.823% |
| Moving Average | 5.082% | 5.662% | 4.454% | 5.066% |
| Prophet | 5.396% | 8.110% | 4.215% | 5.907% |
| XGBoost | 6.263% | 3.787% | 4.352% | 4.801% |
| LSTM | 5.164% | 5.716% | 4.663% | 5.181% |
**Festival calendar:** Prophet holiday features use the project festival calendar at `ml-services/anomaly-detection/config/festival_calendar.yaml`. The YAML is read directly without importing the anomaly-detection package or modifying its source data. Festival windows include the configured days before and after each event.
**Baseline comparison:** A trained model is considered better only when its WAPE is lower than Seasonal Naive across every fold.

- Prophet: Does not beat Seasonal Naive on all folds.
- XGBoost: Does not beat Seasonal Naive on all folds.
- LSTM: Does not beat Seasonal Naive on all folds.

XGBoost has the lowest average WAPE among the evaluated approaches, but it does not satisfy the all-fold acceptance criterion. No consistent improvement over Seasonal Naive is claimed.

All 15 model-fold evaluations had 28 valid MAPE observations and zero skipped zero-actual days.
**Metric scope:** WAPE is computed on the daily total across all eligible SKUs, so errors partly cancel. Production forecasts per `sku_id` and `warehouse_id`; per-SKU WAPE will be higher.

**Eligibility:** `eligible_skus` keeps SKUs with a full forecast window, which uses knowledge of the future window. It only selects which SKUs are scored, not what any model sees.

**Training windows:** The LSTM trains up to `train_end` (28 days before the forecast origin) and uses the last 28 days for early stopping; the other models train up to the origin.

**Seasonal naive implementation:** `rolling_backtest_baselines.seasonal_naive_forecast` replaces `src/seasonal_naive.py` for the backtest because it works on a daily array with a fixed horizon; the old module is unchanged.

## 5. Category-Aware Cold-Start Forecasting

For products with fewer than the configured minimum history weeks:

- Use category peers from the same warehouse to estimate a weekday demand pattern.
- Exclude the target SKU from its peer calculations.
- Scale the category pattern using the target SKU's own observed sales when available.
- Fall back to the warehouse average if category information or category peers are unavailable.
- Log the fallback decision.
- Reject cold-start forecasting when the target SKU meets or exceeds the configured minimum history.

Default minimum history: 12 weeks.

## 6. Cold-Start Validation

The cold-start benchmark evaluates existing synthetic products by hiding their historical sales and forecasting their next 28 days. It evaluates two scenarios:

- **0 weeks kept:** Simulates a brand-new product with no available sales history.
- **3 weeks kept:** Allows target-SKU scaling once the minimum scaling history is reached.

The LSTM synthetic dataset contains only 15 SKUs across 3 warehouses, so a 20-SKU benchmark is not possible. Instead, every eligible SKU/warehouse case is evaluated across the three rolling cutoffs. The benchmark produced 44 cases per scenario with nonzero actual sales.

Run from `ml-services/demand-forecast/prophet`:

```powershell
$env:MLFLOW_TRACKING_URI = "sqlite:///r16_mlflow.db"
py -m src.cold_start_backtest
```

### Results

| Kept history | Cases | Warehouse fallbacks | Category method WAPE | Warehouse average WAPE | Category wins |
|---:|---:|---:|---:|---:|---:|
| 0 weeks | 44 | 35 | 65.45% | 57.25% | 20/44 |
| 3 weeks | 44 | 35 | 24.08% | 57.25% | 40/44 |

**Finding:** With no target-SKU history, the category method performs worse than the warehouse-average baseline (65.5% vs. 57.2% WAPE). Once three weeks of target-SKU sales are available and scaling is enabled, it performs substantially better (24.1% vs. 57.2%).

**Limitation:** 35 of 44 cases use warehouse fallback because most category/warehouse combinations in this synthetic dataset contain only one SKU. Consequently, the category-specific method is exercised in relatively few cases. These results should not be interpreted as a broad validation of category-level forecasting.

Detailed per-case results are written to `reports/cold_start_backtest.csv` and logged to MLflow. The source metadata is read-only; the benchmark does not modify the synthetic dataset or production model configuration.
