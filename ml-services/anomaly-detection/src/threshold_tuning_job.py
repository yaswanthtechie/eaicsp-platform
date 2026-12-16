"""
Tune the sales thresholds per product class from the feedback labels, and
manage the versions (R16-K7).

Run (from ml-services/anomaly-detection):
    python -m src.threshold_tuning_job tune --input <staging sales file or folder> --product-classes <products.csv>
    python -m src.threshold_tuning_job tune --input <sales> --product-classes <products.csv> --activate
    python -m src.threshold_tuning_job list
    python -m src.threshold_tuning_job activate 3
    python -m src.threshold_tuning_job restore

tune reads the labels from ANOMALY_DATABASE_URL and saves the result as a new
version in MLflow (MLFLOW_TRACKING_URI); --dry-run only prints it. A version is
used by the sales batch job only when it is active AND
ANOMALY_TUNED_THRESHOLDS_ENABLED=true.
"""

import argparse
import logging

from . import feedback_store, product_classes, sales_incident_store, threshold_registry
from .sales_anomaly_batch import read_sales
from .sales_anomaly_versions import detect, detector_version
from .threshold_tuning import tune


def print_report(result):
    for row in result["report"]:
        line = f"{row['product_class']} / {row['direction']}: {row['status']}"
        line += f" ({row['labels']} labels)"

        if row["status"] == "tuned":
            line += (
                f", {row['parameter']} {row['default']} -> {row['chosen']}, "
                f"precision {row['precision_before']:.2f} -> "
                f"{row['precision_after']:.2f}, recall {row['recall_after']:.2f}"
            )

        print(line)

    print(
        f"classes tuned: {len(result['classes'])}  "
        f"labels not matched to a flagged day: {result['labels_unmatched']}"
    )


def run_tune(args, parser):
    column = product_classes.class_column()
    path = args.product_classes or product_classes.class_file()

    if path is None:
        parser.error("Set --product-classes or ANOMALY_PRODUCT_CLASS_FILE.")

    try:
        classes = product_classes.load_classes(path, column)
    except (OSError, ValueError) as error:
        parser.error(f"Cannot read the product file: {error}")

    engine = sales_incident_store.make_engine()

    try:
        labels = feedback_store.current_labels(engine)
    finally:
        engine.dispose()

    scores, _ = detect(read_sales(args.input))
    result = tune(
        labels,
        scores,
        classes,
        detector_version=detector_version(),
        class_column=column,
    )
    print_report(result)

    if args.dry_run:
        return

    # A set with no tuned class is still a version: activating it means "defaults".
    version = threshold_registry.save(result)
    print(f"saved as version {version}")

    if args.activate:
        threshold_registry.activate(version)
        print(f"version {version} is active")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    tuning = commands.add_parser("tune", help="Tune from the current labels.")
    tuning.add_argument("--input", required=True, help="Sales CSV or folder.")
    tuning.add_argument("--product-classes", default=None)
    tuning.add_argument("--activate", action="store_true")
    tuning.add_argument("--dry-run", action="store_true")

    commands.add_parser("list", help="List the saved versions.")
    commands.add_parser("activate").add_argument("version", type=int)
    commands.add_parser("restore", help="Go back to the previous set.")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    if args.command == "tune":
        if args.activate and args.dry_run:
            parser.error("Use either --activate or --dry-run, not both.")

        run_tune(args, parser)
    elif args.command == "list":
        for version, is_active in threshold_registry.versions():
            print(f"{version}{'  (active)' if is_active else ''}")
    elif args.command == "activate":
        threshold_registry.activate(args.version)
        print(f"version {args.version} is active")
    else:
        version = threshold_registry.restore()
        print(
            "restored: the defaults are in use"
            if version is None
            else f"restored: version {version} is active"
        )


if __name__ == "__main__":
    main()
