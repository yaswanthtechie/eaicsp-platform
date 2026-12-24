import os
from pathlib import Path

# Elliptic Envelope contamination rate.
# Matches the planted anomaly rate: 20 anomalies out of 5000 samples.
ELLIPTIC_CONTAMINATION = 0.004


# Sales anomaly detection (R15-K4)
# Design values; Z_SPIKE is calibrated on the clean seed (see
# src/calibrate_sales_anomaly.py and the README).

LOOKBACK_WEEKS = 8
MIN_WEEKS = 4
MIN_SERIES_DAYS = 56

# 1.4826 turns a MAD into a standard deviation for normally distributed data.
MAD_TO_SIGMA = 1.4826

# Daily sales are over-dispersed (variance = mu + mu^2 / k). k = 8 matches
# data-platform/seed/demand.py:45 (gamma shape 8).
DISPERSION_K = 8.0

# Spike threshold calibrated on the clean seed (no planted anomalies) to a
# false-alarm budget of 2 per 1000 scored days. See README.
Z_SPIKE = 5.0
SPIKE_MEDIUM = 7.0
SPIKE_HIGH = 10.0

# A drop is a share of the expected value; z cannot see drops under
# over-dispersion (a fall to 0 is only about sqrt(k) = 2.8 scale units).
DROP_MIN_EXPECTED = 15.0
DROP_LOW = 0.20
DROP_MEDIUM = 0.10
DROP_HIGH = 0.05

# False-alarm budget used by src/calibrate_sales_anomaly.py: false alarms per
# scored day on a clean file (2 per 1000).
FALSE_ALARM_BUDGET = 2 / 1000

# A flagged day continues the previous incident when it has the same direction
# and comes at most this many days after the last flagged day. Covers feed-gap
# days and weekdays that fall under DROP_MIN_EXPECTED inside one incident.
RUN_GAP_DAYS = 7

# Calibration needs at least this many days of clean data (three months).
MIN_CALIBRATION_DAYS = 90


# Data drift check (R15-K6)
# The latest load (last DRIFT_LATEST_DAYS days of the input) is compared with the
# setup window (the clean data the thresholds were calibrated on). Both sides
# are two columns: the daily quantity and the zero-sales flag.

# Four full weeks, so every weekday counts the same on both sides.
DRIFT_LATEST_DAYS = 28

# Rows per side given to Evidently (seeded random sample), to keep the report fast.
DRIFT_SAMPLE_ROWS = 50_000

# Per-column drift thresholds (Evidently defaults): normalised Wasserstein
# distance for the quantity, Jensen-Shannon distance for the zero-sales flag.
DRIFT_NUM_THRESHOLD = 0.1
DRIFT_CAT_THRESHOLD = 0.1

# A warning is logged when at least this share of the two columns drifted
# (0.5 = either one).
DRIFT_ALERT_SHARE = 0.5

# Stock shrinkage check (R15-K7)
# Between two inventory snapshots: expected on-hand = start on-hand + received
# - sold; unexplained drop (gap) = expected - actual. A pair is flagged when the
# gap is at least SHRINK_MIN_UNITS units AND at least SHRINK_MIN_PCT of the
# expected on-hand. Design values: there is no labelled loss data yet, so they
# are not calibrated (see README).
SHRINK_MIN_UNITS = 10
SHRINK_MIN_PCT = 0.05

# Severity needs BOTH the units and the share of its level.
SHRINK_MEDIUM_UNITS = 25
SHRINK_MEDIUM_PCT = 0.10
SHRINK_HIGH_UNITS = 50
SHRINK_HIGH_PCT = 0.20


# Festival-aware sales anomaly detection (R16-K1)
# Which detector the batch job runs: "v1" (seasonal-naive, R15-K4) or "v2"
# (festival-aware). Set SALES_ANOMALY_DETECTOR_VERSION to switch; v1 stays
# the default and stays available.
DETECTOR_VERSION = (
    os.environ.get("SALES_ANOMALY_DETECTOR_VERSION", "v1").strip().lower()
)

# Festival calendar: the national calendar plus optional regional files.
# Regional files have the same format; point SALES_ANOMALY_EXTRA_CALENDARS at
# them (comma-separated paths) or add festivals to the files below.
FESTIVAL_CALENDAR_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "festival_calendar.yaml"
)
FESTIVAL_EXTRA_CALENDARS = tuple(
    Path(item.strip())
    for item in os.environ.get("SALES_ANOMALY_EXTRA_CALENDARS", "").split(",")
    if item.strip()
)

