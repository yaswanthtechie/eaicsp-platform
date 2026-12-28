import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import yaml

# --- PATH RESOLUTION ---
# Must run BEFORE any `from data_validator...` import.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from data_validator.load_diff import LoadDiffConfig, LoadDiffer
from data_validator.validator import DataValidator, SecurityError, resolve_env_path

# --- Configuration Constants ---
EXIT_SUCCESS = 0
EXIT_VALIDATION_FAILED = 1
EXIT_TOOL_ERROR = 2
EXIT_SLA_BREACH = 3

DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
DEFAULT_CONFIG_VERSION = "unknown"
JSON_INDENT = 2
ENCODING = "utf-8"


# --- Logger Setup ---
def setup_logger(log_level: str = DEFAULT_LOG_LEVEL, enable_file_logging: bool = False) -> logging.Logger:
    """Configures and returns a logger instance with optional file logging."""
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    # 1. Always configure the console handler
    log_handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    log_file = None

    # 2. Conditionally configure the file handler
    if enable_file_logging:
        log_dir = PROJECT_ROOT / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = log_dir / f"cli_validation_{timestamp}.log"
        log_handlers.append(logging.FileHandler(log_file, mode="w", encoding=ENCODING))

    logging.basicConfig(level=numeric_level, format=DEFAULT_LOG_FORMAT, handlers=log_handlers, force=True)
    custom_logger = logging.getLogger(__name__)
    if enable_file_logging and log_file:
        custom_logger.info("File logging enabled. Writing to: %s", log_file)

    return custom_logger


logger = logging.getLogger(__name__)


def _build_diff_parser() -> argparse.ArgumentParser:
    """Builds the argument parser for the `diff` subcommand."""
    diff_parser = argparse.ArgumentParser(
        prog="validate_cli.py diff",
        description="Compare current client load against previous load.",
    )
    diff_parser.add_argument("--current", type=Path, required=True, help="Path to current CSV file.")
    diff_parser.add_argument(
        "--previous", type=Path, default=None, help="Path to previous CSV file (optional for first load)."
    )
    diff_parser.add_argument("--spec", type=Path, default=None, help="Path to read-only spec.yaml.")
    diff_parser.add_argument(
        "--config",
        type=Path,
        default=PROJECT_ROOT / "configs" / "dev" / "load_diff.yaml",
        help="Path to load_diff.yaml config.",
    )
    diff_parser.add_argument("--output-json", type=Path, default=None, help="Path to write JSON report.")
    diff_parser.add_argument("--output-md", type=Path, default=None, help="Path to write Markdown report.")
    diff_parser.add_argument("--log-to-file", action="store_true", help="Enable timestamped file logging.")
    diff_parser.add_argument(
        "--env",
        type=str,
        default=os.getenv("VALIDATOR_ENV"),
        help="Target environment (e.g., dev, staging, prod). Overrides VALIDATOR_ENV.",
    )
    return diff_parser


def _add_quarantine_subparser(subparsers: argparse._SubParsersAction) -> None:
    q_parser = subparsers.add_parser(
        "quarantine",
        help="Split a client CSV into clean and quarantined rows with masked reject reports.",
    )
    q_parser.add_argument("--input", required=True, type=Path, help="Path to client CSV.")
    q_parser.add_argument("--entity", required=True, help="Entity name in spec.yaml.")
    q_parser.add_argument("--spec", required=True, type=Path, help="Path to read-only spec.yaml.")
    q_parser.add_argument(
        "--config",
        default=None,
        type=Path,
        help="Path to quarantine.yaml. Default: configs/<env>/quarantine.yaml.",
    )
    q_parser.add_argument(
        "--env",
        type=str,
        default=os.getenv("VALIDATOR_ENV"),
        help="Target environment (dev, staging, prod). Overrides VALIDATOR_ENV. Ignored with --config.",
    )

    q_parser.add_argument("--output-dir", required=True, type=Path, help="Output directory.")
    q_parser.add_argument("--log-to-file", action="store_true", help="Enable timestamped file logging.")
    q_parser.set_defaults(func=_run_quarantine_cli)


