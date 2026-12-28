# Sales Data Validation Pipeline

## Objective

This project simulates receiving messy sales data from a client, validates the data quality,
cleans what can be safely corrected, and reports issues before the data is used for downstream forecasting.

## Project Structure

```text
.
├── configs/
│   └── sales_rules.yaml       # Defines the data quality rules and severities
├── data/
│   ├── messy_sales.csv        # Auto-generated messy data (Input)
│   └── clean_sales.csv        # Sanitized data ready for the warehouse (Output)
├── logs/
│   └── validation_*.log       # Timestamps logs tracking rule failures and data drift
├── data_validator/
│   ├── __init__.py            # Frozen public API namespace
│   ├── main.py                # Pipeline orchestrator and CLI entrypoint
│   ├── make_messy_data.py     # Generates synthetic client data mapped to the sales_fact schema
│   ├── validator.py           # Core Pydantic-powered validation engine (Quality Gate)
│   └── registry.py            # Dynamic custom rule registry
├── rules/
│   └── custom_rules.py        # User-defined validation and transformation functions
├── pyproject.toml             # Project build configuration and dependencies
├── CHANGELOG.md               # Semantic versioning history
└── README.md                  # This documentation
```

## Installation & Setup

To install the library and register the CLI commands locally, run:
```bash
# Install core runtime dependencies and CLI tools
pip install -e .

# If you are developing or running tests, include the dev dependencies:
pip install -e ".[dev]"

```

## Public API & Versioning Policy

This project strictly adheres to **Semantic Versioning (SemVer 2.0)**. To guarantee stability for downstream consumers (e.g., orchestrators, DAGs), only the objects explicitly exposed in `data_validator/__init__.py` are considered part of the public API:

*   `DataValidator`
*   `ConfigRule` 
*   `ValidationResult`
*   `RowLevelResult`
*   `resolve_env_path`
*   `ReportComparator`
*   `register_rule`
*   `SecurityError`

**What constitutes a Breaking Change (Major Version Bump `X.0.0`)?**
1. **Configuration Schema:** Removing or renaming keys in the YAML specification (`profiles`, `rules`, `depends_on`, etc.).
2. **Method Signatures:** Changing parameters or return types of the public API methods (e.g., `DataValidator.validate()`, `validate_row()`).
3. **Output Payloads:** Deleting or renaming fields in the `ValidationResult` or `RowLevelResult` payload.
4. **Rule Extension Contract:** Altering the `func(df, *, field, **kwargs)` signature requirement for `@register_rule` functions.
5. **Python Support:** Dropping support for previously supported Python versions.
6. **Import Path:** Renaming or moving the importable package (e.g. `src` → `data_validator`).


## Pipeline

1. Generate intentionally messy sales data.
2. Validate common data quality issues.
3. Clean recoverable problems.
4. Export cleaned dataset.

## Issues Detected

- Missing quantities
- Duplicate rows
- Negative quantities
- Invalid dates

## Cleaning Performed

- Parsed multiple date formats into a single datetime format.
- Removed exact duplicate rows.
- Standardized product names by:
  - converting to lowercase
  - removing leading/trailing spaces
  - removing hyphens

## Decision on Negative Quantities

Negative quantities are **flagged but not removed or changed**.

### Why?

A negative quantity can represent several business situations:

- customer return
- refund
- data entry error
- inventory correction

Automatically changing negatives to zero or deleting those rows risks losing valid business events.

Instead, this pipeline flags them for manual review while preserving the original data. This approach maintains data integrity and allows domain experts to determine whether each record is legitimate before model training.

This is generally the safest strategy in production data pipelines.

# Data Quality Validator (Vivek's Quality Gate):
- A configuration-driven data quality firewall designed to sit between raw data ingestion and the data warehouse. 
- It evaluates business rules defined in YAML, automatically validating data and dropping bad rows before they reach downstream ML models

## 1. Defining Rules (YAML):
- ERROR severity: Flags the pipeline and drops the offending rows during cleaning.
- WARNING severity: Logs the anomaly to track data drift but allows the row to pass through.
```yaml
  # configs/sales_rules.yaml
#  some of the rules provided here 
rules:
  # --- SIMPLE RULES (Built-in) ---
  - name: date_not_null
    field: date
    type: not_null
    severity: ERROR

  - name: unit_price_valid
    field: unit_price
    type: range
    min: 0.01
    severity: ERROR

  # --- COMPLEX RULES (Custom Escape Hatch) ---  
  - name: composite_pk_unique
    type: custom
    function: data_validator.custom_rules.check_composite_unique
    subset: ['date', 'sku_id', 'warehouse_id']
    severity: ERROR

  - name: flag_negative_quantities
    field: quantity_sold
    type: transform
    function: data_validator.custom_rules.flag_negatives
    severity: INFO
```

## 2. Custom Rules Extensibility
- If you need a validation check that standard YAML properties do not support, use the custom or transform rule types.  
- This allows you to dynamically point to external Python functions while maintaining the separation of configuration and execution.
### Calling Convention: 
- All user-supplied Python functions must accept the Pandas DataFrame as the first positional argument. 
- All other configuration properties (including field) are injected dynamically as keyword arguments.

## 3. Integrating with Pipelines
- The DataValidator acts as a drop-in quality gate for orchestrators like Airflow, Prefect, or Dagster.
- The validate() method returns a Pydantic ValidationResult object, offering clean attribute access for pipeline branching.
- Empty data batches will automatically register as a WARNING
- Here is the standard implementation pattern to plug it into your pipeline:

```Python
import pandas as pd
from data_validator.validator import DataValidator

def quality_gate(df: pd.DataFrame, config_path: str):
    """
    Pipeline Node: Validates incoming data batches before warehouse ingestion.
    """
    # 1. Initialize validator from YAML config
    validator = DataValidator.from_config(config_path)
    
    # 2. Evaluate dataset against all rules
    result = validator.validate(df)
    
    # 3. Handle pipeline errors and alert using standard attribute access
    if not result.passed:
        print(f"GATE FAILED: {result.total_rows_affected} rows affected.")
        
        for err in result.errors:
            print(f"  -> Rule: {err['rule']} | Field: {err['field']} | Count: {err['count']} rows failed")
                
        # Return payload for Dead Letter Queue (DLQ) processing
        return "REJECT_BATCH", result.errors
        
    # 4. Return strictly cleaned dataset if valid
    # strict=True drops any rows that triggered an ERROR-level rule
    clean_df = validator.clean(df, strict=True)
    print(f"GATE PASSED: {len(clean_df)} valid rows ready for ingestion.")
    
    return "PROCEED", clean_df

```

## 3. How to run main.py
```bash
id ../data/messy_
Standard run
python -m data_validator.main --input data/messy_sales.csv --config configs/sales_rules.yaml
python -m data_validator.validate_cli --file data/messy_sales.csv --config configs/sales_rules.yaml --output reports/output.json

Force generation of new synthetic data
python -m data_validator.main --generate
```
## Output

Running the project generates:

- `data/messy_sales.csv`
- `data/cleam_sales.csv`
- `logs/validation_time-stamp.log`


# Rule Versioning (The Contract Update):
- Rule versioning is critical for auditing data drift and understanding pipeline behavior over time. 
- By embedding a version string in your configuration, every validation report explicitly states which rule set was active during execution. 
- This ensures that if a data batch that passed in previous batch fails in present batch, we can quickly trace the discrepancy back to a specific configuration change.

## Configuration (YAML):
- Added a version string at the root level of the rules configuration file.
```yaml
# configs/sales_rules.yaml
version: "1.1.0"
rules:
  - name: date_not_null
    field: date
    type: not_null
    severity: ERROR
```

## Output (JSON Report):
- The CLI and pipeline orchestrator will automatically extract this version from the YAML and inject it into the final ValidationResult payload. 
- This makes it highly trackable for downstream CI/CD jobs 
```json
{
  "config_version": "1.1.0",
  "passed": false,
  "total_rows_affected": 8,
  "errors": [
    {
      "rule": "date_not_null",
      "field": "date",
      "count": 1
    }
  ]
}
```

# Standalone Validation CLI (validate_cli.py):
- The project includes a standalone command-line interface designed to act as a quality gate for CI/CD workflows and automated pipelines. 
- It runs the data validator engine, exports a detailed JSON summary, and returns standard system exit codes based on the validation results.

## CLI Arguments:
- --file: The file path to the input CSV dataset (e.g., data/messy_sales.csv).
- --config: The file path to your YAML configuration rules (e.g., configs/sales_rules.yaml).  
- --output: The destination path where the JSON validation report will be saved (e.g., reports/output.json).

## Integration & Behavior:
- JSON Reporting: The CLI extracts the full ValidationResult (including error counts, rows affected, and the configuration version) and exports it to the path specified in --output
- CI/CD Exit Codes: The script behaves like a standard Unix utility. If the data passes all ERROR-level rules, it exits with code 0 (Success). If validation fails, it exits with code 1 (Failure), automatically halting pipeline runners like GitHub Actions or Jenkins.