# A series needs this many years of history before v2 applies the yearly
# factor: it compares last year's level around the same date with last year's
# level one lookback earlier. The level is a 9-week average (whole weeks, so
# every weekday counts the same); a shorter average was too noisy and raised
# false alarms outside festival windows.
YEARLY_LAG_DAYS = 364
YEARLY_BASE_SHIFT_DAYS = 32  # centre of the 8 same-weekday lags (t-7 ... t-56)
YEARLY_WINDOW_DAYS = 63
YEARLY_MIN_PERIODS = 42
YEARLY_MIN_LEVEL = 20.0  # units a day; below this the ratio is mostly noise
YEARLY_RATIO_MIN = 0.7
YEARLY_RATIO_MAX = 1.4

# Festival lift: sales on a festival day divided by the normal baseline for
# that day, learned from festival occurrences that are completely over.
# Each occurrence is smoothed with a running median over this many offsets, so
# one injected anomaly in an earlier year does not become "normal".
LIFT_SMOOTHING_DAYS = 3
LIFT_MIN = 0.2
LIFT_MAX = 10.0

# Spread of the learned lift as a share of the expected value, added to the
# usual noise inside festival windows (the lift is an estimate, not exact).
LIFT_UNCERTAINTY = 0.15


# Stockout-driven vs demand-driven sales drops (R16-K2)
# For a sales DROP, the on-hand of the same product and warehouse is read from
# the inventory snapshots on the drop day and on each of the STOCKOUT_WINDOW_DAYS
# days before it (1 = the day before, which is the stock the day started with,
# and the day itself, which is the stock it ended with).
# A snapshot value at or below the floor means the shelf was empty (or nearly).
STOCKOUT_ON_HAND_FLOOR = 0
STOCKOUT_WINDOW_DAYS = 1


# Anomaly incidents: grouping, cooldown and lifecycle (R16-K3)
# Anomaly days of the same SKU, warehouse and type (spike or drop) form one
# incident, stored in the `anomaly` schema in Postgres.
#
# A day joins the open incident of its key when it comes at most
# INCIDENT_MAX_GAP_DAYS after the incident's last anomaly day (1 = only the
# next day, 3 = up to two quiet days in between). A day further away starts a
# new incident of its own.
INCIDENT_MAX_GAP_DAYS = 3

# An incident is resolved when INCIDENT_RESOLVE_AFTER_DAYS days have passed
# since its last anomaly day with no new one (the data's last day counts).
# Must be larger than INCIDENT_MAX_GAP_DAYS. Keep it larger than
# INCIDENT_MAX_GAP_DAYS + 1 too: a day just outside the gap then opens a second
# incident while the first is still quiet-open, instead of landing in the
# cooldown of an incident that has just resolved.
INCIDENT_RESOLVE_AFTER_DAYS = 7

# After an incident resolves, no new incident is opened for the same key for
# this many days unless the new anomaly has severity high. Anomaly days that
# fall in the cooldown are not opened (they are counted in the run summary).
INCIDENT_COOLDOWN_DAYS = 7

# Where the incident tables live. The URL comes from the environment, never
# from code: ANOMALY_DATABASE_URL (see .env.example).
INCIDENT_DATABASE_ENV = "ANOMALY_DATABASE_URL"
INCIDENT_DB_SCHEMA = "anomaly"


# Shipment delay anomalies by carrier and lane (R16-K4)
# A shipment's delay is (actual - planned delivery) in days, never below 0 (an
# early delivery is not a negative delay). Shipments are counted in the week
# (Monday to Sunday) of their ACTUAL delivery, the day the delay is known.
# Each carrier, and each lane (origin city to destination warehouse), is
# scored week by week against a baseline made only of earlier weeks.

# Baseline: the shipments of the SHIPMENT_BASELINE_WEEKS weeks before the week
# scored, without the weeks already flagged for that carrier or lane (so a slow
# stretch does not become its own normal). It needs at least
# SHIPMENT_MIN_BASELINE_WEEKS weeks with shipments and
# SHIPMENT_MIN_BASELINE_SHIPMENTS shipments, or the week is skipped.
SHIPMENT_BASELINE_WEEKS = 8
SHIPMENT_MIN_BASELINE_WEEKS = 4
SHIPMENT_MIN_BASELINE_SHIPMENTS = 20

