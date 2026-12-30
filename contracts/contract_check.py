import argparse
import os
import sys
from pathlib import Path

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from tools.breaking_checker import check_breaking_changes
from tools.coverage_report import build_coverage_report
from tools.event_checker import (
    FILENAME_RE,
    NON_EVENT_FILES,
    _load_registry,
    check_events,
    find_const as _find_const,
)
from tools.models import Finding
from tools.openapi_checker import check_openapi_dir

__all__ = [
    "FILENAME_RE",
    "NON_EVENT_FILES",
    "_find_const",
    "_load_registry",
    "check_contracts",
    "main",
]


def check_contracts(target_dir: str, against: str | None = None) -> list[Finding]:
    """Run event, OpenAPI, and optional breaking-change contract checks."""
    findings: list[Finding] = []
    findings.extend(check_events(target_dir))
    findings.extend(check_openapi_dir(target_dir))
    if against:
        findings.extend(check_breaking_changes(target_dir, against))
    return findings


def _run_coverage(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="contract_check.py coverage",
        description="Scan repo read-only and report event/OpenAPI contract coverage.",
    )
    parser.add_argument(
        "--repo-root",
        default=".",
        help="Repository root directory (default: current directory)",
    )
    parser.add_argument(
        "--contracts-dir",
        default=None,
        help="Contracts directory (default: <repo-root>/contracts)",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json", "both"),
        default="markdown",
        help="Output format printed to stdout (default: markdown)",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path to write JSON report",
    )
    parser.add_argument(
        "--markdown-out",
        default=None,
        help="Optional path to write Markdown report",
    )
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    contracts_dir = (
        Path(args.contracts_dir).resolve()
        if args.contracts_dir
        else (repo_root / "contracts")
    )
    events_dir = contracts_dir / "events"
    if not events_dir.is_dir():
        print(
            f"Error: Events directory not found at '{events_dir}'. "
            "Run from the repo root or pass --repo-root / --contracts-dir.",
            file=sys.stderr,
        )
        return 2

    report = build_coverage_report(repo_root, contracts_dir=contracts_dir)
    md_output = report.to_markdown()
    json_output = report.to_json()

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            f.write(json_output + "\n")
    if args.markdown_out:
        with open(args.markdown_out, "w", encoding="utf-8") as f:
            f.write(md_output + "\n")

    if args.format == "json":
        print(json_output)
    elif args.format == "both":
        print(md_output)
        print("\n```json\n" + json_output + "\n```")
    else:
        print(md_output)

    return 1 if report.has_errors else 0


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else list(argv)
    if args_list and args_list[0] == "coverage":
        return _run_coverage(args_list[1:])

    parser = argparse.ArgumentParser(
        description="Validate event contracts, OpenAPI specs, and breaking changes."
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default=".",
        help="Base contracts directory (e.g., contracts/ or .)",
    )
    parser.add_argument(
        "--against",
        default=None,
        help="Git ref to diff changed contracts against (e.g., origin/develop)",
    )
    args = parser.parse_args(args_list)

    findings = check_contracts(args.directory, against=args.against)
    for finding in findings:
        print(finding.format())

    errors = [f for f in findings if f.severity == "ERROR"]
    if errors:
        print(f"\nContract check FAILED with {len(errors)} error(s).")
        return 1

    print("Contract check PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