## How to Run:
It is recommended to run the CLI as a module from the root directory of the project. Here are standard execution examples:  
```bash
# Standard validation run
python -m data_validator.validate_cli --file data/messy_sales.csv --config configs/sales_rules.yaml --output reports/output.json

# Running against alternative datasets and rulesets
python -m data_validator.validate_cli --file data/messy_sales_1.csv --config configs/sales_rules_1.yaml --output reports/output_1.json
python -m data_validator.validate_cli --file data/messy_sales_2.csv --config configs/sales_rules_2.yaml --output reports/output_2.json
```
Alternatively, if you prefer not to use the module flag, you can execute using pyproject.toml cofig file:
```bash
pip install -e .
validate_data --file data/messy_sales.csv --config configs/sales_rules.yaml --output reports/output.json
```

# Configuring pyproject.toml file:
- In true enterprise environments, the standard is to not call python directly at all. 
- Instead, the project is packaged using a pyproject.toml file with defined console_scripts. 
- This installs your CLI tool directly into the virtual environment, allowing you to run it like a native system command from anywhere.

## Step 1: Create pyproject.toml
```toml
[build-system]
requires = ["setuptools>=61.0"]
build-backend = "setuptools.build_meta"

[project]
name = "data-validator"
version = "1.0.0"
description = "A configuration-driven data quality firewall."
readme = "README.md"
requires-python = ">=3.9"
dependencies = [
    "pandas",
    "pydantic",
    "pyyaml"
]

[project.scripts]
# This is the magic line.
# It maps the terminal command 'validate-data' to the 'main' function inside 'data_validator/validate_cli.py'
validate_data = "data_validator.validate_cli:main"

# for generating the synthetic data
generate_messy_data = "data_validator.make_messy_data:main"

# for running the complete orchestrator pipeline
run_pipeline = "data_validator.main:main"

[tool.setuptools]
packages = ["data_validator"]
```

## Step 2: Install the Package Locally:
- Ensure your Conda environment (where your app is running) is activated. 
- Then, run the following pip command from your root validation/ directory (where the pyproject.toml file is located):
```bash
pip install -e .
```
- The -e flag stands for "editable". This means if you change the code inside data_validator/validate_cli.py, you do not have to reinstall the package for the changes to take effect.
- The dot (.) tells pip to install the package located in your current folder.

## Step 3: Run Your Native Command:
- You no longer need to call python, use -m, or worry about file paths. 
- The tool is now installed globally in your Conda environment as an executable command.
- You can run your validation from anywhere on your machine using this exact command:
```bash
# data_validator.validate_cli:main
validate_data --file data/messy_sales.csv --config configs/sales_rules.yaml --output reports/output.json

# "data_validator.make_messy_data:main"
generate_messy_data

#"data_validator.main:main"
run_pipeline
```

# Performance Benchmarking (perf_test.py):

## Objective:
- To guarantee performance at scale, this project includes a dedicated benchmarking script. 
- This utility allows you to generate a 100,000-row file to stress-test the validation pipeline. 
- The primary goal is to confirm your rules run in vectorized pandas, not Python loops. 
- The script will measure and log the actual time taken to validate the dataset. 
- This ensures that if it's slow, you can profile and fix before moving on.

## Features:
- **Scalable Data Generation:** Dynamically generate hundreds of thousands of rows on the fly to test pipeline limits.
- **Strict Time Thresholds:** Define maximum acceptable execution durations. The script warns if the validation exceeds this threshold, acting as a performance gate in CI/CD.
- **Audit Logging:** Automatically outputs metrics to the console and generates timestamped audit files in the logs/ directory for historical performance tracking.

## CLI Arguments:
- --data-path: Path where test data will be generated and read from (default: data/perf_100k_sales.csv).
- --config: Path to the YAML validation rules (default: configs/dev/sales_rules.yaml).
- --n-rows: Number of rows to generate (default: 100000).
- --time-threshold: Maximum acceptable execution duration in seconds (default: 3.0).
- --log-dir: Directory for saving timestamped log files (default: logs).
- --log-level: Set the standard logging level (default: INFO).

## How to Run:
- You can execute the performance test using standard Python execution from the root directory:
```bash
# Standard 100k row benchmark using defaults
python -m data_validator.perf_test

# Stress test with 500k rows and a strict 5-second limit
python -m data_validator.perf_test --n-rows 500000 --time-threshold 5.0
```

### Adding to pyproject.toml:
- To follow your existing enterprise standards, add perf_test.py to [project.scripts] section in pyproject.toml
```toml
# for running the  Performance at scale Generate a 100,000-row file
perf_test = "data_validator.perf_test:main"
```
```bash
pip install -e .
perf_test --n-rows 100000 --time-threshold 4.5
```

### Performance Benchmark Results

The validation engine uses heavily optimized, vectorized pandas operations. Scaling tests demonstrate that throughput actually rises with volume. 

A standard benchmark run validates over 100,000 rows in less than a quarter of a second:

> **Rows processed:** 103,100 | **Rules evaluated:** 10 | **Total Execution Time:** 0.3106 seconds

**Scaling Performance:**
* 10,310 rows -> 0.0765s (1,34,771 rows/sec)
* 103,100 rows -> 0.3106 (3,31,938 rows/sec)
* 515,500 rows -> 1.4223s (3,62,441 rows/sec)
* 1,000,000 rows -> 2.8406s (3,52,038 rows/sec)

# Batch Folder Validation (validate_folder.py):

## Objective:
- The validate_folder.py script scales the validation engine to handle entire directories of data files at once. 
- It introduces a routing mechanism that dynamically maps specific CSV file patterns to their corresponding YAML configuration rules. 
- This is ideal for processing daily data lake partitions or batch uploads where multiple datasets with different schemas arrive simultaneously.

## Features:
- **Dynamic Routing:** Use a JSON mapping file to route different file patterns (e.g., sales_*.csv vs hr_data.csv) to entirely different YAML rulesets.
- **Automated JSON Reporting:** Optionally export detailed, row-level JSON error reports for every file processed, alongside a master aggregate summary for the batch.
- **Resilient Processing:** Automatically handles corrupt, empty, or unreadable files by logging the failure and safely continuing the batch job
- **Validator Caching:** Optimizes CPU and I/O by parsing YAML configurations only once and caching the validator objects in memory.

## CLI Arguments:
- --folder: The target directory containing the data files to validate.
- --mapping: Path to a JSON file mapping glob patterns to YAML config files (Mutually exclusive with --config).
- --config: Path to a single YAML config file to apply to all discovered files (Mutually exclusive with --mapping).
- --pattern: File pattern to match when using a single config (default: *.csv).
- --save-reports: Flag to enable generating and saving detailed JSON reports to disk.
- --output-dir: Destination folder for JSON reports when --save-reports is active (default: reports).
- --top-n: Number of top error rules to summarize in the final log output (default: 3).

## The Routing Map:
- When dealing with multiple data sources, create a JSON routing file (e.g., routing_map.json) to dictate which rules apply to which files. 
- The engine will match the keys against the files in your folder.
```json
{
  "sales_*.csv": "configs/sales_rules.yaml"
}
```

## How to Run:
- You can execute this module directly from the root directory:
```bash
# Log-only mode using a mapping file (Fastest)
python -m data_validator.validate_folder --folder data/ --mapping routing_map.json

# Run against a folder using a single config and generate JSON reports
python -m data_validator.validate_folder --folder data/ --config configs/sales_rules.yaml --save-reports --output-dir reports/
```

### Adding to pyproject.toml:
- In true enterprise environments, the standard is to not call python directly at all. 
- We can integrate this batch processor into your existing pyproject.toml file alongside your other commands.
- Add the following line to your [project.scripts] section:
```toml
# for batch validating multiple files and folders
validate_folder = "data_validator.validate_folder:main"
```
- Once added, install the package locally using the editable flag:
```bash
pip install -e .
```
You can now trigger batch validations from anywhere on your machine as a native system command:
```bash
validate_folder --folder data/ --mapping .\configs\routing_map.json --save-reports --output-dir .\reports\csv_files_report
```

# Rule Dependencies (depends_on):
- The validation engine supports rule dependencies to prevent "cascading" errors on garbage data. 
- By using the depends_on parameter, you can suppress downstream rule evaluations for a specific row if it has already been flagged by a foundational rule.
- This ensures cleaner logs, prevents redundant error reporting, and guarantees that complex mathematical or pattern-based rules do not waste resources evaluating fundamentally broken data.

## How It Works:
- When a rule evaluates a dataset, it generates a boolean failure mask. 
- If a rule has a depends_on configuration, the engine checks the failure masks of the specified parent rules. 
- It then applies a bitwise AND NOT operation (mask & ~parent_mask) to explicitly ignore any rows that the parent rule already caught.

