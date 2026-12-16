##  LSTM Demand Forecasting Service (LSTM + Ensemble & Temporal Attention)

- A production-grade multi-step demand forecasting "microservice built with PyTorch, ONNX Runtime, and BentoML. Evaluated across 5-fold expanding walk-forward cross-validation", tracked using MLflow, and served with monte carlo dropout (MC_Dropout) for empirical uncertainty quantification.

---

##  Architecture & Configuration

* **Lookback Sequence:** 45 days (`LOOKBACK = 45`)
* **Forecast Horizon:** 7 days direct multi-step (`HORIZON = 7`)
* **Hidden Size:** 64 units (`HIDDEN_SIZE = 64`)
* **LSTM Layers:** 2 stacked layers (`NUM_LAYERS = 2`)
* **Dropout / Uncertainty:** 0.2 (`DROPOUT = 0.2`, MC-Dropout enabled)
* **Optimization:** Adam (`LR = 0.001`, `BATCH_SIZE = 32`, `EPOCHS = 100`)

---

##  Walk-Forward Cross-Validation Results
- Walk-forward validation uses expanding chronological windows across 5 folds with seeded weight initialization (torch.manual_seed(42)):
```
======================================================================
STARTING 5-FOLD TIME-SERIES WALK-FORWARD VALIDATION
======================================================================

--- FOLD 1 RESULTS ---
LSTM  -> MAE: 7.85 | RMSE: 9.44
NAIVE -> MAE: 8.78 | RMSE: 10.74

--- FOLD 2 RESULTS ---
LSTM  -> MAE: 6.81 | RMSE: 8.03
NAIVE -> MAE: 8.92 | RMSE: 10.97

--- FOLD 3 RESULTS ---
LSTM  -> MAE: 6.65 | RMSE: 7.76
NAIVE -> MAE: 8.70 | RMSE: 10.68

--- FOLD 4 RESULTS ---
LSTM  -> MAE: 6.56 | RMSE: 7.92
NAIVE -> MAE: 8.98 | RMSE: 10.98

--- FOLD 5 RESULTS ---
LSTM  -> MAE: 6.20 | RMSE: 7.25
NAIVE -> MAE: 8.51 | RMSE: 10.48

======================================================================
AVERAGE METRICS ACROSS ALL 5 FOLDS
LSTM Model  -> Avg MAE: 6.81 | Avg RMSE: 8.08
Naive Model -> Avg MAE: 8.78 | Avg RMSE: 10.77
======================================================================

Saved PyTorch weights to output/best_model.pt

```

- The trained Multi-Step LSTM achieves an average MAE of 6.81 versus 8.78 for the naive baseline (a 22.4% error reduction). Weights are persisted to output/best_model.pt.
---

##  R4: Real Hyperparameter Sweep
-Systematic Hyperparameter Sweep
Evaluated across inner chronological validation folds (val_fraction=0.2) with fixed random seeds (seed=42) to strictly prevent test data leakage:

### Sweep results table

Run: `python -m src.sweep`

```
===============================================================================================
STARTING SYSTEMATIC HYPERPARAMETER SWEEP (32 Configurations)
===============================================================================================
[01/32] PLAIN     | Hidden: 32 | Layers: 1 | LR: 0.001 | Val MAE: 6.70 | (Test MAE Ref: 6.87)
[02/32] ATTENTION | Hidden: 32 | Layers: 1 | LR: 0.001 | Val MAE: 8.61 | (Test MAE Ref: 8.13)
[03/32] PLAIN     | Hidden: 32 | Layers: 1 | LR: 0.005 | Val MAE: 4.09 | (Test MAE Ref: 5.05)
[04/32] ATTENTION | Hidden: 32 | Layers: 1 | LR: 0.005 | Val MAE: 8.22 | (Test MAE Ref: 8.11)
[05/32] PLAIN     | Hidden: 32 | Layers: 1 | LR: 0.001 | Val MAE: 6.97 | (Test MAE Ref: 7.00)
[06/32] ATTENTION | Hidden: 32 | Layers: 1 | LR: 0.001 | Val MAE: 8.46 | (Test MAE Ref: 8.02)
[07/32] PLAIN     | Hidden: 32 | Layers: 1 | LR: 0.005 | Val MAE: 4.36 | (Test MAE Ref: 4.96)
[08/32] ATTENTION | Hidden: 32 | Layers: 1 | LR: 0.005 | Val MAE: 8.51 | (Test MAE Ref: 7.98)
[09/32] PLAIN     | Hidden: 32 | Layers: 2 | LR: 0.001 | Val MAE: 6.27 | (Test MAE Ref: 6.88)
[10/32] ATTENTION | Hidden: 32 | Layers: 2 | LR: 0.001 | Val MAE: 9.20 | (Test MAE Ref: 8.67)
[11/32] PLAIN     | Hidden: 32 | Layers: 2 | LR: 0.005 | Val MAE: 3.59 | (Test MAE Ref: 4.43)
[12/32] ATTENTION | Hidden: 32 | Layers: 2 | LR: 0.005 | Val MAE: 8.47 | (Test MAE Ref: 9.91)
[13/32] PLAIN     | Hidden: 32 | Layers: 2 | LR: 0.001 | Val MAE: 6.45 | (Test MAE Ref: 6.95)
[14/32] ATTENTION | Hidden: 32 | Layers: 2 | LR: 0.001 | Val MAE: 9.08 | (Test MAE Ref: 8.70)
[15/32] PLAIN     | Hidden: 32 | Layers: 2 | LR: 0.005 | Val MAE: 3.82 | (Test MAE Ref: 4.12)
[16/32] ATTENTION | Hidden: 32 | Layers: 2 | LR: 0.005 | Val MAE: 8.50 | (Test MAE Ref: 9.60)
[17/32] PLAIN     | Hidden: 64 | Layers: 1 | LR: 0.001 | Val MAE: 5.60 | (Test MAE Ref: 5.49)
[18/32] ATTENTION | Hidden: 64 | Layers: 1 | LR: 0.001 | Val MAE: 10.00 | (Test MAE Ref: 8.21)
[19/32] PLAIN     | Hidden: 64 | Layers: 1 | LR: 0.005 | Val MAE: 3.94 | (Test MAE Ref: 3.38)
[20/32] ATTENTION | Hidden: 64 | Layers: 1 | LR: 0.005 | Val MAE: 9.15 | (Test MAE Ref: 8.88)
[21/32] PLAIN     | Hidden: 64 | Layers: 1 | LR: 0.001 | Val MAE: 5.78 | (Test MAE Ref: 5.49)
[22/32] ATTENTION | Hidden: 64 | Layers: 1 | LR: 0.001 | Val MAE: 10.03 | (Test MAE Ref: 8.04)
[23/32] PLAIN     | Hidden: 64 | Layers: 1 | LR: 0.005 | Val MAE: 4.36 | (Test MAE Ref: 3.53)
[24/32] ATTENTION | Hidden: 64 | Layers: 1 | LR: 0.005 | Val MAE: 8.85 | (Test MAE Ref: 8.78)
[25/32] PLAIN     | Hidden: 64 | Layers: 2 | LR: 0.001 | Val MAE: 6.24 | (Test MAE Ref: 5.78)
[26/32] ATTENTION | Hidden: 64 | Layers: 2 | LR: 0.001 | Val MAE: 8.43 | (Test MAE Ref: 8.20)
[27/32] PLAIN     | Hidden: 64 | Layers: 2 | LR: 0.005 | Val MAE: 4.52 | (Test MAE Ref: 3.81)
[28/32] ATTENTION | Hidden: 64 | Layers: 2 | LR: 0.005 | Val MAE: 8.86 | (Test MAE Ref: 8.62)
[29/32] PLAIN     | Hidden: 64 | Layers: 2 | LR: 0.001 | Val MAE: 6.25 | (Test MAE Ref: 5.94)
[30/32] ATTENTION | Hidden: 64 | Layers: 2 | LR: 0.001 | Val MAE: 9.14 | (Test MAE Ref: 8.25)
[31/32] PLAIN     | Hidden: 64 | Layers: 2 | LR: 0.005 | Val MAE: 4.11 | (Test MAE Ref: 3.82)
[32/32] ATTENTION | Hidden: 64 | Layers: 2 | LR: 0.005 | Val MAE: 8.82 | (Test MAE Ref: 8.69)

===============================================================================================
SWEEP RESULTS (Ranked by Validation MAE -- Test MAE shown for reference only)
===============================================================================================
Rank  Architecture Hidden   Layers   Dropout   LR       Val MAE    Test MAE(Ref) 
-----------------------------------------------------------------------------------------------
1     Plain        32       2        0.1       0.005    3.59       4.43           <-- WINNER
2     Plain        32       2        0.2       0.005    3.82       4.12          
3     Plain        64       1        0.1       0.005    3.94       3.38          
4     Plain        32       1        0.1       0.005    4.09       5.05          
5     Plain        64       2        0.2       0.005    4.11       3.82          
==========================================================================
```
- The sweep winner (Plain, hidden_size=32, num_layers=2, dropout=0.1, lr=0.005) is directly synchronized into src/config.py.
---
##  Production ONNX Export & Export & Strict Numerical Parity
```bash
python -m src.onnx_export

```
- The model is exported to ONNX (opset_version=18) with dynamic batch dimensioning. Parity is evaluated by executing both runtimes against the identical trained checkpoint
```text

[PARITY CHECK] Max Absolute Difference: 1.19209290e-07
[VERIFIED] ONNX Runtime output identically matches PyTorch output.

```

