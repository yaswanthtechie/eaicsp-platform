"""
Detector switch (R16-K1): v1 (seasonal-naive) or v2 (festival-aware).

The version comes from src/config.py (DETECTOR_VERSION, set with the
environment variable SALES_ANOMALY_DETECTOR_VERSION). v1 is the default and
stays available. detect() here has the same call and return as
src.sales_anomaly.detect, so the batch job and anything else that scores
sales can switch without changes.
"""

from . import config
from .sales_anomaly import detect as detect_v1
from .sales_anomaly_v2 import detect as detect_v2
from .sales_anomaly_v2 import tracking_params as tracking_params_v2

DETECTORS = {"v1": detect_v1, "v2": detect_v2}


def detector_version(version=None):
    """The version asked for, or the configured one; unknown values raise."""

    chosen = (config.DETECTOR_VERSION if version is None else version).strip().lower()

    if chosen not in DETECTORS:
        raise ValueError(
            f"Unknown detector version '{chosen}': use one of {sorted(DETECTORS)} "
            "(SALES_ANOMALY_DETECTOR_VERSION)."
        )

    return chosen


def detect(df, version=None, **kwargs):
    """Score sales with the configured (or given) detector version."""

    return DETECTORS[detector_version(version)](df, **kwargs)


def tracking_params(version=None):
    """Version-specific MLflow parameters: detector_version, plus the v2 settings."""

    chosen = detector_version(version)
    params = {"detector_version": chosen}

    if chosen == "v2":
        params.update(tracking_params_v2())

    return params