def _run_quarantine_cli(args: argparse.Namespace) -> int:
    from data_validator.quarantine import quarantine_file

    try:
        config_path = args.config or resolve_env_path(
            PROJECT_ROOT / "configs" / "quarantine.yaml", args.env
        )
        result = quarantine_file(
            input_csv=args.input,
            entity=args.entity,
            spec_path=args.spec,
            config_path=config_path,
            output_dir=args.output_dir,
        )
    except Exception as exc:
        logger.error("Quarantine execution failed: %s", exc)
        return 1

    if result.status == "FAILED_THRESHOLD":
        logger.error(
            "Quarantine threshold breached for %s: %.2f%% > %.2f%%",
            result.file_name,
            result.quarantine_share * 100,
            result.max_quarantine_share * 100,
        )
        return 2
    return 0


def parse_args(args: Optional[list[str]] = None) -> argparse.Namespace:
    raw_args = sys.argv[1:] if args is None else args

    # Route `diff` subcommand without breaking existing top-level flags
    if raw_args and raw_args[0] == "diff":
        diff_parser = _build_diff_parser()
        parsed = diff_parser.parse_args(raw_args[1:])
        parsed.command = "diff"
        return parsed

    # Route `quarantine` subcommand without breaking existing top-level flags
    if raw_args and raw_args[0] == "quarantine":
        q_root = argparse.ArgumentParser(prog="validate_cli.py")
        subparsers = q_root.add_subparsers(dest="command")
        _add_quarantine_subparser(subparsers)
        return q_root.parse_args(raw_args)

    parser = argparse.ArgumentParser(
        description="Standalone Quality Gate CLI (use `diff --help` or `quarantine --help` for subcommands)"
    )
    parser.add_argument("--file", type=Path, required=True, help="Path to input CSV")
    parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "configs" / "dev" / "sales_rules.yaml",
                        help="Path to YAML rules")
    parser.add_argument("--output", type=Path, required=True, help="Path for JSON report output")
    parser.add_argument("--rules-dir", type=Path, default=None,
                        help="Path to the custom rules directory for auto-discovery.")
    parser.add_argument("--profile", type=str, default=None,
                        help="Named validation profile to execute (e.g., 'strict').")
    parser.add_argument("--list-profiles", action="store_true", help="List available profiles in the config and exit.")
    parser.add_argument("--incremental", action="store_true", help="Only process new rows since the last run.")
    parser.add_argument("--watermark-col", type=str, default="transaction_id", help="Column for watermarking.")
    parser.add_argument("--watermark-file", type=Path, default=PROJECT_ROOT / ".watermark_cli.json",
                        help="Path to state tracking file.")
    parser.add_argument("--log-to-file", action="store_true", help="Enable timestamped file logging.")
    parser.add_argument("--chunk-size", type=int, default=None,
                        help="Enable streaming execution. Specify number of rows per chunk.")
    parser.add_argument("--sla-time-limit", type=float, default=None,
                        help="Override the YAML global_max_duration_seconds SLA.")
    parser.add_argument("--env", type=str, default=os.getenv("VALIDATOR_ENV"),
                        help="Target environment (e.g., dev, staging, prod). Overrides VALIDATOR_ENV.")
    parsed = parser.parse_args(raw_args)
    parsed.command = "validate"
    return parsed


def run_diff_command(args: argparse.Namespace) -> int:
    """Executes the `diff` subcommand and returns an integer exit code."""
    config_path: Path = resolve_env_path(args.config, args.env)
    current_path: Path = args.current

    if not config_path.is_file():
        logger.error("Diff config file does not exist or is not a file: %s", config_path)
        return EXIT_TOOL_ERROR

    if not current_path.is_file():
        logger.error("Current input file does not exist or is not a file: %s", current_path)
        return EXIT_TOOL_ERROR

    if args.previous is not None and not args.previous.is_file():
        logger.error("Previous input file was given but does not exist: %s", args.previous)
        return EXIT_TOOL_ERROR

    try:
        config = LoadDiffConfig.from_yaml(config_path)
        differ = LoadDiffer(config=config, spec_path=args.spec)
        report = differ.compare_files(current_path=current_path, previous_path=args.previous)

        if args.output_json:
            args.output_json.parent.mkdir(parents=True, exist_ok=True)
            args.output_json.write_text(report.to_json(indent=JSON_INDENT), encoding=ENCODING)
            logger.info("Diff JSON report generated at: %s", args.output_json)

        if args.output_md:
            args.output_md.parent.mkdir(parents=True, exist_ok=True)
            args.output_md.write_text(report.to_markdown(), encoding=ENCODING)
            logger.info("Diff Markdown report generated at: %s", args.output_md)

    except (pd.errors.EmptyDataError, pd.errors.ParserError, yaml.YAMLError, ValueError, TypeError, KeyError,
            OSError,) as e:
        logger.exception("Load diff execution failed: %s", e)
        return EXIT_TOOL_ERROR

    print(report.to_markdown())
    if report.status == "FAIL":
        logger.error(
            "Load diff FAILED (%d fail, %d warn, %d info).",
            report.counts["fail"],
            report.counts["warn"],
            report.counts["info"],
        )
        return EXIT_VALIDATION_FAILED

    logger.info(
        "Load diff PASSED (%d fail, %d warn, %d info).",
        report.counts["fail"],
        report.counts["warn"],
        report.counts["info"],
    )
    return EXIT_SUCCESS