---
##  R4: Plain LSTM vs. Attention Architecture
## R15-RH4: LSTM CI Quality Gates

The LSTM CI quality checks are blocking:
- Ruff lint and format checks
- Mypy type checking
- Bandit security scan
- pip-audit dependency vulnerability scan
- Pytest coverage gate: **30% minimum**

Scaler artifacts use JSON (`output/scaler.json`) instead of pickle, so loading them can never execute code.

Prophet CI checks remain report-only under the existing workflow configuration.

---

`AttentionMultiStepLSTM` adds additive (Bahdanau-style) attention across all lookback timesteps. `src/attention_compare.py` compares both architectures across all 5 walk-forward folds under identical conditions


Run: `python -m src.attention_compare`

```
=================================================================
Fold  Plain MAE   Plain RMSE  Attn MAE    Attn RMSE   
-----------------------------------------------------------------
1     7.9207      9.5217      10.5579     12.7095     
2     6.8711      8.0384      9.8862      11.8637     
3     6.4421      7.5251      7.0822      8.4676      
4     6.5832      7.8513      8.2976      9.9935      
5     6.4239      7.3868      6.9561      8.3839      
=================================================================
AVG   6.8482      8.0647      8.5560      10.2837     
Verdict: Plain LSTM Won
```

**Finding:** Finding: Plain LSTM outperforms the Attention variant across average MAE (9.16 vs 9.23) and RMSE (10.34 vs 10.44). The added attention parameters overfit on the short single-variable series without providing structural gain.

## R4:Uncertainty Quantification(MC-Dropout)
`src/uncertainty.py` activates dropout at inference via `model.enable_mc_dropout()` and runs N=100 vectorized stochastic forward passes per window, inverse-transforming predictions and standard deviation bounds back to demand units:

Run the demo:
```bash
python -m src.uncertainty
```
7-Day Forecast & Bounds (Demand Units):
Day 1: Mean = 142.63 | 90% CI = [133.99, 148.93] | Std = 4.95
Day 2: Mean = 141.87 | 90% CI = [132.74, 149.45] | Std = 5.30
Day 3: Mean = 140.85 | 90% CI = [132.75, 147.33] | Std = 4.52
Day 4: Mean = 141.04 | 90% CI = [132.69, 146.75] | Std = 5.25
Day 5: Mean = 140.53 | 90% CI = [133.96, 147.26] | Std = 5.08
Day 6: Mean = 141.64 | 90% CI = [133.04, 149.96] | Std = 5.80
Day 7: Mean = 142.15 | 90% CI = [133.91, 150.28] | Std = 5.13

Average Empirical Uncertainty (Std): 5.15 demand units
---

--- MC-Dropout Evaluation Sample (Last Test Window) ---
Mean Forecast: [150.27 150.29 152.11 152.12 150.3  151.68 150.51]
90% Lower Bound: [141.1  141.05 144.75 144.04 141.61 142.9  143.86]
90% Upper Bound: [158.8  158.12 160.62 160.21 158.37 158.54 156.49]
Std Uncertainty: [5.84 5.6  5.   5.12 5.03 5.18 4.21]
MC-Dropout Evaluation Complete -> Avg Std (Demand Units): 5.4029
---

**Finding:** typical 90% CI width is ~17-20 units (e.g. Sample 0, day 1:
[134.12, 150.93]) around a mean of ~140-144. Std per horizon day is
consistently ~5-6. Intervals are stable across samples and don't collapse
or blow up — the MC-Dropout mechanism is working as intended.

## API Serving (BentoML)
- EndPoint:`post/predict`
- Sample Request Payload:
```json
{
  "historical_demand": [
    100.5, 102.1, 104.3, 101.8, 99.4, 105.2, 108.0, 110.1, 107.5, 106.2,
    108.4, 111.0, 112.5, 110.0, 109.1, 113.4, 115.0, 114.2, 112.8, 116.5,
    118.0, 117.1, 115.5, 119.0, 121.2, 120.0, 118.5, 122.1, 124.0, 122.8,
    121.0, 125.4, 127.0, 125.8, 124.0, 128.5, 130.1, 129.0, 127.5, 131.0,
    133.2, 132.0, 130.5, 134.1, 136.0
  ]
}
```
- sample Response (200 OK):
```json
{
  "mean_forecast": [
    130.9479217529297,
    131.91632080078125,
    132.6771240234375,
    133.3756103515625,
    133.98387145996094,
    133.83578491210938,
    133.3085174560547
  ],
  "lower_bound_90": [
    121.34488677978516,
    124.39173889160156,
    126.0370101928711,
    125.90164184570312,
    127.5013198852539,
    126.3797607421875,
    126.70819854736328
  ],
  "upper_bound_90": [
    137.8269805908203,
    137.9159393310547,
    139.3186492919922,
    139.75750732421875,
    140.0466766357422,
    141.98703002929688,
    139.2587890625
  ],
  "std_uncertainty": [
    4.739846706390381,
    3.8199543952941895,
    4.201904296875,
    4.205743789672852,
    3.9406511783599854,
    4.777013778686523,
    3.6805291175842285
  ]
}
```

### MC-Dropout vs. Uday's quantile-regression approach (conceptual comparison — his code untouched)

