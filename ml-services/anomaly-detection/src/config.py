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