def export_report(report: Any, output_path: Path) -> None:
    """Exports the validation report to JSON, handling Pydantic V1/V2 differences."""
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        dump_method = getattr(report, "model_dump", getattr(report, "dict", None))
        if not callable(dump_method):
            raise AttributeError("Report object lacks Pydantic export methods (model_dump/dict)")

        with output_path.open('w', encoding=ENCODING) as f:
            json.dump(dump_method(), f, indent=JSON_INDENT)

        logger.info("JSON report generated at: %s", output_path)
    except (OSError, TypeError, ValueError, AttributeError) as e:
        logger.exception("Failed to write JSON output to %s: %s", output_path, e)
        raise


def _persist_run(report, dataset_name: str, duration_seconds: float) -> Optional[int]:
    """
    Save this batch run to Postgres.

    Returns None when the CLI should carry on, or EXIT_TOOL_ERROR when the
    run could not be saved. If DATABASE_URL is not set, nothing is saved and
    that is logged clearly: an explicit choice, never a pretend save.
    """
    if not os.environ.get("DATABASE_URL"):
        logger.warning(
            "DATABASE_URL is not set: this run is NOT saved to Postgres. "
            "Set it in .env to keep run history."
        )
        return None

    from data_validator.metrics import record_persist_failure
    from data_validator.postgres_client import PersistenceError, persist_validation_result

    try:
        run_id = persist_validation_result(
            dataset_name=dataset_name,
            result=report,
            duration_seconds=duration_seconds,
            mode="batch",
        )
    except PersistenceError as e:
        logger.error("Validation run NOT saved to Postgres: %s", e)
        record_persist_failure()
        return EXIT_TOOL_ERROR

    logger.info("Validation run saved to Postgres as run_id=%s", run_id)
    return None