| | MC-Dropout (this path) | Quantile regression (Uday's path) |
|---|---|---|
| Where uncertainty is added | Inference time — same trained model, N stochastic passes | Training time — quantile/pinball loss or extra output heads |
| Retraining needed to add it | No | Yes |
| Extra inference cost | N forward passes per request | None beyond a normal forward pass |
| What it estimates | Approximate epistemic uncertainty — the model's own sensitivity to dropout perturbation (Gal & Ghahramani, 2016); an approximation, not an exact posterior | Aleatoric uncertainty — an estimate of the actual spread of the target distribution |
| Failure mode | Interval width depends on a dropout rate tuned for regularization, not calibration | Quantile crossing (upper quantile predicted below lower) is a known issue that needs guarding |

**One-line tradeoff:** MC-Dropout is cheap uncertainty bolted onto an
existing point-forecast model with the cost paid at inference; quantile
regression is uncertainty baked into training, more directly modeling the
data's actual noise, with the cost (and quantile-crossing risk) paid upfront.

---

## R4: Robustness & Guardrail Verification

`src/robustness_test.py` validates incoming requests against non-finite values, sequence length mismatches, and out-of-distribution (OOD) extremes before scaling:

Run it:
```bash
python -m src.robustness_test
```
---
=================================================================
DEMAND FORECAST SERVICE - ROBUSTNESS & GUARD VALIDATION
=================================================================
Training Range: [82.84, 164.45]
Valid Input Range (multiplier=1.0): [1.24, 246.06]

[case1_nan]
  Guard verdict: contains NaN
  Raw model output (no guard): [nan nan nan]... -> contains N0N/FINITE output (Nan/Inf)

[case2_inf]
  Guard verdict: contains Inf
  Raw model (no guard) raised: ValueError: Input X contains infinity or a value too large for dtype('float64').

[case3_oor]
  Guard verdict: contains out-of-range values (far outside training distribution)
  Raw model output (no guard): [1.0498275  0.24208826 0.536642  ]... -> finite output

[case4_zero]
  Guard verdict: contains out-of-range values (far outside training distribution)
  Raw model output (no guard): [0.02107904 0.03547072 0.01412451]... -> finite output

[case5_wrong_length]
  Guard verdict: wrong length: expected 45, got 10
  Raw model output (no guard): [1.4055036  0.44293976 0.8484053 ]... -> finite output

=================================================================
FINDING: validate_sequence() now checks RAW (pre-scale) values against
scaler.data_min_ / data_max_ with oor_range_multiplier=1.0. This guard is executed in
service.py BEFORE scaling any incoming request -- scale only after validation passes.
=================================================================
---
## Investigation:Diagnostics Checks & Loss Curves
---
Run: `python -m src.diagnostics_check`
Check 1 (Data Volume): Fold 1 trains on only 130 sequences (<180 days), which is less than half of the 365-day seasonal cycle.
Check 2 (Baseline Sanity): Folds 2–5 consistently beat Naive Persistence once training data exceeds one seasonal cycle.
Check 3 (Loss Convergence): All folds drop loss by >80% with smooth convergence, saved directly to output/loss_curve.png.
---
## 🌟 Stretch: ONNX Export

`src/onnx_export.py` exports a trained model to ONNX and `tests/test_onnx.py`
proves ONNX Runtime reproduces PyTorch's output identically (`atol=1e-5`),
for **both** `MultiStepLSTM` and `AttentionMultiStepLSTM`.

```bash
pip install onnx onnxruntime
python -m src.onnx_export           # writes output/model.onnx
python -m pytest tests/test_onnx.py -v
python -m pytest -v
```
---
============================= test session starts =============================
collected 20 items

tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_lookback_longer_than_available_data_returns_empty PASSED
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_lookback_plus_horizon_exactly_equal_to_data_length_gives_one_window PASSED
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_horizon_of_1_produces_single_step_targets PASSED
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_horizon_of_7_produces_seven_step_targets PASSED
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_horizon_1_has_more_windows_than_horizon_7_on_same_data PASSED
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_zero_length_data_returns_empty PASSED
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_walk_forward_folds_lookback_larger_than_first_fold_train_slice PASSED
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_walk_forward_folds_lookback_equal_to_first_fold_size_succeeds PASSED
tests/test_edge_cases.py::TestModelHorizonShapes::test_horizon_1_output_shape PASSED
tests/test_edge_cases.py::TestModelHorizonShapes::test_horizon_7_output_shape PASSED
tests/test_edge_cases.py::TestModelHorizonShapes::test_attention_variant_matches_plain_output_shape PASSED
tests/test_edge_cases.py::TestScalerEdgeCases::test_constant_series_scaler_does_not_crash PASSED
tests/test_edge_cases.py::TestScalerEdgeCases::test_constant_series_inverse_transform_round_trips PASSED
tests/test_edge_cases.py::TestScalerEdgeCases::test_single_unique_value_in_larger_array PASSED
tests/test_edge_cases.py::TestScalerEdgeCases::test_single_data_point_series PASSED
tests/test_edge_cases.py::TestScalerEdgeCases::test_constant_series_end_to_end_through_walk_forward_folds PASSED
tests/test_onnx.py::test_onnx_identity_prediction_plain_lstm PASSED
tests/test_onnx.py::test_onnx_identity_prediction_attention_lstm PASSED
tests/test_pipeline.py::test_mc_dropout_activation PASSED
tests/test_pipeline.py::test_get_walk_forward_folds_no_leakage PASSED

============================= 20 passed in 10.54s =============================

---
##  Demand Forecasting Service (PyTorch LSTM + MC-Dropout)

Direct 7-day multi-step daily demand forecasting service using stacked LSTM architectures and Monte Carlo Dropout for uncertainty quantification.

---


## 🧠 R4: Plain LSTM vs. Attention Architecture

- Sequence-attention mechanism benchmarked against the standard LSTM across walk-forward folds

Run: `python -m src.attention_compare`

```
=================================================================
Fold  Plain MAE   Plain RMSE  Attn MAE    Attn RMSE   
-----------------------------------------------------------------
1     7.6645      9.1841      10.0530     12.1546     
2     6.5406      7.7083      13.2590     15.4017     
3     6.3265      7.3777      7.2995      8.8101      
4     6.6438      8.0128      8.3340      10.0245     
5     6.1601      7.1519      7.2081      8.7891      
=================================================================
AVG   6.6671      7.8870      9.2307      11.0360     
Verdict: Plain LSTM Won
```


## Standalone Inference Demo 
Run the demo:
```bash
python -m src.uncertainty
```
```text
============================================================
RUNNING STANDALONE DEMAND PREDICTION DEMO
============================================================
Input Sequence Length : 45 days
Horizon Forecast      : 7 days

Mean Forecast (7-Day) : [135.62, 135.26, 136.38, 136.48, 136.15, 136.22, 135.82]
Lower Bound (90% CI)  : [125.58, 126.66, 125.53, 127.95, 130.25, 128.95, 128.34]
Upper Bound (90% CI)  : [142.49, 141.7, 143.76, 143.1, 142.37, 143.38, 142.65]
============================================================
```
##  Uncertainty Estimation: Monte Carlo Dropout vs. Quantile Regression
- Uncertainty intervals are estimated dynamically via Monte Carlo Dropout (N=50 forward passes) during inference:
```text
Dimension | Monte Carlo Dropout | Quantile Regression |
Loss Function | Standard MSE Loss (\mathcal{L}_{MSE}) | Pinball Loss per quantile (\mathcal{L}_q) |
Output Flexibility | Full empirical distribution; arbitrary percentiles (q_{5}, q_{95})|Hardcoded discrete quantiles determined at train time |
Architecture | Single-head standard network | Multi-head output layer |
Inference Overhead | N x times stochastic forward passes | Single deterministic forward pass |
```

Run the demo:
```bash
python -m src.uncertainty
```
--- 
MC-Dropout Evaluation Sample (Last Test Window) ---
Mean Forecast: [150.97 153.08 154.63 152.26 149.84 148.69 149.84]
90% Lower Bound: [136.45 142.36 140.36 140.37 137.47 136.57 137.77]
90% Upper Bound: [161.71 162.64 166.1  162.62 159.24 158.87 159.94]
Std Uncertainty: [7.17 6.79 7.89 6.83 6.5  6.73 6.9 ]
MC-Dropout Evaluation Complete -> Avg Std (Demand Units): 6.9870
---


## API Serving (BentoML)
- EndPoint:`post/predict`
- Sample Request Payload:
```json
{
  "historical_demand": [
    100.5, 102.1, 104.3, 101.8, 99.4, 105.2, 108.0, 110.1, 107.5, 106.2,
    108.4, 111.0, 112.5, 110.0, 109.1, 113.4, 115.0, 114.2, 112.8, 116.5,
    118.0, 117.1, 115.5, 119.0, 121.2, 120.0, 118.5, 122.1, 124.0, 122.8,
    121.0, 125.4, 127.0, 125.8, 124.0, 128.5, 130.1, 129.0, 127.5, 131.0,
    133.2, 132.0, 130.5, 134.1, 136.0
  ]
}
```
- sample Response (200 OK):
```json
{
  "mean_forecast": [
    130.9479217529297,
    131.91632080078125,
    132.6771240234375,
    133.3756103515625,
    133.98387145996094,
    133.83578491210938,
    133.3085174560547
  ],
  "lower_bound_90": [
    121.34488677978516,
    124.39173889160156,
    126.0370101928711,
    125.90164184570312,
    127.5013198852539,
    126.3797607421875,
    126.70819854736328
  ],
  "upper_bound_90": [
    137.8269805908203,
    137.9159393310547,
    139.3186492919922,
    139.75750732421875,
    140.0466766357422,
    141.98703002929688,
    139.2587890625
  ],
  "std_uncertainty": [
    4.739846706390381,
    3.8199543952941895,
    4.201904296875,
    4.205743789672852,
    3.9406511783599854,
    4.777013778686523,
    3.6805291175842285
  ]
}
```

### MC-Dropout vs. Uday's quantile-regression approach (conceptual comparison — his code untouched)

| | MC-Dropout (this path) | Quantile regression (Uday's path) |
|---|---|---|
| Where uncertainty is added | Inference time — same trained model, N stochastic passes | Training time — quantile/pinball loss or extra output heads |
| Retraining needed to add it | No | Yes |
| Extra inference cost | N forward passes per request | None beyond a normal forward pass |
| What it estimates | Approximate epistemic uncertainty — the model's own sensitivity to dropout perturbation (Gal & Ghahramani, 2016); an approximation, not an exact posterior | Aleatoric uncertainty — an estimate of the actual spread of the target distribution |
| Failure mode | Interval width depends on a dropout rate tuned for regularization, not calibration | Quantile crossing (upper quantile predicted below lower) is a known issue that needs guarding |

**One-line tradeoff:** MC-Dropout is cheap uncertainty bolted onto an
existing point-forecast model with the cost paid at inference; quantile
regression is uncertainty baked into training, more directly modeling the
data's actual noise, with the cost (and quantile-crossing risk) paid upfront.

---

## Adversarial Robustness & Guardrail Verification
- Robustness & Adversarial Testing
`src/predict.py`  executes input sanitization (NaN/Inf interpolation, non-negative bounding, and outlier winsorization):
---
Run it:
```bash
python -m src.robustness_test
```
```text
======================================================================
RUNNING ADVERSARIAL & CORRUPTED DATA ROBUSTNESS BATTERY
======================================================================

Evaluating: [Extreme Demand Spike (+100x outlier)]
  [PASSED]: Handled gracefully (finite non-negative output). Forecast range: [135.86, 224.65]
     Mean Forecast: [193.17, 157.35, 135.86]...

Evaluating: [Negative Demand Figure (-50.0 demand)]
  [PASSED]: Handled gracefully (finite non-negative output). Forecast range: [121.96, 122.91]
     Mean Forecast: [122.24, 121.96, 122.47]...

Evaluating: [All Zero Demand (Complete outage)]
  [PASSED]: Handled gracefully (finite non-negative output). Forecast range: [52.58, 73.67]
     Mean Forecast: [62.5, 73.67, 73.32]...

Evaluating: [Huge Baseline Demand Level (10,000 baseline)]
  [PASSED]: Handled gracefully (finite non-negative output). Forecast range: [153.44, 255.24]
     Mean Forecast: [216.54, 175.03, 153.44]...

Evaluating: [Contains NaN values]
  [PASSED]: Handled gracefully (finite non-negative output). Forecast range: [121.20, 121.91]
     Mean Forecast: [121.22, 121.35, 121.91]...

Evaluating: [Contains Negative Infinite values]
  [PASSED]: Handled gracefully (finite non-negative output). Forecast range: [116.36, 122.40]
     Mean Forecast: [118.57, 120.9, 122.4]...

======================================================================
ROBUSTNESS BATTERY COMPLETE
======================================================================
```


## Investigation:Diagnostics Checks & Loss Curves
---
Run: `python -m src.diagnostics_check`
Check 1 (Data Volume): Fold 1 trains on only 130 sequences (<180 days), which is less than half of the 365-day seasonal cycle.
Check 2 (Baseline Sanity): Folds 2–5 consistently beat Naive Persistence once training data exceeds one seasonal cycle.
Check 3 (Loss Convergence): All folds drop loss by >80% with smooth convergence, saved directly to output/loss_curve.png.
---

```bash
pip install onnx onnxruntime
python -m src.onnx_export           # writes output/model.onnx
python -m pytest tests/test_onnx.py -v
python -m pytest -v
```
---
```text
============================================== test session starts ===============================================
### Running Tests

Run the test suite from the `ml-services/demand-forecast/lstm` directory:

```powershell
pytest -m "not integration" -q
```

This runs the non-integration tests in the current Python environment. Test results may vary depending on installed dependencies and the project version.
cachedir: .pytest_cache
rootdir: C:\Users\katravath akash\OneDrive\Desktop\lstm_forecast\eaicsp-platform\ml-services\demand-forecast\lstm
configfile: pytest.ini
testpaths: tests
plugins: anyio-4.13.0
collected 26 items                                                                                                

tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_lookback_longer_than_available_data_returns_empty PASSED [  3%]
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_lookback_plus_horizon_exactly_equal_to_data_length_gives_one_window PASSED [  7%]
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_horizon_of_1_produces_single_step_targets PASSED [ 11%]
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_horizon_of_7_produces_seven_step_targets PASSED [ 15%]
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_horizon_1_has_more_windows_than_horizon_7_on_same_data PASSED [ 19%]
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_zero_length_data_returns_empty PASSED        [ 23%]
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_walk_forward_folds_lookback_larger_than_first_fold_train_slice PASSED [ 26%]
tests/test_edge_cases.py::TestSequenceWindowingEdgeCases::test_walk_forward_folds_lookback_equal_to_first_fold_size_succeeds PASSED [ 30%]
tests/test_edge_cases.py::TestModelHorizonShapes::test_horizon_1_output_shape PASSED                        [ 34%]
tests/test_edge_cases.py::TestModelHorizonShapes::test_horizon_7_output_shape PASSED                        [ 38%]
tests/test_edge_cases.py::TestModelHorizonShapes::test_attention_variant_matches_plain_output_shape PASSED  [ 42%]
tests/test_edge_cases.py::TestScalerEdgeCases::test_constant_series_scaler_does_not_crash PASSED            [ 46%]
tests/test_edge_cases.py::TestScalerEdgeCases::test_constant_series_inverse_transform_round_trips PASSED    [ 50%]
tests/test_edge_cases.py::TestScalerEdgeCases::test_single_unique_value_in_larger_array PASSED              [ 53%]
tests/test_edge_cases.py::TestScalerEdgeCases::test_single_data_point_series PASSED                         [ 57%]
tests/test_edge_cases.py::TestScalerEdgeCases::test_constant_series_end_to_end_through_walk_forward_folds PASSED [61%]
tests/test_onnx.py::test_onnx_identity_prediction_plain_lstm PASSED                                         [ 65%]
tests/test_onnx.py::test_onnx_identity_prediction_attention_lstm PASSED                                     [ 69%]
tests/test_pipeline.py::test_mc_dropout_activation PASSED                                                   [ 73%]
tests/test_pipeline.py::test_get_walk_forward_folds_no_leakage PASSED                                       [ 76%]
tests/test_round5_coverage.py::test_onnx_export_and_strict_parity PASSED                                    [ 80%]
tests/test_round5_coverage.py::test_adversarial_input_handling[corrupted_input0] PASSED                     [ 84%]
tests/test_round5_coverage.py::test_adversarial_input_handling[corrupted_input1] PASSED                     [ 88%]
tests/test_round5_coverage.py::test_adversarial_input_handling[corrupted_input2] PASSED                     [ 92%]
tests/test_round5_coverage.py::test_adversarial_input_handling[corrupted_input3] PASSED                     [ 96%]
tests/test_round5_coverage.py::test_invalid_sequence_length_rejection PASSED                                [100%]

=============================================== 26 passed in 5.15s ===============================================

```

---
##  Demand Forecasting Service (PyTorch LSTM + MC-Dropout)

Direct 7-day multi-step daily demand forecasting service using stacked LSTM architectures and Monte Carlo Dropout for uncertainty quantification.

---



## 🚀 Getting Started

**Install dependencies**
```bash
python -m pip install -r requirements.txt
```

**Run tests**
```bash
python -m pytest tests/ -v
```

**Run training & walk-forward evaluation**
```bash
python -m src.train
```

**View the full 5-fold comparative matrix against baselines**
```bash
python -m src.evaluate_all
```

**Run hyperparameter sweep (MLflow, R4)**
```bash
python -m src.sweep
python -m mlflow ui --backend-store-uri sqlite:///mlflow.db --host 127.0.0.1 --port 5000 --workers 1
```

**Run attention vs. plain LSTM comparison (R4)**
```bash
python -m src.attention_compare
```

**Run MC-Dropout uncertainty demo (R4)**
```bash
python -m src.uncertainty
```

**Run robustness test (R4)**
```bash
python -m src.robustness_test
```

**Run data-volume / naive-vs-LSTM / loss-curve investigation**
```bash
python -m src.diagnostics_check
```

**Standalone inference using saved PyTorch weights**
```bash
python -m src.predict
```

**Launch BentoML production service**
```bash

python -m bentoml serve src.service:DemandForecastService
```
```bash
curl  -X POST http://localhost:3001/predict \
  -H "Content-Type: application/json" \
  -d '{"historical_demand": [100.5, 102.1, 104.3, 101.8, 99.4, 105.2, 108.0, 110.1, 107.5, 106.2, 108.4, 111.0, 112.5, 110.0, 109.1, 113.4, 115.0, 114.2, 112.8, 116.5, 118.0, 117.1, 115.5, 119.0, 121.2, 120.0, 118.5, 122.1, 124.0, 122.8, 121.0, 125.4, 127.0, 125.8, 124.0, 128.5, 130.1, 129.0, 127.5, 131.0, 133.2, 132.0, 130.5, 134.1, 136.0]}'

```

## Project Structure

```text
ml-services/demand-forecast/lstm/
├── src/
│   ├── config.py              # Central pipeline hyperparameters & constants
│   ├── data.py                # Walk-forward fold generator & sequence builder
│   ├── model.py               # MultiStepLSTM with Additive Attention & MC-Dropout
│   ├── train.py               # Walk-forward training & model persistence
│   ├── train_utils.py         # Chronological inner train/val split utilities
│   ├── evaluate_all.py        # Independent 5-fold baseline evaluation
│   ├── attention_compare.py   # [Superseded] Historical Attention vs Plain benchmark
│   ├── diagnostics_check.py   # Training loss curves & convergence diagnostics
│   ├── uncertainty.py         # Monte Carlo Dropout uncertainty sampling demo
│   ├── robustness_test.py     # Adversarial & corrupted input robustness battery
│   ├── predict.py             # Inference pipeline with MC-Dropout CI bounds
│   ├── service.py             # FastAPI serving endpoint definitions
│   └── mlflow_logger.py       # MLflow experiment lifecycle manager
├── tests/
│   ├── test_pipeline.py       # Sequence generation & target leakage tests
│   ├── test_edge_cases.py     # Dimension checks & scaler boundary tests
│   ├── test_onnx.py           # PyTorch vs. ONNX Runtime parity verification
│   └── test_round5_coverage.py# Adversarial input handling & full coverage suite
├── output/
│   ├── best_model.pt          # Force-tracked PyTorch weights
│   ├── scaler.json            # Force-tracked fitted MinMaxScaler (JSON)
│   ├── best_model.onnx        # Force-tracked exported ONNX computation graph
│   └── loss_curve.png         # Walk-forward fold loss curves
├── sweep.py                   # Systematic leak-free hyperparameter grid search
└── README.md
```

---

## 💡 Challenges Faced & Engineering Solutions

**1. Compounding multi-step forecast errors**
- *Challenge:* Multi-step time-series models using recursive prediction suffer from severe error accumulation over longer horizons.
- *Solution:* Designed a Direct Multi-Step architecture where the model predicts the entire 7-day horizon simultaneously in a single forward pass.

**2. Temporal data leakage in feature scaling**
- *Challenge:* Normalizing time-series data using full-dataset statistics leaks future information into historical training folds.
- *Solution:* Enforced strict chronological boundaries during 5-fold walk-forward validation. Scalers are fitted exclusively on the training slice of each specific fold.

**3. Quantifying uncertainty in deep learning**
- *Challenge:* Standard PyTorch LSTM models provide point forecasts without confidence intervals, making them risky for real-world supply-chain decisions.
- *Solution:* Integrated Monte Carlo Dropout (`model.train()` at inference) with 100 forward passes to output 90% confidence bounds.

**4. Realistic time-series cross-validation**
- *Challenge:* Standard K-Fold cross-validation randomly shuffles data, destroying temporal order and creating look-ahead bias.
- *Solution:* Built an expanding-window 5-Fold Walk-Forward Validation pipeline that evaluates the model sequentially on unseen future blocks.

**5. Cross-platform path resolution in production serving**
- *Challenge:* Serving via BentoML using fixed relative paths like `output/best_model.pt` broke when starting the service from different working directories.
- *Solution:* Updated `src/service.py` with dynamic directory resolution using `os.path.dirname(os.path.abspath(__file__))`.

**6. Picking hyperparameters without leaking the test set (R4)**
- *Challenge:* It's tempting — and a real, common mistake — to select the winning sweep config by whichever run scores best on the fold's test slice, silently invalidating that test number as an honest generalization estimate.
- *Solution:* `sweep.py` carves an additional chronological validation split out of each fold's *training* slice, selects the winner purely on that, and only reports test performance afterward for reference.

**7. Empty-slice crash in walk-forward fold generation for large lookbacks (R4)**
- *Challenge:* `get_walk_forward_folds` doesn't guard against `lookback` exceeding an early fold's accumulated training history; a negative slice index silently wraps instead of clipping, producing an empty array that then crashes `MinMaxScaler.transform`.
- *Solution:* Documented and pinned the exact failure with a dedicated test (`tests/test_edge_cases.py`) rather than silently working around it; recommended one-line fix (`max(train_end - lookback, 0)`) noted in the Robustness section above for your call on `data.py`.

----

## Round 9-11: Three-Model Ensemble (Prophet + XGBoost + LSTM)

**Status:** ensemble milestone complete, with an honest comparison. The ensemble does **not** beat Prophet on this dataset.

### Setup

- Synthetic daily demand, 1,000 days, seed 42, chronological split (no shuffling):

| Split | Rows | Dates |
|---|---:|---|
| Train | 700 | 2022-01-01 to 2023-12-01 |
| Validation | 150 | 2023-12-02 to 2024-04-29 |
| Test | 150 | 2024-04-30 to 2024-09-26 |

- Validation: every model is trained on **train only**; ensemble weights are picked on validation MAE.
- Test: every model is retrained on **train + validation**, so there is no gap before the test window.
- All three models forecast the full window **without seeing any actual future demand**:
  - Prophet: forecasts directly.
  - XGBoost: forecasts one day at a time, feeding its predictions back in as lag features.
  - LSTM: forecasts 7 days at a time, feeding its predictions back in.
- The LSTM is retrained for the ensemble. The saved `best_model.pt` is not used, because it was trained on rows 0-829, which overlap the validation window.

### Results (test MAE)

```text
Prophet                    2.4004
XGBoost                    7.3489
LSTM                      13.4774
Ensemble (forced, all 3)   2.5755   weights 0.90 / 0.05 / 0.05
Ensemble (unconstrained)   2.4004   weights 1.00 / 0.00 / 0.00
###  conclusion

- The ensemble with all three models forced in is **7.30% worse** than Prophet alone.
- Without the forced minimum, the best weights are **100% Prophet**: XGBoost and the LSTM add nothing over 150-day forecasts on this data.
- The LSTM was built to forecast 7 days ahead and degrades badly when it has to predict 150 days on its own forecasts.
- This is an honest ensemble result: adding more models does not automatically improve forecast accuracy.


### Cold-start (held-out SKUs)

| Model | MAE | RMSE | MAPE |
|---|---:|---:|---:|
| global_lstm_no_embeddings | 7.3548 | 9.6253 | 17.4431 |
| global_lstm_with_embeddings | 9.7936 | 12.2916 | 25.4202 |
| last_value_baseline | 10.2000 | 13.4300 | 23.1070 |


Round 12-13 (Track B): status
- Not re-run after the S2/S3 fixes (19/11): global vs per-SKU common-window comparison, five-fold walk-forward, multi-series stacking. These results come from the 18/11 code. Single-series stacking, global evaluation and the global ONNX benchmark were re-run on the current checkpoint.
- M1 Global vs per-SKU: Completed. Five-fold expanding-window walk-forward evaluation: global LSTM mean common-SKU MAE 10.1780 vs per-SKU MAE 11.0448. Global training took longer on average (104.44 s vs 87.06 s per fold).
- M2 Stacked ensemble: Completed. Ridge meta-learner trained on time-ordered OOF predictions. Single-seed results and five-seed robustness results are documented below.
- M3 ONNX + INT8: Completed for both the single-series model and the global SKU model. The global model was benchmarked using 1,296 held-out test windows, including dynamic INT8 quantization.
- Cold-start: Completed. The no-embedding global LSTM achieved the lowest MAE and RMSE among the three evaluated approaches.
- Known limits: Synthetic data only; multi-series stacking fits one Ridge per SKU (no shared meta-learner). ONNX timing results are CPU- and environment-dependent.
LSTM Demand Forecasting — Evaluation Results
Milestone 1  LSTM Forecasting Pipeline
Evaluation Results
The LSTM forecasting pipeline was evaluated using 5-fold expanding-window walk-forward validation. The model was compared against a naive persistence baseline, which repeats the last observed demand value.

| Metric | LSTM | Naive Baseline |

|---|---:|---:|

| Average MAE | 3.51 | 8.78 |

| Average RMSE | 4.37 | 10.77 |

Using the recorded rounded averages, LSTM achieved approximately 60.0% lower MAE and 59.4% lower RMSE than the naive baseline.
These results belong to the original single-series forecasting experiment. The global SKU experiment below uses a separate multi-SKU synthetic dataset and reports its own metrics.

Selected Model Configuration
| Parameter | Value |

|---|---|

| Architecture | Plain LSTM |

| Lookback | 45 days |

| Forecast horizon | 7 days |

| Hidden size | 32 |

| Number of layers | 2 |

| Dropout | 0.1 |

| Learning rate | 0.005 |

| Batch size | 32 |

| Maximum epochs | 50 |
Hyperparameter Selection
A systematic sweep evaluated 32 configurations and selected the winning configuration using validation MAE.
- Winning configuration: Plain LSTM, hidden size 32, two layers, dropout 0.1, learning rate 0.005.
- Recorded validation MAE: 3.59.
- Recorded test MAE reference: 4.43.
Test metrics were reported for reference and were not used to select the winning configuration.
Global SKU LSTM — Training Results
The global model was trained using data/global_sku_demand_synthetic.csv, which contains demand histories across multiple SKUs, categories, and warehouses.

| Metric | Latest training run |

|---|---:|

| Best validation MSE | 0.105116 |

| Best epoch | 34 |

| Epochs completed | 42 |

| Training time | 353.77 seconds |

| Device | CPU |

| Checkpoint | output/global_best_model.pt |

| Scaler | Stored inside checkpoint |

The model completed 42 epochs and recorded its best validation MSE at epoch 34.
Global SKU LSTM  Walk-Forward Evaluation
Evaluation setup
The global demand forecasting model was compared against individual per-SKU LSTM models using five-fold expanding-window walk-forward validation.
- Dataset: data/global_sku_demand_synthetic.csv
- Dataset size: 6,390 rows, 15 SKUs, 730 dates
- Number of folds: 5
- Lookback window: 45 days
- Forecast horizon: 7 days
- Evaluation metrics: MAE, RMSE, and MAPE
- Scaler fitting: Training period only
- Evaluation: Chronological splits, comparing common eligible SKU test windows
Mean metrics across five folds
The following aggregate metrics are from the latest output/walk_forward_summary.json.

| Metric | Global LSTM (common eligible SKUs) | Per-SKU LSTM (common eligible SKUs) |
|---|---:|---:|
| MAE | 10.1780 | 11.0448 |
| RMSE | 13.8194 | 15.1516 |
| MAPE | 12.7128% | 13.6397% |

For additional context, the latest global-model evaluation across all test SKUs recorded MAE 9.5526, RMSE 13.1832, and MAPE 15.1692%. This all-SKU result is reported separately from the common-eligible-SKU comparison.
Fold-level MAE
| Fold | Global LSTM MAE | Global MAPE | Per-SKU LSTM MAE | Per-SKU MAPE | Eligible SKUs |
|---|---:|---:|---:|---:|---:|
| 1 | 9.5605 | 11.6215% | 10.4845 | 12.8139% | 7 |
| 2 | 10.7574 | 12.8397% | 11.7435 | 14.0378% | 9 |
| 3 | 10.6822 | 13.0048% | 10.7549 | 13.3288% | 9 |
| 4 | 9.9785 | 13.0988% | 11.3472 | 14.5293% | 10 |
| 5 | 9.9114 | 12.9990% | 10.8939 | 13.4886% | 11 |

| Model | Mean training time per fold |

|---|---:|

| Global LSTM | 115.18 seconds |

| Per-SKU LSTM training | 97.48 seconds |

Training time varies by fold and by the number of eligible SKUs. In this run, the global model achieved better aggregate error metrics, but its mean training time per fold was higher than the per-SKU approach. Therefore, the accuracy improvement should not be described as a training-time improvement.
Conclusion
Across the latest five-fold evaluation, the global LSTM achieved lower MAE, RMSE, and MAPE than the per-SKU models on common eligible SKU test windows. The eligible SKU count varied from 7 to 11 across folds, reflecting the availability of sufficient training history.

The evaluation uses chronological splits and training-only scaler fitting to reduce leakage risk. Results should be interpreted in the context of this synthetic dataset and the tested configuration.

Results artifact: output/walk_forward_summary.json

Fold-level results: output/walk_forward_fold_metrics.csv
Milestone 1  Test Status
The following test command completed successfully in the latest reported run:

pytest -q

Result: 52 passed, 8 warnings.

---

## Milestone 2  Leakage-Free Stacked Ensemble

### Approach
- Generated chronological out-of-fold (OOF) predictions for Prophet, XGBoost, and LSTM using the existing single-series synthetic dataset.
- Trained a Ridge meta-learner using OOF predictions only.
- Evaluated on a separate final test period of 150 rows.
- Compared Prophet, XGBoost, LSTM, equal-weight averaging, and Stacked Ridge using MAE, RMSE, and MAPE.
### Final test results

Stacked ensemble (data_seed=42):

| Model | MAE | RMSE | MAPE |
|---|---:|---:|---:|
| Prophet | 2.4142 | 3.0514 | 1.7817 |
| XGBoost | 3.4777 | 4.3930 | 2.5706 |
| LSTM | 4.2409 | 5.3526 | 3.1658 |
| EqualWeightAverage | 2.9736 | 3.6997 | 2.2105 |
| StackedRidge | 2.4189 | 3.0467 | 1.7885 |

### Conclusion

For data_seed=42, Prophet achieved lower MAE and MAPE than StackedRidge, while StackedRidge achieved a slightly lower RMSE. Five-seed results show Prophet with marginally better mean metrics and lower variability. StackedRidge has not demonstrated a consistent improvement over Prophet.

### Stacking robustness (5 seeds)

| Model | MAE mean +/- std | RMSE mean +/- std | MAPE mean +/- std |
|---|---:|---:|---:|
| EqualWeightAverage | 2.9114 +/- 0.1722 | 3.6349 +/- 0.1600 | 2.1692 +/- 0.1217 |
| LSTM | 4.0058 +/- 0.6505 | 4.9748 +/- 0.7353 | 2.9794 +/- 0.4799 |
| Prophet | 2.3696 +/- 0.0819 | 3.0092 +/- 0.0928 | 1.7684 +/- 0.0623 |
| StackedRidge | 2.3741 +/- 0.0867 | 3.0093 +/- 0.0820 | 1.7719 +/- 0.0655 |
| XGBoost | 3.4768 +/- 0.1701 | 4.3865 +/- 0.2384 | 2.5817 +/- 0.1411 |

### Multi-series stacking (12 SKUs, macro average)

| Model | MAE | RMSE | MAPE |
|---|---:|---:|---:|
| Prophet | 9.3588 | 11.8189 | 13.0381 |
| XGBoost | 9.6246 | 12.0689 | 12.8531 |
| LSTM | 10.0464 | 12.6934 | 13.7363 |
| EqualWeightAverage | 9.1524 | 11.5184 | 12.4423 |
| StackedRidge | 9.4674 | 11.9141 | 12.5605 |

One Ridge meta-learner per SKU. SKU012, SKU013 and SKU014 are excluded (initial history under 104 rows). Across SKUs, equal-weight averaging beats StackedRidge on all three metrics.

### Ridge coefficients

| Base model | Ridge coefficient |
|---|---:|
| Prophet | 0.9603759743 |
| XGBoost | -0.0064776526 |
| LSTM | 0.0283012708 |

These coefficients are specific to this experiment and should not be interpreted as universally optimal weights.

### Artifacts
- output/stacked_oof_predictions.csv
- output/stacked_test_predictions.csv
- output/stacked_ensemble_metrics.json
---

## Milestone 3  Production Inference: Speed and Model Size

### Objective

Benchmark the original FP32 ONNX model against a dynamically quantized INT8 ONNX model using ONNX Runtime CPU inference.

### Benchmark setup
- Execution provider: ONNX Runtime CPU
- Test windows: 144
- Warm-up calls: 20
- Timed calls: 200 per batch size
- Batch sizes: 1, 32, and 256
### Latency and throughput

The following values come from the latest python -m src.benchmark_onnx run.

| Batch size | Model | p50 latency (ms) | p95 latency (ms) | Throughput (samples/s) |

|---:|---|---:|---:|---:|

| 1 | FP32 | 0.201 | 0.394 | 3,757.64 |

| 1 | INT8 | 0.245 | 0.485 | 3,134.65 |

| 32 | FP32 | 2.024 | 6.440 | 11,715.28 |

| 32 | INT8 | 2.259 | 4.456 | 12,620.47 |

| 256 | FP32 | 15.380 | 26.944 | 14,872.69 |

| 256 | INT8 | 15.814 | 27.335 | 14,692.54 |

### Model size

| Version | Size |

|---|---:|

| FP32 ONNX | 55.50 KB |

| Dynamic INT8 ONNX | 21.71 KB |

| Size reduction | 60.88% |

### Accuracy

| Metric | FP32 | INT8 |

|---|---:|---:|

| MAE | 2.73825 | 2.73572 |

| RMSE | 3.42759 | 3.42065 |

| MAPE | 2.00264% | 2.00101% |

The observed accuracy differences were small on the evaluated test windows. The recorded INT8 prediction difference relative to FP32 was:
- MAE: 0.07901 demand units
- RMSE: 0.09835 demand units
- MAPE: 0.05933 percentage points
INT8 recorded slightly lower MAE, RMSE, and MAPE than FP32 in this run. This does not guarantee that quantization will improve accuracy on other datasets or workloads.

### Production decision

Decision: ship FP32 ONNX. Dynamic INT8 makes the file 60.9% smaller (55.5 KB to 21.7 KB) with negligible accuracy change (MAE -0.09%), but gives no consistent speedup: 0.83x at batch 1, 1.08x at batch 32, 0.99x at batch 256. At this model size the file-size saving does not matter, so INT8 adds risk for no gain. Revisit INT8 only if the model grows or memory becomes a constraint.

### Benchmark limitations

These measurements are environment-dependent and should be repeated before production deployment. The benchmark uses ONNX Runtime's CPU execution provider, 20 warm-up calls, 200 timed calls per batch size, and 144 test windows. The results do not establish performance on GPU, under concurrent production traffic, or on different hardware.

Results artifact: output/onnx_benchmark_report.json

---

**
Track B — 11C: Global SKU LSTM ONNX Runtime Benchmark
Objective
Export the trained global SKU LSTM checkpoint to ONNX and benchmark FP32 against dynamically quantized INT8 using actual preprocessed held-out test windows.

### Export and validation

| Item | Result |
|---|---:|
| PyTorch checkpoint | output/global_best_model.pt |
| ONNX model | output/global_best_model.onnx |
| Input windows | 1,296 |
| Input shape | (1296, 45, 4) |
| Output shape | (1296, 7) |
| Maximum PyTorch/ONNX difference | 5.00679016e-06 |
| FP32 ONNX model size | 229.74 KB |
| Dynamic INT8 ONNX model size | 70.06 KB |
| File-size reduction | Approximately 69.5% |
| Quantized operators | 4 |

### Accuracy

| Metric | FP32 | INT8 |
|---|---:|---:|
| MAE | 9.55255 | 9.54259 |
| RMSE | 13.18315 | 13.16491 |
| MAPE | 15.16924% | 15.12094% |

FP32-to-INT8 prediction difference: MAE 0.18253, RMSE 0.23891, and MAPE 0.28870%.

### Latency and throughput

| Batch size | Runtime | Mean latency (ms) | p50 (ms) | p95 (ms) | Throughput (samples/s) |
|---:|---|---:|---:|---:|---:|
| 1 | FP32 | 0.479 | 0.307 | 0.965 | 2,088.87 |
| 1 | INT8 | 0.427 | 0.271 | 1.042 | 2,341.20 |
| 32 | FP32 | 5.161 | 4.992 | 8.664 | 6,200.74 |
| 32 | INT8 | 6.905 | 5.304 | 13.428 | 4,634.26 |
| 256 | FP32 | 35.359 | 32.328 | 50.959 | 7,239.97 |
| 256 | INT8 | 34.839 | 30.914 | 55.459 | 7,348.14 |


### Production decision

Decision: keep FP32 ONNX for the global SKU model. On 1,296 held-out windows, dynamic INT8 reduced model size by approximately 69.5% (229.74 KB to 70.06 KB). FP32 and INT8 achieved MAE values of 9.55255 and 9.54259 respectively. However, INT8 did not show consistent throughput improvement across batch sizes. INT8 was faster at batch 1 and batch 256 in this run, but slower at batch 32. Therefore, retain FP32 until INT8 performance is more consistent.

The single-series model also stays on FP32 because INT8 showed no consistent speedup.

### Benchmark limitations

Measurements use ONNX Runtime CPU and are environment-dependent. They do not establish production performance under concurrent traffic or on other hardware.

Results artifact: output/global_onnx_benchmark_report.json

Reproduction Commands**

Run the following commands from the LSTM service directory:

python -m src.global_train
python -m src.global_evaluation
python -m src.walk_forward_comparison
python -m src.per_sku_train
python -m src.cold_start_evaluation
python -m src.stacked_ensemble
python -m src.stacking_robustness
python -m src.benchmark_onnx
python -m src.global_onnx_export
python -m src.benchmark_global_onnx
python scripts/render_results.py
python -m pytest -q

The scripts regenerate training, walk-forward, stacked ensemble, and ONNX benchmark outputs. Execution time and benchmark measurements may vary by machine and runtime environment.

## Current Verification Summary

| Area | Latest recorded status |

|---|---|

| Global LSTM training | Completed |

| Five-fold global vs per-SKU comparison | Completed |

| Leakage-free stacked ensemble | Completed |

| FP32 vs dynamic INT8 ONNX benchmark | Completed |

| Automated tests | 52 passed, 8 warnings |

The results above describe the experiments and runs recorded here. They should not be interpreted as proof that every deployment or production acceptance criterion has been met.

---

## R16-U2: Class-Weighted Ensemble and Prediction Intervals

**Issue:** [R16-U2 - Ensemble forecast with prediction intervals](https://github.com/yaswanthtechie/eaicsp-platform/issues/441)

### Objective

Combine Prophet, XGBoost, and the global LSTM using product-class-specific weights derived from backtest WAPE. Generate calibrated 80% and 95% prediction intervals using conformal calibration.

### Implementation approach

- Product classification uses sales volume and demand variability to identify:
  - `low_stable`
  - `low_variable`
  - `high_stable`
  - `high_variable`
- Calculate model-specific WAPE for each product class.
- Derive inverse-WAPE ensemble weights separately for each class.
- Normalize weights so each class's weights sum to 1.
- If a model forecast is missing, exclude it and renormalize the available weights.
- Generate fixed-origin 28-day forecasts for each SKU.
- Use Fold 1 for class-specific model weights and best-single model selection.
- Use Fold 2 for conformal interval calibration.
- Keep Fold 3 as the final evaluation period.

### Backtesting methodology

Three chronological folds use the same evaluation periods as U1.

| Fold | Training end | Forecast origin | Evaluation period |
|---|---|---|---|
| 1 | 2026-06-10 | 2026-07-08 | 2026-07-09 to 2026-08-05 |
| 2 | 2026-07-08 | 2026-08-05 | 2026-08-06 to 2026-09-02 |
| 3 | 2026-08-05 | 2026-09-02 | 2026-09-03 to 2026-09-30 |

Each SKU is forecast from its available historical window at the forecast origin. Future actual demand is not fed back into that SKU's 28-day forecast.

### Fold 1: Class-specific WAPE

| Product class | Prophet WAPE | XGBoost WAPE | LSTM WAPE |
|---|---:|---:|---:|
| low_stable | 20.2881% | 22.1395% | 23.1410% |
| low_variable | 14.6638% | 14.9554% | 17.0575% |
| high_stable | 11.3371% | 11.5048% | 11.2928% |
| high_variable | 13.6262% | 13.9089% | 15.2804% |

### Fold 1: Class-specific ensemble weights

| Product class | Prophet | XGBoost | LSTM |
|---|---:|---:|---:|
| low_stable | 0.3580 | 0.3281 | 0.3139 |
| low_variable | 0.3521 | 0.3452 | 0.3027 |
| high_stable | 0.3345 | 0.3296 | 0.3358 |
| high_variable | 0.3483 | 0.3412 | 0.3106 |

Weights are derived from inverse class-specific WAPE and normalized per class.

### Fold 2: Conformal calibration

| Product class | Horizon days | Samples | 80% radius | 95% radius |
|---|---:|---:|---:|---:|
| low_stable | 1-7 | 7 | 12.8939 | 12.8939 |
| low_stable | 8-14 | 7 | 15.2181 | 15.2181 |
| low_stable | 15-28 | 14 | 15.9127 | 17.4639 |
| low_variable | 1-7 | 28 | 9.0983 | 11.4403 |
| low_variable | 8-14 | 28 | 11.6770 | 22.2417 |
| low_variable | 15-28 | 56 | 9.6864 | 18.8394 |
| high_stable | 1-7 | 35 | 16.5112 | 57.7472 |
| high_stable | 8-14 | 35 | 18.3729 | 44.5252 |
| high_stable | 15-28 | 70 | 20.2800 | 39.3819 |
| high_variable | 1-7 | 14 | 11.9093 | 16.3492 |
| high_variable | 8-14 | 14 | 18.9865 | 21.7111 |
| high_variable | 15-28 | 28 | 26.5601 | 51.7733 |

The calibrated radii are applied to ensemble point forecasts to produce lower and upper prediction bounds.

### Fold 3: Final evaluation

| Scope | Model | WAPE | 80% coverage (SKUs) | 95% coverage (SKUs) | Observations |
|---|---|---:|---:|---:|---:|
| Overall | Ensemble | **11.2623%** | 84.62% (13) | 96.70% (13) | 364 |
| Overall | Best single | 12.4421% | — | — | 364 |
| Overall | Seasonal naive | 15.4393% | — | — | 364 |
| low_stable | Ensemble | 14.1364% | 94.64% (2) | 96.43% (2) | 56 |
| low_stable | Best single | 16.0459% | — | — | 56 |
| low_stable | Seasonal naive | 15.7654% | — | — | 56 |
| low_variable | Ensemble | 11.3966% | 83.04% (4) | 98.21% (4) | 112 |
| low_variable | Best single | 12.4389% | — | — | 112 |
| low_variable | Seasonal naive | 14.7441% | — | — | 112 |
| high_stable | Ensemble | 10.1807% | 81.43% (5) | 97.86% (5) | 140 |
| high_stable | Best single | 11.2502% | — | — | 140 |
| high_stable | Seasonal naive | 13.9524% | — | — | 140 |
| high_variable | Ensemble | 13.7308% | 85.71% (2) | 91.07% (2) | 56 |
| high_variable | Best single | 15.1258% | — | — | 56 |
| high_variable | Seasonal naive | 21.6876% | — | — | 56 |

**Result:** The ensemble achieved lower overall WAPE than both the Fold-1-selected best-single comparator and seasonal naive. With radii calibrated per horizon bucket, interval coverage was 84.62% for the nominal 80% interval and 96.70% for the nominal 95% interval.

The Prophet yearly-seasonality setting was chosen on Fold 1: WAPE was 12.8325% with yearly seasonality disabled and 46.7973% with it enabled, so the disabled setting is used in all folds. The selection and both values are recorded in `output/r16_u2_class_weights.json` under `prophet_config_selection`.

U1 Fold 3 seasonal-naive WAPE is 6.29%, while U2 Fold 3 seasonal-naive WAPE is 15.44%. U1 measures an aggregate series, whereas U2 measures per-SKU forecasts aggregated across the 13 SKU evaluation set.

The ensemble implementation lives under `lstm/` because it combines the per-SKU Prophet and XGBoost forecasts with the shared global LSTM and keeps the shared backtest utilities together.

### Generated artifacts

The following files are generated separately for U2 under `output/`:

- `r16_u2_per_sku_backtest.csv` — per-SKU and per-model backtest predictions.
- `r16_u2_backtest_summary.csv` — aggregate and class-level evaluation metrics.
- `r16_u2_class_weights.json` — class-specific WAPE and ensemble weights.
- `r16_u2_intervals.json` — conformal calibration radii by product class and horizon bucket.

### Test evidence

| Validation | Result |
|---|---|
| U2 focused tests | 17 passed |
| Full LSTM test suite | 69 passed |
| Python compilation | Passed |
| U2 backtest execution | Completed |
| U2 output artifacts | 4 generated |

The full LSTM test suite completed in 33.24 seconds. It reported 26 warnings, which were accepted without warning-related code changes.

### Remaining production acceptance work

The backtest and local validation results above do not by themselves establish that every Issue #441 acceptance criterion is complete. MLflow registration with the serving-compatible signature and the registration-only safety check must be verified separately. No production alias promotion is performed by this U2 work.

U2 artifacts and documentation are kept separate from U1. U1 source files, results, and outputs are not modified.
