"""Row-level clean/quarantine splitter with deterministic reports and PII masking."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
import importlib
import json
import logging
import os
from pathlib import Path
import re
import sys
from typing import Any, Callable, Mapping

import yaml

from data_validator.load_diff import get_spec_columns, load_spec

logger = logging.getLogger(__name__)

# Standard reason codes
REASON_NON_CANONICAL_ID = "non_canonical_id"
REASON_MISSING_REQUIRED = "missing_required"
REASON_INVALID_TYPE_OR_DATE = "invalid_type_or_date"
REASON_OUT_OF_RANGE = "out_of_range"
REASON_UNMASKED_PII = "unmasked_pii"
REASON_WRONG_COLUMN_COUNT = "wrong_column_count"

_PROFILING_SRC = Path(__file__).resolve().parents[2] / "profiling" / "src"

# Translates client-format placeholders in spec.yaml (e.g. PRD-#####, CITY-##)
_SPEC_FORMAT_PATTERNS: dict[str, re.Pattern[str]] = {
    "PRD-#####": re.compile(r"^PRD-\d{5}$"),
    "CITY-##": re.compile(r"^[A-Z]{2,10}-\d{2}$"),
}


def _load_pii_module() -> Any:
    """Import data-platform/profiling/src/pii.py without duplicating its logic."""
    src_str = str(_PROFILING_SRC)
    if src_str not in sys.path:
        sys.path.insert(0, src_str)
    return importlib.import_module("pii")


def _get_canonical_patterns(pii_mod: Any) -> dict[str, re.Pattern[str]]:
    """Reuse canonical ID regexes exposed by pii.py (sourced from seed/ids.py)."""
    mapping = {
        "SKU": getattr(pii_mod, "SKU_RE", None),
        "WH": getattr(pii_mod, "WH_RE", None),
        "SUP": getattr(pii_mod, "SUP_RE", None),
        "PO": getattr(pii_mod, "PO_RE", None),
    }
    missing = [k for k, v in mapping.items() if v is None]
    if missing:
        raise AttributeError(
            f"pii.py is missing canonical ID regex attribute(s): {', '.join(missing)}"
        )
    return {k: v for k, v in mapping.items() if v is not None}


def _has_pii(value: str, pii_mod: Any) -> bool:
    """Check a single cell for unmasked PII using pii.py's detect_in_value."""
    if not value:
        return False
    return bool(pii_mod.detect_in_value(value))


def _mask_cell(value: str, pii_mod: Any, salt: str) -> str:
    """Mask PII in a cell using pii.py's deterministic HMAC-SHA256 mask_cell."""
    if not value:
        return value
    return str(pii_mod.mask_cell(value))


@dataclass(frozen=True)
class QuarantineConfig:
    """Resolved quarantine settings for a single entity run."""

    max_quarantine_share: float = 0.10
    max_examples: int = 10
    date_formats: tuple[str, ...] = ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S")
    pii_salt_env: str = "PII_MASK_SALT"
    canonical_id_columns: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class QuarantinedRow:
    """Single quarantined row with its 1-based data row number and sorted reasons."""

    row_number: int
    reason_codes: tuple[str, ...]
    data: dict[str, str]


@dataclass(frozen=True)
class QuarantineResult:
    """Summary returned by quarantine_file()."""

    file_name: str
    entity: str
    status: str  # "PASSED" or "FAILED_THRESHOLD"
    total_rows: int
    clean_rows: int
    quarantined_rows: int
    quarantine_share: float
    max_quarantine_share: float
    reason_counts: dict[str, int]
    clean_path: Path | None
    quarantine_path: Path
    report_json_path: Path
    report_md_path: Path


