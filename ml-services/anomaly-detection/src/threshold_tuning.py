"""
Per product class threshold tuning from feedback labels (R16-K7).

For every product class and direction (spike, drop) the labelled anomaly days
are scored again with the configured detector at the default thresholds, and
the threshold is picked that gives the highest precision while still flagging
at least TUNING_RECALL_FLOOR of the labelled true issues:

    spike   z_spike: a day stays flagged when its score >= z_spike
    drop    drop_low: a day stays flagged when quantity <= drop_low * expected

Only stricter thresholds are tried, because labels exist only for days that
were flagged. A class with fewer than TUNING_MIN_LABELS counted labels, no true
issue, or nothing to gain keeps the default. Severity limits are not tuned.

Scores come from the detector, which uses only earlier days for each day.
"""

import numpy as np
import pandas as pd

from . import config
from . import explanation as explain_shape
from .feedback_store import SALES_TYPES
from .product_classes import UNKNOWN
from .sales_anomaly import run_starts

PARAMETERS = {"spike": "z_spike", "drop": "drop_low"}


def default_thresholds():
    return {"z_spike": float(config.Z_SPIKE), "drop_low": float(config.DROP_LOW)}


def candidates(direction):
    """Thresholds to try, the default first, each stricter than the one before."""

    if direction == "spike":
        start, stop, step = config.Z_SPIKE, config.SPIKE_MEDIUM, config.TUNING_Z_STEP
    else:
        start, stop = config.DROP_LOW, config.DROP_MEDIUM
        step = -config.TUNING_DROP_STEP

    if step == 0 or (stop - start) / step <= 0:
        return [float(start)]

    count = int(np.ceil((stop - start) / step - 1e-9))

    return [round(float(start + i * step), 4) for i in range(count)]


def _flagged(direction, threshold, score, quantity, expected):
    """The same tests as src.sales_anomaly.classify."""

    if direction == "spike":
        return score >= threshold

    return quantity <= threshold * expected


def labelled_days(labels, scores, classes):
    """
    The sales labels matched to the scored day they are about, as a frame with
    product_class, direction, label, score, quantity, expected. Returns
    (frame, unmatched): unmatched labels are those whose day is not flagged in
    the same direction by the detector at the default thresholds on this input.
    """

    flagged = scores[scores["is_anomaly"].astype(bool)]
    by_day = {
        (str(row.product), str(row.warehouse), row.date.date()): row
        for row in flagged.itertuples()
    }
    rows, unmatched = [], 0

    for label in labels:
        if label["incident_type"] not in SALES_TYPES:
            continue

        row = by_day.get((label["sku_id"], label["warehouse_id"], label["day"]))

        if row is None or row.direction != label["incident_type"]:
            unmatched += 1
            continue

        rows.append(
            {
                "product_class": classes.get(label["sku_id"], UNKNOWN),
                "direction": row.direction,
                "label": label["label"],
                "score": float(row.score),
                "quantity": float(row.quantity),
                "expected": float(row.expected),
            }
        )

    columns = [
        "product_class",
        "direction",
        "label",
        "score",
        "quantity",
        "expected",
    ]

    return pd.DataFrame(rows, columns=columns), unmatched


def _measure(group, direction, threshold):
    """(precision, recall, kept true issues, kept counted labels)."""

    keep = _flagged(
        direction,
        threshold,
        group["score"].to_numpy(),
        group["quantity"].to_numpy(),
        group["expected"].to_numpy(),
    )
    true = group["label"].to_numpy() == "true_issue"
    counted = np.ones(len(group), dtype=bool)

    if not config.FEEDBACK_EXPECTED_COUNTS_AGAINST_PRECISION:
        counted = group["label"].to_numpy() != "expected"

    kept_true = int((keep & true).sum())
    kept = int((keep & counted).sum())
    precision = kept_true / kept if kept else None
    recall = kept_true / int(true.sum()) if true.any() else None

    return precision, recall


