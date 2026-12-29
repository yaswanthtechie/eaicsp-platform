# Anomaly Detection

A FastAPI-based anomaly detection service for synthetic supply-chain sensor readings.

This project demonstrates an end-to-end machine learning workflow for unsupervised anomaly detection using synthetic supply-chain sensor data.

Unlike supervised classification, the anomaly detection models are trained **only on normal operating data**. During evaluation, separate synthetic datasets containing injected anomalies are used to measure each model's ability to detect abnormal behaviour.

The project evolved from a basic training/evaluation/API implementation into a more complete anomaly-detection pipeline with model tuning, business-cost threshold selection, adaptive thresholding, regime detection, and temporal-drift protection.

---

# Table of Contents

1. [Project Overview](#project-overview)
2. [Features](#features)
3. [Project Structure](#project-structure)
4. [Requirements](#requirements)
5. [Synthetic Dataset](#synthetic-dataset)
6. [Training Pipeline](#training-pipeline)
7. [Hyperparameter Tuning](#hyperparameter-tuning)
8. [Model Evaluation](#model-evaluation)
9. [Model Selection and Why These Models](#model-selection-and-why-these-models)
10. [Evolution](#evolution)
11. [Project Anomaly Score](#project-anomaly-score)
12. [Cost-Based Threshold Selection](#cost-based-threshold-selection)
13. [Adaptive Threshold](#adaptive-threshold)
14. [Regime Detection and Temporal Drift](#regime-detection-and-temporal-drift)
15. [Adaptive Threshold Challenges](#adaptive-threshold-challenges)
16. [Prediction and SHAP Explanations](#prediction-and-shap-explanations)
17. [FastAPI](#fastapi)
18. [Streaming Simulation](#streaming-simulation)
19. [Retraining / Deployment Stretch Goal](#retraining--deployment-stretch-goal)
20. [Testing](#testing)
21. [Challenges Faced Across the Project](#challenges-faced-across-the-project)
22. [Future Improvements](#future-improvements)
23. [Final Decision Chain](#final-decision-chain)

---

# Project Overview

The project uses synthetic supply-chain sensor readings to simulate warehouse monitoring.

Each reading contains:

- Temperature
- Humidity
- Stock Count

The anomaly detection models learn **normal behaviour only**.

The project then evaluates those models against independently generated anomaly scenarios.

The main anomaly-detection approaches are:

- Isolation Forest
- Local Outlier Factor (LOF)
- One-Class SVM

The system eventually evolved into two distinct paths:

```text
OFFLINE / NON-STREAMING
    |
    +-- Data generation
    +-- Training
    +-- Evaluation
    +-- Hyperparameter tuning
    +-- Cost threshold tuning
    +-- Adaptive-threshold validation
    +-- Final project workflow / reporting
```

and:

```text
STREAMING / PLAYBACK
    |
    +-- Synthetic stream
    +-- Rolling prediction history
    +-- Playback
```

Streaming and playback are deliberately kept separate from the main orchestration workflow.

---

# Features

- Synthetic supply-chain sensor data generation
- Automatic anomaly injection across multiple anomaly scenarios
- Training using normal data only
- Isolation Forest
- Local Outlier Factor (LOF)
- One-Class SVM
- Hyperparameter tuning
- Recall-first model configuration selection
- 3 × 4 anomaly benchmark
- Business-cost threshold tuning
- Fixed/calibration threshold
- Adaptive threshold
- Regime detection
- Temporal drift detection
- Drift quarantine / threshold freezing
- Stateful adaptive prediction
- SHAP-based feature contribution explanations
- Model persistence and versioning using Joblib
- FastAPI REST API
- Single-reading prediction
- Rolling-window prediction
- Synthetic streaming simulation
- Separate rolling-window retraining/deployment workflow
- Incident management
- Comprehensive pytest regression and integration testing

---

# Project Structure

```text
ml-services/
└── anomaly-detection/
    |
    ├── app.py
    ├── schemas.py
    ├── README.md
    ├── requirements.txt
    ├── pytest.ini
    |
    ├── models/
    │   ├── background_sample.csv
    │   ├── isolation_forest_model.joblib
    │   ├── lof_model.joblib
    │   ├── one_class_svm_model.joblib
    │   └── model_metadata.json
    |
    ├── output/
    │   ├── calibration_normal.csv
    │   ├── train_normal.csv
    │   ├── test_normal.csv
    │   ├── test_seasonal_normal.csv
    │   ├── test_temperature_spike.csv
    │   ├── test_temperature_drift.csv
    │   ├── test_stock_anomaly.csv
    │   ├── test_combined_anomaly.csv
    │   ├── test_cross_feature_anomaly.csv
    │   ├── precision_recall.csv
    │   ├── r4_method_anomaly_matrix.csv
    │   ├── hyperparameter_tuning_results.csv
    │   ├── cost_threshold_tuning_results.csv
    │   ├── cost_threshold_primary_results.csv
    │   ├── cost_threshold_production_decision.csv
    │   └── cost_threshold_drift_report.csv
    |
    ├── src/
    │   ├── adaptive_engine.py
    │   ├── adaptive_engine_manager.py
    │   ├── adaptive_threshold.py
    │   ├── cost_threshold_tuning.py
    │   ├── data.py
    │   ├── evaluate.py
    │   ├── incident_manager.py
    │   ├── isolation_forest_model.py
    │   ├── lof_model.py
    │   ├── model_loader.py
    │   ├── one_class_svm_model.py
    │   ├── plot.py
    │   ├── predict.py
    │   ├── regime_calibrate.py
    │   ├── regime_detector.py
    │   ├── retrain.py
    │   ├── stream_playback.py
    │   ├── streaming.py
    │   ├── temporal_detector.py
    │   ├── train.py
    │   ├── tuning.py
    │   └── tuning_utils.py
    |
    └── tests/
        ├── conftest.py
        ├── test_adaptive_engine.py
        ├── test_adaptive_threshold.py
        ├── test_adaptive_threshold_integration.py
        ├── test_adaptive_threshold_lifecycle.py
        ├── test_api.py
        ├── test_cost_threshold_tuning.py
        ├── test_evaluate.py
        ├── test_fixed_vs_adaptive_threshold.py
        ├── test_incident_manager.py
        ├── test_models.py
        ├── test_predict.py
        ├── test_regime_detector.py
        ├── test_regime_integration.py
        ├── test_reproducibility.py
        ├── test_retrain.py
        ├── test_stream_playback.py
        ├── test_temporal_detector.py
        ├── test_temporal_detector_integration.py
        └── test_tuning.py
```

---

# Requirements

Recommended Python versions:

```text
Python 3.11
Python 3.12
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Main dependencies include:

- numpy
- pandas
- scikit-learn
- shap
- fastapi
- uvicorn
- matplotlib
- joblib
- pytest
- httpx
- requests

---

# Synthetic Dataset

The project uses synthetic supply-chain sensor data to simulate warehouse monitoring.

Each reading contains:

```text
temperature
humidity
stock_count
```

## Training Data

Models are trained only on normal readings:

```text
output/train_normal.csv
```

The anomaly datasets are kept separate from training.

This preserves the one-class learning setup.

---

# Evaluation Datasets

Four primary anomaly scenarios are used:

| Dataset | Description |
|---|---|
| `test_temperature_spike.csv` | Sudden temperature increase |
| `test_temperature_drift.csv` | Gradual temperature change |
| `test_stock_anomaly.csv` | Abnormal inventory values |
| `test_combined_anomaly.csv` | Combined anomaly scenario |

Additional datasets are used for adaptive/regime validation:

```text
test_normal.csv
test_seasonal_normal.csv
test_cross_feature_anomaly.csv
calibration_normal.csv
```

The labelled anomaly datasets are used for evaluation and validation, not for normal-model training.

---

# Training Pipeline

The training layer is responsible for fitting the three model wrappers on normal data and saving their artifacts.

The main trained artifacts are:

```text
models/
├── isolation_forest_model.joblib
├── lof_model.joblib
└── one_class_svm_model.joblib
```

A background sample is also maintained for explanation generation:

```text
models/background_sample.csv
```

Model metadata is stored in:

```text
models/model_metadata.json
```

---

# Hyperparameter Tuning

Run:

```bash
python src/tuning.py
```

The tuning workflow evaluates parameter combinations for:

- Isolation Forest
- Local Outlier Factor
- One-Class SVM

The latest tuning results are written to:

```text
output/hyperparameter_tuning_results.csv
```

## Important change from the original implementation

The original tuning approach ranked configurations primarily using:

```text
PR Score
F1
False Positives
False Negatives
```

That was not sufficient for the R4 production objective.

The current selection policy is **recall-first**.

The current logic is:

```text
1. Find maximum average recall.
2. Keep configurations within 0.02 of maximum recall.
3. Among eligible configurations, maximize average precision.
4. Then maximize minimum recall.
5. Then maximize F1.
6. Then minimize false positives.
7. Then minimize false negatives.
```

The reason is simple:

> Missing a real anomaly is more expensive than generating an additional alert.

Temperature drift is not allowed to dominate point-anomaly model selection because sustained temporal drift is handled separately by the temporal/adaptive path.

---

# Actual Latest Tuning Results

The latest tuning result contains the current `OVERALL` rankings.

## Isolation Forest — Rank 1

```text
contamination = 0.004
n_estimators  = 500
max_samples   = 1.0
```

Overall:

```text
Precision      = 0.440236
Recall         = 0.983333
Minimum Recall = 0.950000
PR Score       = 0.711785
F1             = 0.608173

TP = 59
TN = 14865
FP = 75
FN = 1
```

Maximum recall for the search:

```text
0.983333
```

Recall eligibility floor:

```text
0.963333
```

---

## Local Outlier Factor — Rank 1

```text
contamination = 0.004
n_neighbors   = 10
metric        = manhattan
```

Overall:

```text
Precision      = 0.471932
Recall         = 0.983333
Minimum Recall = 0.950000
PR Score       = 0.727633
F1             = 0.637758

TP = 59
TN = 14874
FP = 66
FN = 1
```

LOF maximum recall:

```text
1.000000
```

Eligibility floor:

```text
0.980000
```

A recall-1.0 configuration existed, but had lower precision:

```text
Recall    = 1.000000
Precision = 0.454545
FP        = 72
FN        = 0
```

The selected configuration instead achieved:

```text
Recall    = 0.983333
Precision = 0.471932
FP        = 66
FN        = 1
```

This is why the final configuration can have recall below the absolute maximum while still being the selected configuration: it remains inside the recall eligibility band and wins the later precision-based ranking.

---

## One-Class SVM — Rank 1

```text
kernel = rbf
nu     = 0.004
gamma  = 0.001
```

Overall:

```text
Precision      = 0.471932
Recall         = 0.983333
Minimum Recall = 0.950000
PR Score       = 0.727633
F1             = 0.637758

TP = 59
TN = 14874
FP = 66
FN = 1
```

Maximum recall:

```text
1.000000
```

Eligibility floor:

```text
0.980000
```

---

# Model Evaluation

Run the benchmark/evaluation workflow independently from tuning.

The evaluation covers:

```text
3 models × 4 anomaly scenarios = 12 combinations
```

The benchmark results are stored in:

```text
output/precision_recall.csv
output/r4_method_anomaly_matrix.csv
```

## Actual 3 × 4 Results

| Dataset | Model | Precision | Recall | Detected | False Alarms |
|---|---|---:|---:|---:|---:|
| Temperature Spike | Isolation Forest | 0.286 | 0.400 | 8 | 20 |
| Temperature Spike | One-Class SVM | 0.278 | 1.000 | 20 | 52 |
| Temperature Spike | **LOF** | **0.541** | **1.000** | **20** | **17** |
| Temperature Drift | Isolation Forest | 0.710 | 0.170 | 49 | 20 |
| Temperature Drift | One-Class SVM | 0.769 | 0.566 | 163 | 49 |
| Temperature Drift | **LOF** | **0.905** | **0.531** | **153** | **16** |
| Stock Anomaly | Isolation Forest | 0.167 | 0.200 | 4 | 20 |
| Stock Anomaly | One-Class SVM | 0.274 | 1.000 | 20 | 53 |
| Stock Anomaly | **LOF** | **0.556** | **1.000** | **20** | **16** |
| Combined Anomaly | Isolation Forest | 0.487 | 0.950 | 19 | 20 |
| Combined Anomaly | One-Class SVM | 0.264 | 0.950 | 19 | 53 |
| Combined Anomaly | **LOF** | **0.556** | **1.000** | **20** | **16** |

---

# Model Selection and Why These Models

The three algorithms were deliberately selected because they represent different anomaly-detection assumptions:

```text
Isolation Forest
    → isolation-based/global structure

LOF
    → local-density behaviour

One-Class SVM
    → learned boundary around normal data
```

This gives the project three substantially different ways of detecting abnormal observations.

## Isolation Forest

Strength:

- efficient global isolation-based detection.

Weakness observed in the benchmark:

- lower recall on stock anomaly and temperature drift.

Stock anomaly:

```text
Recall = 0.200
```

Temperature drift:

```text
Recall = 0.170
```

## One-Class SVM

Strength:

- very high anomaly recall.

For example:

```text
Temperature Spike Recall = 1.000
Stock Anomaly Recall      = 1.000
```

Weakness:

- high false-alarm count.

For temperature spikes:

```text
False Alarms = 52
```

compared with LOF:

```text
False Alarms = 17
```

## Local Outlier Factor

LOF provides the strongest benchmark balance.

It achieved:

```text
Temperature Spike:
Precision = 0.541
Recall    = 1.000
FP        = 17

Stock Anomaly:
Precision = 0.556
Recall    = 1.000
FP        = 16

Combined:
Precision = 0.556
Recall    = 1.000
FP        = 16
```

On temperature drift:

```text
Precision = 0.905
Recall    = 0.531
FP        = 16
```

This is also why drift is treated separately instead of expecting a point-anomaly model to solve every type of distribution change.

---

# Evolution

The original implementation provided:

```text
normal-data training
       ↓
3 anomaly models
       ↓
benchmark evaluation
       ↓
prediction API
       ↓
SHAP explanations
       ↓
streaming
       ↓
retraining stretch goal
```

Required the project to become more rigorous around:

- model-selection methodology,
- anomaly-score semantics,
- threshold selection,
- adaptive behaviour,
- regime changes,
- temporal drift,
- incident handling,
- and proof through tests.

The resulting architecture became:

```text
TRAINING
    ↓
MODEL EVALUATION
    ↓
HYPERPARAMETER SELECTION
    ↓
PROJECT SCORE NORMALIZATION
    ↓
COST-BASED THRESHOLD SELECTION
    ↓
ADAPTIVE THRESHOLD
    ↓
REGIME DETECTION
    ↓
TEMPORAL DRIFT PROTECTION
    ↓
INCIDENT MANAGEMENT
    ↓
ORCHESTRATION
```

Streaming/playback remains separate.

---

# Project Anomaly Score

Different anomaly models expose scores with different native semantics.

To make thresholding consistent across the project, the project-level anomaly score is:

```text
score = -model.score(features)
```

Therefore:

```text
higher score = more anomalous
```

The project threshold rule is:

```text
score >= threshold
        ↓
     ANOMALY
```

This convention is important because the adaptive and cost-threshold layers need one common interpretation.

The original native model prediction still remains available for compatibility.

---

# Cost-Based Threshold Selection

Cost tuning is deliberately separate from hyperparameter tuning.

Run:

```bash
python src/cost_threshold_tuning.py
```

Costs:

```text
False-positive cost = 2
False-negative cost = 500
```

Expected business cost:

```text
(FP × 2) + (FN × 500)
```

Primary cost datasets:

```text
temperature_spike
stock_anomaly
combined_anomaly
```

Temperature drift is reported separately.

The production selection rule is:

```text
1. Minimize total expected business cost.
2. If tied, maximize aggregate recall.
3. If tied, maximize aggregate precision.
4. If tied, maximize F1.
```

---

# Actual Production Threshold Results

| Model | Threshold | Precision | Recall | F1 | TP | FP | FN | Expected Cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Isolation Forest | -0.04819341 | 0.1993 | 1.0000 | 0.3324 | 60 | 241 | 0 | 482 |
| One-Class SVM | -0.05911529 | 0.1987 | 1.0000 | 0.3315 | 60 | 242 | 0 | 484 |
| **LOF** | **-0.07028774** | **0.4000** | **1.0000** | **0.5714** | **60** | **90** | **0** | **180** |

Therefore the production recommendation is:

```text
Model:
    Local Outlier Factor

Threshold:
    -0.07028774

Rule:
    score >= -0.07028774 → anomaly
```

Business cost:

```text
LOF              = 180
Isolation Forest = 482
One-Class SVM    = 484
```

LOF therefore provides the lowest expected business cost while retaining:

```text
Recall = 1.0000
FN    = 0
```

on the primary cost datasets.

---

# Adaptive Threshold

A fixed threshold assumes the normal score distribution remains stable.

In a changing operating environment:

```text
normal operating regime
        ↓
seasonal/legitimate regime change
        ↓
different normal score distribution
```

a fixed threshold can generate unnecessary alerts.

The adaptive layer therefore maintains a rolling trusted baseline.

Core mechanism:

```text
window_size = 50
percentile  = model-specific
```

Only trusted normal observations should update the baseline.

---

# Adaptive Threshold Architecture

```text
                    MODEL SCORE
                         │
                         ▼
                 CURRENT THRESHOLD
                         │
                         ▼
                  REGIME DETECTOR
                   /           \
                  /             \
           NO CHANGE            CHANGE
              │                    │
              ▼                    ▼
       KEEP THRESHOLD        TEMPORAL CHECK
                                  │
                          ┌───────┴───────┐
                          │               │
                        DRIFT        NO DRIFT
                          │               │
                          ▼               ▼
                    FREEZE / ALERT   REGIME CONFIRM
                                           │
                                           ▼
                                    ACCEPT NEW REGIME
                                           │
                                           ▼
                                    ADAPT THRESHOLD
```

The adaptive engine does not change the threshold after one unusual observation.

---

# Adaptive Configuration

Validated model-specific adaptive settings:

| Model | Percentile | Shift Sigma | Stability Tolerance |
|---|---:|---:|---:|
| Isolation Forest | 98.0 | 1.50 | 0.20 |
| LOF | 97.0 | 2.50 | 0.30 |
| One-Class SVM | 97.0 | 2.25 | 0.20 |

Separate state is maintained for each model.

---

# Fixed vs Adaptive Results

The validated fixed-vs-adaptive lifecycle results compare the same model under:

```text
fixed/calibration threshold
```

versus:

```text
adaptive threshold
```

These fixed-vs-adaptive results measure adaptive lifecycle behaviour and are separate from the production cost-threshold selection experiment.

The validated continuous-lifecycle results are:

| Model | Fixed F1 | Adaptive F1 | Δ F1 | Fixed FPR | Adaptive FPR | Δ FPR |
|---|---:|---:|---:|---:|---:|---:|
| Isolation Forest | 0.2544 | **0.3141** | **+0.0597** | 5.96% | **3.78%** | **-2.18%** |
| LOF | 0.1824 | **0.3735** | **+0.1911** | 9.77% | **2.62%** | **-7.16%** |
| One-Class SVM | 0.1655 | **0.2787** | **+0.1132** | 11.44% | **4.33%** | **-7.10%** |

The recall trade-off is:

| Model | Fixed Recall | Adaptive Recall |
|---|---:|---:|
| Isolation Forest | 70.13% | 63.64% |
| LOF | 72.73% | 61.36% |
| One-Class SVM | 75.00% | 61.04% |

The adaptive system is therefore not claimed to improve every metric.

Its measured effect is:

```text
F1       ↑
FPR      ↓
Recall   ↓
```

The adaptive layer is designed to reduce unnecessary alerts caused by legitimate operating-regime changes while the temporal-drift layer protects the baseline from learning actual drift.

---

# Adaptive Threshold Lifecycle

The validated lifecycle is:

```text
NORMAL
    ↓
SEASONAL NORMAL
    ↓
REGIME CONFIRMATION
    ↓
THRESHOLD ADAPTATION
    ↓
TEMPORAL DRIFT
    ↓
THRESHOLD FROZEN
    ↓
ALERT
    ↓
RECOVERY
```

## Isolation Forest

Example transition:

```text
Initial threshold : -0.0630831489
Seasonal threshold: -0.0156662207
Drift threshold   : -0.0630831489
```

The lifecycle validates that the threshold can transition during a legitimate regime and that temporal drift can freeze the adaptive baseline.

## LOF

Example transition:

```text
Initial threshold : -0.3433180266
Seasonal threshold: -0.0073476383
Final threshold   : -0.0073476383
```

Recorded lifecycle:

```text
Threshold changes = 1
Adaptations       = 1
Regime changes    = 2
Confirmations     = 1
Acceptances       = 1
Drift signals     = 1
Alerts            = 1
```

## One-Class SVM

Example transition:

```text
Initial threshold : 0.0002062611
Seasonal threshold: 0.0004233632
Final threshold   : 0.0004233632
```

Recorded lifecycle:

```text
Threshold changes = 1
Adaptations       = 1
Regime changes    = 2
Confirmations     = 1
Acceptances       = 1
Drift signals     = 1
Alerts             = 1
```

---

# What Proves Adaptive Thresholding Works?

The project does not consider adaptive thresholding successful simply because a threshold variable changes.

The tests verify:

### 1. Compatibility

Adaptive mode starts from the same calibration/fixed threshold.

```text
adaptive threshold == fixed threshold
```

### 2. Transition

A confirmed legitimate regime can change the threshold.

### 3. Stability

Normal operation does not continuously change the threshold.

### 4. Drift protection

Temporal drift freezes the threshold rather than being learned as normal.

### 5. Spike protection

Temperature spikes do not automatically contaminate the trusted baseline.

### 6. Post-transition behaviour

After adaptation, predictions use the new threshold with the same project decision semantics:

```text
higher score = more anomalous
score >= threshold = anomaly
```

---

# Regime Detection and Temporal Drift

The project separates three concepts:

```text
point anomaly
    ≠
legitimate regime change
    ≠
temporal drift
```

A point anomaly is a sudden observation outside the expected normal score range.

A legitimate regime change is a sustained shift that can become the new normal.

Temporal drift is a sustained distribution change that should not automatically be incorporated into the trusted baseline.

This distinction prevents the adaptive engine from learning harmful behaviour as normal.

---

# Adaptive Threshold Challenges

## Score direction

The underlying models did not expose scores with one common intuitive direction.

Without normalization, one model could interpret a higher score as more normal while another could interpret it as more anomalous.

Solution:

```text
score = -model.score(features)
higher score = more anomalous
```

All adaptive and cost-threshold logic uses this project-level convention.

---

## Baseline contamination

If anomaly scores are inserted into the trusted baseline, the percentile threshold can move toward the anomaly distribution.

That can make future anomalies harder to detect.

Solution:

```text
Only trusted normal scores
        ↓
rolling baseline
        ↓
adaptive threshold
```

---

## Regime change vs anomaly

A persistent legitimate change should not be treated as a single point anomaly.

The system therefore requires regime evidence and confirmation before changing the threshold.

---

## Drift vs legitimate adaptation

A dangerous failure mode would be:

```text
drift begins
    ↓
adaptive engine learns drift
    ↓
drift becomes "normal"
    ↓
future drift anomalies are missed
```

The temporal detector prevents this by freezing adaptation during detected drift.

---

## Stability

Adapting too quickly causes threshold oscillation.

Adapting too slowly causes unnecessary false alarms.

The solution is:

```text
candidate regime
    ↓
confirmation
    ↓
acceptance
    ↓
baseline update
```

rather than adapting after every observation.

---

## Model-specific score distributions

The three algorithms produce different score distributions.

Therefore each model needs independent threshold state and adaptive configuration.

---

# Prediction and SHAP Explanations

`src/predict.py` handles stateless and adaptive prediction.

The prediction response includes:

```text
model
model_label
is_anomaly
score
reasons
model_version
```

The feature set is:

```text
temperature
humidity
stock_count
```

Feature contributions are normalized and tested to approximately sum to:

```text
1.0
```

This allows the system to answer:

```text
Is this anomalous?
```

and:

```text
Which features contributed most?
```

---

# FastAPI

Start the API:

```bash
uvicorn app:app --reload
```

Swagger:

```text
http://127.0.0.1:8000/docs
```

## Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Health check and model version |
| POST | `/detect` | Single stateless prediction |
| POST | `/detect-window` | Stateless prediction over supplied readings |
| POST | `/detect-adaptive` | Stateful adaptive prediction |
| POST | `/stream/start` | Start synthetic stream |
| POST | `/stream/stop` | Stop stream |
| POST | `/stream/reset` | Reset stream |
| GET | `/stream/rolling-window` | Current rolling window |
| GET | `/stream/latest/{model}` | Latest prediction |
| GET | `/stream/prediction-history/{model}` | Prediction history |

`/detect` and `/detect-window` intentionally use native/stateless prediction.

`/detect-adaptive` uses the adaptive engine.

Streaming endpoints remain separate.

---

# Streaming Simulation

The project includes a synthetic streaming simulator.

It maintains:

- latest prediction,
- rolling prediction history,
- rolling window state.

Streaming is intended for demonstration and is not part of the offline model/threshold selection workflow.

The playback simulator supports three selectable modes:

```text
1. Adaptive
2. Window
3. Both
```

Adaptive playback sends readings sequentially through the stateful `AdaptiveEngine`.

Window playback uses the rolling-window stateless detection path.

Both mode runs the two detection paths together for comparison.

The adaptive playback therefore exercises the same adaptive engine that is exposed through `/detect-adaptive`, while the window path remains a separate stateless detection path.

For production multi-process deployment, in-memory state should be replaced by a shared state/message infrastructure such as Redis, Kafka, MQTT, or another appropriate streaming architecture.

---

# Retraining / Deployment Stretch Goal

The project also includes a deployment-oriented retraining workflow.

The retraining system simulates:

```text
recent normal data
      ↓
rolling training window
      ↓
candidate model
      ↓
benchmark
      ↓
compare with deployed model
      ↓
conditional deployment
      ↓
version update
      ↓
performance/deployment logs
```

This is deliberately separate from the current cost-threshold and adaptive-threshold workflows.

Model metadata is maintained in:

```text
models/model_metadata.json
```

The retraining workflow can maintain:

```text
output/retrain_log.csv
output/model_performance_history.csv
```

The purpose is to demonstrate how a deployed anomaly-detection system could be maintained as normal data changes.

---

# Project Workflow

The project is organized as separate workflows.

The main non-streaming workflow is:

```text
Data Generation
      ↓
Training
      ↓
3 × 4 Evaluation
      ↓
Hyperparameter Tuning
      ↓
Cost-Based Threshold Tuning
      ↓
Adaptive Threshold Validation
      ↓
Regime / Temporal Drift Validation
      ↓
Prediction / API
```

The workflow components remain independently executable so that each phase can be inspected and tested separately.

Important separation:

```text
Offline / model workflow
    ├── training
    ├── evaluation
    ├── tuning
    ├── cost threshold selection
    └── adaptive-threshold validation

Streaming workflow
    ├── streaming.py
    └── stream_playback.py
```

Streaming and playback are deliberately kept separate from the offline model-selection and threshold-tuning workflow.

---

# Testing

The current test suite covers:

```text
test_api.py
test_evaluate.py
test_models.py
test_predict.py
test_reproducibility.py
test_retrain.py
test_adaptive_engine.py
test_adaptive_threshold.py
test_adaptive_threshold_integration.py
test_adaptive_threshold_lifecycle.py
test_fixed_vs_adaptive_threshold.py
test_regime_detector.py
test_regime_integration.py
test_temporal_detector.py
test_temporal_detector_integration.py
test_cost_threshold_tuning.py
test_tuning.py
test_incident_manager.py
test_stream_playback.py
```

## `conftest.py`

Prepares the required datasets/model artifacts for tests so the suite can run from a fresh checkout without requiring a manual training run first.

---

## `test_models.py`

Tests the three model wrappers:

```text
Isolation Forest
LOF
One-Class SVM
```

It verifies:

- training succeeds,
- predictions have the expected length,
- predictions use sklearn anomaly labels `-1 / 1`,
- planted anomalies are detected above the required recall floor.

---

## `test_evaluate.py`

Tests the evaluation layer.

It verifies:

- a DataFrame is returned,
- all three models are evaluated,
- required metric columns exist,
- metrics remain within valid ranges,
- every model/anomaly combination is represented.

The R4 benchmark requirement is:

```text
3 models × 4 anomaly types = 12 evaluations
```

---

## `test_predict.py`

Tests prediction behaviour.

It verifies:

- response schema,
- model identifier,
- model version,
- boolean anomaly result,
- numeric score,
- three feature contributions,
- contribution normalization,
- invalid model handling.

It also tests adaptive prediction:

- adaptive threshold is available,
- calibration threshold is used initially,
- baseline state does not change from an ordinary prediction,
- adaptive explanations remain valid.

---

## `test_adaptive_threshold.py`

Tests the threshold component itself.

It verifies:

- initialization,
- percentile calculation,
- rolling-window behaviour,
- threshold retrieval,
- anomaly boundary behaviour,
- reset,
- model-specific threshold managers,
- independent state.

---

## `test_adaptive_threshold_integration.py`

Tests the threshold against the real calibration and phase datasets.

It verifies:

- calibration scores are available,
- seasonal scores are available,
- drift scores are available,
- spike scores are available,
- initialization works,
- baseline remains protected,
- sustained regime evidence can build,
- real spikes do not automatically contaminate the baseline.

---

## `test_adaptive_threshold_lifecycle.py`

Tests the complete lifecycle:

```text
initial calibration
        ↓
normal
        ↓
seasonal regime
        ↓
confirmation
        ↓
adaptation
        ↓
drift
        ↓
freeze
        ↓
recovery
```

This is important because a unit test showing that a percentile can be calculated is not enough to prove that the adaptive system behaves correctly over time.

---

## `test_fixed_vs_adaptive_threshold.py`

This is the direct compatibility test between the original/fixed threshold behaviour and adaptive threshold behaviour.

It verifies:

- fixed and adaptive start from compatible thresholds,
- the same score direction is used,
- the anomaly boundary remains compatible,
- adaptation actually occurs after a confirmed regime,
- the new threshold is actually used,
- the threshold stabilizes,
- anomaly protection remains present.

This test provides the direct evidence that adaptive thresholding is an extension of the normal threshold mechanism rather than a completely different decision system.

---

## `test_regime_detector.py`

Tests regime detection independently.

It verifies that:

- stable normal observations do not immediately trigger a regime,
- sustained distribution shifts can form a candidate regime,
- confirmation requires sufficient evidence,
- isolated anomalies do not automatically become a new normal regime.

---

## `test_regime_integration.py`

Tests regime detection using the real generated datasets.

It validates the interaction between:

```text
model scores
    ↓
regime detection
    ↓
candidate regime
    ↓
confirmation
```

---

## `test_temporal_detector.py`

Tests temporal drift detection.

It verifies that sustained temporal changes can be detected and that the temporal layer can distinguish them from ordinary point anomalies.

---

## `test_temporal_detector_integration.py`

Tests temporal detection with real generated phase data.

It verifies:

- real drift is detected,
- drift state is maintained,
- adaptation is protected during drift,
- recovery can occur after the drift condition clears.

---

## `test_incident_manager.py`

Tests incident lifecycle/state handling.

This keeps operational incident state separate from the raw anomaly score.

---

## `test_tuning.py`

Tests the hyperparameter-tuning workflow and its selection logic.

The important regression is that the current tuning process remains:

```text
recall-first
    ↓
0.02 eligibility band
    ↓
precision
    ↓
minimum recall
    ↓
F1
    ↓
FP/FN
```

rather than silently reverting to the older PR-score-first selection rule.

---

## `test_cost_threshold_tuning.py`

Tests the business-cost threshold workflow.

It validates:

- cost calculation,
- threshold scoring,
- expected-cost minimization,
- project score direction,
- production threshold selection,
- result schema.

---

## `test_reproducibility.py`

Ensures synthetic dataset generation remains reproducible when the same seeds and generation parameters are used.

This prevents accidental changes to the benchmark data from silently changing the reported model results.

---

## `test_retrain.py`

Tests the rolling-window retraining/deployment workflow.

It verifies:

- rolling-window generation,
- candidate evaluation,
- deployment decisions,
- versioning,
- retraining logs,
- performance history.

---

## `test_api.py`

Tests:

```text
/health
/detect
/detect-window
/detect-adaptive
```

and validates API-level error handling and response contracts.

---

## Latest Test Result

Latest full-suite execution:

```text
531 passed
3 warnings
0 failures
```

The three warnings were `PendingDeprecationWarning` messages from the installed SHAP dependency.

No test failures occurred.

---

# Challenges Faced Across the Project

The challenges were not limited to adaptive thresholding. They appeared throughout the project as the implementation evolved.

## 1. Training One-Class Models

The models need normal data rather than conventional supervised anomaly labels.

This required keeping:

```text
normal training data
```

separate from:

```text
labelled anomaly evaluation data
```

---

## 2. Different Model Behaviours

The three algorithms behave differently.

Isolation Forest, LOF and One-Class SVM cannot simply be judged from one metric or one anomaly scenario.

This led to the:

```text
3 × 4 benchmark
```

so model behaviour could be compared across multiple anomaly types.

---

## 3. Hyperparameter Selection

The first tuning strategy focused on a general balance between precision and recall.

R4 exposed a more important business requirement:

> Anomaly misses are more expensive than additional false alarms.

The selection policy was therefore changed to recall-first with a recall eligibility band and precision tie-breaking.

This prevents a configuration from winning simply because it has a better aggregate F1 while sacrificing too much anomaly recall.

---

## 4. Score Direction

The native anomaly scores did not provide one intuitive project-wide direction.

Without normalization, one model could interpret a higher score as more normal while another could interpret it as more anomalous.

The project standardized:

```text
score = -model.score(features)
higher = more anomalous
```

This was essential for both fixed and adaptive thresholding.

---

## 5. Fixed Threshold Selection

A model's native prediction does not directly answer:

> What threshold minimizes business cost?

R4 introduced explicit cost-based threshold tuning:

```text
FP cost = 2
FN cost = 500
```

This separates model configuration from operational alert policy.

---

## 6. Adaptive Threshold Contamination

The adaptive threshold can become unsafe if anomalies are allowed into the trusted baseline.

The system therefore needed a distinction between:

```text
trusted normal
```

and:

```text
anomalous / drift observations
```

Only trusted normal observations should update the rolling baseline.

---

## 7. Legitimate Regime Changes

A new normal operating condition can look anomalous to a model trained on an older normal distribution.

The system therefore needed regime detection before adapting.

The threshold does not change simply because the model sees an unusual score.

---

## 8. Temporal Drift

A particularly dangerous failure mode was:

```text
real drift
    ↓
adaptive learning
    ↓
drift becomes baseline
    ↓
future drift no longer detected
```

The temporal detector was introduced to prevent this.

During temporal drift:

```text
threshold = frozen
```

and an incident/alert can be generated.

---

## 9. Threshold Stability

A threshold that changes every few samples is not useful operationally.

The adaptive implementation therefore uses:

```text
candidate
    ↓
confirmation
    ↓
acceptance
    ↓
adaptation
```

rather than immediate adaptation.

The lifecycle tests specifically verify this stability.

---

## 10. Fixed vs Adaptive Compatibility

A further challenge was proving that adaptive thresholding had not accidentally created a different anomaly decision system.

The solution was to test:

```text
fixed threshold
        vs
adaptive threshold
```

using the same project score semantics.

The tests demonstrate that adaptive mode:

- starts from the same calibration threshold,
- uses the same anomaly direction,
- changes only after accepted regime evidence,
- remains stable afterward.

---

## 11. Separating Drift From Point Anomalies

Temperature spikes and temperature drift are fundamentally different behaviours.

A spike is:

```text
sudden point anomaly
```

while drift is:

```text
sustained distribution change
```

Treating both identically would either:

- generate excessive false alarms for drift, or
- incorrectly learn dangerous drift into the baseline.

The system therefore separates point anomaly, regime change, and temporal drift handling.

---

## 12. Streaming State

The original streaming implementation uses in-memory state.

That works for a development/demo process but would not be sufficient for a distributed production deployment.

The current project therefore keeps streaming/playback separate from the reproducible offline orchestration workflow.

---

## 13. Fresh-Clone Reliability

The test suite originally depended on generated model/data artifacts being available.

`conftest.py` was used to prepare the required environment automatically so the test suite can run from a fresh clone without manually executing the entire training pipeline first.

This reduces setup-related test failures.

---
# Round 9-10-11 - Milestone Status

| Milestone | Status | Notes |
|---|---|---|
| M2 - Self-adjusting thresholds | **Done (standalone)** | `src/auto_threshold.py`. Not wired into the API or `AdaptiveEngine` yet. |
| M3 - Incident playbooks | **Done (standalone)** | `src/playbook.py`. Not returned by the API yet; content needs an operations review. |
| M4 - ETA error vs anomaly flags | **Method done; question untestable on current data** | `src/eta_anomaly_correlation.py`. The two datasets share no key (see M4 below). |

Test suite for this round: 546 passed.

# Round 9-10-11 - Milestone 2: Self-Adjusting Thresholds

`src/auto_threshold.py` is a standalone auto-tuning threshold (numpy and
scipy only; no dependency on `AdaptiveEngine` or any external framework).

The threshold moves only when ALL of these hold for a window of scores:

1. **Shift** - a two-sample KS test against the trusted reference is
   significant (p < 0.01) AND the median moved at least 0.5 robust sigma
   (statistical and practical significance).
2. **Stable** - the window has no internal shift or monotonic trend. A
   trending window is treated as drift and the threshold is frozen.
3. **Not drifting across windows** - the medians of the last 3 windows do
   not climb (or fall) in steady, similar-sized steps. Slow drift that
   looks flat inside each window is frozen once the tuner has at least 3
   windows of history (see limitations).
4. **Not contaminated** - for an upward shift, the lower part of the
   window (10th percentile) must move by at least 0.2 of the median's
   move. A window of normal readings plus a cluster of anomalies fails
   this, so a sustained incident is not learned as the new normal.
5. **Confirmed** - two consecutive windows shift the same way and agree
   with each other (KS between them not significant).
6. **Material** - the current threshold lies outside the bootstrap 95%
   confidence interval of the new percentile estimate.

Safety: extreme points are trimmed before a window is trusted; raising
the threshold (which loses recall) is capped at 1 sigma per step and
lowering at 2 sigma; the threshold can never rise more than 4 sigma above
its initial value (`max_total_raise_sigma`; results carry `at_ceiling` so
a human can decide on any further rise); after a drift freeze the tuner
holds for 2 windows; a capped move keeps converging toward the new
regime's percentile over later stable windows.

## Demo on the project's models

`python -m src.auto_threshold_demo` (writes `output/auto_threshold_demo.csv`),
seasonal regime, tuned threshold versus the fixed calibration-percentile
threshold:

| Model | False-alarm rate (fixed -> tuned) | Spike recall (fixed -> tuned) |
|---|---|---|
| Isolation Forest | 16.0% -> 1.5% | 1.00 -> 0.95 |
| LOF | 24.7% -> 7.9% | 1.00 -> 1.00 |
| One-Class SVM | 18.0% -> 2.1% | 1.00 -> 1.00 |

Each model adapted once and then refined once. On the temperature-drift
dataset the tuner froze (1-2 times per model) and never adapted, so drift
was not learned as normal.

## Synthetic checks

`python -m src.auto_threshold_simulation` (40 trials each, reproducible):

| Scenario | Result |
|---|---|
| No change in the data | 0 threshold moves in 1,000 windows |
| Stable +2 sigma shift | adapted in 40/40 |
| Trend inside one window | frozen in 40/40 |
| Slow drift across windows (+0.4 sigma per window), running tuner (3 warm-up windows) | learned as normal in 0/40 |
| Same slow drift, cold start (0 warm-up windows) | learned as normal in 9/40 |
| Windows with 20% anomalies mixed in | learned as normal in 1/40 |
| Windows with 50% anomalies mixed in | learned as normal in 0/40 |

## Limitations

- Isolation Forest missed 1 of 20 spikes after tuning (recall 1.00 -> 0.95).
  A minimum-recall guard is a proposed follow-up.
- Cold start: the cross-window drift guard needs 3 windows of history. If
  drift begins in the tuner's first windows it can be adopted (9 of 40
  simulated trials). Start the tuner on normal data, or require a warm-up
  period before enabling adaptation. The 4-sigma ceiling bounds the damage.
- The contamination guard is tuned on this project's score shapes. Re-check
  it if the models change.
- The baseline is the calibration-percentile threshold, not the
  cost-optimised production threshold (R4.5).
- The tuner is standalone and not wired into the API or `AdaptiveEngine`.
- The step caps, ceiling and effect-size gate are judgment calls and are
  configurable.

# Round 9-10-11 - Milestone 3: Incident Playbooks

`src/playbook.py` maps a prediction to a response playbook. The incident
type comes from the `root_cause_hint` added in round 6-8.

- Adaptive `temporal_drift` takes priority (drift playbook), and a drift
  alert gets the drift playbook even when the reading itself is below the
  threshold (`is_anomaly=False`).
- Unknown, missing or malformed hints get a generic triage playbook.
- A match below 0.90 similarity is flagged low-confidence (as are hints
  with no similarity), and the playbook opens with a "verify first" step.

Playbooks: temperature_spike, stock_anomaly, combined_anomaly,
relationship_break, temperature_drift and unknown. A test fails if an
incident type is added without a playbook.

Generate examples with `python -m src.playbook` (writes to the gitignored
`output/` folder). Example, stock-count anomaly:

```text
Stock-count anomaly response  [HIGH]
Owner: Inventory control  |  Respond within 60 min
Type: stock_anomaly  (confidence: high)

Immediate actions:
  - Check for an unlogged bulk receipt or transfer.
  - Check the scanner for a double-count or duplicate scan.
  - Hold related orders if the count affects fulfilment.

Investigate:
  - Compare the count with the last cycle count.
  - Review receiving and dispatch logs around the reading.
  - Check whether other SKUs in the same location are off.

Escalate if:
  - A physical recount does not match the system count.
  - The pattern repeats within the same shift.

Close when:
  - System count matches a physical recount, or an adjustment is approved and logged.
```

Limitations: owners, SLAs and steps are initial proposals and should be
reviewed by operations. Playbooks are not yet returned by the API.

# Round 9-10-11 - Milestone 4: ETA Error vs Anomaly Flags

## Finding

The literal question (do warehouse-sensor anomaly flags relate to ETA
prediction error?) cannot be tested on the current real data, because the
two datasets share nothing to join on:

| | ETA service | Anomaly service |
|---|---|---|
| Data | Olist e-commerce delivery orders | Synthetic warehouse sensor readings |
| Period | 2016-09 to 2018-08 | synthetic, starting 2026-01-01 |
| Row is | an order | a sensor reading (temperature, humidity, stock_count) |
| Identifier | order_id | none linking to orders, shipments or places |

The Logistics re-prediction contract defines future `shipment_id` and
`event_id` fields but does not connect the two datasets, and states that
no integration exists yet. Joining them would require inventing a link, so
no correlation is reported. This is "untestable on current data", not
"no correlation found".

## What was built

`src/eta_anomaly_correlation.py` is a tested analysis that runs as soon as
real joined data exists: Mann-Whitney U, Cliff's delta, point-biserial,
bootstrap CI, permutation test and a minimum detectable effect. The
verdict rule was fixed in advance: p < 0.05 AND |Cliff's delta| >= 0.147.

The method is validated on synthetic data with known truth
(`tests/test_eta_anomaly_correlation.py`): a world with no relationship is
not reported as an association, and a planted relationship is detected.
This validates the method only, not any real service.

## Input contract

Two CSVs joined on a shared key:

- ETA file: `<key>`, `eta_error` (actual minus predicted, days).
- Anomaly file: the same key, `is_anomaly` (0/1), optional `anomaly_score`.
- One row per key in each file (duplicates are rejected, because repeated
  rows would be counted as independent evidence). Rows with a missing flag
  are dropped. Flags must be 0/1 or True/False; sklearn's -1/1 labels are
  rejected with a message saying how to map them.

Run:

    python -m src.eta_anomaly_correlation <eta.csv> <anomaly.csv> <key> <label>

## What real data could detect

Smallest effect (Cliff's delta) detectable with 80% power at alpha 0.05,
with about 19,000 rows in total:

| Flagged rows | Minimum detectable abs(delta) |
|---|---|
| 20 | 0.36 |
| 50 | 0.23 |
| 100 | 0.16 |
| 200 | 0.12 |
| 500 | 0.07 |
| 1000 | 0.05 |

With fewer than about 100 flagged rows, effects below the 0.147 practical
threshold cannot be ruled out, so a null result would not be conclusive.

## Next steps

1. A shared key between the services (shipment/order or a time window).
2. ETA error per record (needs actual delivery times, not only predictions).
3. Run the command above and report the result, positive or null.

An alternative that would give a real result today is to run the anomaly
method on the Olist order features the ETA model already uses and
correlate the flags with ETA residuals by `order_id`. That needs changes
in the `eta-prediction` folder.

# Round 14 - Streaming Anomaly Detection (Kafka + InfluxDB)

Simulator -> Kafka `iot.sensor.reading` -> consumer -> InfluxDB (every reading)
+ anomaly scoring -> one `iot.anomaly.detected` event per episode.

| File | Role |
|---|---|
| `src/stream_simulator.py` | 3 sensors, 5-min steps, injected episodes with known start/end; held-out patterns |
| `src/stream_model.py` | 4-feature Isolation Forest + SHAP on `-score`; versioned save/load (separate from the 3-feature production models) |
| `src/train_stream_model.py` | trains and saves the model, logs to MLflow |
| `src/episode_detector.py` | time-gap grouping, `min_flagged_readings`, severe exception, duplicate/late rejection |
| `src/stream_events.py` | event envelope (inventory-service schema) |
| `src/stream_processor.py` | pure core, in-memory fakes for tests |
| `src/stream_consumer.py` | Kafka + InfluxDB I/O |
| `src/stream_eval.py` | event precision/recall via `eval_framework.event_scores`, detection delay, MLflow logging |
| `src/stream_tune.py` | picks the threshold percentile on a separate tuning stream |
| `src/check_influx.py` | counts rows stored in InfluxDB (parameterized Flux) |
| `docker-compose.stream.yml` | Kafka 4.0.0 (KRaft) + InfluxDB 2.7 |
| `results/` | evaluation outputs (CSV/JSONL) |

## Design rules

- Score: `anomaly_score = -model.score(X)`; `score >= threshold` is anomaly.
- Episode: flags within 15 minutes join; closed on quiet; open episodes are flushed at shutdown with `closed_by: "shutdown"` (only with `--flush-open-episodes`).
- `min_flagged_readings=2` by default. A single reading with `score >= threshold + severe_margin * scale` (`severe_margin=3.0`, a fixed design value, not tuned on results) still opens an episode. This keeps the recall-first policy (miss 500, false alarm 2).
- Threshold: `SignificanceThresholdTuner(percentile=97)`, calibrated on normal data only. It is fed only readings that are unflagged and outside any episode. Each sensor has 1,000 clean readings before its first episode. The M2 cold-start limitation applies.
- Seeds differ for training, calibration, evaluation, held-out and tuning streams. Readings carry no labels.
- Event envelope is exactly the six blueprint fields of `contracts/events/envelope.v1.json`: `event_id, event_type, producer, occurred_at, event_version (integer 1), payload`. There is no `trace_id`: the envelope has `additionalProperties: false`, and a team that needs tracing proposes it on the blueprint first. `occurred_at` is wall-clock creation time; sensor time is in the payload. A test (`tests/test_stream_contract.py`) validates every produced event against both `envelope.v1.json` and the event schema, so the code and the contract cannot drift apart.
- `payload.top_features`: each feature's share of the positive (toward-anomaly) SHAP push; features pushing toward normal are not listed. Each item also carries the signed `shap_value` and `direction` (high/low vs the training mean). Computed once per episode, on the peak-score reading.
- Delivery is at-least-once. Consumers de-duplicate on `payload.episode_id` (`sensor_id|window_start`).
- InfluxDB 2.x: measurement `warehouse_sensor`, tag `sensor_id`, fields `temperature, humidity, door_open, power, anomaly_score, is_flagged`.

## Operational behaviour

- Invalid messages are logged and skipped; the consumer does not crash. This covers bad JSON, missing fields, non-finite values, a `sensor_id` that is not a string matching `[A-Za-z0-9._-]{1,64}` (so no newlines, commas or spaces can reach the InfluxDB line protocol), and a `door_open` that is not the integer 0 or 1 (0.9, `true` and `"1"` are rejected, not truncated).
- Duplicate or late readings (same or earlier timestamp for a sensor) are skipped before scoring or writing.
- Offsets are committed only when no sensor has an open or candidate episode. After a crash, replay from the last commit rebuilds the same episodes with the same `episode_id`. A unit test replays from several crash points and also shows that a naive commit inside an open episode gives different ids.
- The threshold tuner restarts from its calibration state (not persisted).
- The consumer and the evaluation load the saved model `models/stream_model.joblib` (checked for features and version); neither trains at runtime.
- Event publishing retries 3 times with backoff.
- Training and evaluation runs are logged to MLflow experiment `anomaly-detection-r14-streaming` (`sqlite:///mlflow.db`): one `train-stream-1.0` run, and one `stream-eval` run with child runs A-D, `heldout-B` and `run-E`.

## Evaluation

`python -m src.stream_eval` (in-memory, same stream for all runs, 3 sensors x 3000 readings, 18 injected episodes). Event metrics come from `eval_framework.event_scores`. Detection delay and cost are computed in `stream_eval.py`. Results: `results/stream_eval_results.csv`, `results/stream_eval_by_kind.csv`. No winner was chosen after seeing results.

| Run | min_flagged | Threshold | Detected | Missed | Events | False-alarm events | Event precision | Event recall | Cost (500/2) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| A | 1 | tuner on | 17 | 1 | 264 | 247 | 0.0644 | 0.9444 | 994 |
| B | 2 | tuner on | 15 | 3 | 49 | 34 | 0.3061 | 0.8333 | 1568 |
| C | 1 | frozen | 17 | 1 | 264 | 247 | 0.0644 | 0.9444 | 994 |
| D | 2 | frozen | 15 | 3 | 49 | 34 | 0.3061 | 0.8333 | 1568 |

Detection delay (first flag minus episode start): median 0 min in all runs. Maximum delay to confirmation: 0 min at min 1, 5 min at min 2. Dropped candidates (min 2): 215. Flagged readings: 381 of 9,000. Initial threshold: -0.0782.

Recall by episode kind:

| Kind | min 1 | min 2 |
|---|---:|---:|
| combined | 1.00 | 1.00 |
| door_stuck | 1.00 | 1.00 |
| power_surge | 1.00 | 1.00 |
| temperature_spike | 1.00 | 1.00 |
| single_severe | 1.00 | 1.00 |
| single_mild | 0.67 | 0.00 |

What this shows:
- `min_flagged_readings=2` cut false-alarm events from 247 to 34 and lost the single-reading mild anomalies (17 -> 15 detected). The severe exception caught every severe single reading.
- Under the 500/2 cost policy, min 1 is cheaper on this stream (994 vs 1568) because a miss costs 500. This applies to this stream only; the default stays at 2 as agreed.
- Tuner on and frozen are identical because the tuner made 0 adaptations and 0 freezes. The stream has no regime change, so this run does not test the tuner.
- Precision at the 97th percentile is low because about 4% of readings are flagged (381 of 9,000) and scattered flags pair up into false episodes within the 15-minute gap.

## Held-out patterns (not used for any design choice)

Patterns the settings were not designed around: a slow temperature ramp (`gradual_drift`, +8 C over 24-36 readings) and a stuck sensor (`flatline`, all features frozen at the first value). Separate stream (seed `STREAM_SEED + 100`), run B settings. Results: `results/stream_eval_heldout.csv`.

| Kind | Detected | Total |
|---|---:|---:|
| gradual_drift | 9 | 9 |
| flatline | 0 | 9 |

Overall: 9 of 18 detected (recall 0.5), 49 events, 36 false-alarm events, precision 0.2653, cost 4572, dropped candidates 205. For detected episodes: median delay to first flag 55 min, to confirmation 65 min, maximum 95 min. On average 1.44 events per detected episode (some drift episodes were split into more than one event).

Findings:
- Slow drift is always caught, but late (median 55 min), because a flag needs the ramp to reach the model's threshold.
- Stuck-sensor episodes are never detected. A frozen reading near normal values looks normal to a per-reading model, and there is no "value has not changed" check. Not fixed here; it needs a window-based rule (future work).

## Precision follow-up

The percentile was chosen on a separate tuning stream (seed `STREAM_SEED + 10` = 2013) with the rule fixed in advance: lowest episode cost, ties to higher recall; min 2, frozen threshold. Results: `results/stream_tuning_stream.csv`.

| Percentile | Detected | Missed | False-alarm events | Precision | Recall | Cost |
|---:|---:|---:|---:|---:|---:|---:|
| 95.0 | 15 | 3 | 84 | 0.1515 | 0.8333 | 1668 |
| 97.0 | 15 | 3 | 47 | 0.2419 | 0.8333 | 1594 |
| 98.0 | 15 | 3 | 18 | 0.4545 | 0.8333 | 1536 |
| 99.0 | 15 | 3 | 4 | 0.7895 | 0.8333 | 1508 |
| 99.5 | 14 | 4 | 1 | 0.9333 | 0.7778 | 2002 |

Chosen: 99.0. Single report on the evaluation stream (run E, `results/stream_eval_extra.csv`, threshold -0.0364, min 2, frozen): 15 of 18 detected, 3 missed, 21 events, 6 false-alarm events, precision 0.7143, recall 0.8333, cost 1512, dropped candidates 92, maximum confirmation delay 5 min. Recall equals run B; false-alarm events fall from 34 to 6. The consumer default stays at percentile 97 until the team decides on a change.

## Real Kafka + InfluxDB run

Status: **DONE** (Docker Desktop, `docker-compose.stream.yml`). Consumer settings: min_flagged_readings=2, tuner on, `--flush-open-episodes`.

| Check | Result |
|---|---|
| Consumer summary | `processed=9000 skipped_invalid=0 skipped_stale=0 flagged=381 episodes=49 dropped_candidates=215 final_threshold=-0.078208` |
| Rows stored in InfluxDB (`python -m src.check_influx`) | wh1-s1 3000, wh1-s2 3000, wh1-s3 3000; total 9000 |
| Events in `results/real_run_events.jsonl` | 49 |
| Integration test (`pytest -m integration`, 700 readings, one sensor) | 1 passed |

Evaluation of the real events (`python -m src.stream_eval --events-file output/stream_events.jsonl`, de-duplicated on `episode_id`, `results/real_run_eval.csv`): 15 of 18 detected, 3 missed, 34 false-alarm events, precision 0.3061, recall 0.8333, cost 1568, median delay 0 min, maximum confirmation delay 5 min. These match in-memory run B exactly.

Run it:

```powershell
Copy-Item .env.example .env        # fill in local dev values
docker compose -f docker-compose.stream.yml up -d
docker exec iot-anomaly-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --if-not-exists --topic iot.sensor.reading --partitions 1 --replication-factor 1
docker exec iot-anomaly-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --if-not-exists --topic iot.anomaly.detected --partitions 1 --replication-factor 1
python -m src.train_stream_model
python -m src.stream_consumer --idle-exit 30 --flush-open-episodes --events-log output\stream_events.jsonl   # terminal 1
python -m src.stream_simulator --publish                                                                       # terminal 2
python -m src.check_influx
python -m src.stream_eval --events-file output\stream_events.jsonl
docker compose -f docker-compose.stream.yml down -v
```

Use local dev values for the token and password; never commit `.env`. Run `down -v` between runs: old messages left on the topic would be replayed. The console consumer used to inspect the topic ends with a `TimeoutException` after `--timeout-ms`; this is how it stops once all messages are read.

## Limitations

- All sensors share one simulated normal distribution, so one model fits. Real sensors would need per-sensor or per-site models.
- Injected amplitudes are design choices; results describe this simulation only.
- Stuck-sensor (flatline) episodes are not detected, and slow drift is flagged about an hour late (see held-out results).
- The stream has no regime change, so the tuner's behaviour on shifting data is not evaluated here (see the M2 simulation results).
- Not tested: multi-partition topics, per-sensor models.
- The consumer writes to InfluxDB one reading at a time (several minutes for 9,000 readings); batching is a possible improvement.
- Known follow-ups (next round): an episode on a sensor that goes silent stays open and blocks offset commits; InfluxDB writes have no retry; `PERCENTILE`, `GAP` and `SEVERE_MARGIN` are duplicated in `stream_consumer.py` and `stream_eval.py` and should move to one config module.
- Full test suite: 651 passed (1 integration test deselected by default; run with `pytest -m integration`).

# Round 15 - Sensors on canonical warehouses (#232)

- `src/sensor_config.py` generates `config/sensors.json` from the shared seed warehouses (`python -m src.sensor_config`): 2 sensors per warehouse, ids `WH-XXX-NN-S1/S2`, with a sensor-to-warehouse map. Re-generate when the seed changes.
- The simulator takes `--sensors-config config/sensors.json` and `--n-per-sensor`. Round 14 ids (`wh1-s1`) remain only in unit tests and the in-memory evaluation.
- Events now carry `warehouse_id`, `severity` and `message` and are validated against `contracts/events/iot.anomaly.detected.v1.json` in `tests/test_stream_contract.py`. `event_version` is the integer `1`, like every other platform event.
- Severity rule, fixed in code before any run: critical = severe and >= 10 flagged readings; high = severe; medium = >= 3 flagged readings; low otherwise.
- Readings from sensors missing from the config are counted (`skipped_unknown_sensor`) and not scored.
- Docker: `ml-services/anomaly-detection/Dockerfile` (build context = repo root). Services `anomaly-detector` and `anomaly-simulator` are in the shared `infra/docker-compose.yml` (network `shared`, Kafka `kafka:9092`, InfluxDB token from `INFLUXDB_ADMIN_TOKEN`). Start with `make up`, then `docker compose --env-file .env -f infra/docker-compose.yml up -d --build anomaly-detector anomaly-simulator`. The model is mounted from `models/` and never trained in the container.
- Real run (shared stack, `infra/docker-compose.yml`: Kafka, InfluxDB bucket `telemetry`, `anomaly-simulator`, `anomaly-detector`): 18000 rows stored (12 sensors x 1500), 131 events on `iot.anomaly.detected`, 0 invalid against `contracts/events/iot.anomaly.detected.v1.json`, all six seed warehouses present. The detector ran without `--flush-open-episodes`, so an episode still open at the end of a sensor's stream is not in this count.
- The sensor count per warehouse (2) and the sensor id format (`WH-XXX-NN-S<n>`) are my choice; proposed for the blueprint ID table.

# Round 15 - On-demand demo episode (#233)

- `make demo-anomaly` (from the repo root; runs `python -m src.demo_anomaly` in `ml-services/anomaly-detection`) injects one anomaly episode on demand and measures how long the `iot.anomaly.detected` event takes to arrive. Where make is not installed, run `cd ml-services/anomaly-detection && python -m src.demo_anomaly`.
- The episode is 8 flagged readings 10 seconds apart plus one closing reading stamped 16 minutes after the last flag (sensor time), so the detector closes the episode at once. A real live episode closes only after the 15-minute quiet gap.
- "Episode start" = the moment the first anomalous reading is handed to Kafka. The script prints the time until the event for that episode arrives, and exits non-zero above 5 seconds.
- The consumer builds the SHAP explainer at startup (`warm_up`), so the first event is not delayed.
- Each sensor can be used again only about 17 minutes after its previous demo episode, because the detector skips readings that are not later than the last one it saw. The script remembers this in `output/demo_state.json` and picks a free sensor; `--sensor` overrides it.
- Requires the shared stack up, the topics `iot.sensor.reading` and `iot.anomaly.detected` created, and `anomaly-detector` running (log shows `consumer ready`). Kafka host address: `localhost:29092`.
- Measured delivery time, 5 runs on 5 different sensors: 0.81, 0.72, 0.73, 0.75 and 0.66 seconds after episode start (all within the 5-second target). About 0.55 s of each is the Kafka publish of the 9 readings.

# Round 15 - Sales anomaly detection (#326)

Flags unusual spikes and drops in daily sales, per product and warehouse. Run: `python -m src.sales_anomaly --input <sales.csv> --output output/sales_anomalies.csv`. Input columns: `sale_date` or `date` (format YYYY-MM-DD), `sku_id` or `product_code`, `warehouse_id`, `warehouse_code` or `warehouse` (canonical columns first, so staging rows that carry both a client code and a canonical ID use the canonical one), `quantity_sold` (extra columns such as `unit_price` are ignored). The file is read as text, so product codes keep their leading zeros. Rows for the same day are summed. A missing day counts as 0 sales only when the warehouse reported other products that day; a day the whole warehouse is missing is a feed gap and is left unscored (`--no-fill-zero` leaves all missing days unscored). A warehouse day counts as reported when at least one row arrived; a partly loaded export makes the missing products look like drops, so load complete days only. A product that stops selling while the rest of its warehouse keeps reporting gets zero days and is flagged as a drop. Rows with an invalid date, an invalid or infinite quantity, a blank product or warehouse, or a negative quantity (returns) are dropped with a warning. The seed file lists every day for every series (2,190,000 rows = 3,000 series x 730 days), so the zero-fill rule does not change seed results.

**Method and why.** Seasonal-naive baseline plus a robust z-score. The expected value for a day is the median of the same weekday over the previous 8 weeks, so weekly seasonality is handled without a fitted model. Daily sales are over-dispersed (variance = mu + mu^2 / k, with k = 8 as in the seed, `data-platform/seed/demand.py:45`), so the scale is `max(1.4826 x MAD, sqrt(rate + rate^2 / 8), 1)`, where `rate = max(expected, mean of the 8 lagged values, 1)`. MAD is robust to earlier anomalies, the dispersion term reflects real day-to-day noise, and the mean keeps the scale honest for slow sellers whose median is 0. It needs no training, works per series, and every flag can be explained with two numbers (expected value and score). An Isolation Forest was not used because per-series seasonality and the "no future data" rule are simpler to guarantee with this method.

**No future data.** A day's score uses only values from strictly earlier days (`t-7 ... t-56`). A test changes all later values and checks that earlier scores do not move.

**Skips.** A series with fewer than 56 days of data (8 weeks, counting days that have sales rows, not the date span) is skipped with a log line (`Skipping <product> / <warehouse>: N days of data, need at least 56`) and never flagged. The first 28 days of a series are not scored (fewer than 4 same-weekday values of history).

**Anomaly and severity.** Spikes and drops use separate rules, both in one tested function (`classify`). Under over-dispersed sales a fall to 0 is only about sqrt(8) = 2.8 scale units, so no z threshold can catch drops without flooding spikes; drops are therefore judged by share of the expected value. All thresholds are in `src/config.py`. `classify` refuses a `z_spike` that is not below the medium and high bands (7 and 10), because no spike would ever be low.

| Direction | Rule | Low | Medium | High |
|---|---|---|---|---|
| Spike | z score | >= 5.0 | >= 7 | >= 10 |
| Drop (only when expected >= 15) | share of expected | <= 20% | <= 10% | <= 5% |

**One incident, one event.** The rule has no memory, so a product that stops selling is flagged every day for about 5 weeks, and a 3-day promotion gives 3 rows. `run_start` is true on the first day of each incident. A flagged day continues the incident when it has the same direction as the last flagged day and comes at most 7 days after it (`RUN_GAP_DAYS`), so a feed-gap day or a weekday under the drop minimum inside one incident does not start a new one. Downstream jobs (#327) should publish only `run_start` rows. Each flagged row also has a `reason`, for example `sold 0 vs expected 50 (0% of the same weekday median of the last 8 weeks)`; the number of weeks is the history actually available for that day.

**Calibration.** `Z_SPIKE = 5.0` is set so that spike and drop false alarms together stay within 2 per 1000 scored days on the clean seed (no planted anomalies, so there are no labels to overfit to). To regenerate it when client data arrives:

```
python -m seed.generate
python -m src.calibrate_sales_anomaly <seed out>/sales_daily.csv
```

On the current seed this prints `drop false alarms per 1000: 0.49` and `Z_SPIKE = 5.0 (quantile 4.907)`. The printed threshold is rounded up, never down, because a lower threshold flags more than the budget; the raw quantile is shown next to it. The script needs at least 90 days of clean data (three months) and stops with a message on a shorter file. It also stops if drop false alarms alone exceed the budget (review `DROP_LOW` and `DROP_MIN_EXPECTED`), or if the result is not below `SPIKE_MEDIUM` (raise `SPIKE_MEDIUM` and `SPIKE_HIGH` first). It does not change `Z_SPIKE` for the running process; `detect` takes a `z_spike` argument for this. The eval data uses different seeds.

**Evaluation** (`python -m src.sales_anomaly_eval`, synthetic data only: 40 series x 365 days with weekday pattern, trend, gamma day-level noise (shape 8) and Poisson noise, 25% slow sellers (0.5 to 3 units a day); 6 injected spikes (x2.5 to x4) or drops (x0 to x0.3) per series, at least 14 days apart; precision and recall from `eval_framework.precision_recall`, day level, scored days only). The realistic run is the default; the Poisson run (`dispersion=None, slow_share=0.0`) is the old generator, kept for comparison.

| Measure | Before fixes | After fixes |
|---|---|---|
| Seed false alarms per 1000 days (in-sample, see note) | 21.3 (44,846 flags) | 1.85 (3,898 flags) |
| Realistic eval: precision / recall | 0.18 / 0.47 | 0.82 / 0.55 |
| Realistic eval: spike / drop recall | 0.82 / 0.13 | 0.60 / 0.49 |
| Realistic eval: clean false alarms per 1000 | 40.2 | 1.71 |
| Poisson eval: precision / recall | 0.92 / 0.93 | 1.00 / 0.74 |

Recall goes down, and that is the honest number: under real noise a x2.5 one-day spike on a 50-unit item is often inside normal variation.

The seed's 1.85 per 1000 is in-sample: `Z_SPIKE` was calibrated on that same seed to a budget of 2 per 1000, so it stays within the budget by construction. The out-of-sample figure is the eval's 1.71 per 1000 on clean series with a different seed.

These numbers come from synthetic data with the same noise model the detector assumes (gamma shape 8) and one-day events only. Not covered: multi-day promotions under about x3, sustained level drops (the baseline adapts within a few weeks), slow-seller spikes under 6 units, and client data whose noise differs from the seed. Rerun the calibration script on the first three clean months of client data.

Realistic run in detail: precision 0.8188, recall 0.5458, F1 0.6550; spikes found 71 of 118, drops found 60 of 122; flagged by severity low 90, medium 39, high 31; clean series 23 flagged days of 13,480 scored. Poisson run: precision 1.00, recall 0.7417, F1 0.8517; spikes found 76 of 105, drops found 102 of 135; no false alarms on 13,480 clean days.

**Runtime.** Full seed after the fixes, on my machine:

| Item | Value |
|---|---|
| Rows | 2,190,000 |
| Series | 3,000 |
| Runtime | about 9.9 seconds |
| Days scored | 2,106,000 |
| Flags | 3,898 |
| Flags per 1000 days | 1.85 |
| Incidents (run starts) | 3,820 |
| Spikes (low / medium / high) | 2,619 / 247 / 5 (2,871 total) |
| Drops (low / medium / high) | 911 / 90 / 26 (1,027 total) |

**Limits.** Under realistic noise the detector is conservative: it keeps false alarms near 2 per 1000 days and accepts that moderate one-day spikes are missed. Drops are only called when the expected value is at least 15 units, so slow sellers get no drop flags. Injected events stay in later baselines, which can hide a second event soon after the first. The thresholds are design values calibrated on the seed; real client data may need `src.calibrate_sales_anomaly` re-run. Publishing events and the batch job are #327.

# Round 15 - Sales anomaly events and batch job (#327)

Sales anomalies are published as `anomaly.sales.detected` events, with the same envelope as every other platform event. Contract: `contracts/events/anomaly.sales.detected.v1.json`, example: `contracts/events/examples/anomaly.sales.detected.v1.json`. Topic = event type, producer `anomaly-detection-service`, partition key `sku_id|warehouse_id` so one product at one warehouse stays in order.

| Payload field | Meaning |
|---|---|
| `sku_id`, `warehouse_id` | Canonical ids (`SKU-000123`, `WH-BLR-01`) |
| `date` | Sales day (YYYY-MM-DD); the first day of the incident |
| `expected_quantity` | Median of the same weekday over the previous 8 weeks |
| `actual_quantity` | Units sold that day (0 for a product that stopped selling) |
| `score` | Robust z-score, positive for a spike, negative for a drop |
| `severity` | `high`, `medium` or `low` (the #326 rule) |

**One event per incident.** The job publishes only `run_start` rows (see "One incident, one event" above), so a product that stops selling gives one event, not one a day for five weeks. Severity is the one on the first day of the incident; if the incident gets worse later, no second event is sent.

**Running it.** From any folder (the ledger path does not depend on the working directory):

```
python -m src.sales_anomaly_batch --input <staging sales file or folder> --last-days 7
python -m src.sales_anomaly_batch --input <sales.csv> --dry-run
python -m src.sales_anomaly_batch --input <sales.csv> --no-kafka --events-log output/sales_events.jsonl --last-days 7
```

`--input` is one CSV or a folder of CSVs (the staging sales files, canonical columns `date`, `sku_id`, `warehouse_id`, `quantity_sold`). It expects one row per day, product and warehouse; if files in a folder overlap, the same day is summed twice. Kafka comes from `KAFKA_BOOTSTRAP_SERVERS` (default `localhost:9092`); the topic is always the event type. `--dry-run` publishes and records nothing and only prints the counts. `--no-kafka --events-log <file>` writes the events to a JSON-lines file instead. The job prints one line: incidents found, published, already published, older than `--last-days`, and rows skipped for non-canonical ids.

**First run.** A first run over a long history would publish every past incident as a live alert (3,820 on the 2-year seed). So when the ledger is empty the job refuses to run unless you choose: `--last-days N` publishes only the incidents in the last N days of the data and records the older ones as skipped, so a later run never publishes them; `--publish-all` sends the whole history on purpose. After that, runs need no flag.

**Running it twice.** Every anomaly (`sku_id|warehouse_id|date`) is written to a ledger, `output/sales_anomaly_published.jsonl` in the service folder (`--ledger` changes the path; the folder is gitignored). A run skips anything in it, so a second run over the same data publishes nothing. On the synthetic seed (3,820 incidents), the first run with `--last-days 7` published 68 and recorded the other 3,752 as skipped; the second run published 0 (`already published: 68`). Before an event is delivered, the job writes a `pending` ledger line with its `event_id`; after delivery it writes the confirmed line. If the job dies in between, the next run sends the same anomaly again with the same `event_id`, so consumers de-duplicate on `event_id` like on every other topic. If delivery fails, the job stops and the events not yet delivered are sent on the next run. Delete the ledger only if you want every incident treated as new.

**Kafka.** The producer is idempotent. A message that is only slow is flushed again rather than queued twice; it is sent again only after the broker reported an error, and the job stops after 3 attempts.

**Not published.** Rows whose product or warehouse is not a canonical id (for example client codes such as `PRD-10482` or `HYD-01`) are counted in the output line and never published, because the contract only allows canonical ids.

The gateway BFF does not read this topic yet (`KAFKA_TOPICS` in `services/api-gateway/app/core/config.py`), and an event type it does not know about shows as `info` until it is mapped (#320).

# Round 15 - MLflow tracking and data drift (#366)

Every sales anomaly run is logged to MLflow, and the batch job checks whether the latest load looks different from the data the thresholds were set up on.

## Tracking

`MLFLOW_TRACKING_URI` must be set (for the compose server: `http://localhost:5000`); it is never hard-coded. If it is not set, nothing is logged and a warning says so. MLflow errors are turned into warnings and never stop a run.

When the MLflow server stores artifacts in MinIO (as the compose server does), also set `MLFLOW_S3_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`; see `.env.example`. A failed artifact upload only logs a warning and sets the tag `artifact_upload=failed`.

Each run (the evaluation, and every batch run except `--dry-run`) logs, in the experiment `anomaly-detection-r15-sales`:

- parameters: every threshold in `src/config.py`, the drift settings, and the run's own settings (input, seeds, window)
- data date range: `data_start`, `data_end`, `data_days`
- metrics: `anomalies_high`, `anomalies_medium`, `anomalies_low`, `anomalies_total`; precision and recall on the injected anomalies (evaluation); the drift numbers (batch)
- artifact: the Evidently report `drift_report.html` (batch)

## Running against the compose stack

From the repo root, with a `.env` made from `.env.example`:

    docker compose --env-file .env -f infra/docker-compose.yml up -d mlflow
    docker compose --env-file .env -f infra/docker-compose.yml up minio-init-models

`up -d mlflow` starts MLflow with PostgreSQL and MinIO. `minio-init-models` is a one-shot service that creates the `ml-models` bucket; MLflow stores artifacts there, and without it uploads fail with `NoSuchBucket`. The first MLflow start installs its packages and takes a few minutes. Then set the variables from `.env.example` in your shell and run the commands below.

## Model registry

    python -m src.sales_anomaly_eval --register

registers the thresholds in force (and a copy of the code) as a new version of `sales-anomaly-detector`. Versions carry a `config_hash` tag, a fingerprint of the thresholds and the detector code, so the same thresholds with the same code never get a second version, and a change to either does. If `--register` cannot register (MLflow unreachable, no URI, no artifact access) it prints `REGISTRATION FAILED` and exits with code 1.

The batch job tags each run with the registered version and logs its precision and recall (`setup_precision`, `setup_recall`). If the thresholds in force are not registered, the run is tagged `not registered` and a warning is logged; if MLflow cannot be reached for the lookup, it is tagged `lookup failed`.

## Data drift

    python -m src.sales_anomaly_batch --input <sales.csv> --reference <setup window sales.csv> --last-days 7

`--reference` is the setup window: the clean sales file the thresholds were calibrated on. It is compared with the latest `DRIFT_LATEST_DAYS` (28) days of `--input` on two columns: the quantity distribution and the share of zero-sales days. A column drifts when its drift score passes `DRIFT_NUM_THRESHOLD` / `DRIFT_CAT_THRESHOLD` (0.1). The comparison uses fixed distance measures (Wasserstein for quantity, Jensen-Shannon for zero-sales days), so a higher threshold always means fewer alerts, whatever the file size. If the share of drifted columns reaches `DRIFT_ALERT_SHARE` (0.5, so either column), the job logs `DATA DRIFT: ...` as a warning and sets the MLflow tag `drift_alert=true`. The job still runs and publishes events. The summary line ends with `drift: ok`, `drift: ALERT` or `drift: not checked`.

All drift settings are in `src/config.py`. The tests use synthetic data only and a mocked MLflow, plus one round trip (register, load back, predict) against a local sqlite store.

## Limits

- The setup window is a file passed with `--reference`; it is not stored anywhere yet.
- MLflow waits are capped (1 retry, 10 s timeout) so an outage does not hold a run up; set `MLFLOW_HTTP_REQUEST_MAX_RETRIES` / `MLFLOW_HTTP_REQUEST_TIMEOUT` to change that.
- A failed publish is not logged to MLflow, series under 56 days are not covered by drift, and the setup window is one file compared with the latest 28 days, so strong seasonality can raise false alerts.
- Evidently is needed for the drift check (`evidently==0.7.23` in `requirements.txt`).

# Round 15 - Stock shrinkage check (#367)

Flags stock that disappears without a sale (damage, loss, wrong counts), using the three files the client already sends: `inventory_snapshot.csv`, `sales_history.csv` and `purchase_order_history.csv`.

**Incidents (#501):** the flags can also be grouped into incidents (`--incidents`, `--windows`); see "Round 16 - Stock shrinkage in the incident pipeline (#501)" below.

## The rule

For each product and warehouse, between two inventory snapshots (start and end):

    received  = quantity_ordered of purchase orders with po_status Received and received_date after the start day, up to and including the end day
    sold      = quantity_sold on the same days
    expected  = start on-hand + received - sold
    gap       = expected - actual on-hand      (the unexplained drop)
    gap_pct   = gap / expected

A pair is flagged when `gap >= SHRINK_MIN_UNITS` (10) **and** `gap_pct >= SHRINK_MIN_PCT` (5%). Severity needs both the units and the share of its level:

| Severity | Gap (units) | Gap (% of expected on-hand) |
|----------|-------------|-----------------------------|
| high     | at least 50 | at least 20%                |
| medium   | at least 25 | at least 10%                |
| low      | at least 10 | at least 5%                 |

All six numbers are in `src/config.py` (`SHRINK_*`). They are design values: there is no labelled loss data yet, so they are not calibrated.

Assumptions: a snapshot is taken at the end of its day, so the start day's own sales and receipts are already in the start count. The client file has no received quantity, so a received order counts as its `quantity_ordered`. A pair with no purchase order in the window has received 0. A drop that is a share of the *expected* on-hand cannot pass 100%.

## Each flag shows its numbers

`product_code`, `warehouse_code`, `start_date`, `end_date`, `start_on_hand`, `received`, `sold`, `expected`, `actual`, `gap`, `gap_pct`, `severity`. Client codes are kept; canonical ids are assigned at ingestion (#325).

## Missing data is skipped, never guessed

A pair is skipped, and counted in the log and the summary line, when it has:

- `missing_start_snapshot` / `missing_end_snapshot`: no row at that date
- `duplicate_snapshot`: two rows for the pair at one date
- `invalid_on_hand`: a blank, negative or non-numeric on-hand
- `bad_sales_row` / `bad_po_row`: a sales row or a Received order for the pair in the window whose quantity is invalid (blank, negative or not a whole number)
- `no_sales_in_window`: no sales rows at all in the window (zero sales is not assumed)
- `negative_expected`: more was sold than was ever there (start on-hand + received - sold is below 0), which is a data problem

Rows with no product or warehouse code (in the inventory snapshots, or in the sales and purchase orders of the window) cannot be matched to a pair; they are counted as `unmatched rows`. Sales and Received purchase order rows with no valid date cannot be placed in any window; they are counted as `undated rows` and left out of every window, so one bad date never disables a pair. A pair that has more stock than expected is counted as `above expected` and is not flagged.

## Run it

From `ml-services/anomaly-detection`:

    python -m src.stock_shrinkage --inventory <inventory.csv> --sales <sales_history.csv> --purchase-orders <purchase_order_history.csv>

By default the window is the two latest snapshot dates in the inventory file; `--start` and `--end` set it (pass both or neither). A window date with no snapshot in the file is an error, not an empty run. The flags go to `output/stock_shrinkage_flags.csv` (`--out` changes it). The exit code is 0, or 2 when a file or column is wrong or there are fewer than two snapshot dates.

The client sample has one snapshot date only. `python -m src.stock_shrinkage_demo --samples <client_format folder> --out output/demo` builds a synthetic earlier snapshot, balanced for every pair except three planted losses (one high, one medium, one low), and writes `output/demo/inventory_two_snapshots.csv`.

Example on the synthetic sample (`inventory_two_snapshots.csv` from the demo, 14-day window):

    window: 2026-10-26 to 2026-11-09  checked: 49  flagged: 3 (high 1, medium 1, low 1)  above expected: 0  skipped: 202 (missing_start_snapshot 202)  unmatched rows: 0

The 202 skipped pairs have no start snapshot because the demo only builds one for pairs that have sales data (49 pairs); the 3 flags are the planted losses.

## MLflow

The run is logged like the sales anomaly runs (experiment `anomaly-detection-r15-sales`, run name `stock-shrinkage`, tag `run_kind=shrinkage`): the `SHRINK_*` thresholds and the file names as parameters; `data_start` / `data_end` as the two snapshot dates; the metrics `anomalies_high`, `anomalies_medium`, `anomalies_low`, `anomalies_total`, `pairs_checked`, `pairs_skipped`, `above_expected`, `unmatched_rows`, `undated_rows`, `units_unexplained` and one `skipped_<reason>` per reason; and the flags as the artifact `flags.csv`. `MLFLOW_TRACKING_URI` is read from the environment; without it nothing is logged. To log to the compose server, set the variables as in "Running against the compose stack" above. The run also carries the sales thresholds, because the tracking helper adds them to every run.

## Limits

- About 200 of the 251 inventory pairs in the client sample have no sales history, so on real data they are all skipped as `no_sales_in_window`.
- Files only: it reads the CSVs, not the database tables from #325 (that PR is still open).
- It compares two snapshots at a time; a series of snapshots is not scored.
- The thresholds are design values, not calibrated on real loss data.
- A late-arriving receipt or a return makes the gap look like a loss until the next snapshot.

# Round 16 - Festival-aware sales anomaly detection, v2 (#399)

v1 compares a day with the same weekday of the previous 8 weeks, so every normal festival spike (Diwali, Pongal, year-end) is flagged. v2 keeps that baseline and adds a yearly factor and a festival lift:

    expected(day) = weekday baseline x yearly factor x festival lift

**Method and why (not Prophet or STL).** A plain numpy/pandas model: the weekday baseline of v1 (festival days left out of it), a yearly factor from last year's movement, and a festival lift learned from earlier occurrences of the same festival. Prophet and STL both need a heavy dependency and a fit over the whole series, which makes "each day scored with data up to that day" easy to get wrong; this model adds no dependency except PyYAML, and every number in a flag's reason can be traced. Spikes and drops are classified exactly as in v1 (`classify()`), so thresholds and severities mean the same.

- **Weekly seasonality**: median of the same weekday over the previous 8 weeks, as in v1.
- **Yearly seasonality**: last year's level around the same date divided by last year's level one lookback earlier (9-week averages, clipped to 0.7 to 1.4). It needs a year of history and a series of at least `YEARLY_MIN_LEVEL` units a day; otherwise the factor is 1.
- **Festival lift**: sales on a festival day divided by the normal baseline, from earlier occurrences of the same festival at the same offset (median over occurrences, running median over 3 offsets so one earlier anomaly is not learned). A festival with no earlier occurrence uses the pooled lift of all finished windows; with none at all the lift is 1, which is v1 behaviour (so the first year of data still flags its festivals). Inside a window the scale also carries `LIFT_UNCERTAINTY`, because the lift is an estimate.
- **No future data**: the baseline uses days before the day, the yearly factor uses data a year old, a lift uses only festival windows that already ended. A test checks that scoring a series cut at day t gives the same rows as scoring the full series.
- **Limit**: a one-day festival peak is not learned as a festival (it looks like a one-day anomaly), so windows should cover the days around the date.

## Festival calendar

`config/festival_calendar.yaml`: one entry per festival and year (2024 to 2027), with `name`, `region`, `date`, `before` and `after` (days in the window). It has the Indian national festivals: Republic Day, Holi, Eid al-Fitr, Independence Day, Raksha Bandhan, Ganesh Chaturthi, Dussehra, Diwali and Christmas. Lunar dates are the usual national dates; check them against the business calendar each year.

To add regional festivals (Pongal, Onam, ...), copy `config/festival_calendar_regional_example.yaml`, edit it, and set `SALES_ANOMALY_EXTRA_CALENDARS=path1,path2`. The same festival and date listed twice keeps the wider window. A missing or malformed file is an error, never silently ignored.

## Choosing v1 or v2

`SALES_ANOMALY_DETECTOR_VERSION=v2` selects v2 (`DETECTOR_VERSION` in `src/config.py`; default `v1`). `python -m src.sales_anomaly_batch ...` then scores with v2. v1 stays available and unchanged. Output has the v1 columns plus `festival`, `festival_lift` and `lift_source` (`festival`, `pooled`, `none`); the Kafka event is unchanged (no contract change).

## MLflow

Each version logs its own run: the batch job logs `sales-anomaly-batch` (v1) or `sales-anomaly-batch-v2`, the evaluation logs `sales-anomaly-festival-eval-v1` and `-v2`. Every run has the tag and parameter `detector_version`; v2 runs also log the calendar summary and every v2 setting. The model registry holds the v1 setup only, so v2 batch runs are tagged `setup_model_version=not registered for v2`.

## v1 vs v2 on the synthetic festival set

    python -m src.sales_anomaly_festival_eval

Synthetic only (`src/sales_anomaly_festival_eval.py`, seed 9901): 40 series over 2024 to 2026 (2024 is history, 2025 and 2026 are scored) with weekday pattern, yearly swing, over-dispersed noise, slow sellers, and a lift in every festival window (peak on the festival date, fading to the window edges, different per festival and series). 320 real anomalies are injected (8 per series: spikes x3.5 to x6, drops to x0 to x0.15 of that day's expected sales), 3 per series inside festival windows and 5 outside. The magnitudes and seeds are fixed design values, set before the results were looked at. Both versions are scored on the same days. Output: `results/sales_anomaly_festival_eval.csv` (same columns as the other eval files, plus `version`).

| | precision | recall | recall inside windows | false alarms inside windows | false alarms outside windows |
|---|---|---|---|---|---|
| v1 | 0.657 | 0.744 | 0.742 | 80 (23.5 per 1000 days) | 44 (1.7 per 1000) |
| v2 | 0.751 | 0.744 | 0.742 | 26 (7.6 per 1000 days) | 53 (2.1 per 1000) |

v2 cuts false alarms inside festival windows by 68% and loses 0 recall points (the limit is 5). Over seeds 1, 2, 3 and 9901 the recall loss is at most 1.8 points and festival false alarms fall from 73 to 94 down to 20 to 30. Known cost: false alarms outside windows rise from 1.7 to 2.1 per 1000 days, because v1's baseline was inflated by earlier festival days, which hid some ordinary spikes. Both are close to the 2 per 1000 budget of v1.

Tests: `tests/test_sales_anomaly_v2.py` (festival spike not flagged, injected anomaly on a festival day still flagged, short series skipped, no future data, calendar, switch, MLflow run names) and `tests/test_sales_anomaly_festival_eval.py`.

# Round 16 - Stockout-driven vs demand-driven sales drops (#400)

A sales drop means one of two things: customers stopped buying, or there was nothing on the shelf. For each sales DROP anomaly the cause is set from the on-hand of the same product and warehouse, so planners fix the right problem. Spikes get no cause.

## The rule

The on-hand values come from the inventory snapshots, read with the same cleaning as the stock shrinkage check in `src/stock_shrinkage.py`. Both column formats load: the client format (`product_code`, `warehouse_code`) and the seed format (`sku_id`, `warehouse_id`). The window is the drop day and the `STOCKOUT_WINDOW_DAYS` days before it (default 1: the day before is the stock the day started with, the drop day is the stock it ended with, as a snapshot is end-of-day).

| cause | when |
|---|---|
| `stockout_driven` | the on-hand was at or below `STOCKOUT_ON_HAND_FLOOR` (default 0) on any snapshot day of the window |
| `demand_driven` | every day of the window has a snapshot, and all of them are above the floor: stock was available |
| `unknown` | some day of the window has no usable snapshot and none of the others was at the floor: nothing proves stock was there |

- A shelf empty at the start of the day counts as a stockout even if it was refilled by the end of it (the sales fell because the day started empty).
- Two identical rows for one day (a re-sent file) count once. Rows that disagree, or an invalid quantity, are not guessed: that day counts as missing.
- Product and warehouse codes in the inventory file must be the same codes as in the sales file.
- The floor and the window are in `src/config.py`, not in the code. The floor is in units, default 0 (the issue's "zero"). A shelf with 1 to 5 units left is **not** a stockout at floor 0 (see the evaluation); set `STOCKOUT_ON_HAND_FLOOR` to a small number if that matters for a client. A floor as a share of normal stock is a possible follow-up; it needs real data to set.
- Without `--inventory` no cause is set at all (the job behaves as before).

## Incidents

A run of drop days is one incident (as for the events). The incident gets one `incident_cause` over its days found so far: `stockout_driven` if any day was, `demand_driven` only if every day was, otherwise `unknown`. This is the cause sent on the event.

**Limit:** the daily batch publishes an incident the first time it sees it, usually on day D. A stockout that starts on D+1 cannot change an event that is already out, so it only shows in the results file (the `late_stockout_drops_results_file` row of the evaluation scores that file, not what a day-D run publishes). A backfill over D to D+3 sees the later stockout and publishes `stockout_driven` for the same incident, so the cause on an event depends on the run window; the contract description says so. If planners need it on the event, that is a follow-up for an update event.

## What is stored with each anomaly result

Every anomaly day has `cause` (that day's own cause, empty for spikes), `on_hand_min` (the lowest on-hand in the window) and `on_hand_used` (the values used, for example `2026-03-09=30;2026-03-10=0`). Drop days also have `incident_cause`; the results file has one row per anomaly day with `incident_start` marking the first day of each incident. They are in the scores frame (`src/sales_anomaly_cause.py`), in the file given with `--results-out` and in the command output below.

The `anomaly.sales.detected` event gets an optional `cause` field (`stockout_driven`, `demand_driven`, `unknown`); it is left out for spikes and when no inventory file is given. Only a field was added, so the event stays v1; `contracts/events/anomaly.sales.detected.v1.json` and its example are updated. The v1 schema does not allow extra fields, so a consumer that validates strictly must load the current schema; the api-gateway ignores unknown fields.

## Run it

    python -m src.sales_anomaly_cause --sales <sales.csv> --inventory <inventory_snapshot.csv>
    python -m src.sales_anomaly_batch --input <sales.csv> --inventory <inventory_snapshot.csv> --results-out output/sales_incidents.csv --last-days 7

The first writes the drops with their cause to `output/sales_anomaly_causes.csv` (`--out` changes it); the exit code is 2 when a file or column is wrong. The batch job with `--inventory` adds the cause to each event and logs `cause_stockout_driven`, `cause_demand_driven` and `cause_unknown` (the incidents published in that run, or that would be in a dry run, by cause; incidents outside `--last-days`, already published or skipped are not counted) to MLflow.

## Evaluation on planted stockouts

    python -m src.sales_anomaly_cause_eval

Synthetic only (seed 4242): 30 series over 420 days with a daily inventory snapshot, and 9 planted events per series, at least 21 days apart: 2 stockouts (on-hand 0 for 3 days), 2 demand drops (healthy stock), 1 drop with the snapshot rows missing, 1 spike, and three patterns the rule was not built around (below). 2% of all snapshot rows are also missing at random. Each event is checked on its first day; "correct" means what a planner would want. The run is logged to MLflow (`sales-anomaly-cause-eval`: seed, floor and window as parameters, the counts as metrics, the CSV as an artifact). Output: `results/sales_anomaly_cause_eval.csv`.

| planted event | planted | found by the sales detector | labelled correctly |
|---|---|---|---|
| stockout drops (on-hand 0) | 60 | 60 | **60** (all stockout_driven) |
| demand drops (healthy stock) | 60 | 60 | 57 (3 unknown: random missing snapshots) |
| drops with no snapshot | 30 | 30 | 30 (all unknown) |
| near empty (1 to 5 units) | 30 | 30 | **0** at floor 0 (all demand_driven); 30 at floor 5 |
| empty at the start of the day, full at the end | 30 | 30 | 29 (1 unknown) |
| demand drop, then stock 0 from the next day | 30 | 30 | 30 (the incident is stockout_driven) |
| spikes (check only) | 30 | 26 | 26 have no cause (a non-drop always has none; this checks the rule, it is not an accuracy) |

What this says: the rule is right on the patterns it was built for, and it does exactly what its floor says on a near-empty shelf: with the default floor 0 a nearly empty shelf is labelled demand_driven, so the floor is the setting to change (floor 5 labels all 30 correctly, and no demand drop has so little stock). On seeds 1, 2 and 3 every stockout drop the sales detector found was labelled correctly (60 of 60, 60 of 60 and 59 of 59). A planted drop the sales detector does not flag is not labelled (a sales detector miss, not a cause error).

Tests: `tests/test_sales_anomaly_cause.py` (zero stock gives stockout_driven, stock available gives demand_driven, missing snapshot gives unknown, spikes get no cause, the event and the contract, incidents, the batch job, the seed files) and `tests/test_sales_anomaly_cause_eval.py`.

# Round 16 - Anomaly incidents: grouping, cooldown and lifecycle (#401)

One problem that lasts five days used to be five alerts on a dashboard. The anomaly days of one product at one warehouse are now grouped into an **incident** that opens, updates and resolves, and one `anomaly.incident` event is published for each state change. `anomaly.sales.detected` is published exactly as before; nothing that consumes it changes.

## The rules

An incident is the anomaly days of one SKU, one warehouse and one type (`spike` or `drop`; a spike and a drop of the same product are two incidents). All numbers are in `src/config.py`:

| setting | default | meaning |
|---|---|---|
| `INCIDENT_MAX_GAP_DAYS` (N) | 3 | a day joins the open incident when it comes at most N days after the incident's last day (1 = only the next day) |
| `INCIDENT_RESOLVE_AFTER_DAYS` (M) | 7 | the incident is **resolved** when M days have passed since its last anomaly day with no new one (the last day of the data counts) |
| `INCIDENT_COOLDOWN_DAYS` (K) | 7 | after an incident resolves, no new one is opened for the same key for K days (counted from the day it resolved) unless the new anomaly has severity `high` |

| state | when |
|---|---|
| `open` | the first anomaly day |
| `updated` | a new day was added; the severity is the highest of the days, so a rise in severity always comes with a new day |
| `resolved` | M quiet days |

- M must be larger than N (checked at start-up). Keep it larger than N + 1 as well: a day just outside the gap then opens a second incident while the first is quiet but not resolved yet (both are open for a few days, the old one resolves on schedule). With M = N + 1 the same day would resolve the first incident and fall into its cooldown.
- **Cooldown and the days before resolving.** The cooldown starts when the incident resolves (`last_seen` + M), not at its last day. With the defaults (N = 3, M = 7, K = 7) a low-severity day 4 to 6 days after the last one is too far to join but the old incident is not resolved yet, so it opens a second incident straight away; a day 7 to 13 days after the last one is held by the cooldown; from day 14 on it opens a new incident. A recurrence that comes sooner is therefore announced and one that comes later is held. To make the whole period behave the same, set M = N + 1 (for example M = 4): the first incident then resolves at the first day outside the gap, and every later low-severity day is held for K days. A `high` severity day always opens a new incident.
- A day inside the cooldown is not stored; the run summary counts it (`held by cooldown`). The same days are held again on a re-run.
- A `resolved` incident keeps `last_seen` = its last anomaly day, not the day it resolved.
- These grouping numbers are separate from `RUN_GAP_DAYS` (7), which decides the first-day-only `anomaly.sales.detected` events and is not changed. One long run can therefore be one sales event and two incidents.

## One event per state change, and a re-run sends nothing

Each run compares what an event would say now (state, severity, last day, count) with the last event of that incident and writes a new one only when it differs. A run that covers several days sends the net change once: the first event of an incident that is still going says `open` even when it already has several days, and an incident that is already over is announced as `resolved`. Consumers keep the latest event per `incident_id` and treat an unknown id as new.

History is not rewritten: an anomaly day that is not newer than the last day of the key's latest incident is ignored. That is why running the same file again, or a longer file that still holds the old days, changes nothing.

Events are written in the same transaction as the incident state (status `pending`) and marked `published` after delivery. If the job dies in between, or Kafka is down, the next run sends the same event again with the **same `event_id`** (at-least-once; consumers de-duplicate on `event_id`). With `--last-days N`, incidents that were never announced and whose last day is older than the last N days are stored, but their event is recorded as `skipped` and never sent, as for `anomaly.sales.detected`. An incident that was announced always gets its later events (its resolve too), so a dashboard never keeps one open for ever.

The `incident_id` is `INC-` plus 12 hex characters of a hash of the SKU, warehouse, type and first day, so the same data always gives the same ids.

## Where it is stored

Postgres, schema `anomaly`, created by the Alembic migration in `alembic/versions/` (same pattern as `services/inventory/`). The JSONL ledger is still used for `anomaly.sales.detected` only; incidents do not use it.

| table | content |
|---|---|
| `anomaly.incidents` | one row per incident: id, key, state, severity, `first_seen`, `last_seen`, `anomaly_count`, `resolved_on` |
| `anomaly.incident_days` | the anomaly days of each incident (a day is counted once) |
| `anomaly.incident_events` | every event (full envelope), with status `pending`, `published` or `skipped` |
| `anomaly.alembic_version` | the migration version (inside the schema, so it never clashes with another service's) |

The connection comes from the environment: `ANOMALY_DATABASE_URL` (a fake value is in `.env.example`; use your own user and password, never commit them). Only one job at a time changes incident state (Postgres advisory lock).

## Contract

`contracts/events/anomaly.incident.v1.json` and its example: `incident_id`, `sku_id`, `warehouse_id`, `type`, `state`, `severity`, `first_seen`, `last_seen`, `anomaly_count`, in the standard envelope. Topic `anomaly.incident`, key `sku_id|warehouse_id`. New event, so nothing existing is changed.

## Run it

From `ml-services/anomaly-detection`, with `ANOMALY_DATABASE_URL` set:

    python -m alembic upgrade head
    python -m src.sales_anomaly_batch --input <sales.csv> --last-days 7 --incidents
    python -m src.sales_anomaly_batch --input <sales.csv> --last-days 7 --incidents --no-kafka --events-log output/sales_events.jsonl --incident-events-log output/incident_events.jsonl
    python -m src.sales_anomaly_batch --input <sales.csv> --incidents --dry-run

- Incident tracking is on only with `--incidents`; without it the batch job behaves exactly as before.
- Like the ledger, an empty incident table needs `--last-days N` (recommended) or `--publish-all` on the first run; otherwise the whole history would go out as live incident events.
- `--dry-run` rolls everything back and sends nothing; the run line says how many events it would send.
- The run line shows `incidents: <opened> opened, <updated> updated, <resolved> resolved, <n> held by cooldown, sent <n> events`; the same counts go to MLflow (`incidents_opened`, `incidents_updated`, `incidents_resolved`, `incident_suppressed_by_cooldown`, `incident_events_sent`).
- `python -m alembic downgrade base` removes the tables again.

## Tests

`tests/test_sales_incidents.py` (no database needed: the same tables run on SQLite files with an attached `anomaly` database): five consecutive days give one incident, a gap longer than N gives two, resolve after M quiet days, cooldown blocks a low-severity reopen (and not a high one), a re-run is idempotent, a failed delivery is re-sent with the same `event_id`, `--last-days` skips old incidents, the events validate against the contract, the batch and the command line.

`tests/test_sales_incidents_postgres.py` runs the Alembic migration on a real Postgres, checks that it matches the table definitions in the code (`alembic check`), that it can be undone, and the same scenarios. It is marked `integration` and skipped without a throwaway database:

    set ANOMALY_TEST_DATABASE_URL=postgresql+psycopg2://<user>:<password>@localhost:5432/<throwaway database>
    python -m pytest tests/test_sales_incidents_postgres.py -o addopts= -m integration

## Incidents never stop the sales events

Incident tracking runs before the `anomaly.sales.detected` events are sent, but it cannot stop them:

- Rows whose SKU or warehouse is not canonical (`SKU-...`, `WH-...`) are skipped by the incident tracker too, and counted (`skipped_ids` in the incident summary), exactly as for the sales events.
- If incident tracking fails (the database, Kafka or anything else), the error is logged with its traceback, the run line says `incidents: FAILED (<error class>); sales events not affected`, `summary["incident_error"]` holds the class name, and the sales events are sent as usual. Incident events that were already written stay `pending` and go out, with the same `event_id`, on the next run. The command still exits with 0 in that case; watch the log line.

## Not done / limits

- The anomaly CI workflow has no Postgres service, so the Postgres tests do not run there (they run locally); adding one is a change to the workflow, which belongs to its owner.
- Incident state is kept per key only for the latest incident; a day older than it is never added later (data that is corrected after the fact does not change past incidents).
- The cause of a drop (R16-K2) is on the `anomaly.sales.detected` event, not on the incident event.
- Dashboards and consumers do not show incidents yet; that is a separate issue for their owner.

# Round 16 - Shipment delay anomalies by carrier and lane (#453)

Catches a carrier or a route that suddenly gets slower than its own normal pattern, before it shows up as late stock. A slow carrier or lane becomes **one incident** (type `shipment_delay`) in the same incident system as the sales anomalies, not one alert a week.

## Input

Shipment history in the client format (`data-platform/etl/client_ingest/spec.yaml`, entity `shipment_history`), read the same way as the sales files: `--input` is one staging CSV or a folder of CSVs, read as text. Used columns: `carrier_name`, `origin_city`, `dispatch_date`, `planned_delivery_date`, `actual_delivery_date`, `shipment_id`, and the destination warehouse as `warehouse_id` (canonical, e.g. `WH-BOM-01`) or `destination_warehouse_code` (client code, e.g. `MUM-01`); staged rows carry both and the canonical one wins, as for the sales files. The detector does not change the client loader or the spec.

`--staging-db` reads the same rows from the client ingest database instead (`client_ingest_staging`, entity `shipment_history`): one `SELECT` in a read-only transaction, URL from `CLIENT_INGEST_DATABASE_URL`, nothing is ever written to staging (checked on a real Postgres: a write in that transaction is refused).

Left out and counted (each row once, for the first reason): `duplicates` (a `shipment_id` seen again; the last row wins), `missing_fields` (no carrier, origin or warehouse), `missing_actual` (no actual delivery date: still in transit), `bad_dates` (an invalid date, or delivered before it was dispatched). The run line and MLflow show all four.

## The method, and why

- **Delay** = actual minus planned delivery date in days, never below 0 (an early delivery is not a negative delay and must not cancel a late one).
- **Week** = Monday to Sunday of the *actual* delivery date: that is the day the delay becomes known.
- **Two kinds of series**: each **carrier** (all its lanes) and each **lane** (origin city to destination warehouse, all carriers). A carrier-wide slowdown can also show up on the lanes it runs on; those are separate incidents with their own keys.
- **Baseline** for a week = the shipments of the 8 weeks before it. Only earlier weeks are used, so a later week can never change an earlier answer (tested). Weeks already flagged for that carrier or lane are left out of the baseline, so a five-week slowdown does not turn into its own normal after two weeks; a permanent shift is flagged for a while and stops once the history in the baseline has caught up with the new level.
- **Flag** a week when its mean delay is at least `SHIPMENT_Z_LOW` (4) standard errors above the baseline mean **and** at least `SHIPMENT_MIN_EXCESS_DAYS` (1.5) days above it. The standard error is the spread of one shipment's delay in the baseline divided by the square root of this week's shipments, with the spread never below 1 day (`SHIPMENT_SD_FLOOR_DAYS`), so a very steady lane does not turn half a day into a huge score. Why a mean and a standard error: a week has only a handful of shipments, most on time and a few late, so the weekly mean is noisy and the score has to account for how many shipments it rests on; why also a minimum in days: a statistically clear change of a few hours is not something anyone acts on.
- **Skipped, never flagged**: a carrier or lane with fewer than `SHIPMENT_MIN_WEEKLY_SHIPMENTS` (5) delivered shipments in that week, and a week whose baseline has fewer than 4 weeks with shipments or fewer than 20 shipments. Both are counted (`skipped_low_volume`, `skipped_no_baseline`).
- **Severity** needs both the score and the extra days of its level:

| severity | score at least | extra days at least |
|---|---|---|
| high | 10 | 4 |
| medium | 6 | 2.5 |
| low | 4 | 1.5 |

Each flag carries its numbers: `baseline_delay_days`, `week_delay_days`, `shipments` (this week), `baseline_shipments`, `baseline_weeks`, `excess_days` and `score` (`--results-out` writes them to a CSV; MLflow gets the same CSV as an artifact).

All numbers are in `src/config.py` (`SHIPMENT_*`) and checked at start-up (`ShipmentSettings`).

## Incidents

The flagged weeks feed the existing incident grouping with `type = shipment_delay` (`src/sales_incidents.py`, same lifecycle: open, updated, resolved, cooldown, one event per state change, re-run sends nothing). An incident is the flagged weeks of one **carrier** (`scope = carrier`) or one **lane** (`scope = lane`, origin city and canonical destination warehouse). A flag is dated the Monday of its week, so the numbers are in days but mean whole weeks: `SHIPMENT_INCIDENT_MAX_GAP_DAYS` 14 (one quiet week in between still joins), `SHIPMENT_INCIDENT_RESOLVE_AFTER_DAYS` 21 (three quiet weeks), `SHIPMENT_INCIDENT_COOLDOWN_DAYS` 14. `--last-days N` counts days of data, so use 14 or more.

- A run only resolves incidents of its own family: a sales run never resolves a shipment incident and the other way round (tested).
- A lane whose warehouse is only a client code (no canonical `WH-...`) is still flagged and counted, but cannot be an incident; it is counted in `skipped_ids`, as for the sales incidents.
- **Tables**: migration `002_shipment_delay_incidents` makes `sku_id` and `warehouse_id` nullable, adds `carrier` and `origin_city`, lets `type` be `shipment_delay`, and adds a check so every row is complete for its type. Existing sales incidents are not changed. The downgrade deletes the shipment delay incidents (the old tables cannot hold them).
- **Contract**: `contracts/events/anomaly.incident.v1.json` gets the `type` value `shipment_delay` and the optional fields `scope`, `carrier` and `origin_city` (new fields only; sales incidents are unchanged). `sku_id` and `warehouse_id` move from the plain `required` list to a conditional one: they are still required for every `spike` or `drop` incident, and a `shipment_delay` incident requires `scope` and `carrier`, or `scope`, `origin_city` and `warehouse_id`. Partition key for shipment incidents: `carrier|<carrier>` or `lane|<origin city>|<warehouse>`.

## Run it

From `ml-services/anomaly-detection`:

    python -m src.shipment_delay_batch --input <staging shipment file or folder>
    python -m src.shipment_delay_batch --input <shipments.csv> --results-out output/shipment_delay_flags.csv
    python -m alembic upgrade head
    python -m src.shipment_delay_batch --input <shipments.csv> --incidents --last-days 14
    python -m src.shipment_delay_batch --input <shipments.csv> --incidents --no-kafka --incident-events-log output/incident_events.jsonl --last-days 14
    python -m src.shipment_delay_batch --staging-db --incidents --dry-run

The run line shows the shipments used and left out (with the reason), the weeks scored, the weeks skipped, the flags by severity, and with `--incidents` the incident counts. Without `--incidents` nothing is stored or published.

## MLflow

Every run is logged when `MLFLOW_TRACKING_URI` is set, to the experiment `anomaly-detection-r16-shipment-delay` (run `shipment-delay-batch`; the evaluation logs `shipment-delay-eval`): the thresholds as parameters, the data range, the rows read, used and left out (by reason), weeks scored and skipped, flags by scope and by severity (`anomalies_high/medium/low/total`), the incident counts, and the flags CSV. An MLflow problem is a warning and never stops the job.

## Evaluation on synthetic data with planted slowdowns

`python -m src.shipment_delay_eval` (synthetic only; `--calibrate` runs clean data). The generator makes 6 carriers, 4 origin cities, 5 warehouses and 40 weeks of shipments in the client format; every carrier and lane has its own normal pattern (most shipments on time, some late by a few days). Each seed plants 6 slowdowns, each on a carrier or on a lane, for 2 to 5 weeks, adding 1 to 6 days to every shipment of it, starting after the detector has had 14 weeks to learn the pattern. Only carriers and lanes busy enough to be scored are planted (the others are skipped by design and cannot be caught). *Caught* = a planted slowdown with a flag of the same carrier or lane in its weeks; a *false alarm* = a flag on a week where fewer than 20% of the shipments were slowed (a carrier slowdown also slows the lanes it runs on, and flags on those are real).

The thresholds were chosen on clean data (calibration seeds 11 to 15) for a false-alarm budget of about 2 per 1000 scored weeks, and then evaluated on different seeds (101 to 105), so the numbers below are not fitted to them:

| data | seeds | planted | caught | false alarms | scored weeks | false alarms per 1000 |
|---|---|---|---|---|---|---|
| clean, nothing planted (calibration) | 11-15 | 0 | | 4 | 3,499 | 1.14 |
| planted slowdowns (evaluation) | 101-105 | 30 | **28** (recall 0.933) | **2** | 3,334 | 0.60 |

On the evaluation seeds the first flag came 0.07 weeks after the start of a slowdown on average (almost always in its first week), and the 5 seeds flagged 146 carrier-weeks and lane-weeks (34 high, 49 medium, 63 low). The two misses are both slowdowns of **1 extra day**, below the 1.5 days a week must exceed its baseline by. Tuning on seeds 21 to 25 gave the same picture: lowering the minimum to 1 day catches them but doubles the false alarms on clean data, so the 1.5 days stay as the stated limit.

The synthetic client sample (`data-platform/etl/client_ingest/samples/client_format/shipment_history.csv`, copied to `tests/fixtures/`) has 353 shipments over a year: 12 have no actual delivery date and 1 has a bad date; its carriers and lanes are all below 5 shipments a week, so every week is skipped and nothing is flagged, as intended.

## Tests

`tests/test_shipment_delay.py`: a steady lane is not flagged; a planted slowdown is flagged (carrier and lane) with its numbers; low-volume series and weeks without history are skipped and counted; rows without an actual delivery date are excluded and counted (and the other bad rows, once each); only past data is used (a later mess does not change earlier weeks); flagged weeks are left out of the baseline; severity needs the score and the days; the staging reader only reads; five slow weeks are one incident per carrier and per lane, with the lifecycle open, updated, resolved, the gap, the cooldown (low held, high opened), and a re-run that changes and sends nothing; sales and shipment runs do not resolve each other; real events match `contracts/events/anomaly.incident.v1.json`; the job, its MLflow logging and the evaluation. `tests/test_sales_incidents_postgres.py` also runs migration 002 on a real Postgres (up, down, the completeness check, a slow carrier end to end).

## Not done / limits

- Two incidents for one problem are possible: a carrier that is slow on every lane gives a carrier incident and, where the lanes are busy enough, lane incidents too. They are separate on purpose (different owners: carrier contract vs route); a consumer can join them on the carrier.
- A week with fewer than 5 shipments is skipped, so a small carrier or lane can be slow without a flag; lower `SHIPMENT_MIN_WEEKLY_SHIPMENTS` to include them at the price of noisier scores.
- The last week of the data can be partial; the volume minimum is what protects it.
- Thresholds are calibrated on synthetic data only; there is no labelled real delay history yet.
- The anomaly CI workflow has no Postgres service (issue #452), so the Postgres tests run locally only.
- No dashboard or consumer shows `shipment_delay` incidents yet; that is for their owners.

# Round 16 - Anomaly and incident query API (#454)

Live events only show what is new. These endpoints let the dashboard and other services look back at the anomaly and incident history. They are read-only, served by the same FastAPI app (`app.py`, `uvicorn app:app`), with the routes in `src/query_routes.py` and the logic in `src/incident_queries.py`. Contract: `contracts/openapi/anomaly-detection.yaml` (an example for every endpoint and every error).

## Endpoints

| endpoint | what it returns |
|---|---|
| `GET /api/v1/anomalies` | the stored anomaly days, **newest first** (by day, then incident id) |
| `GET /api/v1/incidents` | the incidents, **open ones first** |
| `GET /api/v1/incidents/{incident_id}` | one incident with its anomaly days, newest first; `404` when there is no such incident |

Filters (all optional, combined with AND):

| endpoint | filters |
|---|---|
| `/api/v1/anomalies` | `type` (`spike`, `drop`, `shipment_delay`, `systemic`), `sku_id`, `warehouse_id`, `severity`, `date_from`, `date_to` (both inclusive, `YYYY-MM-DD`), and since R16-K6 `category` and `systemic_incident_id` |
| `/api/v1/incidents` | `state` (`open`, `updated`, `resolved`), `type`, `severity`, `sku_id`, `warehouse_id`, and since R16-K6 `category` |

Both lists are paginated with `limit` (1 to 500, default 50) and `offset` (default 0), and answer `{"items": [...], "total": n, "limit": n, "offset": n}`; `total` is the number of matches before pagination.

- **What an anomaly is here**: one stored anomaly day of an incident (for a shipment delay, the Monday of the flagged week). `type`, `sku_id` and `warehouse_id` are those of its incident; `severity` is the severity of that day, which can be lower than the incident's. A sales day the incident rules held back (cooldown) or could not use (an id that is not `SKU-...` / `WH-...`) is not stored, so it is not listed.
- **Open first**: incidents that are not resolved yet (`open` and `updated`) come before resolved ones; inside each group the incident seen last comes first. `state=open` gives only the ones still in the first day, `state=updated` the ones that have grown; there is no filter for "both", ask without `state` and read the order.
- **Shipment delays** have `scope` `carrier` (with `carrier`) or `lane` (with `origin_city` and `warehouse_id`) and no `sku_id`; for a spike or drop `scope`, `carrier` and `origin_city` are `null`. A `sku_id` filter never returns a shipment delay.
- **Errors**: `{"detail": ...}` like the Platform service. `422` for a value that is not valid (unknown `type`, a `sku_id` that is not `SKU-` and six digits, a bad date, `date_from` after `date_to`, `limit` out of range), `404` for an unknown incident (an id that cannot exist, such as `nonsense`, is also `404`), `503` when the history database is not available (no details in the answer).

## The service API key

Every new endpoint needs `X-API-Key: <service key>` (header only, never in the URL), the Platform pattern in `docs/architecture/service-api-keys.md`: this service asks Platform (`POST /api/v1/auth/service-verify`, `PLATFORM_SERVICE_URL`) who the key belongs to.

| case | answer |
|---|---|
| no key (or an empty one or one that cannot be a key) | `401`, Platform is not asked |
| a key Platform rejects (wrong, revoked, expired) | `401` |
| a valid key of a service that may not read the history | `403` |
| Platform down, slow or answering badly | `503` (fails closed, never open) |

The services that may read are `ANOMALY_API_ALLOWED_SERVICES` (default `gateway-bff,inventory,supplier-portal`). The key is never logged or put in an answer. `GET /health` and every existing route (`/detect`, `/stream/...`) are not changed and still need no key.

## Reading never blocks or slows the batch jobs

- **Own connections**: the API reads through its own engine and a small pool of its own (3 connections, 2 more when busy), never the batch job's. Set `ANOMALY_API_DATABASE_URL` to give it a read-only user or a replica; when it is not set the API uses `ANOMALY_DATABASE_URL`.
- **No locks**: every read is one read-only snapshot transaction (`REPEATABLE READ, READ ONLY`): no row locks, no `FOR UPDATE`, never the advisory lock the jobs take, and the page and its `total` come from the same snapshot. Postgres lets a writer commit while a reader is open and a reader never waits for a running job (it sees the last committed state).
- **Never long**: a statement over 5 seconds is stopped (`statement_timeout`) and a read waits at most 0.5 seconds for a lock (`lock_timeout`); the answer is then `503`.
- Checked on a real Postgres (`tests/test_query_api_postgres.py`): a whole job runs while a read is open and finishes at once; a job holding the advisory lock with uncommitted changes does not delay a read (which does not see them); four threads reading in a loop while six jobs run all get `200`; a write inside a read is refused; a slow read is cancelled.

## Run it

    uvicorn app:app --port 8010
    curl -H "X-API-Key: $GATEWAY_BFF_SERVICE_API_KEY" "http://localhost:8010/api/v1/incidents?state=open&limit=10"
    curl -H "X-API-Key: $GATEWAY_BFF_SERVICE_API_KEY" "http://localhost:8010/api/v1/anomalies?sku_id=SKU-000123&date_from=2026-11-01"
    curl -H "X-API-Key: $GATEWAY_BFF_SERVICE_API_KEY" "http://localhost:8010/api/v1/incidents/INC-3fa91c07d2b4"

It needs the incident tables (`python -m alembic upgrade head`), `ANOMALY_DATABASE_URL` and a running Platform service. Settings are in `.env.example` (`PLATFORM_SERVICE_URL`, `ANOMALY_API_ALLOWED_SERVICES`, `ANOMALY_API_DATABASE_URL`) and `src/config.py` (`QUERY_API_*`).

## Gateway

Routing `/api/v1/anomalies*` and `/api/v1/incidents*` to this service is owned by the gateway team (`SERVICE_ROUTES`); it is requested in a separate issue linked from #454. Until it is merged the API is reachable directly on this service's port.

## Tests

`tests/test_query_api.py` (no database server needed: SQLite files with an attached `anomaly` database, and a fake Platform): each filter of both lists, the order, pagination (complete pages, no overlap, past the end, defaults, bad limits), an incident with its anomalies, `404` for an unknown or impossible id, `422` for bad values, the key (missing `401` without asking Platform, wrong or revoked `401`, other service `403`, Platform down `503`, the key not logged), `/health` and the existing routes still open, and the contract (parameters match the code, every example matches its schema, real answers match the contract). `tests/test_query_api_postgres.py` is the real-Postgres part (marked `integration`; set `ANOMALY_TEST_DATABASE_URL`).

## Not done / limits

- Reading is capped by `limit` (500) and `offset`; a very deep `offset` on a large history gets slower (keyset paging can be added later without changing the filters).
- Only anomaly days that became part of an incident are in the history; sales days held back or skipped by the incident rules are not stored anywhere.
- The history is not filtered by carrier or origin city yet (a shipment incident is found by `type=shipment_delay`); adding those filters later is additive.
- The gateway does not route these paths yet (separate issue).

# Round 16 - Systemic vs local anomalies (#492)

When many SKUs of one warehouse or category move together on the same day, the cause is usually one thing: a warehouse outage, a holiday nobody configured, a missing or broken data feed. After the SKU-level detection, a **second pass** (`src/systemic_anomaly.py`) looks at every warehouse, and at every category when a product file is given, day by day. It raises **one systemic anomaly** for the group instead of hundreds of SKU alerts, and says whether it looks like a business event or a data problem.

```
python -m src.sales_anomaly_batch --input <sales.csv> --last-days 7 --incidents --categories <products.csv>
```

`--categories` is a CSV with a product column (`sku_id`, `product_code` or `sku`: the one the sales file uses) and a `category` column; the client `product_master.csv` works as it is. Without it only warehouses are looked at. `--no-systemic` turns the pass off, `--systemic-out <csv>` writes every systemic anomaly found.

## The rules

All numbers are in `src/config.py` (`SYSTEMIC_*`).

1. **When is a group systemic?** For a group (warehouse or category), a day and a direction (spike or drop): *eligible* SKUs are those scored that day (for a drop also expected at least `DROP_MIN_EXPECTED`, the SKUs that can be flagged as a drop at all), *flagged* are the eligible ones the SKU-level detector flagged in that direction. The group is systemic when at least `SYSTEMIC_MIN_SKUS` (10) are eligible, at least `SYSTEMIC_MIN_FLAGGED` (5) are flagged, and **flagged / eligible is at least `SYSTEMIC_SHARE_THRESHOLD` (0.3)**.
2. **data_issue or business_event?** The row count of the day for the group is **measured from the loaded input**, not from the flags, and compared with its same-weekday median of the previous 8 weeks (at least 4 of them, past days only; judged only when the group normally has `SYSTEMIC_ROWS_MIN_EXPECTED` (10) rows a day or more).
   - **data_issue**: no rows at all, or every quantity is 0, or at most `SYSTEMIC_ROWS_DROP_RATIO` (50%) of the expected rows.
   - **business_event**: anything else, that is sales are present and moved together.
3. **A feed problem is systemic by itself** (direction drop, data_issue), even when too few SKUs are flagged: a warehouse or category whose rows are far below normal or all 0. A day with no rows at all counts only when the group sends rows on a **later** day (a gap inside the file); a feed that is simply a day behind at the end of the data is not a gap, as for the SKU detector.
4. **Only the cause is raised.** A warehouse outage also moves a share of every category (and a category event a share of every warehouse). A systemic anomaly is dropped when at least `SYSTEMIC_EXPLAINED_SHARE` (80%) of its flagged SKUs are also flagged SKUs of a systemic anomaly of the other scope (same day, same direction) with the larger impact (a tie goes to the warehouse).
5. **Severity** from how much of the group moved (the larger of the flagged share and the share of rows missing): high from 80%, medium from 50%, else low.

Every systemic anomaly has a `reason` in words, for example `WH-BOM-01, 2026-11-16: 44 of 47 SKUs (94%) dropped; 60 rows vs about 60 expected; sales are present and moved together: a business event.` or `WH-DEL-01, 2026-10-03: no rows in the input (normally about 60); looks like a data problem.`

## What happens to the SKU anomalies it covers

A SKU anomaly day is **covered** by a systemic anomaly of its warehouse (or of its category), the same day and the same direction (when both cover it, the larger impact wins, a tie goes to the warehouse).

- It is **linked** to the systemic incident (`incident_days.systemic_incident_id`) and **stays stored and queryable**: `GET /api/v1/anomalies?systemic_incident_id=INC-...` returns exactly the SKU days a systemic incident covers.
- It is **not sent as a separate alert**: no `anomaly.sales.detected` event (the ledger records it as `suppressed`), and its SKU incident sends no `anomaly.incident` event for a covered day. A SKU incident is announced when it has a day that no systemic incident covers, and an incident that was announced is still told when it resolves.
- A covered day is never held back by the SKU cooldown (it sends no alert, so it is stored).
- **Suppression needs `--incidents`.** Without the incident tables nothing replaces those alerts, so none is suppressed; the pass only reports. If the systemic pass or its tracking fails, no alert is suppressed either: the SKU alerts go out as before.

## Incidents and events

Systemic anomalies feed the incident grouping as `type = systemic` (migration `003_systemic_incidents`; run `alembic upgrade head`): one incident per warehouse (or category) and direction, with the sales grouping numbers (gap 3 days, resolve after 7) and **no cooldown**, so a systemic day is never left without an incident. `classification` and `member_count` are those of the incident's latest day; every day keeps its own, with the reason.

The `anomaly.incident` event (contract still v1) only gets **optional** fields, and `type` / `scope` get new values (`systemic`; `warehouse`, `category`): `scope`, `warehouse_id` or `category`, `direction`, `classification`, `member_count`; no `sku_id`. Kafka key: `warehouse|<id>` or `category|<name>`. Two examples are in the schema (`examples`); the one example file (`contracts/events/examples/anomaly.incident.v1.json`) stays the SKU drop, because the contract check allows one example file per schema. `anomaly.sales.detected` is unchanged: the SKU alerts a systemic incident replaces are simply not sent. The query API (`/api/v1/incidents`, `/api/v1/anomalies`) lists systemic incidents with the same fields.

## Evaluation on synthetic data (`python -m src.systemic_anomaly_eval`)

Synthetic only: 60 SKUs x 4 warehouses x 365 days (weekday pattern, trend, over-dispersion, 20% slow sellers, five categories) with single-SKU anomalies on about half the series. Planted: a warehouse-wide drop (2 days, all SKUs of a warehouse at 0 to 20% of normal, rows present), a category-wide spike (2 days, a category in every warehouse at 2.5 to 4 times normal), a missing day (a warehouse sends no rows), a partial feed (rows for 20% of a warehouse's SKUs) and a day of zeros (all rows, quantity 0).

The threshold was chosen on calibration seeds 21 to 23, then run on evaluation seeds 201 to 205 that were not used for anything:

- On files **without** a systemic event the largest flagged share of any warehouse or category on any day is 0.043; the weakest planted event (a category spike: the SKU detector needs z >= 5, so many SKUs that really moved are not flagged) is 0.48. 0.3 sits between them. (At 0.5 the category spike was missed on one calibration seed.)
- Without rule 4 a warehouse outage also raised one category incident per category (each category had 25% of its SKUs flagged, all in the one warehouse); with it, none.

| planted event | found | classified | SKU anomaly days covered | SKU alerts suppressed (5 files) |
|---|---|---|---|---|
| warehouse-wide drop | 5/5 | business_event 5/5 | 410 of 410 | 233 |
| category-wide spike | 5/5 | business_event 5/5 | 246 of 246 | 186 |
| missing day of data | 5/5 | data_issue 5/5 | 0 (no rows, nothing to flag) | 0 |
| partial feed | 5/5 | data_issue 5/5 | 191 of 191 | 190 |
| day of zeros | 5/5 | data_issue 5/5 | 238 of 238 | 236 |

SKU alerts (event starts) over the 5 files: **2002 without the pass, 1157 with it: 845 suppressed.** The remaining alerts are the local ones (497 planted, 261 flagged, **0 covered by mistake**) and the SKU detector's own false alarms and aftermath days. **False systemic anomalies outside the planted windows: 0.** Full results: `results/systemic_eval.json`.

## Limits

- The thresholds are design values chosen on synthetic data; there is no labelled history of real outages. Before trusting them on a real file, look at the flagged shares it produces (`--systemic-out`) on a period without events.
- Row count is the "data issue" signal, as the issue says. On order-level files (one row per order line) a real collapse of more than half the orders also halves the rows and is classed `data_issue`; the `reason` shows the numbers so a person can tell.
- A spike that is really a duplicated load (rows far above normal) is not classed as a data issue; only the low side is.
- A feed that stops entirely (no rows to the end of the data) is not a gap for this pass; that needs a freshness check.
- A SKU whose problem outlasts a systemic incident gets an `anomaly.incident` event on its first uncovered day (with all its days counted), but no `anomaly.sales.detected` event, because that one is only sent on the first day of a run.

# Round 16 - Feedback labels and per-class threshold tuning (#493)

Planners label stored anomalies as real or not, and those labels tune the sales thresholds per product class so that fewer false alarms go out.

## The anomaly id

An anomaly is one stored anomaly day. Its id is `ANM-<12 hex of the incident id>-<YYYYMMDD>`, for example `ANM-3fa91c07d2b4-20261118`. `GET /api/v1/anomalies` and the incident detail now return it as `anomaly_id`. It needs no new column and stays the same when a run is repeated.

## Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/anomalies/{anomaly_id}/feedback` | Set or change the label (`true_issue`, `expected`, `false_alarm`), optional `note`, `labelled_by`. `201` the first time, then `200` |
| GET | `/api/v1/anomalies/{anomaly_id}/feedback` | Current label and every earlier version |
| GET | `/api/v1/anomalies/feedback/summary` | Counts by label and precision per detector and product class |

    curl -H "X-API-Key: $GATEWAY_BFF_SERVICE_API_KEY" -H "Content-Type: application/json" \
      -d '{"label": "false_alarm", "note": "stock count day", "labelled_by": "planner-1"}' \
      "http://localhost:8010/api/v1/anomalies/ANM-3fa91c07d2b4-20261118/feedback"

- **Who may label**: only the services in `ANOMALY_FEEDBACK_ALLOWED_SERVICES` (default `gateway-bff`). Reading follows the query API's list. `labelled_by` is what the caller sends: the key identifies the service, not the person.
- **One current label, full history**: tables `anomaly.feedback` and `anomaly.feedback_history` (migration 004, `python -m alembic upgrade head`). Sending the same label, note and `labelled_by` again adds nothing. There is no foreign key to the incident tables, so rebuilding incidents keeps the labels.
- **Precision** = `true_issue` / all labels of the group. `expected` (a real movement that needed no alert) counts against it; set `FEEDBACK_EXPECTED_COUNTS_AGAINST_PRECISION = False` to leave it out.
- **Personal data**: `labelled_by` is a person's name or id. It is kept in the history and returned by the GET endpoint, and must stay out of logs, events and MLflow. Nothing logs it today; keep it that way.
- **Product class**: the column `ANOMALY_PRODUCT_CLASS_COLUMN` (default `category`; `abc_class` or `xyz_class` work the same) of `ANOMALY_PRODUCT_CLASS_FILE`, a CSV with `sku_id`, `product_code` or `sku`. The client product master works for `category`. The summary shows `unknown` for a SKU without a class.
- A read-only user for the query API (`ANOMALY_API_DATABASE_URL`) needs `SELECT` on the two new tables. Labels are written with `ANOMALY_FEEDBACK_DATABASE_URL`, else `ANOMALY_DATABASE_URL`.

## Tuning (`src/threshold_tuning.py`)

    python -m src.threshold_tuning_job tune --input <sales file or folder> --product-classes <products.csv> --dry-run
    python -m src.threshold_tuning_job tune --input <sales file or folder> --product-classes <products.csv> --activate
    python -m src.threshold_tuning_job list
    python -m src.threshold_tuning_job activate <version>
    python -m src.threshold_tuning_job restore

Give `tune` the sales history that covers the labelled days, with at least 8 weeks before them. It scores the labelled days again with the configured detector at the default thresholds (each day with earlier days only), then for every class and direction:

- picks the threshold with the **highest precision** that still flags at least `TUNING_RECALL_FLOOR` (90%) of the labelled true issues: `z_spike` for spikes, the drop share for drops;
- tries **only stricter** thresholds (`z_spike` from 5.0 up to below 7.0, the drop share from 0.20 down to above 0.10), because labels exist only for days that were flagged;
- keeps the default with fewer than `TUNING_MIN_LABELS` (20) labels for that class and direction, with no true issue, or with nothing to gain. A tie keeps the threshold nearest the default.

A label whose day is not flagged in this input is counted as unmatched and not used.

## Versions, switching on and restoring

Each tuning run is logged to MLflow (experiment `sales-anomaly-threshold-tuning`, the set in `thresholds.json`) and registered as a version of `sales-anomaly-thresholds`. Saving changes nothing by itself:

1. the version must be **active** (`--activate` or `activate <version>`), and
2. `ANOMALY_TUNED_THRESHOLDS_ENABLED=true` for the batch job.

    python -m src.sales_anomaly_batch --input <sales.csv> --last-days 7 --product-classes <products.csv>

`restore` steps back one activation at a time (every activation is kept in a history, so switching between versions cannot trap it) until the defaults are back. With the setting off the job behaves exactly as before. If MLflow cannot be read, the last set seen is used (`output/tuned_thresholds.json`); without one, the defaults. A set made with another detector version (v1/v2) is not used.

Tuned thresholds only remove SKU flags; severities are unchanged and the systemic pass still sees the default flags. When the first day of an incident is filtered out, the ledger keeps the default first day too, so switching or restoring thresholds does not announce the same incident twice (the ledger records that day as `replaced`, and a run counts it as already published).

## Check the gain on synthetic data

    python -m src.threshold_tuning_eval            # seed 7, 120 SKUs; --seed and --skus change it

It builds synthetic series with false alarms just above the default threshold and true issues well above it, tunes on the labels of the first half of the anomaly days only, and measures precision on the later half, which tuning never saw. With seed 7: alerts 120 -> 60, precision on the later days 0.54 -> 1.00, all 36 true issues still flagged (seed 11: 0.49 -> 1.00). The synthetic classes are cleanly separated, so real labels will gain less. The same steps by hand: `tune --dry-run` on a staging file prints the per-class result before anything is saved.

## Tests

`tests/test_feedback.py` (SQLite, fake caller), `tests/test_threshold_tuning.py` (synthetic sales and labels, a temporary MLflow store) and `tests/test_feedback_postgres.py` (marked `integration`).

## Not done / limits

- The 20 labels and 90% recall are design values, not calibrated on real labels.
- The `tune` report measures precision on the labels used for tuning, so it is optimistic for new data; `src/threshold_tuning_eval.py` shows the gain on later days on synthetic data, not on real labels.
- Only sales thresholds are tuned. Shipment delay and systemic anomalies can be labelled and are summarised, but have no product class. Stock shrinkage can be labelled since #501 (detector `shrinkage`); IoT anomalies are not stored as incidents, so they cannot be labelled.
- A day the tuned thresholds filter out is not stored, so it gets no new labels. Tuning always starts from the default flags, so earlier labels still count.
- Restoring can publish alerts that the tuned set held back, if they are inside `--last-days`.
- There is no labelling screen yet (a separate frontend issue), and the gateway route is #485.

# Round 16 - Anomaly detection at client scale (#494)

The client has thousands of SKUs in many warehouses and sends new data every week. `src/scale_runner.py` runs the same detectors (v1 and v2) on a load of new days only, in parallel, within a memory limit, and can resume a run that stopped halfway.

## Run it

    # first load, or a full re-run (throws the saved state away)
    python -m src.scale_runner --input <sales.csv or folder> --last-days 7 --events-log output/events.jsonl --no-kafka --full

    # every week: only the new days are read, scored and published
    python -m src.scale_runner --input <the weekly file> --last-days 7 --events-log output/events.jsonl --no-kafka

| Flag / setting | Meaning |
|---|---|
| `--state-dir`, `ANOMALY_SCALE_STATE_DIR` | where each series keeps its state (default `output/scale_state`) |
| `--workers`, `ANOMALY_SCALE_WORKERS` | worker processes; 0 (default) = one per core, at most 8 |
| `--memory-limit-mb`, `ANOMALY_SCALE_MEMORY_LIMIT_MB` | memory for the whole run, default 4096 (see below) |
| `--full` | score every day again; the state is rebuilt from this input |
| `--shards` | number of shards when the state is created (default 64) |
| `--dry-run` | score and report; no state, ledger or event is written |
| `--ledger`, `--last-days`, `--publish-all`, `--events-log`, `--no-kafka`, `--incidents`, `--incident-events-log`, `--results-out` | the same as `src/sales_anomaly_batch.py` |

The input is the client format (`date,sku_id,warehouse_id,quantity_sold,unit_price`; the same column names as the batch job accept).

## How a load works

1. **Read.** The CSV is read in chunks (sized from the memory limit) and the rows are written to one staging file per shard. A series belongs to a shard by a hash of product and warehouse. Rows with a bad date, quantity or id are dropped, as in the batch job.
2. **Only new days.** Each warehouse has a watermark, the last day loaded. Rows of that day or earlier are ignored and counted (`already loaded`), so loading a file twice changes nothing. Days between two loads that a warehouse did not send are gaps (not zero sales), as in the batch job.
3. **Score.** A process pool scores the shards. Each series loads its saved state, adds the new days (zero where its warehouse sent rows that day, a gap otherwise), scores them and saves its state.
4. **Publish.** The flagged days go through `sales_anomaly_batch.run()`: ledger, `--last-days`, incident events with `--incidents`.
5. **Commit.** Only now the new state replaces the old one (one `manifest.json` renamed into place).

**What a series keeps.** For v1, the last 63 days (the 56 days of the baseline plus the 7 days an incident can reach back) and how many distinct days it has had. The new days are scored together with that context by the same functions as a full run, and only the new days are kept, so a day's score and incident start are exactly those of a full run. A series with fewer than 56 days of data keeps what it has and is scored, from its first day, in the load in which it gets long enough. For v2 the state is the whole history of the series (its yearly factor and festival lifts need it): the result is exact too, but a v2 load is not cheaper than a full run.

## Resume

An unfinished run is kept in `<state>/run`. Run the same command again:

- shards that finished are not scored again (each shard writes its result, then a stats file; the stats file means finished);
- events go through the ledger as before (`pending` before sending, `confirmed` after), so a replay re-uses the same `event_id` and never sends a confirmed one again;
- the state is committed after the events were sent, so a crash cannot lose an alert: the days are scored again on the resume and the ledger recognises what was already sent;
- a run for other input or settings drops the unfinished one with a warning (nothing of it was committed).

A run that goes over the memory limit stops after the shard that did it, with a message, and is resumed the same way (raise `--memory-limit-mb` or lower `--workers`).

## Memory

The chunk size is a quarter of the limit divided by about 500 bytes a row; the worker count is lowered until `150 MB + 4 x the biggest shard` per worker fits; and after each shard the memory of this process plus the workers is checked against the limit. These are estimates from the benchmark, not a hard cap: the operating system is not asked to enforce the limit.

## Benchmark (`python -m src.scale_benchmark --workdir output/scale_benchmark`)

It generates the data (`src/scale_generator.py`, client format, seed model of `data-platform/seed/demand.py`, planted spikes and drops and warehouse feed gaps, all synthetic and from `--seed`), then times a full run, one new week and the same week again. `--verify-skus N` also compares the flags of N SKUs with `src.sales_anomaly.detect` over the whole history. Measured on a 2-core, 8 GB sandbox (Linux, Python 3.13, pandas 3.0.6), 5,000 SKUs x 20 warehouses = 100,000 series:

| Run | Rows | Time | Peak memory (all processes) |
|---|---|---|---|
| Full run, 730 days | 72,800,000 | 110 s (read 59 s, score 48 s, publish and commit 2 s) | 786 MB (limit 4,096) |
| Same, `--memory-limit-mb 1000` | 72,800,000 | 108 s | 707 MB |
| One new week (7 days) | 700,000 | 25 s (score 24 s) | 664 MB |
| The same week again | 700,000 | 1.1 s, nothing scored | 649 MB |

The old single-process v1 run (table under "Runtime", 3,000 series) took about 9.9 s on another machine, which is about 330 s for 100,000 series; the new full run is 110 s on this machine. The state of the 100,000 series is 58 MB. Targets I set: a full run of 73M rows in under 15 minutes and under 4 GB, and a weekly load in under 2 minutes. They are design values for a 2-core machine; the client's machine will differ, so run the benchmark there.

Exactness is tested (`tests/test_scale_runner.py`: incremental loads equal one full run equal `detect()`, for v1 and v2, including feed gaps, a series that starts late and an incident that spans two loads) and checked on the benchmark data: 100 SKUs x 20 warehouses (2,000 series, 737 days, 3,252 flagged days) are identical between the incremental runs and the plain detector.

## Tests

`tests/test_scale_runner.py` (synthetic data): incremental equals full, parallel equals single worker (results and saved state), resume after a crash in scoring, resume after a broker failure without a duplicate event, a crash after the commit, dry run, memory limit and worker planning, bad rows and column aliases, incident tracking, the generator, the command line.

## Not done / limits

- **Not in this path:** the systemic pass (R16-K6), tuned thresholds (R16-K7), causes from inventory (R16-K2) and the drift check. They need the whole sales frame; use `src/sales_anomaly_batch.py` for those. `run()` refuses them when scores are passed in.
- v2 keeps the whole history per series, so a v2 load is exact but not faster than a full run, and its state is larger (the tail of every series). It is tested on small data only; the benchmark is v1.
- A late correction (a row for a day already loaded) is ignored. Correcting history needs `--full`.
- Changing the detector version needs `--full`; the number of shards is fixed when the state is created.
- The memory limit is checked, not enforced by the operating system (see above). The memory check on Windows uses the Windows API and could not be tested here.
- The numbers above are from one 2-core sandbox, and the data has about 2 flagged days per 1,000, so the work per row on the client's data may differ.
- The state is files in a folder, not tables in Postgres: one process at a time may use a state folder (there is no lock yet). The incident tables are as before.

---

# Round 16 - Stock shrinkage in the incident pipeline (#501)

Stock shrinkage (on-hand that drops without a sale) used to end in a CSV and MLflow. It now goes through the same incident system as sales and shipment problems: grouped per SKU and warehouse, cooled down, published as `anomaly.incident` v1 events and queryable, so planners see it next to the other problems.

## Run it

From `ml-services/anomaly-detection`:

    python -m alembic upgrade head
    python -m src.stock_shrinkage --inventory <inventory_snapshot.csv> --sales <sales_history.csv> --purchase-orders <purchase_order_history.csv> --incidents --last-days 14
    python -m src.stock_shrinkage --inventory ... --sales ... --purchase-orders ... --incidents --windows 8 --publish-all --no-kafka --incident-events-log output/incident_events.jsonl
    python -m src.stock_shrinkage --inventory ... --sales ... --purchase-orders ... --incidents --dry-run --last-days 14

| Flag | Meaning |
|---|---|
| `--incidents` | also group the flags into shrinkage incidents and publish one event per state change |
| `--windows N` | check the last N pairs of consecutive snapshot dates (default 1, the latest pair). Not with `--start`/`--end` |
| `--last-days N` | only send events for flags from the last N days up to the latest snapshot. Needed on the first `--incidents` run |
| `--publish-all` | first run only: send the whole history on purpose |
| `--incident-events-log`, `--no-kafka` | write the events to a JSON-lines file, with or instead of Kafka |
| `--dry-run` | report what would happen; nothing is stored or sent |

Without `--incidents` the job behaves as before (flags CSV and MLflow only). The flags CSV is always written first; if the incident step fails the run says so and exits with 1.

## How a flag becomes an incident

- A flagged window is one **anomaly day**, dated the **end snapshot date** of the window. Each window only uses data up to its own end date, so a later file can never change an earlier answer (tested).
- The incident key is SKU + warehouse + `type = shrinkage`. Same lifecycle as the other types (`src/sales_incidents.py`): open, updated (a new flagged day within the gap), resolved after quiet days, and the cooldown after a resolve (not for high severity). Severity is the one `check()` already gives.
- The incident carries the numbers of its **latest** day: `gap` (units missing), `gap_pct`, `expected_on_hand` and `actual_on_hand`. Every day keeps its own numbers in `incident_days`.
- A run only resolves incidents of its own family, so a shrinkage run never closes a sales or shipment incident and the other way round (tested). Resolution is as of the latest snapshot date.
- Only canonical ids make incidents (`SKU-000123`, `WH-BLR-01`). A flag with another id, or a number that cannot be stored (not whole units, a negative gap, a percentage outside 0 to 1), is left out and counted in `skipped_ids`.
- **Re-running the same window is a no-op**: a day on or before the incident's last day is not written again, and an event whose payload equals the last one is not created again. A crash between writing and sending replays the same `event_id` from the outbox (tested, also on Postgres). No separate ledger file is needed.

## Settings

`SHRINKAGE_INCIDENT_MAX_GAP_DAYS`, `SHRINKAGE_INCIDENT_RESOLVE_AFTER_DAYS`, `SHRINKAGE_INCIDENT_COOLDOWN_DAYS` in `src/config.py`. The defaults are the sales values (3, 7, 7 days), which suit **daily** snapshots. With **weekly** snapshots each flag is a week apart, so raise them (for example 10, 21, 14) or every flag would open its own incident.

## Tables and migration 005

`alembic/versions/005_shrinkage_incidents.py` (after 004) lets `ck_incidents_type` accept `shrinkage`, adds `gap`, `gap_pct`, `expected_on_hand` and `actual_on_hand` (all nullable) to `incidents` and `incident_days`, and widens `ck_incidents_subject` so a shrinkage row must have SKU, warehouse and all four numbers (gap and on-hand at least 0, gap_pct from 0 to 1). Existing rows are not changed. The downgrade deletes the shrinkage incidents (the old tables cannot hold them), restores both old constraints and drops the columns; the other incident types stay (tested on a real Postgres, up, down and up again).

## Event and API

- **Event**: `contracts/events/anomaly.incident.v1.json` gets the `type` value `shrinkage` and the optional fields `gap`, `gap_pct`, `expected_on_hand`, `actual_on_hand`. `sku_id` and `warehouse_id` are required for shrinkage as for spike and drop. The event stays v1, and the new example is in the schema's `examples` list (the contract tooling allows only one file in `contracts/events/examples/` per schema, and that file is unchanged). Partition key: `sku|warehouse`, as for sales.
- **API**: `GET /api/v1/incidents?type=shrinkage` and `GET /api/v1/anomalies?type=shrinkage` (also without the filter) return the four numbers; they are `null` for other types. `contracts/openapi/anomaly-detection.yaml` has the new enum values, the optional fields and one shrinkage example in each list (add only).
- **Feedback**: a planner can label a shrinkage anomaly like any other; its summary row has `detector: shrinkage`.

## Tests

`tests/test_shrinkage_incidents.py`: flags become anomaly days dated the end snapshot; windows use only data up to their end; 3 flagged days give one incident that opens, updates and resolves, with the numbers of its latest day; a backfill gives the same incident id as day by day; re-running a window (also an older one) changes and sends nothing; a failed delivery is replayed with the same `event_id`; cooldown from config; shrinkage and sales runs do not resolve each other; dry run; non-canonical ids and unusable numbers are skipped and counted; events and the contract example validate against the schema, and the new fields are optional and checked; both query endpoints with the type filter, the incident detail, labelling; the command line and its refusals; MLflow counts. `tests/test_shrinkage_incidents_postgres.py`: the 3-day scenario and re-run on Postgres, the database check refusing incomplete shrinkage rows, migration 005 down and up, and the migration matching the table definitions (run with `ANOMALY_TEST_DATABASE_URL`, see the other Postgres tests).

## Not done / limits

- The three `SHRINKAGE_INCIDENT_*` values are design values, not tuned on real data; weekly snapshots need larger ones (see Settings).
- `--windows N` runs `check()` once per window and parses the sales and purchase-order files each time, so a long backfill on very large files is slow. The daily run (one window) is not affected.
- A window is only checked when the SKU sold something in it (the existing `no_sales_in_window` rule), so shrinkage of a SKU that did not sell at all is not flagged.
- No product-class tuning for shrinkage; the thresholds (10 units, 5%) are the ones from #367.
- The anomaly CI workflow has no Postgres service (issue #452), so the Postgres tests run locally only.
- No dashboard or consumer shows shrinkage incidents yet; that is for their owners.

# Round 16 - A reason on every anomaly (#502)

A planner who sees an alert must know why it fired without opening a notebook. Every anomaly the service stores or publishes now carries a short, structured **explanation**: what was expected, what was seen, by how much, the limit that was crossed, what the detector used, the biggest factors and one line of plain English.

## The shape

`src/explanation.py` has the one shape and the builders. Every detector fills it:

| Field | Meaning |
|---|---|
| `expected`, `observed` | the two numbers compared, in the unit of the anomaly (units sold, days of delay, units on hand, rows) |
| `deviation` | `{"value", "unit"}`: a z-score (`z`), or a percent above (+) or below (-) the expected value (`pct`) |
| `threshold_used` | `{"metric", "value"}`: the limit that was crossed (the tuned one when the product class has one, R16-K7) |
| `context` | what the detector used, scalars only: `detector`, severity, baseline, festival window and lift, cause split, shrinkage stock walk, systemic counts, settings |
| `top_factors` | ranked `[{"name", "contribution"}]`, shares from 0 to 1 that add up to at most 1 |
| `summary` | one line, up to 240 characters |

| Detector | What it says |
|---|---|
| sales v1 | sold vs the same-weekday median of the last N weeks; z for a spike, percent of expected for a drop |
| sales v2 | the same, plus the festival name, its lift and where the lift came from (`festival`, `pooled` or `none`), the yearly factor and the weekday baseline. `top_factors` splits the move from the plain baseline into `festival_lift`, `yearly_trend` and `vs_model_expectation` (in log space) |
| stockout cause (R16-K2) | on a drop, `context.cause` and `on_hand_min`; a stockout also becomes the top factor and the summary says "Stockout driven" |
| shipment delay | this week's mean delay vs the baseline weeks, z-score, excess days, shipments in the week |
| stock shrinkage | expected on-hand (start + received - sold) vs counted, the gap in units and percent, the stock walk in `context` |
| systemic | SKUs that moved together (share of the group), or rows lost (rows vs expected) for a feed problem; `top_factors` splits `skus_moved` and `rows_missing` |

The detectors already compute the baseline, the scale and the score. The builders only put those numbers into the shape; nothing is detected again. The functions are pure: the same input gives the same explanation, byte for byte (keys sorted, numbers rounded; tested twice over the same data).

**What the summary may contain.** Numbers, dates and the canonical ids the event already has (a warehouse id on a systemic day). It never names a carrier, a city or a product category; the event and the API have those as their own fields. A test checks every summary for plain words and numbers only.

## Where it goes

- **Results frames:** a column `explanation` (JSON text, empty on days that are not anomalies) on the output of `src.sales_anomaly.detect`, `src.sales_anomaly_v2.detect`, the client-scale runner (same text as a full run, tested), the shipment flags, the shrinkage flags and the systemic rows. `src.threshold_tuning.apply_thresholds` updates `threshold_used` of a day that stays flagged under a tuned class threshold; `attach_cause` adds the cause.
- **Nothing without a reason:** `sales_incidents.track(..., require_explanation=True)`, which the sales batch (SKU pass and systemic pass), the shipment batch and the shrinkage job all set, skips a day that has no explanation, or an invalid one, and counts it in `skipped_explanations` of the run summary. A caller that does not set it (older code) still works: its days are stored with a null explanation. An explanation that is present but invalid is never stored, whatever the flag.
- **Database:** migration `alembic/versions/006_anomaly_explanations.py` adds a nullable JSON column `explanation` to `incident_days` (the day) and `incidents` (the latest day, the one the incident event describes). Old rows are untouched and read as null. The downgrade drops the two columns; nothing else changes. Tested on a real Postgres: up, down, up again, and the JSON can be queried inside.
- **Events (optional field, still v1):** `anomaly.incident` (every type) and `anomaly.sales.detected` get an optional `explanation` object, declared in the schema (`additionalProperties: false` inside it). For `anomaly.sales.detected` it explains the first day of the incident, the day in `payload.date`. Consumers that ignore it keep working. The incident event is only sent again when its payload changes; the explanation is deterministic, so a re-run of the same window sends nothing.
- **API:** `GET /api/v1/anomalies`, `GET /api/v1/incidents` and `GET /api/v1/incidents/{incident_id}` return `explanation` on the anomaly day, on the incident (its latest day) and on every day of the incident detail. It is `null` on rows stored before this change. A stored value in a shape this version does not know is shown as null instead of failing the page.

## Examples

The new event example for `anomaly.incident` (a Diwali-window spike) is in the schema's `examples` list, and the one example file of `anomaly.sales.detected` (a stockout-driven drop) now has an `explanation`; the contract tooling allows one example file per schema. The OpenAPI file has the shrinkage list examples and the incident detail example with an explanation.

## Tests

`tests/test_explanation.py`: the shape (what is refused, ranking, stable JSON, missing values); every detector gives the expected keys and its own numbers, and the same input gives the same text; a festival-day spike in v2 names the festival; a stockout-driven drop says so; tuned thresholds; no carrier, city or category in a summary; the client-scale path equals the full run; the sales, shipment, shrinkage and systemic jobs store an explanation for every day and publish it; nothing is stored without one when it is required; events and contract examples validate and a bad explanation is refused; the three endpoints return it; **old rows without an explanation still come back**. `tests/test_explanation_postgres.py`: migration 006 up and down on Postgres.

## Not done / limits

- `top_factors` for v1 sales, shipment delay and shrinkage have a single factor, because those detectors have one comparison and no parts to split; v2 and systemic split into real parts. They are not a causal analysis, and the stockout factor is a rule (the stock was empty), not a measured share.
- The explanation of an incident is that of its latest day, the same rule as the shrinkage numbers; the earlier days are in the incident detail.
- A systemic day found by SKUs moving together has `expected` 0 SKUs flagged, because no SKU is expected to be flagged together by chance; the deviation is the share that moved.
- Anomalies stored before this change get no explanation: they are not recomputed (history is not rewritten).
- IoT sensor anomalies (`src/root_cause.py`) are not part of the incident pipeline and are not covered.
- The summary is English only and built from fixed sentences, not generated text. A long summary is never cut: if the cause sentence or the festival sentence would pass 240 characters, it is left out of the summary and stays in `context` (`cause`, `festival`).
- A drop day's `context.cause` is that day's own cause; the event and the incident carry the cause of the whole incident (a stockout on any day wins), so on a mixed incident the two can differ.
- A sales anomaly with no valid explanation is not published (counted as `skipped_explanations`); it stays out of the ledger and a warning is logged; the explanation is deterministic, so it is sent once the builder is fixed.
- Only well formed warehouse ids (`WH-XXX-00`) are named in a systemic summary; any other text becomes "a warehouse". Festival names are cut to 40 characters in the summary.

# Round 16 - Generalisation eval on unseen anomaly patterns (#503)

Every detector so far was evaluated on anomalies planted in the shapes it was tuned on: one-day spikes and drops, a constant carrier or lane slowdown, one big loss of stock. That shows it finds what it was taught, not that it generalises. `src/held_out_eval.py` plants other shapes, scores sales v1, sales v2, shipment delay and stock shrinkage on them, and a regression gate (`pytest -m eval_gate`) stops a change from quietly making detection worse. Synthetic data only.

## The held-out patterns

`src/held_out_patterns.py` generates them. They are seeded (`HELD_OUT_SEED` in `src/config.py`, the pattern name and the dataset number give the seed, so the same call gives the same data and the same dataset hash) and every parameter is in `src/config.py` (`HELD_OUT_*`). The base data is the data of the existing evaluations (`src/sales_anomaly_festival_eval.py`: three years of daily sales with weekday, yearly and festival patterns; `src/shipment_delay_eval.py`: shipment history), so nothing is duplicated.

| Pattern | Sales (daily) | Shipment delay (weekly) | Stock shrinkage (daily stock, weekly snapshot) |
|---|---|---|---|
| `gradual_drift` | sales move to x1.6-2.0 or x0.4-0.6 over 14-21 days, then the episode ends | extra delay climbs to 3-5 days over 3 weeks | share of stock lost climbs to 3-5% a day over 14-21 days |
| `level_shift` | permanent x1.5-1.9 or x0.45-0.65 | permanent +2-4 days | permanent loss of 1.5-3% of stock a day |
| `intermittent_zeros` | 3-4 days of zero sales scattered in 21 days (each zero day is an event) | 3 slow weeks (+3-5 days) with a normal week in between | 4-5 loss days of 6-10% of stock in 21 days |
| `multi_day_ramp` | climbs to x2.4-3.2 (or falls to x0.2-0.4) over 3-5 days and returns the same way | 5-week triangle up to +4-6 days | 3-5 day triangle up to 8-12% a day |
| `festival_off_calendar` | x2.6-3.4 on a day that is in no calendar window, x1.4-1.6 the day after | not applicable | not applicable |
| `low_volume_noisy` | sellers of 1-3 units a day with very noisy days (gamma 3, not 8) and a x6-10 spike | shipments thinned to 25% (many weeks under the 5 shipments minimum) and +4-6 days for 4 weeks | stock of 30-80 units, 0.5-2.5 sold a day, a loss of 25-45% |

The known shape of each detector is the first column of the gate: `known` (festival-calendar spikes and drops for sales, planted slowdowns for shipments, a one-off loss of 20-35% of stock for shrinkage, pattern `known_one_off`).

## How it is scored

- **Events.** Each planted episode is an event with the days that count as anomalous. The days of a drift or ramp before half of the move is done are not labelled (nothing is wrong yet). A permanent sales level shift is labelled for its first 14 days only: after that the new level is the normal one, so a flag later is a false alarm (an earlier version labelled it to the end of the series, which hid those false alarms). A shipment or shrinkage level shift is different: the extra delay or the missing stock goes on every week, so it is labelled to the last week, and only the first 3 weeks (14 days for shrinkage) count for catching it.
- **Recall** is per event: an event is caught when one of its days (or weeks, or snapshot windows) has a flag in time. **Delay** is the median number of days from the first labelled day to the first flag of the caught events (a shipment flag is dated the Monday of its week, a shrinkage flag the end of its snapshot window, so a delay of 0 weeks or up to 6 days is the resolution, not speed).
- **Precision** is the share of flags that belong to an event: a flag from the event's first day to its last day plus `HELD_OUT_GRACE_DAYS` (2) days. For stock shrinkage a flag is dated the end of its snapshot window and is correct when that window holds any planted loss, including the first days of a drift that are not labelled (stock is already being lost then). A shipment flag whose carrier or lane had at least 20% slowed shipments that week also counts, as in `src/shipment_delay_eval.py`. Every other flag is a **false alarm**, reported per 1,000 series-days (a shipment week is 7 series-days).
- Sales are scored from 2025-01-01 (the first year is history only); no event starts before 2025-03-01.

## Time-based split

Only a time-based split is used. The first year of sales is history and is never scored; each day is scored with data up to that day. `check_time_split()` proves it for every detector: it cuts the data at a day, scores again, and demands the same flags and scores for every day known by then. A detector that used a later day gives a different answer and raises `LeakError`. `tests/test_held_out_eval.py` runs it for each detector, and checks that it catches a detector that scores a day with the data of the next one (`python -m src.held_out_eval` runs it too).

## Results

Run `python -m src.held_out_eval` (about 40 seconds). Numbers below are the committed seed. Events are counted per planted episode, so the sample is small for some patterns (12 to 105 events); read recall as roughly plus or minus 0.1.

| Detector | Pattern | Events | Found | Recall | Precision | Delay (days) | False alarms per 1,000 series-days |
|---|---|---|---|---|---|---|---|
| sales_v1 | gradual_drift | 48 | 13 | 0.27 | 0.12 | 7.0 | 6.7 |
| sales_v1 | level_shift | 24 | 12 | 0.50 | 0.11 | 2.5 | 7.2 |
| sales_v1 | intermittent_zeros | 84 | 83 | 0.99 | 0.44 | 0.0 | 6.1 |
| sales_v1 | multi_day_ramp | 48 | 22 | 0.46 | 0.26 | 1.5 | 5.1 |
| sales_v1 | festival_off_calendar | 48 | 16 | 0.33 | 0.14 | 0.0 | 5.6 |
| sales_v1 | low_volume_noisy | 72 | 52 | 0.72 | 0.30 | 0.0 | 6.8 |
| sales_v2 | gradual_drift | 48 | 9 | 0.19 | 0.11 | 6.0 | 4.0 |
| sales_v2 | level_shift | 24 | 12 | 0.50 | 0.16 | 4.0 | 5.0 |
| sales_v2 | intermittent_zeros | 84 | 83 | 0.99 | 0.55 | 0.0 | 3.9 |
| sales_v2 | multi_day_ramp | 48 | 19 | 0.40 | 0.36 | 2.0 | 2.7 |
| sales_v2 | festival_off_calendar | 48 | 22 | 0.46 | 0.28 | 0.0 | 3.3 |
| sales_v2 | low_volume_noisy | 72 | 50 | 0.69 | 0.30 | 0.0 | 6.7 |
| shipment_delay | gradual_drift | 12 | 12 | 1.00 | 0.91 | 0.0 | 0.3 |
| shipment_delay | level_shift | 12 | 12 | 1.00 | 0.96 | 0.0 | 0.2 |
| shipment_delay | intermittent_zeros | 36 | 36 | 1.00 | 0.91 | 0.0 | 0.3 |
| shipment_delay | multi_day_ramp | 12 | 12 | 1.00 | 0.97 | 0.0 | 0.2 |
| shipment_delay | low_volume_noisy | 12 | 7 | 0.58 | 1.00 | 0.0 | 0.0 |
| stock_shrinkage | gradual_drift | 24 | 24 | 1.00 | 1.00 | 4.5 | 0.0 |
| stock_shrinkage | level_shift | 24 | 24 | 1.00 | 1.00 | 5.5 | 0.0 |
| stock_shrinkage | intermittent_zeros | 105 | 93 | 0.89 | 1.00 | 3.0 | 0.0 |
| stock_shrinkage | multi_day_ramp | 48 | 48 | 1.00 | 1.00 | 2.0 | 0.0 |
| stock_shrinkage | low_volume_noisy | 48 | 40 | 0.83 | 1.00 | 2.0 | 0.0 |

By detector (all held-out patterns together):

| Detector | Events | Found | Recall | False alarms per 1,000 series-days |
|---|---|---|---|---|
| sales_v1 | 324 | 198 | 0.61 | 6.3 |
| sales_v2 | 324 | 195 | 0.60 | 4.3 |
| shipment_delay | 84 | 79 | 0.94 | 0.2 |
| stock_shrinkage | 249 | 229 | 0.92 | 0.0 |

The known shapes, from the existing evaluations (the same code, run again):

| Detector | Known shape | Recall | Precision | False alarms per 1,000 series-days |
|---|---|---|---|---|
| sales_v1 | planted spikes and drops in festival-calendar sales (day level) | 0.74 | 0.66 | 4.3 |
| sales_v2 | planted spikes and drops in festival-calendar sales (day level) | 0.74 | 0.75 | 2.7 |
| shipment_delay | planted carrier and lane slowdowns (event level, 5 seeds) | 0.93 | - | 0.1 |
| stock_shrinkage | one-off loss of stock (event level) | 0.97 | 1.00 | 0.0 |

## What each detector misses, and why

These results were not tuned: no threshold was changed after seeing them, and none should be changed to improve them on this data. They are reported as they are.

**Sales v1 and v2.**
- *Drift, level shift and ramps are mostly missed* (recall 0.19 to 0.50, 0.40 to 0.46 for ramps). The two rules cannot see them. A spike needs z of 5 or more, and with the over-dispersion allowance (`DISPERSION_K` 8) the scale of a fast seller is about 0.35 of its expected value, so the day must reach about x2.8 of expected. A drop is only flagged below 20% of expected (`DROP_LOW`). A move to x1.5-2.0 or x0.4-0.65, which is where drifts and level shifts end, crosses neither. Some catches are luck: with nothing planted, v1 still has a flag on 3 of the 24 level shift events (12%) and v2 on 2 (8%), against 12 caught in the real run; the other patterns give 0 to 2 events. The flags on the shifted level long after the first 14 days are false alarms (v1 precision 0.11, 7.2 per 1,000; v2 0.16, 5.0). The few that are caught are the upper end of the range, or an ordinary noisy day inside the window. The baseline (median of the same weekday over 8 weeks) also catches up with a move that lasts weeks, which is why a drift is found late (6 to 7 days) when it is found. Ramps to x2.4-3.2 or x0.2-0.4 are caught only when the peak crosses the same limits.
- *A festival spike on a day the calendar does not know* is found for 33% (v1) and 46% (v2) of the events, for the same reason: x2.6-3.4 is around the x2.8 limit. v2 finds more (22 against 16 of 48); I did not investigate why. Its calendar does not help here, which is the point: it is not a way to find a surprise festival.
- *Zero days are found* (83 of 84 events, no delay). The false alarms are not caused by the pattern: with nothing planted at all (same series, same event days) v1 flags 5.0 to 7.5 days per 1,000 and v2 3.0 to 7.9, so most of the 3.9 to 6.8 per 1,000 in the table is the background rate on this data (v1 is calibrated for about 2 on data without festivals; v2 is the festival-aware one). This also explains the low precision: a few hundred events against a background of flags. `python -m src.held_out_eval --background` prints these rates.
- *Noisy low-volume series* are found for 72% (v1) and 69% (v2) of the spikes, with 6.7 false alarms per 1,000. The noise here (gamma 3) is higher than the one the scale allows for (8), so ordinary days look unusual. Drops on these series cannot be flagged at all: the expected value is under `DROP_MIN_EXPECTED` (15 units).

**Shipment delay.**
- Every pattern on a carrier or lane with enough volume is found (12 of 12, 12 of 12, 36 of 36, 12 of 12) with under 0.4 false alarms per 1,000 series-days, in the first labelled week. The planted slowdowns are large (+2 to +6 days on carriers and lanes with at least 10 shipments a week); a drift of less than a day was not tested, so this is not evidence for small ones.
- *Low volume is missed* (7 of 12): a carrier or lane with fewer than 5 shipments in a week is skipped by design (`SHIPMENT_MIN_WEEKLY_SHIPMENTS`), and a baseline needs 20 shipments over 4 weeks. When it is silent here it is the rule, not a failure; whether those weeks should be watched is a decision for the owner.

**Stock shrinkage.**
- Drifts, level shifts and ramps are all found (24 of 24, 24 of 24, 48 of 48). The detector compares two snapshots, so it has no baseline to be fooled by, and a slow leak adds up inside the window. A permanent leak is flagged every week (415 flags, all real), which the incident grouping of R16-K9 turns into one incident.
- *Intermittent single-day losses are missed* 12 times of 105: one day's loss of 6-10% of the stock fell below the rule (gap of at least 10 units AND 5% of expected) because the week had other sales and received orders, so the gap in the window was 2-5% of the expected stock, or under 10 units.
- *Low-volume stock is missed* 8 times of 48: the loss was 4 to 8 units (under the 10 units minimum) even when it was a large share of the stock, or the window had no sales and was skipped (`no_sales_in_window`). Detection delay is the snapshot interval (2 to 6 days with weekly snapshots).
- The false alarms are 0.0 per 1,000 on every pattern because the only noise the generator adds is about one unit a week of natural loss, and every window with a real planted loss is a correct flag. Counting errors, late purchase order receipts and returns are not simulated, so real false alarms will be higher. Treat the shrinkage false alarm number as a lower bound; the gate ceiling is 0.5 and a loosened threshold (3 units and 1% instead of 10 units and 5%) gives about 7 per 1,000.

## Regression gate

```
cd ml-services/anomaly-detection
python -m pytest -m eval_gate -q
```

The gate runs the whole evaluation (about 30 seconds) and fails when, for any detector:

- recall on a pattern, or on its `known` shape, is below its floor (`EVAL_GATE_MIN_RECALL` in `src/config.py`), or
- false alarms per 1,000 series-days, on the held-out patterns together or on the known shape, are above their ceiling (`EVAL_GATE_MAX_FALSE_ALARMS`), or
- a pattern has no floor (a new pattern must get one on purpose).

The floors and ceilings are not targets. They were set once, from the first run, by one rule: the recall floor is the measured recall minus 0.10 (rounded down to 0.05); the false alarm ceiling is 1.5 times the measured value (rounded up to 0.5, never under 0.5). The room covers small differences between machines; a change that clearly makes a detector worse still fails. A weak pattern has a low floor, for example 0.05 for sales v2 on gradual drift, and passing it does not mean the detector handles it. Do not raise a floor to a number the detector has not reached and do not tune a detector on this data to pass it; if a change improves a pattern, raise its floor in the same PR so the improvement is kept.

The gate runs in the existing anomaly-detection CI: its tests are ordinary tests (the workflow runs everything except `integration`), so no workflow change was needed. `pytest -m eval_gate` runs only them.

## MLflow

`python -m src.held_out_eval` logs one run per detector (`held-out-eval-<detector>`) to the experiment `HELD_OUT_MLFLOW_EXPERIMENT` (`anomaly-detection-r16-held-out-eval`): parameters (seed, patterns, grace days, `dataset_hash` of the generated data, the rows compared by the time split check, and the detector thresholds as `threshold_*`: the sales baseline and, for v2, the festival and yearly settings) and metrics per pattern (`recall_<pattern>`, `precision_<pattern>`, `delay_days_<pattern>`, `false_alarms_per_1000_<pattern>`), plus `held_out_recall`, `held_out_false_alarms_per_1000`, `known_recall` and `known_false_alarms_per_1000`. The tracking URI comes from `MLFLOW_TRACKING_URI`; without it nothing is logged. `--no-mlflow` skips it, `--gate` also exits with 1 when the gate fails. It writes `results/held_out_eval.csv` and `results/held_out_eval_known.csv`.

## Tests

`tests/test_held_out_eval.py` (60 tests): each generator is reproducible by seed (and another seed or dataset number gives other data), parameters come from the config, events start after the history, the off-calendar spikes are outside every calendar window; matching, grace days, precision, recall, delay and false alarms per 1,000; the time split check passes for every detector and catches a detector that reads the whole series and one that scores a day with the next day; the gate passes on the current detectors, fails on a deliberately broken threshold (sales, shipment and shrinkage), on false alarms above the ceiling, on a drop of the known recall, and on a pattern with no floor; every floor has a pattern; a flag months after a sales level shift is a false alarm; a flag in the early days of a shrinkage drift is not; the dataset hash is the same on every operating system (line endings fixed) and one hash is pinned; the gate also fails when a real threshold is loosened (shrinkage minimums, shipment limits), not only when the results table is edited; the background rates; MLflow logging (mocked) of params (with the detector thresholds), per pattern metrics and the dataset hash.

## Not done / limits

- The held-out data is still synthetic and made by the same people (me) who know the detectors: it is a harder test than the tuning data, not a real one. Real client data may behave differently, and no real file was used.
- Event-level recall on small samples (12 to 105 events per pattern) is noisy. One seed per sales and shrinkage pattern, three for shipments.
- Sales v1 and v2 are scored on the same data; the known row of sales is day level, the rest event level, so they are not on one scale.
- Shipments: only carrier and lane slowdowns of at least 2 days on busy entities were planted. Shrinkage: no counting errors or late receipts. IoT detectors and the multivariate models are not covered.
- The IoT and stream evaluations (`src/stream_eval.py`, `src/multivariate_eval.py`) were not changed.
- The gate floors depend on the generator staying as it is: changing a `HELD_OUT_*` value changes the data and the floors must be set again, on purpose, in the same PR.

# Future Improvements

Potential future enhancements include:

- Automatic scheduled retraining.
- Production drift monitoring.
- Redis/Kafka/MQTT-based streaming state.
- Docker support.
- CI/CD integration.
- More anomaly scenarios.
- Additional feature engineering.
- Persistent incident storage.
- Automatic model promotion/rejection.
- More rigorous threshold calibration on production-like data.
- Monitoring of adaptive-threshold stability over long periods.

---

# Final Decision Chain

The complete project reasoning is:

```text
NORMAL DATA
    ↓
TRAIN THREE ONE-CLASS MODELS
    ↓
3 × 4 BENCHMARK
    ↓
HYPERPARAMETER SELECTION
    │
    │ recall-first
    ▼
SELECT MODEL CONFIGURATIONS
    ↓
PROJECT SCORE NORMALIZATION
    │
    │ higher = more anomalous
    ▼
COST-BASED THRESHOLD TUNING
    │
    │ FP = 2
    │ FN = 500
    ▼
LOF PRODUCTION THRESHOLD
    │
    │ -0.07028774
    ▼
ADAPTIVE THRESHOLD
    ↓
REGIME DETECTION
    ├── legitimate regime → confirm → adapt
    │
    └── temporal drift → freeze → alert
    ↓
INCIDENT MANAGEMENT
    ↓
FINAL PROJECT REPORTING
```

The final operational decisions are therefore based on separate evidence:

```text
Hyperparameter tuning
    → chooses the best configuration

3 × 4 evaluation
    → compares model behaviour

Cost tuning
    → chooses the fixed production threshold

Adaptive threshold
    → handles legitimate distribution changes

Temporal detector
    → prevents harmful drift adaptation

Tests
    → prove each stage behaves as intended
```

---

# Final Numbers at a Glance

## Current rank-1 configurations

| Model | Configuration | Precision | Recall | F1 |
|---|---|---:|---:|---:|
| Isolation Forest | contamination=0.004, n_estimators=500, max_samples=1.0 | 0.440236 | 0.983333 | 0.608173 |
| **LOF** | contamination=0.004, n_neighbors=10, metric=manhattan | **0.471932** | 0.983333 | **0.637758** |
| One-Class SVM | nu=0.004, gamma=0.001, kernel=rbf | **0.471932** | 0.983333 | **0.637758** |

## Production threshold

```text
Preferred model      = LOF
Threshold            = -0.07028774
Expected cost        = 180
Precision            = 0.4000
Recall               = 1.0000
F1                   = 0.5714
FP                   = 90
FN                   = 0
```

## Fixed vs adaptive

The project evaluates the adaptive layer with **recall as the primary metric**, followed by precision and F1.

The validated continuous-lifecycle results are:

| Model | Fixed Recall | Adaptive Recall | Fixed F1 | Adaptive F1 | Δ F1 | Fixed FPR | Adaptive FPR |
|---|---:|---:|---:|---:|---:|---:|---:|
| Isolation Forest | 70.13% | 63.64% | 0.2544 | 0.3141 | **+0.0597** | 5.96% | **3.78%** |
| **LOF** | 72.73% | 61.36% | 0.1824 | **0.3735** | **+0.1911** | 9.77% | **2.62%** |
| One-Class SVM | 75.00% | 61.04% | 0.1655 | 0.2787 | **+0.1132** | 11.44% | **4.33%** |

## Test suite

```text
985 passed
3 warnings
0 failures
```
Milestone 3 – Multivariate Anomaly Detection
Objective

Extend anomaly detection beyond a single sensor signal and detect anomalies using multiple warehouse features simultaneously.

The service uses:

temperature
humidity
stock_count

Three anomaly detection algorithms are trained and evaluated:

Isolation Forest
One-Class SVM
Local Outlier Factor (LOF)
M3 Pipeline
Normal Sensor Data
        ↓
Feature Generation
        ↓
temperature + humidity + stock_count
        ↓
Train Anomaly Detection Models
        ↓
Isolation Forest
One-Class SVM
LOF
        ↓
Model Deployment
        ↓
Anomaly Scenario Testing
        ↓
Precision / Recall / F1 Evaluation
Anomaly Scenarios

The models are evaluated against multiple anomaly patterns:

Temperature Spike
Sudden temperature increase.
Stock Anomaly
Abnormal stock_count while other sensor values remain normal.
Temperature Drift
Gradual temperature change over time without a sudden spike.
Combined Anomaly
Multiple sensor features change together in an unusual pattern.

This tests whether the models can detect anomaly patterns beyond the original planted temperature anomalies.

M3 Evaluation

Each model is evaluated separately for each anomaly scenario using:

Precision
Recall
F1 score
Number of anomalies caught
Number of false alarms

The evaluation results are printed by the training/evaluation pipeline.



## Milestone status

| Milestone | Status | Notes |
|---|---|---|
| M3 - Multivariate | **Done (evaluation only)** | `src/multivariate_eval.py` trains on correlated normal data and tests relationship breaks (every value within 2σ, the pair wrong). Two test sets: the original planted breaks and a weaker, noisy variant. Not yet in the production models. Details below. |
| M4 - Root-cause hints | **Done** | `/detect` returns `root_cause_hint`: the nearest labeled past incident type (k=5 cosine vote over a history library built from separate seeds), or `unknown` when similarity < 0.8 or the reading is at the normal centre. The hint and explanation follow the final (adaptive) alert decision. Held-out matching: 59/60. |


### M3 Multivariate Evaluation

The anomaly detectors were evaluated on two synthetic relationship-break
cases using 5,000 normal training samples and 20 planted anomalies.

- Original planted breaks: LOF and Elliptic Envelope both achieved 1.00 recall
  with 18 false alarms.
- Weaker noisy breaks: LOF achieved 0.55 recall with 18 false alarms;
  Elliptic Envelope achieved 0.40 recall with 18 false alarms.
- Isolation Forest and One-Class SVM did not detect the weaker noisy breaks.
- These results are evaluation-only; the multivariate detectors are not yet
  part of the production models.

### Known limitations / next steps
- Production models are still trained on independent data, so `/detect` cannot yet flag relationship breaks. Next: switch `train_normal` to `generate_correlated_normal_data()`, re-run the R4.5 cost-threshold tuning, update `PRODUCTION_THRESHOLDS`, and add `relationship_break` to `default_history()`.
- Recall of 1.0 is against planted breaks of 1.5–2σ. Also report recall on smaller breaks (around 1σ) before relying on that number.
- In the current independent-data setup, a humidity-only spike matches `combined_anomaly` (similarity 0.93), because humidity is the only signal both share.
- SHAP uses an `Independent` masker, which ignores feature correlation, so `reasons` blames a single feature even for relationship breaks. `root_cause_hint` covers this case.

Milestone 4 – Root Cause / Explainable Anomaly Detection
Objective

M3 answers:

"Is this reading anomalous?"

M4 extends the system to answer:

"Why is this reading anomalous?"

The anomaly prediction API now provides feature-level explanations using SHAP-based feature contributions.

M4 Explanation Flow
Sensor Reading
      ↓
temperature + humidity + stock_count
      ↓
Anomaly Detection Model
      ↓
Anomaly Score
      ↓
SHAP Feature Contributions
      ↓
Top 3 Contributing Features
      ↓
Primary Reason
      ↓
Human-Readable Explanation
Feature Contributions

For every prediction, the service calculates normalized feature contributions for:

temperature
humidity
stock_count

The API returns the top contributing features in descending order.

Example:

"reasons": [
    {
        "feature": "stock_count",
        "contribution": 0.9968
    },
    {
        "feature": "humidity",
        "contribution": 0.0024
    },
    {
        "feature": "temperature",
        "contribution": 0.0008
    }
]

The contributions are normalized so that the returned feature contributions represent their relative contribution to the explanation.

Primary Reason

M4 additionally exposes the highest-contributing feature through primary_reason.

Example:

"primary_reason": {
    "feature": "stock_count",
    "contribution": 0.9968
}

The primary reason is derived directly from the top entry in the reasons list.

Human-Readable Explanation

The API also returns an explanation field so that downstream applications can display a readable explanation instead of only numerical feature contributions.

Example:

stock_count is the primary contributor to the anomaly
(99.7% of the normalized feature contribution).
/detect API Response

The anomaly detection API now exposes:

model
model_label
model_version
is_anomaly
score
production_threshold
model_prediction
model_is_anomaly
reasons
primary_reason
explanation
M4 Validation

M4 was validated through:

Unit tests
API tests
Feature contribution validation
Primary reason validation
Explanation field validation
Live FastAPI /detect verification
Swagger UI verification

The API was verified to return:

reasons
primary_reason
explanation

and primary_reason matches the highest-contributing feature from reasons.

M4 Status

Milestone 4: COMPLETED

Implemented:

SHAP-based feature explanations
Top-3 feature contributions
Normalized contribution values
Primary root-cause feature
Human-readable explanation
/detect API integration
API test coverage
Swagger verification
Live API verification