def load_quarantine_config(
    config_path: Path, entity: str
) -> QuarantineConfig:
    """Load quarantine.yaml and merge entity-specific overrides."""
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    defaults = raw.get("defaults", {})
    entity_overrides = (raw.get("entities") or {}).get(entity, {})
    merged = {**defaults, **entity_overrides}

    return QuarantineConfig(
        max_quarantine_share=float(merged.get("max_quarantine_share", 0.10)),
        max_examples=int(merged.get("max_examples", 10)),
        date_formats=tuple(
            merged.get("date_formats", ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"))
        ),
        pii_salt_env=str(merged.get("pii_salt_env", "PII_MASK_SALT")),
        canonical_id_columns=dict(raw.get("canonical_id_columns", {})),
    )


def _get_entity_columns(spec: dict[str, Any], entity: str) -> dict[str, dict[str, Any]]:
    """Normalize column rules for an entity from spec.yaml via load_diff.get_spec_columns."""
    raw_cols = get_spec_columns(spec, file_key=entity)
    if not raw_cols:
        raise KeyError(f"Entity '{entity}' not found in spec.yaml")

    if isinstance(raw_cols, dict):
        return {
            col: (meta if isinstance(meta, dict) else {"type": str(meta)})
            for col, meta in raw_cols.items()
        }

    return {
        str(item["name"]): dict(item)
        for item in raw_cols
        if isinstance(item, dict) and item.get("name")
    }


def _parse_numeric(value: str, col_type: str) -> float | int | None:
    """Parse int/float values; return None if unparseable."""
    try:
        if col_type in {"int", "integer"}:
            return int(value)
        return float(value)
    except ValueError:
        return None


def _parse_date(value: str, formats: tuple[str, ...]) -> bool:
    """Return True if value matches any configured date format."""
    for fmt in formats:
        try:
            datetime.strptime(value, fmt)
            return True
        except ValueError:
            continue
    return False


def _sanitize_row(
    raw_row: Mapping[str | None, Any], fieldnames: list[str]
) -> tuple[dict[str, str], bool]:
    """
    Detect extra/missing columns from csv.DictReader and return a DictWriter-safe dict.
    DictReader stores extra columns under key None (as a list) and missing columns as None.
    """
    has_extra = None in raw_row
    has_missing = any(raw_row.get(col) is None for col in fieldnames)
    clean_dict = {
        col: ("" if raw_row.get(col) is None else str(raw_row.get(col)))
        for col in fieldnames
    }
    return clean_dict, (has_extra or has_missing)


def _evaluate_row(
    row: Mapping[str, str],
    columns_spec: Mapping[str, Mapping[str, Any]],
    config: QuarantineConfig,
    canonical_patterns: Mapping[str, re.Pattern[str]],
    pii_mod: Any,
    wrong_column_count: bool = False,
) -> tuple[str, ...]:
    """Evaluate all rules on a single row and return sorted unique reason codes."""
    reasons: set[str] = set()
    if wrong_column_count:
        reasons.add(REASON_WRONG_COLUMN_COUNT)

    for col_name, col_rule in columns_spec.items():
        raw_val = (row.get(col_name) or "").strip()

        # 1. Missing required column value
        if col_rule.get("required", False) and raw_val == "":
            reasons.add(REASON_MISSING_REQUIRED)
            continue

        if raw_val == "":
            continue

        # 2. Canonical ID check (only for canonical ID columns)
        id_kind = col_rule.get("canonical_id") or config.canonical_id_columns.get(col_name)
        if id_kind and id_kind in canonical_patterns:
            if not canonical_patterns[id_kind].fullmatch(raw_val):
                reasons.add(REASON_NON_CANONICAL_ID)

        # 2b. Client-format code check from spec.yaml `format` (e.g. PRD-#####, CITY-##)
        spec_fmt = str(col_rule.get("format", "")).strip()
        if spec_fmt in _SPEC_FORMAT_PATTERNS:
            if not _SPEC_FORMAT_PATTERNS[spec_fmt].fullmatch(raw_val):
                reasons.add(REASON_NON_CANONICAL_ID)

        # 3. Wrong type or unparseable date + 4. Out of allowed range
        col_type = str(col_rule.get("type", "string")).lower()
        if col_type in {"int", "integer", "float", "number", "decimal"}:
            parsed = _parse_numeric(raw_val, col_type)
            if parsed is None:
                reasons.add(REASON_INVALID_TYPE_OR_DATE)
            else:
                min_val = col_rule.get("min")
                if min_val is None and spec_fmt.lower() == "non-negative":
                    min_val = 0
                max_val = col_rule.get("max")
                if (min_val is not None and parsed < min_val) or (
                    max_val is not None and parsed > max_val
                ):
                    reasons.add(REASON_OUT_OF_RANGE)
        elif col_type in {"date", "datetime"}:
            if not _parse_date(raw_val, config.date_formats):
                reasons.add(REASON_INVALID_TYPE_OR_DATE)

        # 5. Unmasked personal data (reuses profiling/src/pii.py)
        if _has_pii(raw_val, pii_mod):
            reasons.add(REASON_UNMASKED_PII)

    # Also scan any extra columns not listed in spec for unmasked PII
    for col_name, val in row.items():
        if col_name not in columns_spec and _has_pii((val or "").strip(), pii_mod):
            reasons.add(REASON_UNMASKED_PII)

    return tuple(sorted(reasons))


def _write_csv(
    path: Path, fieldnames: list[str], rows: list[dict[str, Any]]
) -> None:
    """Write CSV deterministically with UTF-8 and LF line endings."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=fieldnames, lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def _build_masked_examples(
    quarantined: list[QuarantinedRow],
    max_examples: int,
    pii_mod: Any,
    salt: str,
) -> list[dict[str, Any]]:
    """Build masked example rows for JSON/Markdown reports."""
    examples: list[dict[str, Any]] = []
    for item in quarantined[:max_examples]:
        masked_row = {
            k: _mask_cell(v, pii_mod, salt) for k, v in item.data.items()
        }
        examples.append(
            {
                "row_number": item.row_number,
                "reason_codes": list(item.reason_codes),
                "row": masked_row,
            }
        )
    return examples


def _render_markdown_report(payload: Mapping[str, Any]) -> str:
    """Render deterministic client-facing Markdown reject report."""
    lines = [
        f"# Quarantine Reject Report: `{payload['file_name']}`",
        "",
        f"- **Entity:** `{payload['entity']}`",
        f"- **Status:** `{payload['status']}`",
        f"- **Total rows:** {payload['total_rows']}",
        f"- **Clean rows:** {payload['clean_rows']}",
        f"- **Quarantined rows:** {payload['quarantined_rows']} "
        f"({payload['quarantine_share'] * 100:.2f}% / max "
        f"{payload['max_quarantine_share'] * 100:.2f}%)",
        "",
        "## Reason Code Counts",
        "",
        "| Reason Code | Count |",
        "| --- | ---: |",
    ]
    if payload["reason_counts"]:
        for code, count in payload["reason_counts"].items():
            lines.append(f"| `{code}` | {count} |")
    else:
        lines.append("| _(none)_ | 0 |")

    lines.extend(["", "## Example Quarantined Rows (PII Masked)", ""])
    if payload["example_rows"]:
        lines.append("| Row # | Reason Codes | Masked Row |")
        lines.append("| ---: | --- | --- |")
        for ex in payload["example_rows"]:
            codes = ", ".join(f"`{c}`" for c in ex["reason_codes"])
            row_json = json.dumps(ex["row"], sort_keys=True, ensure_ascii=False)
            lines.append(f"| {ex['row_number']} | {codes} | `{row_json}` |")
    else:
        lines.append("_No quarantined rows._")

    return "\n".join(lines) + "\n"


def quarantine_file(
    input_csv: Path,
    entity: str,
    spec_path: Path,
    config_path: Path,
    output_dir: Path,
    pii_module_loader: Callable[[], Any] | None = None,
) -> QuarantineResult:
    """Split a client CSV into clean and quarantined outputs with reject reports."""
    input_csv = Path(input_csv)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    config = load_quarantine_config(Path(config_path), entity)
    salt = os.environ.get(config.pii_salt_env, "")
    if not salt:
        raise KeyError(
            f"Required environment variable '{config.pii_salt_env}' is not set."
        )

    spec = load_spec(Path(spec_path))
    columns_spec = _get_entity_columns(spec, entity)

    loader = pii_module_loader or _load_pii_module
    pii_mod = loader()
    canonical_patterns = _get_canonical_patterns(pii_mod)

    clean_rows: list[dict[str, str]] = []
    quarantined: list[QuarantinedRow] = []
    reason_counts: dict[str, int] = {}

    with input_csv.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        for idx, raw_row in enumerate(reader, start=1):
            row, wrong_col_count = _sanitize_row(raw_row, fieldnames)
            reasons = _evaluate_row(
                row=row,
                columns_spec=columns_spec,
                config=config,
                canonical_patterns=canonical_patterns,
                pii_mod=pii_mod,
                wrong_column_count=wrong_col_count,
            )
            if reasons:
                quarantined.append(
                    QuarantinedRow(row_number=idx, reason_codes=reasons, data=row)
                )
                for code in reasons:
                    reason_counts[code] = reason_counts.get(code, 0) + 1
            else:
                clean_rows.append(row)

    total_rows = len(clean_rows) + len(quarantined)
    quarantine_share = (len(quarantined) / total_rows) if total_rows > 0 else 0.0
    threshold_breached = quarantine_share > config.max_quarantine_share
    status = "FAILED_THRESHOLD" if threshold_breached else "PASSED"

    stem = input_csv.stem
    clean_path = output_dir / f"{stem}.clean.csv"
    quarantine_path = output_dir / f"{stem}.quarantine.csv"
    report_json_path = output_dir / f"{stem}.reject_report.json"
    report_md_path = output_dir / f"{stem}.reject_report.md"

    # Never leave a stale clean file behind if threshold is breached
    if threshold_breached:
        if clean_path.exists():
            clean_path.unlink()
        final_clean_path: Path | None = None
    else:
        _write_csv(clean_path, fieldnames, clean_rows)
        final_clean_path = clean_path

    quarantine_fieldnames = ["row_number", "reason_codes", *fieldnames]
    quarantine_csv_rows = [
        {
            "row_number": item.row_number,
            "reason_codes": "|".join(item.reason_codes),
            **item.data,
        }
        for item in quarantined
    ]
    _write_csv(quarantine_path, quarantine_fieldnames, quarantine_csv_rows)

    sorted_reason_counts = dict(sorted(reason_counts.items()))
    payload = {
        "file_name": input_csv.name,
        "entity": entity,
        "status": status,
        "total_rows": total_rows,
        "clean_rows": len(clean_rows),
        "quarantined_rows": len(quarantined),
        "quarantine_share": round(quarantine_share, 6),
        "max_quarantine_share": config.max_quarantine_share,
        "reason_counts": sorted_reason_counts,
        "example_rows": _build_masked_examples(
            quarantined, config.max_examples, pii_mod, salt
        ),
    }

    report_json_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    report_md_path.write_text(
        _render_markdown_report(payload),
        encoding="utf-8",
    )

    logger.info(
        "Quarantine complete for %s (%s): status=%s clean=%d quarantined=%d share=%.2f%%",
        input_csv.name,
        entity,
        status,
        len(clean_rows),
        len(quarantined),
        quarantine_share * 100,
    )

    return QuarantineResult(
        file_name=input_csv.name,
        entity=entity,
        status=status,
        total_rows=total_rows,
        clean_rows=len(clean_rows),
        quarantined_rows=len(quarantined),
        quarantine_share=round(quarantine_share, 6),
        max_quarantine_share=config.max_quarantine_share,
        reason_counts=sorted_reason_counts,
        clean_path=final_clean_path,
        quarantine_path=quarantine_path,
        report_json_path=report_json_path,
        report_md_path=report_md_path,
    )