# A carrier or lane with fewer delivered shipments than this in a week is
# skipped for that week (not flagged).
SHIPMENT_MIN_WEEKLY_SHIPMENTS = 5

# The spread of one shipment's delay is never taken below this many days, so a
# very steady lane does not turn a small change into a huge score.
SHIPMENT_SD_FLOOR_DAYS = 1.0

# A week is flagged when its mean delay is at least SHIPMENT_Z_LOW standard
# errors above the baseline mean AND at least SHIPMENT_MIN_EXCESS_DAYS days
# above it. Severity needs BOTH the score and the days of its level.
# Chosen on clean synthetic data (calibration seeds, src/shipment_delay_eval.py)
# for a false-alarm budget of about 2 per 1000 scored weeks; see README.
SHIPMENT_Z_LOW = 4.0
SHIPMENT_MIN_EXCESS_DAYS = 1.5
SHIPMENT_Z_MEDIUM = 6.0
SHIPMENT_MEDIUM_EXCESS_DAYS = 2.5
SHIPMENT_Z_HIGH = 10.0
SHIPMENT_HIGH_EXCESS_DAYS = 4.0

# Incident grouping for shipment delays works in whole weeks (the flag is
# dated the Monday of its week): a flagged week joins the open incident when it
# is at most 14 days after the last flagged week (one quiet week in between is
# allowed), an incident resolves after 21 days (three quiet weeks), and a
# new low or medium one is held for 14 days after a resolve. Same rules as
# INCIDENT_* above, in weeks.
SHIPMENT_INCIDENT_MAX_GAP_DAYS = 14
SHIPMENT_INCIDENT_RESOLVE_AFTER_DAYS = 21
SHIPMENT_INCIDENT_COOLDOWN_DAYS = 14

# Where the shipments are read from when not given as a file: the client
# ingest database (read-only, SELECT only). The URL comes from the environment,
# never from code: CLIENT_INGEST_DATABASE_URL (see .env.example).
CLIENT_INGEST_DATABASE_ENV = "CLIENT_INGEST_DATABASE_URL"


# Systemic vs local anomalies (R16-K6)
# After the SKU-level detection a second pass looks at every warehouse and every
# category (a product group, from a product file) day by day. When many SKUs of
# one group move the same way on the same day, the cause is usually one thing (an
# outage, a holiday nobody configured, a broken feed): one systemic anomaly is
# raised for the group and the SKU anomalies it covers are linked to it instead
# of being sent as separate alerts.
#
# A group is systemic on a day and direction (spike or drop) when
#   * at least SYSTEMIC_MIN_SKUS SKUs could be flagged in that direction (scored
#     that day; for a drop also expected >= DROP_MIN_EXPECTED),
#   * at least SYSTEMIC_MIN_FLAGGED of them are flagged, and
#   * the flagged share is at least SYSTEMIC_SHARE_THRESHOLD.
# Design values chosen on synthetic calibration seeds (src/systemic_anomaly_eval.py):
# on files without a systemic event no group ever had more than 4.3% of its SKUs
# flagged in one direction, while the weakest planted category spike had 48%
# (the SKU detector needs z >= 5, so many SKUs of a group that really moved are
# not flagged). 0.3 sits well above the first and below the second. There is no
# labelled history of real outages yet, so they are not calibrated on real data
# (see the README).
SYSTEMIC_SHARE_THRESHOLD = 0.3
SYSTEMIC_MIN_SKUS = 10
SYSTEMIC_MIN_FLAGGED = 5

# A warehouse outage also moves a share of every category (and a category event
# a share of every warehouse). A systemic anomaly of one scope is dropped when
# at least this share of its flagged SKUs already belong to a systemic anomaly
# of the other scope with the larger impact (a tie goes to the warehouse): only
# the real cause is raised.
SYSTEMIC_EXPLAINED_SHARE = 0.8

# Data issue or business event. The row count of the day (rows of the input for
# the group, measured from the loaded file, not from the flags) is compared with
# its same-weekday median of the previous LOOKBACK_WEEKS weeks (at least
# MIN_WEEKS of them). A day with at most SYSTEMIC_ROWS_DROP_RATIO of the
# expected rows, or with no sales at all (every quantity 0), is a data_issue;
# otherwise the sales are present and moved together: a business_event. The row
# count is only judged when the group normally has SYSTEMIC_ROWS_MIN_EXPECTED
# rows a day or more. The same row count also raises a data_issue for a warehouse
# or category with no flagged SKUs at all (a day missing from the file).
SYSTEMIC_ROWS_DROP_RATIO = 0.5
SYSTEMIC_ROWS_MIN_EXPECTED = 10