## Configuration Example:
In your YAML configuration, add the depends_on key as a list of parent rule names.
```yaml
rules:
  # 1. Foundational Rule: Catches completely unparseable strings
  - name: unparseable_dates
    field: date
    type: custom
    function: data_validator.custom_rules.check_unparseable_dates
    severity: ERROR

  # 2. Dependent Rule: Only evaluates rows that passed the 'unparseable_dates' rule
  - name: date_in_range
    field: date
    type: range
    min: '2024-01-01'
    max: '2026-12-31'
    severity: WARNING
    depends_on: ["unparseable_dates"]
```

## Important Behaviors & Best Practices:
- **Sequential Execution:** The validation engine processes rules top-to-bottom as they appear in the YAML file. Parent rules must be defined before the rules that depend on them.
- **Missing Dependencies:** If a rule specifies a dependency that has not been executed yet (or does not exist), the engine will gracefully log a WARNING and evaluate the rule normally without suppression.
- **Cleaning Phase:** Dependencies are fully respected during the clean() phase as well. If a row is targeted for removal by a parent rule, it will not be double-counted or redundantly processed by dependent rules.


# 1. Secure Custom Rule Registry

- To prevent malicious actors from injecting arbitrary system commands via the YAML configuration, a config can only call functions that were registered with `@register_rule()`.

## How It Works:
- The pipeline does not blindly use `eval()` or `importlib` on the string provided in the `function` key.
- Rule functions live in `.py` files inside the rules folder (`rules/` by default, or `--rules-dir`) and are decorated with `@register_rule()` from `data_validator/registry.py`.
- **Provable Safety:** If a configuration file names a function that is not in the registry (e.g., `os.system`), the validator raises a `SecurityError` and halts before any data is processed.
- **Trust boundary:** every `.py` file under the rules folder is executed when rules are discovered. Only point `--rules-dir` at a folder you trust as much as this repository's own code.

# 2. Rule Conflict Detection

- To prevent wasted compute cycles on validation checks that can never pass, the engine evaluates the logical integrity of your YAML configuration at load time.

## How It Works:
- When the `DataValidator` initializes, it maps out the boundaries of all numerical constraints (like `range` rules).
- **Intra-rule Conflicts:** If a single rule is impossible (e.g., `min: 100`, `max: 10`), it immediately raises a `ValueError`.
- **Inter-rule Conflicts:** If two separate rules mathematically contradict each other on the same field (e.g., one requires `quantity > 0` and another requires `quantity < -1`), the engine detects the overlap and aborts pipeline startup.

# 3. The Golden Regression Suite

- As custom rules evolve, there is a risk that tweaking a Python function might accidentally alter its baseline behavior (a regression). 
- To prevent this, the project includes a fixed "Golden Regression" suite.

## How It Works:
- A static, "known messy" dataset (`data/messy_sales_500.csv`) is paired with a strictly controlled test script (`tests/test_regression.py`).
- The test asserts exact, hardcoded expectations—down to the specific number of rows each rule is expected to flag.
- Executing `pytest` automatically runs this suite, acting as a strict safety net when refactoring code. If a rule's logic breaks, the regression test fails instantly.

# 4. Performance Profiling Per Rule

When a pipeline runs slowly, aggregate execution times are not enough to find the bottleneck. The validation engine tracks and logs the exact execution duration of every individual rule down to the microsecond.

## How It Works:
- High-resolution timers wrap the evaluation logic for each rule.
- The `ValidationResult` object now includes a `rule_timings` dictionary and a `slowest_rule` property.
- When executing via `main.py` or `perf_test.py`, the CLI automatically prints a sorted performance breakdown so data engineers can target the exact rule that needs optimization.

```text
--- RULE TIMINGS (Slowest First) ---
  • unparseable_dates              : 0.114520s
  • composite_pk_unique            : 0.082140s
  • sku_format                     : 0.045230s
  • unit_price_valid               : 0.002130s
```
# 5. Incremental Validation (Watermarking)
- For large datasets, re-validating the entire historical file every day is inefficient. 
- The incremental validation feature allows the pipeline to process only the newly arrived rows (the delta).

## How It Works:
- **State Tracking:** The engine requires a monotonic identifier, such as a sequential transaction_id or an updated_at timestamp.
- **Pre-Filtering:** Upon execution, the pipeline reads the previous high-water mark from a hidden state file (e.g., .watermark.json). It strictly filters the incoming data (df = df[df['id'] > last_watermark]) before validation begins.
- **Append Mode:** If validation passes, the engine intelligently appends the new rows to the existing output file (skipping headers) and updates the local state file to the new maximum ID.

## CLI Arguments:
- --incremental: Enables the watermarking engine.
- --watermark-col: Defines the column to track (e.g., transaction_id).

### without pyproject.toml config:
```bash
# Standard incremental run
python -m data_validator.main --incremental --watermark-col "transaction_id"

# validate_cli run
python -m data_validator.validate_cli --file data/messy_sales.csv --config configs/sales_rules.yaml --output reports/cli_report.json --incremental --watermark-col "transaction_id"

# Batch processing multiple files incrementally
python -m data_validator.validate_folder --folder data/ --config configs/sales_rules.yaml --save-reports --output-dir reports/ --incremental --watermark-col "transaction_id"
```

### with pyproject.toml config:
```bash
pip install -e .

# Standard incremental run
run_pipeline --incremental --watermark-col ""transaction_id"

# validate_cli run
validate_data --file data/messy_sales.csv --config configs/sales_rules.yaml --output reports/cli_report.json --incremental --watermark-col "transaction_id"

# Batch processing multiple files incrementally
validate_folder --folder data/ --config configs/sales_rules.yaml --save-reports --output-dir reports/op --incremental --watermark-col "transaction_id"
```


# Validation Profiles

## Feature Description
The **Validation Profiles** feature allows you to define multiple named rule-sets (e.g., `default`, `strict`, `lenient`, `sales`, `finance`) inside a **single YAML configuration file**. 

