"""
Versioned tuned thresholds in MLflow (R16-K7).

Every tuning run is logged through src/sales_anomaly_tracking.py with the set
as thresholds.json, and registered as a new version of TUNING_MODEL_NAME. The
version with the alias "active" is the one in use. Every activation is
appended to a history, so restore() steps back one activation at a time, and
reaches the defaults in src/config.py when the history is used up.

The batch job reads the active set with load_for_run(). The last answer is kept
in a small cache file, so an MLflow outage does not silently change which
alerts go out.
"""

import json
import logging
from pathlib import Path

from . import config, sales_anomaly_tracking

log = logging.getLogger("threshold_registry")

ARTIFACT = "thresholds.json"
# Registered-model tag with the activation history (a JSON list of versions).
HISTORY_TAG = "activation_history"
HISTORY_LIMIT = 100


def _client():
    uri = sales_anomaly_tracking.tracking_uri()

    if uri is None:
        raise RuntimeError("MLFLOW_TRACKING_URI is not set.")

    sales_anomaly_tracking.limit_waiting()

    import mlflow
    from mlflow.tracking import MlflowClient

    mlflow.set_tracking_uri(uri)

    return MlflowClient()


def _not_found(error):
    return getattr(error, "error_code", None) == "RESOURCE_DOES_NOT_EXIST"


def save(thresholds):
    """Log a threshold set and register it. Returns the new version number."""

    client = _client()
    report = thresholds.get("report", [])
    logged = sales_anomaly_tracking.log_run(
        "threshold-tuning",
        experiment=config.TUNING_EXPERIMENT,
        sales_params=False,
        params={
            "detector_version": thresholds["detector_version"],
            "class_column": thresholds["class_column"],
            "min_labels": thresholds["min_labels"],
            "recall_floor": thresholds["recall_floor"],
        },
        metrics={
            "classes_tuned": len(thresholds["classes"]),
            "groups_reported": len(report),
            "labels_unmatched": thresholds["labels_unmatched"],
        },
        texts={ARTIFACT: json.dumps(thresholds, indent=2, sort_keys=True)},
    )
    run = client.get_run(logged["run_id"])

    # log_run only warns when an upload fails; a version must have its file.
    if ARTIFACT not in {a.path for a in client.list_artifacts(run.info.run_id)}:
        raise RuntimeError(f"{ARTIFACT} could not be saved to MLflow.")

    try:
        client.get_registered_model(config.TUNING_MODEL_NAME)
    except Exception as error:
        if not _not_found(error):
            raise

        client.create_registered_model(config.TUNING_MODEL_NAME)

    version = client.create_model_version(
        config.TUNING_MODEL_NAME,
        source=f"{run.info.artifact_uri}/{ARTIFACT}",
        run_id=run.info.run_id,
    )

    return int(version.version)


def _download(client, version):
    import mlflow

    found = client.get_model_version(config.TUNING_MODEL_NAME, str(version))
    path = mlflow.artifacts.download_artifacts(
        run_id=found.run_id, artifact_path=ARTIFACT
    )

    return json.loads(Path(path).read_text(encoding="utf-8"))


def _active_number(client):
    """The active version number, or None when the defaults are in use."""

    try:
        model = client.get_registered_model(config.TUNING_MODEL_NAME)
    except Exception as error:
        if _not_found(error):
            return None

        raise

    value = model.aliases.get(config.TUNING_ACTIVE_ALIAS)

    return None if value is None else int(value)


def active():
    """(version, thresholds) in use, or (None, None) for the defaults."""

    client = _client()
    version = _active_number(client)

    if version is None:
        return None, None

    return version, _download(client, version)


def versions():
    """[(version, is_active)] newest first."""

    client = _client()
    current = _active_number(client)
    found = client.search_model_versions(f"name='{config.TUNING_MODEL_NAME}'")

    return [
        (int(v.version), int(v.version) == current)
        for v in sorted(found, key=lambda v: -int(v.version))
    ]


def _history(client, current):
    """
    The versions activated so far, oldest first, the one in use last. The
    defaults are the implied start. Kept as a tag on the registered model so it
    only ever grows (the last HISTORY_LIMIT entries); restore() walks back along
    it, so repeated activations of the same versions cannot trap it in a loop.
    """

    try:
        model = client.get_registered_model(config.TUNING_MODEL_NAME)
        found = [int(v) for v in json.loads(model.tags.get(HISTORY_TAG, "[]"))]
    except (ValueError, TypeError):
        found = []

    # Changed by hand in MLflow: start again from what is really in use.
    if (found[-1] if found else None) != current:
        found = [] if current is None else [current]

    return found


def _save_history(client, history):
    client.set_registered_model_tag(
        config.TUNING_MODEL_NAME, HISTORY_TAG, json.dumps(history[-HISTORY_LIMIT:])
    )


def activate(version):
    """Make a version the one in use."""

    client = _client()
    client.get_model_version(config.TUNING_MODEL_NAME, str(version))
    current = _active_number(client)

    if current == int(version):
        return

    history = _history(client, current)
    history.append(int(version))
    _save_history(client, history)
    client.set_registered_model_alias(
        config.TUNING_MODEL_NAME, config.TUNING_ACTIVE_ALIAS, str(version)
    )


def restore():
    """
    Step back to what was in use before the active version, as often as needed,
    until the defaults are back. Returns the version now in use, or None for
    the defaults.
    """

    client = _client()
    current = _active_number(client)

    if current is None:
        raise RuntimeError("The defaults are in use: there is nothing to restore.")

    history = _history(client, current)
    history.pop()

    # An earlier entry equal to the one being left is not a step back.
    while history and history[-1] == current:
        history.pop()

    _save_history(client, history)

    if not history:
        client.delete_registered_model_alias(
            config.TUNING_MODEL_NAME, config.TUNING_ACTIVE_ALIAS
        )
        return None

    client.set_registered_model_alias(
        config.TUNING_MODEL_NAME, config.TUNING_ACTIVE_ALIAS, str(history[-1])
    )

    return history[-1]


def load_for_run(cache=None):
    """
    (version, thresholds) for a batch run; (None, None) means the defaults.
    Never raises: when MLflow cannot be read the cached answer is used, and
    without one the defaults.
    """

    cache = Path(cache or config.TUNING_CACHE_FILE)

    try:
        version, thresholds = active()
    except Exception as error:  # noqa: BLE001 - tracking never stops a run
        log.warning("Cannot read the tuned thresholds from MLflow: %s", error)

        try:
            saved = json.loads(cache.read_text(encoding="utf-8"))
            version, thresholds = saved["version"], saved["thresholds"]
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("No cached thresholds: the defaults are used.")
            return None, None

        log.warning("Using the cached threshold set (version %s).", version)

        return version, thresholds

    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps({"version": version, "thresholds": thresholds}),
            encoding="utf-8",
        )
    except OSError as error:
        log.warning("Could not write the threshold cache: %s", error)

    return version, thresholds