# Severity of a systemic anomaly from how much of the group moved (the flagged
# share, or the share of rows missing when that is larger).
SYSTEMIC_SEVERITY_MEDIUM = 0.5
SYSTEMIC_SEVERITY_HIGH = 0.8

# Systemic incidents use the sales grouping numbers (INCIDENT_MAX_GAP_DAYS and
# INCIDENT_RESOLVE_AFTER_DAYS) with no cooldown: a day that is not stored would
# leave the SKU anomalies it covers without any alert at all.
SYSTEMIC_INCIDENT_COOLDOWN_DAYS = 0

# Longest category name stored.
SYSTEMIC_CATEGORY_MAX_LENGTH = 64


# Query API for anomaly and incident history (R16-K5)
# GET /api/v1/anomalies, GET /api/v1/incidents, GET /api/v1/incidents/{id}.

# The calling services must send a Platform-issued service API key in the
# X-API-Key header (docs/architecture/service-api-keys.md). The key is checked
# with Platform (POST /api/v1/auth/service-verify), at PLATFORM_SERVICE_URL.
QUERY_API_PLATFORM_URL_ENV = "PLATFORM_SERVICE_URL"
QUERY_API_PLATFORM_URL_DEFAULT = "http://127.0.0.1:8005"
QUERY_API_PLATFORM_TIMEOUT_SECONDS = 3.0

# Service identities allowed to read the history (comma separated, from the
# environment ANOMALY_API_ALLOWED_SERVICES). A valid key of any other service
# gets 403. The history is read-only data, so the default is the gateway (for
# the dashboard) and the two services that already call other services.
QUERY_API_ALLOWED_SERVICES_ENV = "ANOMALY_API_ALLOWED_SERVICES"
QUERY_API_ALLOWED_SERVICES_DEFAULT = "gateway-bff,inventory,supplier-portal"

# Reading uses its own connection pool, never the batch job's. The URL is
# ANOMALY_API_DATABASE_URL when set (a read-only user or a replica is the best
# choice), else ANOMALY_DATABASE_URL.
QUERY_API_DATABASE_ENV = "ANOMALY_API_DATABASE_URL"
QUERY_API_POOL_SIZE = 3
QUERY_API_MAX_OVERFLOW = 2

# A read never waits long: a statement over this many milliseconds is stopped,
# and waiting for a lock is capped. Reads take no lock a writer waits for
# (read-only snapshot transaction, no row locks, no advisory lock).
QUERY_API_STATEMENT_TIMEOUT_MS = 5000
QUERY_API_LOCK_TIMEOUT_MS = 500

# Pages: limit defaults to 50 and is at most 500.
QUERY_API_DEFAULT_LIMIT = 50
QUERY_API_MAX_LIMIT = 500


# Feedback labels on anomalies (R16-K7)
# Planners label stored anomaly days; the labels live in the anomaly schema.
FEEDBACK_LABELS = ("true_issue", "expected", "false_alarm")
# Who may set a label: a narrower list than who may read, because labels change
# thresholds. A writer must also be allowed to read (QUERY_API_ALLOWED_*).
FEEDBACK_ALLOWED_SERVICES_ENV = "ANOMALY_FEEDBACK_ALLOWED_SERVICES"
FEEDBACK_ALLOWED_SERVICES_DEFAULT = "gateway-bff"
FEEDBACK_NOTE_MAX_LENGTH = 1000
FEEDBACK_LABELLED_BY_MAX_LENGTH = 128
# "expected" is a real movement that needed no alert (a planned promotion), so
# by default it counts against precision like a false alarm. With False it is
# left out of precision instead.
FEEDBACK_EXPECTED_COUNTS_AGAINST_PRECISION = True
# Writes use their own connection (the query API's may be a read-only user):
# ANOMALY_FEEDBACK_DATABASE_URL, else ANOMALY_DATABASE_URL.
FEEDBACK_DATABASE_ENV = "ANOMALY_FEEDBACK_DATABASE_URL"
FEEDBACK_STATEMENT_TIMEOUT_MS = 5000
FEEDBACK_LOCK_TIMEOUT_MS = 2000