Previously, if you needed to change a single threshold for a specific pipeline run, you had to duplicate the entire YAML file, leading to a maintenance nightmare. With Validation Profiles, you can apply the **DRY (Don't Repeat Yourself)** principle by defining core rules once and creating specialized profiles that inherit and override those rules as needed.

## ⚙️ How It Works
The engine dynamically builds a tailored rule-set in memory just before execution based on your CLI arguments.

1. **Hierarchical Structure:** The YAML configuration now uses a `profiles:` key.
2. **Deep Inheritance (Multi-Level):** A profile can use the `inherits: <profile_name>` key to pull in all rules from a parent profile. The engine recursively resolves the entire inheritance tree, allowing you to build complex profile chains without repetition.
3. **Smart Overrides:** If a child profile defines a rule with the *same name* as a rule in any of its ancestor profiles, the child's version completely overwrites the parent's version.
4. **Loud Fallbacks:** If you do not specify a profile via the CLI, the system will automatically look for and run the `default` profile, logging this action clearly so you always know what rules were applied.
5. **Fail-Fast Security:** If you specify a profile that does not exist (e.g., a typo like `--profile strct`), the pipeline will immediately halt and throw an error to prevent you from accidentally validating data against the wrong rules.

### Configuration Example
```yaml
version: "1.0.0"
profiles:
  default:
    rules:
      - name: date_not_null
        field: date
        type: not_null
        severity: ERROR
      - name: quantity_positive
        field: quantity_sold
        type: range
        min: 0
        severity: WARNING  # Warns on negative numbers

  strict:
    inherits: default
    rules:
      - name: quantity_positive  # Overrides the parent rule
        field: quantity_sold
        type: range
        min: 1
        severity: ERROR    # Fails and drops rows with 0 or negative numbers
```

## How to Run:
* All core CLI scripts have been updated to support the --profile and --list-profiles arguments.

### 1. List Available Profiles:
* Don't want to open the YAML file? You can ask the CLI to list all available profiles in a given config file. This intercepts the script and exits cleanly without running any data processing.
```bash
python -m data_validator.main --list-profiles
python -m data_validator.validate_cli --config configs/sales_rules.yaml --list-profiles
python -m data_validator.validate_folder --config configs/sales_rules.yaml --list-profiles
```

### 2. Standard Pipeline (main.py)
* Run your end-to-end simulation and validation flow.
```bash
# Automatically falls back to the 'default' profile
python -m data_validator.main

# Explicitly run the 'strict' profile
python -m data_validator.main --profile strict
```

### 3. CI/CD Pipeline Gate (validate_cli.py)
* Run the strict validation gate designed for automated environments.
```bash
python -m data_validator.validate_cli --file data/messy_sales.csv --config configs/sales_rules.yaml --profile strict --output reports/report.json
```

### 4. Batch Folder Validation (validate_folder.py)
* Apply profiles across an entire directory of CSV files.

#### Single Profile for the Whole Folder:
```bash
python -m data_validator.validate_folder --folder data/ --config configs/sales_rules.yaml --profile strict --save-reports
```

#### Hybrid Mapping (Advanced):
* If you are using a mapping.json file to route different data to different configs, you can now define specific profiles directly inside the JSON mapping!
```json
{
  "sales_data/*.csv": "configs/sales_rules.yaml", 
  "finance_data/*.csv": {
    "config": "configs/finance_rules.yaml",
    "profile": "strict"
  }
}
```
```bash
python -m validate_folder --folder data/ --mapping configs/mapping.json
```


# Config-Driven Data Validation Pipeline

This project is a robust, config-driven data validation and cleaning pipeline. It allows data analysts to define strict quality gates in a declarative YAML file, without needing to write or edit Python code. 

Recently, the pipeline was upgraded with two major capabilities: **Cross-Field (Conditional) Rules** and **Aggregate Thresholds**. 

---

## New Features

### 1. Cross-Field (Conditional) Rules
**Description:**
Real-world data rules often depend on multiple columns. For example, "If the country is US, the zip code must be 5 digits." Previously, these cross-column checks required writing custom Python functions. Now, you can define them entirely in the YAML configuration using the `conditional` rule type. This keeps the configuration accessible to non-engineers.

**How It Works:**
When the validator engine encounters a `conditional` rule, it performs a clever two-step intersection:
1. It looks at the `condition_field` and creates a hidden mask of rows where the condition is met (e.g., `warehouse_id == "WH-01"`).
2. It mocks a temporary rule and evaluates the `target_type` against the target `field` across the entire dataset.
3. It combines the two masks: a row is only flagged as a failure if it matches the condition *and* fails the target rule check.

**YAML Configuration Example:**
```yaml
- name: wh_01_minimum_price
  type: conditional
  condition_field: warehouse_id
  condition_value: "WH-01"
  field: unit_price
  target_type: range
  min: 15.0
  severity: WARNING
```
### 2. Aggregate Thresholds (Batch Rejection)

#### Description:
Data cleaning pipelines should not silently process garbage data. If a dataset is heavily corrupted (e.g., 90% of the rows are missing critical IDs), the pipeline shouldn't just filter out the 90% and pass along a tiny, mangled dataset. Aggregate thresholds act as a "circuit breaker," refusing to clean a batch if the failure rate is too high.

#### How It Works:
The validator keeps a running tally of failures:

* **Per-Rule Thresholds (max_fail_pct):** Different rules have different tolerances. You can define a maximum acceptable failure rate for a specific rule. If breached, the batch is rejected. Note that `max_fail_pct` is only enforced on `ERROR`-severity rules; `WARNING`-severity rules allow rows to pass through and do not participate in threshold-based batch rejection.

* **Global Profile Thresholds (global_max_fail_pct):** Acts as a final safety net. If the total percentage of bad rows in the entire dataset exceeds this limit, the batch is rejected.

* **The Safeguard:** If thresholds are breached during validation, the batch_rejected flag is flipped to True. If you attempt to call .clean() on a rejected batch, the pipeline throws a hard error and refuses to touch the data.

#### YAML Configuration Example:
```yaml
profiles:
  default:
    global_max_fail_pct: 0.20  # Rejects if >20% of ALL rows fail anything
    rules:
      - name: sku_format
        field: sku_id
        type: regex
        pattern: "^SKU-[0-9]{4}$"
        severity: ERROR
        max_fail_pct: 0.05     # Rejects if >5% of rows fail THIS specific rule
```

# Data Validation Pipeline: Drift Detection & Observability

## Feature Description

The pipeline now includes stateful **Drift Detection (Data Observability)**. Instead of evaluating data quality in a vacuum where batches merely pass or fail, the system now possesses a "memory." It tracks the failure rates of specific validation rules over time to detect gradual degradation (the "boiling frog" effect) or sudden spikes in bad data.

To prevent alert fatigue, the drift detection utilizes a **Dual-Threshold Alarm System** configured in the YAML ruleset:
*   **Relative Jump (`drift_rel_min`):** The failure rate must increase by a significant percentage compared to its historical baseline (e.g., doubling).
*   **Absolute Floor (`drift_abs_min`):** The raw failure rate must also increase by a meaningful percentage of the total dataset (e.g., a flat 5% increase) to ensure tiny blips are ignored.

These thresholds can be defined globally per profile or overridden on a per-rule basis.

## How It Works

The drift detection logic is decoupled from the core validation engine to ensure that historical trends do not forcefully reject an otherwise internally valid batch. The execution flow follows these steps:

*   **Validation:** The `DataValidator` evaluates the incoming batch against the defined rules and compiles a `ValidationResult` report containing the `total_rows` and failure counts.
*   **History Retrieval:** The `ReportComparator` accesses the hidden `.history/` directory to load past JSON validation reports.
*   **Baseline Computation:** The comparator establishes two baselines for every rule: the immediate previous run and a rolling average of the last 10 runs.
*   **Threshold Evaluation:** The current failure rate is mathematically compared against both baselines. An alert is only prepared if **both** the relative and absolute thresholds are breached. 
*   **Non-Blocking Alerts:** Any triggered drift alerts are logged directly to the console and log files as `WARNING` level messages, leaving the batch's actual pass/fail status untouched.
*   **State Preservation:** The current `ValidationResult` is securely serialized to a JSON string and saved into the `.history/` directory to act as a baseline for future runs.

# Scalable Streaming Engine (Chunked Validation)

## Feature Description
The Streaming Engine is a high-performance architectural upgrade designed to process massive datasets (e.g., 5+ million rows, multiple gigabytes) that are too large to fit into active system memory (RAM). 

Instead of attempting to load an entire CSV file into a single Pandas DataFrame—which causes systems to freeze or crash with Out-Of-Memory (OOM) errors—the Streaming Engine processes the file sequentially in bite-sized chunks. It seamlessly tracks global error thresholds, aggregates rule performance, and handles cross-row validation without losing the big picture.

## How It Works: The "Two-Pass" Architecture
Validating chunks in isolation creates a unique challenge: *How do you know if a row in Chunk 10 is an exact duplicate of a row in Chunk 1 if Chunk 1 has already been cleared from memory?* 

To solve this while drastically reducing memory usage, the `validate_stream` engine uses a highly efficient Two-Pass approach:

*   **Pass 1: The Global Scout** 
    The engine rapidly skims the file chunk-by-chunk, loading *only* the specific columns required for global rules (like `date`, `sku_id`, and `warehouse_id` for composite key checks). It uses vectorized string concatenation to build a lightweight, global "cheat sheet" (a hash set) of all duplicate keys across the entire file.
*   **Pass 2: The Deep Validation**
    The engine streams through the file a second time, processing all standard configuration rules (Regex, Ranges, Null checks) on each chunk. For global rules, instead of looking at the whole file, it instantly cross-references the current row against the "cheat sheet" generated in Pass 1.
*   **Aggregation & Thresholds**
    As each chunk finishes, its error counts, warnings, and execution timings are aggregated into a running tally. Once the final chunk completes, the global failure rate is calculated against your profile's thresholds (e.g., `global_max_fail_pct: 0.25`), and a single, unified JSON report is produced.

---

## How to Run
The chunking feature is fully integrated into the existing Command Line Interfaces and is strictly opt-in. If you do not provide a chunk size, the application will default to the standard, fully in-memory execution.

### 1. Generate Massive Test Data Safely
* The data generator has been upgraded to write data to disk in batches, preventing OOM crashes during the creation of massive test files.
```bash
# Generate 5 million rows in safe batches of 500,000
python -m data_validator.make_messy_data --n-base 5000000 --chunk-size 500000 --output data/large_messy_sales.csv
```

### 2. Execute Streaming Validation
* To trigger the Streaming Engine, simply add the --chunk-size flag to your standard validation command.
```bash
# Validate the massive dataset using 500,000 row chunks
python -m data_validator.validate_cli --file data/large_messy_sales.csv --config configs/sales_rules.yaml --profile bulk --output reports/stream_report.json --chunk-size 500000
```
### Empirical Streaming Benchmarks (Evidence):
--- BENCHMARK RESULTS ---
Total Rows:     5,155,000
Chunk Size:     500,000
Wall Time:      59.73s
Peak RSS:       109.4 MB


# Auto-Generated Data Quality Contracts

## Feature Description
The **Auto-Generated Documentation** feature bridges the gap between data engineering and business stakeholders. Instead of expecting non-technical users to read complex YAML configurations or Python code, this tool automatically translates your validation rules into human-readable Markdown (`.md`) files. 

These generated files act as **Data Contracts**, providing a clear, scannable definition of what constitutes a "valid" row in your dataset, alongside the operational SLAs (Service Level Agreements) that govern your pipeline's drift and rejection limits.

## How It Works
The generator uses a "Documentation-as-Code" architecture to ensure your documentation never drifts from your actual code:

1. **Profile Flattening:** If you use environment profiles (e.g., a `strict` profile that inherits from a `default` profile), the generator automatically resolves the inheritance tree. It outputs a fully flattened view of exactly what runs in that specific environment.
2. **Two-Tiered Structure:**
    * **Section 1: Data Shape & Business Rules:** Details the fields, allowed ranges, regex patterns, and nullability for stakeholders.
    * **Section 2: SLAs & Thresholds:** Extracts pipeline-halting limits (`max_fail_pct`) and anomaly detection bounds (`drift_abs_min`, `drift_rel_min`) for DataOps teams.
3. **Smart Descriptions:** 
    * It looks for a human-readable `description` field directly in your YAML rule.
    * If missing, it auto-generates a description based on standard rule types (e.g., translating `type: range` to "Value must be between X and Y").
    * For `custom` or `transform` rules, it dynamically inspects `data_validator/custom_rules.py` and extracts the Python docstrings to explain the logic.

## How to Run

You can generate the documentation using the standalone CLI script. By default, it will read your configuration and output the markdown files into a `docs/` directory.

### Basic Command
Run the script from your project root, pointing it to your target YAML configuration:

```bash
python -m data_validator.generate_docs 
```

### Advanced Usage
You can customize the output directory using the --output-dir flag:
```bash
python -m data_validator.generate_docs --config configs/sales_rules.yaml --output-dir custom_docs_folder/
```

### Expected Output
When you run the command, the script will discover all profiles in your configuration and generate a separate Markdown file for each. For example:
```text
Found profiles: default, strict
Successfully generated: docs\data_contract_default.md
Successfully generated: docs\data_contract_strict.md
```

* You can then push these Markdown files to GitHub, GitLab, or integrate them into your internal wiki (like MkDocs or Confluence) for stakeholders to review!

# Dynamic Custom-Rule Registry & Auto-Discovery

A modular, drop-in extension system for data validation pipelines. This feature replaces hardcoded function registries with a decoupled, decorator-driven auto-discovery engine that dynamically registers custom validation and transformation rules from standalone Python files.

---

## Feature Description

* **Decorator-Based Rule Registration:** Rules are explicitly marked with `@register_rule()`, avoiding accidental registration of imports, helper utilities, or internal functions.
* **Drop-in File System Auto-Discovery:** Python modules placed into the designated rules folder (`rules/` by default) are automatically discovered and loaded via `importlib` at runtime.
* **Flat YAML Referencing:** Rules are referenced directly by their bare function name (e.g., `function: check_outliers`) in configuration files, decoupling pipeline configuration from file structure or module paths.
* **Fail-Fast Collision Detection:** Re-registering conflicting functions under the same rule identifier immediately raises a `ValueError` (`RegistryError`) at load time to prevent silent overrides.
* **Configurable Rules Directory (`--rules-dir`):** All CLI entry points (`main.py`, `validate_cli.py`, `validate_folder.py`, `generate_docs.py`) accept a `--rules-dir` parameter to point the auto-discovery engine to custom rule locations on demand.
* **Dynamic Parameter Forwarding:** Custom parameters declared in YAML rules (e.g., `lower_q`, `multiplier`, `subset`) are automatically captured and passed directly to the registered functions via `**kwargs`.

---

## How It Works

### 1. Registration (`data_validator/registry.py`)
Functions decorated with `@register_rule(name=None)` are stored in the global `RULE_REGISTRY` dictionary:

```python
from data_validator.registry import register_rule
import pandas as pd

@register_rule()
def check_unparseable_dates(df: pd.DataFrame, *, field: str, **kwargs) -> pd.Series:
    """Flags dates that failed standard parsing and remained as malformed strings."""
    valid_format = df[field].astype(str).str.match(r'^\d{4}-\d{2}-\d{2}$')
    return ~valid_format & df[field].notna()
```

* If name is omitted, the decorator uses func.__name__.

* If a duplicate name is registered with a different function reference, the engine halts with a RegistryError.

* If the identical function is re-registered (e.g., repeated test discovery cycles), the call is treated as idempotent and avoids duplicate-registration crashes

### 2. Auto-Discovery Lifecycle
When DataValidator.from_config(yaml_path, rules_dir="rules") is called:

* The engine scans the specified rules_dir path for all non-dunder Python files (*.py excluding __*).

* Each file is dynamically loaded into memory using importlib.util.spec_from_file_location under the dynamic_rules.<stem> namespace.

* Executing the module triggers the @register_rule() decorators, populating RULE_REGISTRY.

* The YAML configuration is parsed by Pydantic (ConfigRule). Each custom or transform rule checks its function field against RULE_REGISTRY. If not present, a SecurityError halts execution before any data is processed.

### 3. Execution & Dynamic Kwargs
During validation (evaluate) or transformation (apply_transform), ConfigRule captures rule-specific parameters from YAML (via Pydantic's extra='allow') and passes them into the custom function:
```yaml
    - name: detect_quantity_outliers
      type: custom
      field: quantity_sold
      severity: WARNING
      function: check_outliers
      lower_q: 0.25
      upper_q: 0.75
      multiplier: 1.5
```

## How to Run

### 1. Project Directory Layout
Ensure custom rules reside in the configured rules directory:
```text
├── configs/
│   └── sales_rules.yaml
├── rules/
│   └── custom_rules.py
├── data_validator/
    ├── registry.py
    ├── validator.py
    ├── main.py
    ├── validate_cli.py
    └── validate_folder.py
```

### 2. Running main.py (Full Pipeline)
Runs data generation/reading, rule validation, drift comparison, and cleaning.

### Running in Default directory (rules/):
```bash
# Running main.py file
python -m data_validator.main --config configs/sales_rules.yaml --input data/messy_sales.csv --output data/clean_sales.csv --rules-dir rules/

# Running validate_cli.py In-memory mode:
python -m data_validator.validate_cli --file data/messy_sales.csv --config configs/sales_rules.yaml --output reports/report.json --rules-dir rules/

# Running validate_cli.py Chunked streaming mode:
python -m data_validator.validate_cli --file data/large_messy_sales.csv --config configs/sales_rules.yaml --output reports/report.json --chunk-size 500000 --rules-dir rules/ --profile bulk

# Running validate_folder.py (Batch Processing):
# Single config:
python -m data_validator.validate_folder --folder data/ --config configs/sales_rules.yaml --rules-dir rules/ --save-reports --output-dir reports/op1
# Pattern mapping file:
python -m data_validator.validate_folder --folder data/ --mapping configs/routing_map.json --rules-dir rules/ --save-reports --output-dir reports/op2

# Running generate_docs.py (Data Contract Generator)
python -m data_validator.generate_docs --config configs/sales_rules.yaml --output-dir docs/ --rules-dir rules/
```


# Real-Time (Row-Level) Validation Mode

## Feature Description
Beyond batch and streaming file validation, the `DataValidator` supports real-time, single-row validation via the `validate_row()` method. This is designed for event-driven architectures where data arrives one record at a time (e.g., via Kafka, Kinesis, or an HTTP endpoint).

To provide a clean API boundary, `validate_row()` accepts a standard Python dictionary or a JSON string. You do not need to wrap your data in a Pandas DataFrame; the engine handles this internally.

## POC of validate_row:
```python
import json
from data_validator.validator import DataValidator

validator = DataValidator.from_config("configs/dev/sales_rules.yaml")

# Accept a raw dict (or JSON string) from your consumer
incoming_event = {
    "transaction_id": 9912,
    "date": "2024-04-10",
    "sku_id": "SKU-9999",
    "warehouse_id": "WH-01",
    "quantity_sold": -5,
    "unit_price": 12.50
}

# Execute the row-level validation
result = validator.validate_row(incoming_event)

# Print the lightweight RealtimeResult payload as JSON
print(json.dumps(result.model_dump(), indent=2))
```
## Expected Output:
- You will see the lightweight RealtimeResult JSON payload print to your console, indicating whether the row passed, which specific rules failed, and explicitly listing any stateful rules (like composite_pk_unique) that were bypassed.
```json
{
  "passed": true,
  "errors": [],
  "warnings": [
    "wh_01_minimum_price",
    "quantity_positive",
    "date_in_range"
  ],
  "info": [],
  "skipped_stateful": [
    "composite_pk_unique"
  ]
}
```

## Architectural Decisions & Limitations

### Engine Implementation:"Option A" (Pandas Wrapper) vs. "Option B" (Dual Engine)
To process single rows, validate_row() wraps the incoming dictionary into a 1-row Pandas DataFrame and utilizes the existing vectorized rules engine (Option A) rather than building a separate, native Python scalar engine (Option B).

#### Reasoning:
While Option B would yield better per-row latency by avoiding Pandas' initialization overhead, it requires building a dual-evaluation engine. Every rule would need two implementations that must stay behaviorally identical, introducing significant correctness risks and doubling the rule-execution surface area.

By choosing Option A, we guarantee 100% behavioral consistency with the batch engine. We designed the public function signature (validate_row(row) -> RealtimeResult) so that if actual measured latency fails to meet future SLAs, the internals can be swapped to Option B transparently without breaking any downstream callers.

### Stateful Rules: Skip vs. Cache
Rules that evaluate row uniqueness (unique, composite_pk_unique) inherently require visibility across a dataset. In an isolated, single-row event, this context is missing.

#### Reasoning:
We chose to explicitly skip these rules rather than evaluating them (which would yield false positives/negatives) or silently ignoring them. Because pretending a rule was evaluated is worse than skipping it, skipped rules are explicitly listed in the skipped_stateful array in the response payload. This ensures no downstream consumer mistakes "not checked" for "passed."


# Auto-Remediation & Audit Trails

## Objective
Moving beyond simply flagging bad data, the pipeline now supports **Safe Auto-Remediation** (e.g., trimming whitespace, standardizing case, formatting dates). To meet strict enterprise compliance and data governance standards, the engine automatically generates a comprehensive **Audit Trail** detailing exactly what was changed, by which rule, and how many rows were affected. 

Dates are only reformatted when they can mean exactly one date (`Mar 18 2024`, `24/03/2024`, `05/05/2024`).
A date like `02/01/2024` could be 1 Feb or 2 Jan, so it is never changed; it is left as-is and flagged by `unparseable_dates`.

If a source is known to write dates in one order, its config can say so with
`date_order: dayfirst` (DD/MM/YYYY) or `date_order: monthfirst` (MM/DD/YYYY) on the
`standardize_dates` rule. Ambiguous dates are then converted, and the rule's
`description` is recorded as the reason in the audit trail. The default, `strict`,
never guesses.

Importantly, ambiguous issues (like replacing a negative quantity with a zero) should still be handled via `range` rules that flag/drop rows, reserving auto-remediation exclusively for deterministic data standardization.

## How It Works: Engine-Level Vectorized Diffing
The audit trail is generated automatically by the core `DataValidator` engine, requiring **Zero Boilerplate** from developers writing custom rules.

1. **Snapshot & Execute:** Before a `transform` rule runs, the engine snapshots the target column. It then executes your standard Pandas transformation logic.
2. **Vectorized Diffing:** The engine compares the "before" and "after" states using highly optimized vectorized Pandas operations. It explicitly ignores `NaN` to `NaN` comparisons to prevent false positives.
3. **Schema-Safe Cross-Field Tracking:** If a rule modifies the entire DataFrame (e.g., adding or dropping columns), the engine detects the structural schema change and logs it as a `cross_field` remediation.
4. **Bounded Sampling:** To prevent massive JSON payloads and memory bloat on multi-million row datasets, the engine captures the exact "before" and "after" values for up to **5 representative rows** per rule.

## Output (JSON Report & Console)
Because the audit trail is baked directly into the `ValidationResult` Pydantic model, all remediations automatically appear in the JSON reports generated by the CLI. 

**JSON Payload Example:**
```json 
{
  "remediations": [
    {
      "rule": "standardize_dates_transform",
      "field": "date",
      "rows_modified": 267,
      "reason": "Converted to YYYY-MM-DD only where the date has exactly one possible meaning; ambiguous dates like 02/01/2024 are left unchanged and flagged"
    }
  ],
  "sample_remediations": {
    "standardize_dates_transform": [
      {
        "row_index": 0,
        "original": "Apr 06 2024",
        "remediated": "2024-04-06"
      },
      {
        "row_index": 8,
        "original": "Mar 18 2024",
        "remediated": "2024-03-18"
      },
      {
        "row_index": 9,
        "original": "Feb 27 2024",
        "remediated": "2024-02-27"
      },
      {
        "row_index": 12,
        "original": "Jan 27 2024",
        "remediated": "2024-01-27"
      },
      {
        "row_index": 13,
        "original": "Mar 14 2024",
        "remediated": "2024-03-14"
      }
    ]
  }
}
```

# Service Level Agreements (SLAs) & Alerting

To ensure operational resilience, the validation engine supports a tiered SLA framework. Instead of treating every data issue as a fatal pipeline crash, you can define soft thresholds (SLAs) that trigger orchestrator alerts while allowing valid data to continue flowing to downstream consumers.

## 1. Declarative SLA Configuration
You can define execution time limits and soft data-quality warning thresholds directly in your YAML configuration profiles.

*   **`global_max_duration_seconds`**: Tracks performance degradation. If the validation engine takes longer than this threshold, it flags a time-based SLA breach.
*   **`global_warning_fail_pct`**: Acts as a proactive observability monitor. If the percentage of bad rows exceeds this limit, an SLA breach is triggered, but the batch is **not** rejected (unlike the hard `global_max_fail_pct` circuit breaker).

**YAML Configuration Example:**
```yaml
profiles:
  default:
    global_max_fail_pct: 0.30  # Very relaxed rejection threshold for dirty dev data
    global_warning_fail_pct: 0.15
    global_max_duration_seconds: 30.0 # High timeout limit for local/dev execution
    rules:
      - name: date_not_null
        field: date
        type: not_null
        severity: ERROR
```

The shipped values per environment are:

| Setting | dev | staging | prod |
|---|---|---|---|
| `global_max_fail_pct` (reject batch) | 30% | 10% | 10% |
| `global_warning_fail_pct` (SLA warning) | 15% | 5% | 5% |
| `global_max_duration_seconds` (SLA warning) | 30s | 8s | 5s |
| `strict` profile rejection limit | 10% | 5% | 5% |

## 2. CI/CD Integration & Orchestrator Exit Codes
- The pipeline is designed to plug directly into enterprise orchestrators (e.g., Airflow, Datadog, GitHub Actions) using standardized POSIX exit codes and JSON payloads.

- When you run the pipeline via the CLI, it evaluates the SLA thresholds and returns specific system codes to help your orchestrator route the alert appropriately:
  * **0 (Success):** Data passed and all SLAs were met.
  * **1 (Validation Failed):** Hard data quality rules or rejection thresholds were breached. The batch is unsafe.
  * **2 (Tool Error):** File not found, invalid YAML, or runtime crash.
  * **3 (SLA Breach):** Data passed hard validation and is safe to use, but execution time or warning thresholds were violated.
  * **4 (Global Timeout):** A batch folder process was halted early due to a time limit.

- The generated JSON report explicitly captures these breaches under the sla_breached (boolean) and sla_violations (list of strings) keys for easy parsing by monitoring tools.

## 3. CLI Overrides & Global Folder Timeouts
Because execution speed relies heavily on the environment (e.g., a slow CI runner vs. a production cluster), time-based SLAs can be overridden at runtime.

### Single File Run:
Override the YAML configuration for a specific execution using `--sla-time-limit`.
```bash
python -m data_validator.validate_cli --file data/messy.csv --config configs/rules.yaml --output report.json --sla-time-limit 15.5
```

### Batch Folder Processing (Soft Timeouts):
When validating entire directories of files, use --global-timeout-seconds. This implements a graceful interruption: if the batch takes too long, the engine finishes processing the current file, skips the remaining files, logs an SLA breach, and safely exits with code 4 (EXIT_GLOBAL_TIMEOUT) without corrupting data.
```bash
python -m data_validator.validate_folder --folder data/ --config configs/rules.yaml --global-timeout-seconds 600
```

# Auto-Generated Data Quality Contracts

## Feature Description
The **Auto-Generated Documentation** feature bridges the gap between data engineering and business stakeholders. Instead of expecting non-technical users to read complex YAML configurations or Python code, this tool automatically translates your validation rules into human-readable files.

It supports generating a **Zero-Dependency Interactive HTML Dashboard** (a single-page application with tabbed navigation across all profiles) or standard Markdown (`.md`) files. These generated files act as **Data Contracts**, providing a clear, scannable definition of what constitutes a "valid" row in your dataset, alongside the operational SLAs (Service Level Agreements) that govern your pipeline's drift and rejection limits.

## How It Works
The generator uses a "Documentation-as-Code" architecture to ensure your documentation never drifts from your actual code:

1. **Profile Flattening:** If you use environment profiles (e.g., a `strict` profile that inherits from a `default` profile), the generator automatically resolves the inheritance tree to output a fully flattened view of exactly what runs in that specific environment.
2. **Two-Tiered Structure:**
    * **Section 1: Data Shape & Business Rules:** Details the fields, allowed ranges, regex patterns, and nullability for stakeholders.
    * **Section 2: SLAs & Thresholds:** Extracts pipeline-halting limits (`max_fail_pct`) and anomaly detection bounds (`drift_abs_min`, `drift_rel_min`) for DataOps teams.
3. **Format Routing:** Based on your CLI arguments, it dynamically compiles the contract into a standalone HTML file with embedded styling, or outputs individual Markdown files per profile.
4. **Smart Descriptions:** It looks for a human-readable `description` field directly in your YAML rule, auto-generates a description based on standard rule types, or dynamically extracts Python docstrings for `custom` and `transform` rules.

## How to Run

You can generate the documentation using the standalone CLI script. By default, it will read your configuration and output a standalone HTML dashboard into a `docs/` directory.

### Basic Command (HTML Dashboard Default)
Run the script from your project root, pointing it to your target YAML configuration:

```bash
python -m data_validator.generate_docs --config configs/sales_rules.yaml
```
### Advanced Usage (Format Selection & Custom Directories)
You can specify the output format (html, markdown, or all) using the --format flag, and customize the output directory using the --output-dir flag:
```bash
# Generate only Markdown artifacts
python -m data_validator.generate_docs --config configs/sales_rules.yaml --format markdown

# Generate both HTML and Markdown in a custom folder
python -m data_validator.generate_docs --config configs/sales_rules.yaml --format all --output-dir custom_docs_folder/
```
### Expected Output
The default HTML generation creates a single docs/data_contract_dashboard.html file. This zero-dependency file can be opened directly in any browser (no server required) and contains an interactive sidebar to toggle between different data validation profiles. If generating Markdown, the script will output a separate .md file for each discovered profile

# Cross-Environment Rule Versioning

To support enterprise CI/CD workflows, the pipeline supports physically separated data contracts for different environments (`dev`, `staging`, `prod`). This ensures data engineering teams can test relaxed SLAs and experimental rules in `dev` without risking the stability of the strict `prod` pipeline.

Each environment maintains its own independent `version` string at the root of its YAML file. When a contract's rules are updated, the version is bumped in `dev` and safely promoted through the environments as an immutable artifact.

## How It Works: Dynamic Path Resolution

The pipeline uses the `VALIDATOR_ENV` OS environment variable to automatically route execution to the correct configuration subdirectory. If an environment is specified, the pipeline dynamically injects the environment name into the configuration path (e.g., `configs/sales_rules.yaml` resolves to `configs/prod/sales_rules.yaml`). 

This allows you to keep orchestration commands static across all environments while routing to the appropriate ruleset.

### Recommended Directory Structure

```text
configs/
├── dev/
│   ├── sales_rules.yaml    
│   └── routing_map.json
├── staging/
│   ├── sales_rules.yaml    
│   └── routing_map.json
└── prod/
    ├── sales_rules.yaml    
    └── routing_map.json
```

## Execution & CLI Arguments
All core CLI entry points (main.py, validate_cli.py, validate_folder.py) support environment routing.
* `--env:` Explicitly sets the target environment (e.g., dev, staging, prod). This overrides the VALIDATOR_ENV OS environment variable and is ideal for local testing.

## CI/CD Integration (Using OS Variables)
In production environments (Airflow, Kubernetes, GitHub Actions), inject the environment variable. The pipeline will automatically resolve to the prod/ subdirectory.
```bash
$env:VALIDATOR_ENV="prod"

# The CLI automatically routes to 'configs/prod/sales_rules.yaml'
python -m data_validator.validate_folder --folder data/ --mapping configs/routing_map.json --rules-dir rules/ --save-reports --output-dir reports/prod_op
```

## Local Development (Using CLI Overrides)
When testing a new rule locally, use the `--env` flag to bypass system variables and point the engine to your development contract.
```bash
# Explicitly tests the rules located in 'configs/dev/sales_rules.yaml'
python -m data_validator.validate_folder --file data/messy_sales.csv --config configs/sales_rules.yaml --env dev --save-reports --output-dir reports/dev_op

# Works identically for batch folder validation
python -m data_validator.validate_folder --folder data/ --mapping configs/routing_map.json --env dev --save-reports --output-dir reports/dev_op
```

# Current Status (Round 9-11)

| Milestone | Status | What is built | Not built yet |
|---|---|---|---|
| M1 Row-level validation | Done | `validate_row()` takes a dict or JSON string. A row missing a required field is rejected with `schema_error`. A rule that crashes counts as a failure of that rule's severity, never as a pass. Dataset-wide rules (uniqueness, outliers) are skipped and listed in `skipped_stateful`. | Duplicate detection across separate `validate_row()` calls. |
| M2 Auto-fix + audit trail | Done | Two safe fixes: `clean_whitespace_and_case` (SKU) and `standardize_dates` (unambiguous dates only). Batch reports record rule, field, rows changed, reason and up to 5 before/after samples. `validate_row()` records original, fixed value and reason. Negative quantities are flagged (`quantity_positive` warning, `flagged_for_review` column), never changed. | Fixes for other columns (e.g. warehouse_id case). |
| M3 Validation SLA + alerting | Mostly done | Duration SLA and failure-rate warning SLA per environment, `sla_violations` in the JSON report, exit code 3 on an SLA breach. | Alerts only go to the log, JSON report and exit code; nothing is written to an alerts table or sent as a notification. |
| M4 Docs site | Done | `python -m data_validator.generate_docs --config configs/prod/sales_rules.yaml` writes an HTML page per profile with every rule in plain English and every SLA setting. | Custom rules are described using their docstrings, so those docstrings must be written for a non-technical reader. |
| M5 Per-environment rules | Done | `configs/dev`, `configs/staging`, `configs/prod`, chosen with `--env` or `VALIDATOR_ENV` (default `dev`; anything else is rejected). Thresholds differ per environment (table above), and a test shows the same file is accepted in dev and rejected in staging and prod. | The rules themselves are the same in every environment; only the thresholds differ. |


# Real-Time Streaming Validation (Kafka)

The pipeline supports event-driven architectures by directly integrating with Apache Kafka. Using the `validate_row()` engine, the consumer reads individual records, validates them in real-time, and routes them to target topics.

*   **`sales.raw`:** The ingestion topic for incoming unvalidated events.
*   **`sales.valid`:** The destination topic for events that pass all rules.
*   **`sales.dlq`:** The Dead-Letter Queue. Bad records are routed here along with their original payload and the specific rules that failed. A bad record never crashes the consumer.

### Fault Tolerance (at-least-once)
- The input offset is committed only **after** the broker confirms the write to
  `sales.valid` or `sales.dlq`. If that write fails (for example, Kafka is down),
  the offset is not committed and the same record is retried, so **no record is lost**.
- A bad record (invalid JSON, failing rules, or a crashing rule) goes to the DLQ
  with `failed_rules` and a human-readable `reasons` entry per rule. It never stops the consumer.
- If the consumer is killed after a write but before its commit, that record is
  processed again on restart and appears twice downstream. Consumers of
  `sales.valid` must de-duplicate by `transaction_id`. Kafka's idempotent producer
  does **not** prevent this; it only removes the producer's own retries.
- Proof: `tests/test_integration_postgres_metrics.py::test_restart_mid_stream_loses_nothing_and_skips_committed_records`.

## Local Infrastructure & Execution

To maintain independence and avoid conflicts with shared environments, **all required infrastructure must be run locally using Docker Compose.** Do not use the shared `infra/` directory.

### 1. Start Local Infrastructure
```bash
cp .env.example .env          # then set POSTGRES_USER, POSTGRES_PASSWORD and DATABASE_URL
docker compose -f docker-compose.dev.yml up -d
set -a; source .env; set +a   # export the variables into this Git Bash session
```
If Postgres was started before `infra/postgres/init.sql` existed, recreate it once:
`docker compose -f docker-compose.dev.yml down -v`

### 2. Run the Streaming Pipeline
Once the container is healthy, you can use the natively installed CLI commands to test the routing.

```bash
# In terminal 1, start the consumer (it will listen indefinitely):
validate_stream_kafka

# In terminal 2, inject a mix of clean and messy records to trigger the routing:
produce_kafka_test_data
```

## Testing Protocol
Tests are strictly divided into Unit Tests and Integration Tests to ensure CI/CD pipelines can run instantly without requiring heavy Docker containers.
* **Unit Tests:** Must pass cleanly on a fresh machine without any external infrastructure.
* **Integration Tests:** Require the `docker-compose.dev.yml` stack to be running (e.g., testing the actual Kafka consumer/producer). These are decorated with `@pytest.mark.integration`.
```bash
# Run ONLY unit tests (skips Kafka tests)
pytest -m "not integration"

pytest -m integration --no-cov   
```

# Observability & Persistence

## 1. Prometheus `/metrics`
The streaming consumer starts a Prometheus endpoint on `METRICS_PORT` (default 8000)
and updates it from real traffic:

* `validation_pass_rate`: fraction of records that passed (stream so far)
* `validation_records_per_second`: throughput
* `validation_dlq_total`: records routed to the DLQ
* `validation_persist_failures_total`: runs that could NOT be saved to Postgres

Check it while the consumer is running: `curl http://localhost:8000/metrics`

## 2. PostgreSQL run history
Every batch run (`validate_data`) and every streaming window (each
`STREAM_PERSIST_EVERY` records, plus once on shutdown) is saved to `validation_runs`
with run id, mode, dataset, rules applied, pass/fail counts and duration.

```sql
SELECT run_id, mode, dataset_name, total_rows, total_rows_affected, duration_seconds, created_at
FROM validation_runs ORDER BY run_id DESC LIMIT 10;
```

If saving fails, the batch CLI exits with code 2 and the consumer logs it and
increments `validation_persist_failures_total`. A run is never silently "mock saved".
If `DATABASE_URL` is not set, the CLI logs that the run was **not** saved.

# Current Status (Round 12-13)

| Milestone | Status | What is built | Not built yet |
|---|---|---|---|
| M1 Library Packaging | Done | `pip install -e .` from a clean venv; package `data_validator`; frozen public API; versioning rule; single version source. | - |
| M2 Kafka Streaming | Done (at-least-once) | Routes to `.valid` / `.dlq` with reasons; commits only after a confirmed write; restart tested. | Exactly-once (Kafka transactions); standard event envelope. |
| M3 Postgres + Prometheus | Done | Batch and streaming runs saved to `validation_runs`; `/metrics` serves real numbers; failures are counted, never hidden. | Alert routing (Slack/PagerDuty) from Prometheus. |

# Known Limitations
* **Streaming Memory Growth:** While chunked streaming prevents massive Out-Of-Memory (OOM) crashes, Pass 1 still tracks every unique composite key seen in a set. Memory usage scales linearly O(N) with the number of distinct rows, so it is not strictly "near zero".
* **Watermark Advancement:** The incremental pipeline advances the watermark based on the incoming dataset, *including rows that fail validation*. Failed rows are not automatically queued for reprocessing.
* **Date Sorting:** String-based watermark columns (like dates) are compared lexicographically. ISO-8601 (`YYYY-MM-DD`) works flawlessly; localized formats (`MM/DD/YYYY`) will filter incorrectly.
* **Incremental Write Amplification:** Append mode rewrites the entire output file each run (read_csv → concat → drop_duplicates → to_csv), which is O(total rows) per run rather than O(new rows). This is deliberate: the drop_duplicates pass makes the pipeline crash-safe if a run dies between writing data and writing the watermark. A plain to_csv(mode='a') would be cheaper but would double-write rows on a mid-run failure.
* **Deduplication:** Incremental append mode deduplicates based on full-row identity. Updates to existing records require a genuine Primary Key configuration (currently unsupported).
* **Conflict Detection Boundaries:** The _detect_conflicts method only catches impossible range vs range bounds. Contradictions between not_null + strict regex, or unique + custom duplicate checks on the same field currently pass through undetected.
* **WARNING Rule Thresholds:** `max_fail_pct` is strictly enforced on `ERROR`-severity rules to trigger batch rejection. Setting `max_fail_pct` on `WARNING`-severity rules is unsupported and ignored, as warnings are non-blocking and designed strictly for observability and drift tracking rather than halting pipelines.
* **Streaming Aggregate Rules:** Rules that calculate dataset-wide metrics (e.g., quantiles, IQR, medians) cannot be evaluated accurately in chunked streaming mode because local chunk distributions will not match the global distribution. These rules must be explicitly flagged with `requires_full_dataset: true` in the YAML configuration. Attempting to stream a profile containing these rules will intentionally raise a `RuntimeError` to prevent silent data discrepancies.


# Client ingestion contracts

Validate all 10 client CSV files against `spec.yaml` and the environment-specific client rules config:

```python
from data_validator.client_ingest import validate_client_folder

report = validate_client_folder(
    folder="path/to/client_csvs",
    spec_path="data-platform/etl/client_ingest/spec.yaml",
    env="dev",
)
report.passed      # bool
report.findings    # list of {file, row, column, value, rule, message}
report.warehouse_iata
```

# Client load-to-load diff

A client file can pass schema validation and still be wrong (e.g., half the rows missing, prices shifted 10x, or an unexpected warehouse code). The `diff` check compares each incoming load against the previous load using `spec.yaml` (read-only) and per-environment thresholds in `configs/<env>/load_diff.yaml`.

## What is checked
- **Row count change %:** Flags sudden drops or spikes against configurable `warn` / `fail` thresholds.
- **Null rate change:** Tracks percentage-point shifts in nulls per column.
- **Numeric columns:** Flags mean and p95 shifts, plus values falling outside the previous `[min, max]` range by more than `out_of_range_margin_pct`.
- **Text code columns:** Flags new unseen values (`warn`) and disappeared values (`info`).
- **First load:** If `--previous` is omitted or does not exist, emits an `info` baseline report and exits `0` with no failures.

## How to run
```bash
python -m data_validator.validate_cli diff \
  --current path/to/current_load.csv \
  --previous path/to/previous_load.csv \
  --spec data-platform/etl/client_ingest/spec.yaml \
  --config configs/dev/load_diff.yaml \
  --output-json reports/load_diff.json \
  --output-md reports/load_diff.md
```

## Client Load Diff Check (Airflow Integration)

Compare each incoming client file against the previous load before ingestion:

```python
from airflow.operators.bash import BashOperator

check_client_load_diff = BashOperator(
    task_id="check_client_load_diff",
    bash_command=(
        "python -m data_validator.validate_cli diff "
        "--current {{ ti.xcom_pull(task_ids='fetch_client_file') }} "
        "--previous {{ var.value.last_client_load_path }} "
        "--spec data-platform/etl/client_ingest/spec.yaml "
        "--config data-platform/validation/configs/{{ var.value.env }}/load_diff.yaml "
        "--output-json /tmp/client_load_diff.json "
        "--output-md /tmp/client_load_diff.md"
    ),
)
```


# Client row-level quarantine

One bad row should neither fail an entire client file nor slip into the warehouse with only a log line. The `quarantine` splitter evaluates each row against `spec.yaml` (read-only) and `configs/dev/quarantine.yaml`, writes clean rows to `<stem>.clean.csv` and rejected rows to `<stem>.quarantine.csv` (preserving the original row, 1-based row number, and reason codes), and generates deterministic JSON and Markdown reject reports with all personal data masked via `profiling/src/pii.py` (`PII_MASK_SALT`).

## What is checked
- **Non-canonical IDs (`non_canonical_id`):** Validates `SKU-000123`, `WH-BLR-01`, `SUP-00045`, and `PO-2026-000123` formats using the shared regexes in `profiling/src/pii.py`.
- **Missing required values (`missing_required`):** Flags blank values in columns marked `required: true` in `spec.yaml`.
- **Wrong type or unparseable date (`invalid_type_or_date`):** Flags invalid integers, floats, or dates outside configured formats.
- **Out of range (`out_of_range`):** Flags numeric values outside `min`/`max` bounds in `spec.yaml`.
- **Unmasked personal data (`unmasked_pii`):** Scans all columns (including extra columns) using `profiling/src/pii.py`; personal data is always masked in both JSON and Markdown reject reports.
- **Threshold circuit breaker:** If the quarantined row share exceeds `max_quarantine_share`, the file status is `FAILED_THRESHOLD`, no `.clean.csv` is written, and the CLI exits with code `2`.
- **Security note:** <stem>.quarantine.csv preserves the original unmasked rows for internal remediation and must not be sent to the client. Only <stem>.reject_report.json and <stem>.reject_report.md (where personal data is masked) are safe to share externally.

## How to run
```bash
export PII_MASK_SALT="your-secret-salt"

python -m data_validator.validate_cli quarantine --input data/messy_sales.csv --entity sales_history --spec ../etl/client_ingest/spec.yaml --config configs/dev/quarantine.yaml --output-dir reports/quarantine/
```

## Calling it from a DAG

Run one quarantine task per client file, then load the clean files. The loader reads `<entity>.csv`
from a folder, so each task copies `<entity>.clean.csv` to that name.

| Exit code | Meaning | Effect in the DAG |
|---|---|---|
| 0 | Clean file written | The file is copied for the loader |
| 1 | Config error or unreadable file | Task fails, nothing is loaded |
| 2 | Too many bad rows | Task fails, nothing is loaded. Send the client the reject report |

```python
from airflow.operators.bash import BashOperator

DATA_PLATFORM = "/opt/airflow/data-platform"  # adjust to your deployment
RUN_DIR = "/tmp/client_ingest/{{ ds_nodash }}"
ENTITIES = [
    "product_master", "warehouse_master", "supplier_master", "carriers", "sales_history",
    "inventory_snapshot", "supplier_lead_times", "supplier_incidents",
    "purchase_order_history", "shipment_history",
]

load_clean_files = BashOperator(
    task_id="load_clean_files",
    cwd=DATA_PLATFORM,
    bash_command=f"python etl/client_ingest/load_client_data.py --dir {RUN_DIR}/load",
)

for entity in ENTITIES:
    quarantine = BashOperator(
        task_id=f"quarantine_{entity}",
        cwd=f"{DATA_PLATFORM}/validation",
        # PII_MASK_SALT and VALIDATOR_ENV come from the worker environment
        bash_command=(
            "set -e; "
            f"mkdir -p {RUN_DIR}/load; rm -f {RUN_DIR}/load/{entity}.csv; "
            "python -m data_validator.validate_cli quarantine "
            f"--input {RUN_DIR}/incoming/{entity}.csv --entity {entity} "
            f"--spec ../etl/client_ingest/spec.yaml --output-dir {RUN_DIR}/quarantine; "
            f"cp {RUN_DIR}/quarantine/{entity}.clean.csv {RUN_DIR}/load/{entity}.csv"
        ),
    )
    quarantine >> load_clean_files
```


## How to test
```bash
pytest -m "not integration"
```