def main(cli_args: Optional[list[str]] = None) -> int:
    """Main execution flow. Returns an integer exit code."""
    args = parse_args(cli_args)
    # Initialize the handlers when the script actually runs
    setup_logger(
        os.getenv("LOG_LEVEL", DEFAULT_LOG_LEVEL),
        enable_file_logging=getattr(args, "log_to_file", False),
    )

    # --- INTERCEPT: LOAD DIFF SUBCOMMAND ---
    if getattr(args, "command", "validate") == "diff":
        return run_diff_command(args)

    # --- INTERCEPT: QUARANTINE SUBCOMMAND ---
    if getattr(args, "command", "validate") == "quarantine":
        return _run_quarantine_cli(args)

    input_path: Path = args.file
    # Resolve the config path dynamically based on the environment
    config_path: Path = resolve_env_path(args.config, args.env)
    output_path: Path = args.output

    # Validate file existence strictly as files, not just paths
    if not config_path.is_file():
        logger.error("Config file does not exist or is not a file: %s", config_path)
        return EXIT_TOOL_ERROR

    # --- INTERCEPT: LIST PROFILES ---
    if getattr(args, 'list_profiles', False):
        profiles = DataValidator.list_profiles(str(config_path))
        if profiles:
            logger.info(f"Available profiles in {config_path.name}: {', '.join(profiles)}")
        else:
            logger.warning(f"No profiles found in {config_path.name}.")
        return EXIT_SUCCESS

    if not input_path.is_file():
        logger.error("Input file does not exist or is not a file: %s", input_path)
        return EXIT_TOOL_ERROR

    df = pd.DataFrame()
    run_started = time.perf_counter()

    # Load Data & Validate (Fixed broad exception)
    try:
        # 1. Setup Watermark (WITHOUT loading the DataFrame globally)
        current_watermark = None
        wm = None
        if args.incremental:
            from data_validator.watermark import WatermarkManager
            wm = WatermarkManager(args.watermark_file)
            current_watermark = wm.get_watermark()

        # 2. Branch execution based on streaming vs. in-memory
        if args.chunk_size:
            validator = DataValidator.from_config(str(config_path), profile_name=args.profile, rules_dir=args.rules_dir)
            # Override the YAML config if the CLI flag is provided
            if args.sla_time_limit is not None:
                validator.global_max_duration_seconds = args.sla_time_limit
            logger.info(f"Streaming mode enabled (chunk size: {args.chunk_size})")
            report = validator.validate_stream(filepath=str(input_path), chunksize=args.chunk_size,
                                               watermark_col=args.watermark_col if args.incremental else None,
                                               current_watermark=current_watermark)
        else:
            # Fully backward compatible in-memory execution
            df = pd.read_csv(input_path)
            if args.incremental:
                df = DataValidator.filter_incremental(df, args.watermark_col, current_watermark)
                if df.empty:
                    logger.info("Incremental Mode: No new data to process. Exiting cleanly.")
                    return EXIT_SUCCESS
                logger.info(f"Incremental Mode: Identified {len(df)} new rows to validate.")

            validator = DataValidator.from_config(str(config_path), profile_name=args.profile, rules_dir=args.rules_dir)
            # Override the YAML config if the CLI flag is provided
            if args.sla_time_limit is not None:
                validator.global_max_duration_seconds = args.sla_time_limit
            report = validator.validate(df)

    except (pd.errors.EmptyDataError, pd.errors.ParserError, ValueError, OSError, SecurityError) as e:
        logger.exception("Validation execution failed: %s", e)
        return EXIT_TOOL_ERROR
    except RuntimeError as e:
        logger.exception("Runtime error during validation: %s", e)
        return EXIT_TOOL_ERROR

    # 3. Export JSON Report (Fixed broad exception)
    try:
        export_report(report, output_path)

        # --- WATERMARK SAVING ---
        if args.incremental:
            new_wm = None
            col_name = str(args.watermark_col)

            if args.chunk_size:
                if getattr(report, 'total_rows', 0) > 0:
                    logger.warning("LIMITATION: Watermark advances past failed rows.")
                    # Stream ONLY the watermark column to find the max safely
                    for chunk in pd.read_csv(input_path, usecols=[col_name], chunksize=args.chunk_size):
                        chunk_max = chunk[col_name].max()
                        if new_wm is None or chunk_max > new_wm:
                            new_wm = chunk_max
            else:
                # In-memory mode: df is already loaded and filtered
                if not df.empty:
                    logger.warning("LIMITATION: Watermark advances past failed rows.")
                    new_wm = df[col_name].max()

            if new_wm is not None and wm is not None:
                # Convert NumPy scalar to native Python type for safe logging/saving
                safe_wm = new_wm.item() if hasattr(new_wm, 'item') else new_wm
                wm.set_watermark(safe_wm)
                logger.info(f"Watermark updated to: {safe_wm}")

    except (OSError, TypeError, ValueError, AttributeError) as e:
        logger.exception("Failed during report export or watermark saving: %s", e)
        return EXIT_TOOL_ERROR

    # 4. Persist the run to Postgres
    exit_code = _persist_run(report, input_path.name, time.perf_counter() - run_started)
    if exit_code is not None:
        return exit_code

    if hasattr(report, "rule_timings") and report.rule_timings:
        logger.info("--- RULE TIMINGS (Slowest First) ---")
        sorted_timings = sorted(report.rule_timings.items(), key=lambda x: x[1], reverse=True)
        for rule_name, rule_duration in sorted_timings:
            logger.info(f"  • {rule_name:30s} : {rule_duration:.6f}s")

    # 5. CI/CD Exit Codes
    passed = getattr(report, 'passed', False)
    # Extract the version natively from the generated report
    config_ver = getattr(report, 'config_version', 'unknown')

    if not passed:
        rows_affected = getattr(report, 'total_rows_affected', 'unknown')
        logger.error(f"Validation FAILED. {rows_affected} rows affected (Config version:{config_ver}).")
        return EXIT_VALIDATION_FAILED

    if getattr(report, 'sla_breached', False):
        logger.warning(f"Validation PASSED with SLA BREACHES (Config version:{config_ver})")
        for violation in getattr(report, 'sla_violations', []):
            logger.warning(f"  -> SLA Violation: {violation}")
        return EXIT_SLA_BREACH

    logger.info(f"Validation PASSED (Config version:{config_ver})")
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