# The product class used by the feedback summary and the threshold tuning: a
# CSV with a product column (sku_id, product_code or sku) and the class column
# (category by default; abc_class or xyz_class work the same way).
PRODUCT_CLASS_FILE_ENV = "ANOMALY_PRODUCT_CLASS_FILE"
PRODUCT_CLASS_COLUMN_ENV = "ANOMALY_PRODUCT_CLASS_COLUMN"
PRODUCT_CLASS_COLUMN_DEFAULT = "category"

# Per-class threshold tuning (R16-K7, src/threshold_tuning.py). Design values,
# not calibrated on real labels.
# A class and direction (spike or drop) is tuned only with at least this many
# labels; with fewer it keeps the default.
TUNING_MIN_LABELS = 20
# The share of labelled true issues a tuned threshold must still flag.
TUNING_RECALL_FLOOR = 0.9
# Only stricter thresholds are tried (labels exist for flagged days only):
# z_spike from Z_SPIKE upwards, staying below SPIKE_MEDIUM; the drop share from
# DROP_LOW downwards, staying above DROP_MEDIUM.
TUNING_Z_STEP = 0.1
TUNING_DROP_STEP = 0.01
# Tuned thresholds are used by the sales batch job only when this is "true".
TUNED_THRESHOLDS_ENABLED_ENV = "ANOMALY_TUNED_THRESHOLDS_ENABLED"
# MLflow registry name of the versioned threshold sets; the version with the
# alias "active" is the one in use.
TUNING_MODEL_NAME = "sales-anomaly-thresholds"
TUNING_ACTIVE_ALIAS = "active"
TUNING_EXPERIMENT = "sales-anomaly-threshold-tuning"
# The last set read from MLflow, used when MLflow cannot be reached.
TUNING_CACHE_FILE = (
    Path(__file__).resolve().parents[1] / "output" / "tuned_thresholds.json"
)

# Anomaly detection at client scale (R16-K8, src/scale_runner.py). Design
# values: the numbers measured on the benchmark are in the README.
# The context a v1 series needs to score a new day exactly: the 8 same-weekday
# lags (56 days) plus the days an incident can reach back to (RUN_GAP_DAYS).
SCALE_CONTEXT_DAYS = LOOKBACK_WEEKS * 7 + RUN_GAP_DAYS
# Where the per-series state lives (one folder per detector; not committed).
SCALE_STATE_DIR_ENV = "ANOMALY_SCALE_STATE_DIR"
SCALE_STATE_DIR_DEFAULT = "output/scale_state"
# Worker processes for the series. 0 means one per CPU core, at most 8.
SCALE_WORKERS_ENV = "ANOMALY_SCALE_WORKERS"
SCALE_WORKERS_DEFAULT = 0
SCALE_WORKERS_MAX_AUTO = 8
# The memory the whole run (this process plus the workers) may use, in MB. The
# chunk size and the worker count are chosen to stay below it; a run that
# still goes over stops after the shard that did it and can be resumed.
SCALE_MEMORY_LIMIT_ENV = "ANOMALY_SCALE_MEMORY_LIMIT_MB"
SCALE_MEMORY_LIMIT_MB_DEFAULT = 4096
# Series are spread over this many shards (by a hash of product and
# warehouse). Fixed when the state is created; more shards = less memory per
# worker.
SCALE_SHARDS = 64
# Fewest and most CSV rows read at once.
SCALE_CHUNK_ROWS_MIN = 50_000
SCALE_CHUNK_ROWS_MAX = 1_000_000

# Stock shrinkage incidents (R16-K9). A shrinkage flag is dated the end snapshot
# of its window, so these are days between snapshots: the numbers below suit a
# daily snapshot (the same as the sales ones). With weekly snapshots raise
# them (for example 10 / 21 / 14, as for shipment delays) or every flag is its
# own incident. Design values, not calibrated on real losses.
SHRINKAGE_INCIDENT_MAX_GAP_DAYS = INCIDENT_MAX_GAP_DAYS
SHRINKAGE_INCIDENT_RESOLVE_AFTER_DAYS = INCIDENT_RESOLVE_AFTER_DAYS
SHRINKAGE_INCIDENT_COOLDOWN_DAYS = INCIDENT_COOLDOWN_DAYS