def tune_group(group, direction, *, min_labels, recall_floor):
    """The choice for one class and direction, as a report row."""

    default = candidates(direction)[0]
    precision, recall = _measure(group, direction, default)
    counted = len(group)

    if not config.FEEDBACK_EXPECTED_COUNTS_AGAINST_PRECISION:
        counted = int((group["label"] != "expected").sum())

    report = {
        "labels": counted,
        "true_issues": int((group["label"] == "true_issue").sum()),
        "parameter": PARAMETERS[direction],
        "default": default,
        "chosen": default,
        "precision_before": precision,
        "precision_after": precision,
        "recall_after": recall,
    }

    if counted < min_labels:
        return {**report, "status": "too_few_labels"}

    if not report["true_issues"]:
        return {**report, "status": "no_true_issues"}

    best = (precision, default, recall)

    for threshold in candidates(direction)[1:]:
        p, r = _measure(group, direction, threshold)

        # Strictly better only: a tie keeps the threshold nearer the default.
        if p is not None and r >= recall_floor and p > best[0]:
            best = (p, threshold, r)

    status = "tuned" if best[1] != default else "no_improvement"

    return {
        **report,
        "chosen": best[1],
        "precision_after": best[0],
        "recall_after": best[2],
        "status": status,
    }


def tune(
    labels,
    scores,
    classes,
    *,
    detector_version,
    class_column,
    min_labels=None,
    recall_floor=None,
):
    """
    A threshold set from the current labels and the scored input:
    {"classes": {class: {"z_spike": x, "drop_low": y}}, "report": [...], ...}.
    "classes" holds only what differs from the default. SKUs without a class are
    reported and never tuned.
    """

    min_labels = config.TUNING_MIN_LABELS if min_labels is None else min_labels
    recall_floor = config.TUNING_RECALL_FLOOR if recall_floor is None else recall_floor

    if min_labels < 1:
        raise ValueError("TUNING_MIN_LABELS must be at least 1.")

    if not 0 < recall_floor <= 1:
        raise ValueError("TUNING_RECALL_FLOOR must be above 0 and at most 1.")

    days, unmatched = labelled_days(labels, scores, classes)
    chosen, report = {}, []

    for (name, direction), group in days.groupby(
        ["product_class", "direction"], sort=True
    ):
        if name == UNKNOWN:
            row = {"labels": len(group), "status": "unknown_class"}
        else:
            row = tune_group(
                group, direction, min_labels=min_labels, recall_floor=recall_floor
            )

        report.append({"product_class": name, "direction": direction, **row})

        if row["status"] == "tuned":
            chosen.setdefault(name, {})[row["parameter"]] = row["chosen"]

    return {
        "detector_version": detector_version,
        "class_column": class_column,
        "defaults": default_thresholds(),
        "min_labels": min_labels,
        "recall_floor": recall_floor,
        "labels_unmatched": unmatched,
        "classes": chosen,
        "report": report,
    }


def apply_thresholds(scores, thresholds, classes):
    """
    Scores with the anomaly flags that the tuned thresholds of each product
    class no longer accept cleared. It only removes flags: a stored value looser
    than the configured default has no effect.

    The result has default_start: for each flagged day, the first day of the
    incident it belonged to before tuning, so that an incident whose first day
    is now filtered out is not announced a second time.
    """

    out = scores.copy()
    out["default_start"] = pd.NaT
    start = None

    for i in out.index[out["is_anomaly"].astype(bool)]:
        if bool(out.at[i, "run_start"]):
            start = out.at[i, "date"]

        out.at[i, "default_start"] = start

    names = out["product"].astype(str).map(classes)
    defaults = default_thresholds()

    for name, values in thresholds.get("classes", {}).items():
        of_class = (names == name).to_numpy()
        z_spike = max(float(values.get("z_spike", 0)), defaults["z_spike"])
        drop_low = min(float(values.get("drop_low", 1)), defaults["drop_low"])

        quiet = of_class & (
            ((out["direction"] == "spike") & (out["score"] < z_spike))
            | (
                (out["direction"] == "drop")
                & (out["quantity"] > drop_low * out["expected"])
            )
        ).to_numpy(dtype=bool)

        out.loc[quiet, "is_anomaly"] = False

        # A day that stays flagged was flagged under the tuned threshold too:
        # say so in its explanation (R16-K10).
        if "explanation" in out.columns:
            for i in out.index[of_class & out["is_anomaly"].astype(bool) & ~quiet]:
                if not out.at[i, "explanation"]:
                    continue

                spike = out.at[i, "direction"] == "spike"
                tuned = z_spike if spike else drop_low
                default = defaults["z_spike"] if spike else defaults["drop_low"]

                if tuned != default:
                    out.at[i, "explanation"] = explain_shape.with_threshold(
                        out.at[i, "explanation"], tuned, "tuned"
                    )

        for column in ("severity", "direction", "reason", "explanation"):
            if column in out.columns:
                out.loc[quiet, column] = ""

    out["run_start"] = False

    for _, group in out.groupby(["product", "warehouse"], sort=False):
        out.loc[group.index, "run_start"] = run_starts(
            group["direction"].to_numpy(dtype=str)
        )

    return out
