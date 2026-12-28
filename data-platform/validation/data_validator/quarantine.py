"""Row-level clean/quarantine splitter with deterministic reports and PII masking."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
import importlib.util
import json
import logging
import math
import os
from pathlib import Path
import re
from typing import Any, Callable, Mapping

import yaml

from data_validator.client_ingest import _parse_allowed_values
from data_validator.load_diff import get_spec_columns, load_spec

logger = logging.getLogger(__name__)

# Standard reason codes
REASON_NON_CANONICAL_ID = "non_canonical_id"
REASON_MISSING_REQUIRED = "missing_required"
REASON_INVALID_TYPE_OR_DATE = "invalid_type_or_date"
REASON_OUT_OF_RANGE = "out_of_range"
REASON_UNMASKED_PII = "unmasked_pii"
REASON_WRONG_COLUMN_COUNT = "wrong_column_count"

_PROFILING_PII_FILE = (
    Path(__file__).resolve().parents[2] / "profiling" / "src" / "pii.py"
)
_BOOL_VALUES = {"true", "false", "1", "0", "yes", "no"}
# Same text formats the loader's validate() checks
_TEXT_FORMATS = (
    ("email", re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")),
    ("10 digits", re.compile(r"\d{10}")),
    ("6 digits", re.compile(r"\d{6}")),
)
_REDACTED = "[REDACTED]"

def _load_pii_module() -> Any:
    """Import data-platform/profiling/src/pii.py without polluting sys.path."""
    spec = importlib.util.spec_from_file_location("_eaicsp_pii", _PROFILING_PII_FILE)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load pii.py from {_PROFILING_PII_FILE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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


def _has_pii(value: str, pii_mod: Any, *, check_names: bool = False) -> bool:
    """Check a single cell for unmasked PII using pii.py's detect_in_value."""
    if not value:
        return False
    return bool(pii_mod.detect_in_value(value, check_names=check_names))


def _mask_cell(
    value: str, pii_mod: Any, salt: str, *, check_names: bool = False
) -> str:
    """Mask PII in a cell using pii.py's deterministic HMAC-SHA256 mask_cell."""
    if not value:
        return value
    prev_salt = os.environ.get("PII_MASK_SALT")
    os.environ["PII_MASK_SALT"] = salt
    try:
        return str(pii_mod.mask_cell(value, check_names=check_names))
    finally:
        if prev_salt is None:
            os.environ.pop("PII_MASK_SALT", None)
        else:
            os.environ["PII_MASK_SALT"] = prev_salt


@dataclass(frozen=True)
class QuarantineConfig:
    """Resolved quarantine settings for a single entity run."""

    max_quarantine_share: float = 0.10
    max_examples: int = 10
    date_formats: tuple[str, ...] = ("%Y-%m-%d",)
    pii_salt_env: str = "PII_MASK_SALT"
    canonical_id_columns: dict[str, str] = field(default_factory=dict)
    pii_allowed_columns: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"contact_email", "email", "phone", "contact_phone"}
        )
    )
    free_text_columns: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"description", "notes", "comments", "incident_description", "remarks"}
        )
    )
    code_patterns: dict[str, re.Pattern[str]] = field(default_factory=dict)


@dataclass(frozen=True)
class QuarantinedRow:
    """Single quarantined row with its 1-based data row number and sorted reasons."""

    row_number: int
    reason_codes: tuple[str, ...]
    data: dict[str, str]
    extra_values: tuple[str, ...] = ()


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


def _load_code_patterns(
    config_path: Path, rules_rel_path: str | None
) -> dict[str, re.Pattern[str]]:
    """Reuse code_patterns from client_ingest_rules.yaml."""
    if not rules_rel_path:
        return {}
    rules_path = Path(rules_rel_path)
    if not rules_path.is_absolute():
        rules_path = config_path.parent / rules_path
    if not rules_path.is_file():
        raise FileNotFoundError(f"client_ingest_rules_path not found: {rules_path}")
    raw_rules = yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}
    patterns = raw_rules.get("code_patterns") or {}
    return {
        str(fmt): re.compile(str(regex))
        for fmt, regex in patterns.items()
        if regex
    }


def load_quarantine_config(
    config_path: Path, entity: str
) -> QuarantineConfig:
    """Load quarantine.yaml, validate thresholds, and merge entity overrides."""
    config_path = Path(config_path)
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    defaults = raw.get("defaults", {})
    entity_overrides = (raw.get("entities") or {}).get(entity, {})
    merged = {**defaults, **entity_overrides}

    max_share = float(merged.get("max_quarantine_share", 0.10))
    if not (0.0 <= max_share <= 1.0):
        raise ValueError(
            f"max_quarantine_share must be between 0.0 and 1.0, got {max_share}"
        )

    pii_allowed = raw.get(
        "pii_allowed_columns",
        ["contact_email", "email", "phone", "contact_phone"],
    )
    free_text = raw.get(
        "free_text_columns",
        ["description", "notes", "comments", "incident_description", "remarks"],
    )
    code_patterns = _load_code_patterns(
        config_path, merged.get("client_ingest_rules_path", "client_ingest_rules.yaml")
    )

    return QuarantineConfig(
        max_quarantine_share=max_share,
        max_examples=int(merged.get("max_examples", 10)),
        date_formats=tuple(merged.get("date_formats", ("%Y-%m-%d",))),
        pii_salt_env=str(merged.get("pii_salt_env", "PII_MASK_SALT")),
        canonical_id_columns=dict(raw.get("canonical_id_columns", {})),
        pii_allowed_columns=frozenset(str(c) for c in pii_allowed),
        free_text_columns=frozenset(str(c) for c in free_text),
        code_patterns=code_patterns,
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
    """Parse finite int/float values; return None if unparseable or non-finite."""
    try:
        if col_type in {"int", "integer"}:
            return int(value)
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except ValueError:
        return None


def _parse_date(value: str, formats: tuple[str, ...]) -> bool:
    """Return True if value matches any configured date format exactly."""
    for fmt in formats:
        try:
            datetime.strptime(value, fmt)
            return True
        except ValueError:
            continue
    return False


def _extract_allowed_values(col_rule: Mapping[str, Any]) -> set[str] | None:
    """Extract allowed enum values from spec.yaml (values/allowed_values or pipe format)."""
    for key in ("values", "allowed_values", "enum"):
        vals = col_rule.get(key)
        if isinstance(vals, list) and vals:
            return {str(v).strip().casefold() for v in vals}
        parsed = _parse_allowed_values(
            str(col_rule.get("type", "string")).lower(), str(col_rule.get("format", ""))
        )
        return {v.casefold() for v in parsed} if parsed else None

def _matches_text_format(value: str, spec_fmt: str) -> bool:
    """Check email, phone and pincode formats the same way the loader does."""
    fmt = spec_fmt.lower()
    return all(p.fullmatch(value) for marker, p in _TEXT_FORMATS if marker in fmt)

def _too_many_decimals(value: str, spec_fmt: str) -> bool:
    """True if the spec allows 2 decimal places and the value has more."""
    return "2 decimal" in spec_fmt.lower() and Decimal(value).as_tuple().exponent < -2

def _check_code_formats(
        columns_spec: Mapping[str, Mapping[str, Any]], config: QuarantineConfig
) -> None:
    """Fail loudly if a code format in the spec has no pattern to check it with."""
    unknown = sorted(
        fmt
        for fmt in {str(r.get("format", "")).strip() for r in columns_spec.values()}
        if "#" in fmt and fmt not in config.code_patterns
    )
    if unknown:
        raise ValueError(f"No code_patterns entry for spec format(s): {', '.join(unknown)}")


def _check_numeric_bounds(
    col_name: str,
    parsed: float | int,
    col_rule: Mapping[str, Any],
) -> bool:
    """Return True if parsed value is within allowed spec bounds."""
    fmt = str(col_rule.get("format", "")).strip().lower()
    min_val = col_rule.get("min")
    max_val = col_rule.get("max")

    # Infer bounds from spec.yaml format conventions and known rate/price columns
    if min_val is None:
        if "positive" in fmt and "non-negative" not in fmt:
            if parsed <= 0:
                return False
        elif "non-negative" in fmt or col_name in {"unit_price", "sales_amount", "unit_cost"}:
            min_val = 0
        elif "0 to 1" in fmt or "0-1" in fmt or "0..1" in fmt or col_name.endswith("_rate"):
            min_val = 0.0
            if max_val is None:
                max_val = 1.0

    if min_val is not None and parsed < min_val:
        return False
    if max_val is not None and parsed > max_val:
        return False
    return True


def _sanitize_row(
    raw_row: Mapping[str | None, Any], fieldnames: list[str]
) -> tuple[dict[str, str], tuple[str, ...], bool]:
    """
    Detect extra/missing columns from csv.DictReader and return a DictWriter-safe dict
    plus preserved extra values.
    """
    raw_extra = raw_row.get(None)
    extra_values = (
        tuple(str(v) for v in raw_extra)
        if isinstance(raw_extra, list)
        else ()
    )
    has_missing = any(raw_row.get(col) is None for col in fieldnames)
    clean_dict = {
        col: ("" if raw_row.get(col) is None else str(raw_row.get(col)))
        for col in fieldnames
    }
    return clean_dict, extra_values, (bool(extra_values) or has_missing)


def _evaluate_row(
    row: Mapping[str, str],
    columns_spec: Mapping[str, Mapping[str, Any]],
    config: QuarantineConfig,
    canonical_patterns: Mapping[str, re.Pattern[str]],
    pii_mod: Any,
    wrong_column_count: bool = False,
    extra_values: tuple[str, ...] = (),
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

        # A line break inside a value usually means a stray quote swallowed other rows
        if col_name not in config.free_text_columns and re.search(r"[\r\n]", raw_val):
            reasons.add(REASON_INVALID_TYPE_OR_DATE)

        # 2. Canonical ID check (only for canonical ID columns)
        id_kind = col_rule.get("canonical_id") or config.canonical_id_columns.get(col_name)
        if id_kind and id_kind in canonical_patterns:
            if not canonical_patterns[id_kind].fullmatch(raw_val):
                reasons.add(REASON_NON_CANONICAL_ID)

        # 2b. Client-format code check from client_ingest_rules.yaml code_patterns
        spec_fmt = str(col_rule.get("format", "")).strip()
        if spec_fmt in config.code_patterns:
            if not config.code_patterns[spec_fmt].fullmatch(raw_val):
                reasons.add(REASON_NON_CANONICAL_ID)

        # 3. Type, boolean, date, enum, and numeric range checks
        col_type = str(col_rule.get("type", "string")).lower()
        if col_type in {"int", "integer", "float", "number", "decimal"}:
            parsed = _parse_numeric(raw_val, col_type)
            if parsed is None:
                reasons.add(REASON_INVALID_TYPE_OR_DATE)
            else:
                if _too_many_decimals(raw_val, spec_fmt):
                    reasons.add(REASON_INVALID_TYPE_OR_DATE)
                if not _check_numeric_bounds(col_name, parsed, col_rule):
                    reasons.add(REASON_OUT_OF_RANGE)
        elif col_type in {"bool", "boolean"}:
            if raw_val.lower() not in _BOOL_VALUES:
                reasons.add(REASON_INVALID_TYPE_OR_DATE)
        elif col_type in {"date", "datetime"}:
            if not _parse_date(raw_val, config.date_formats):
                reasons.add(REASON_INVALID_TYPE_OR_DATE)
        else:
            allowed = _extract_allowed_values(col_rule)
            if allowed is not None and raw_val.casefold() not in allowed:
                reasons.add(REASON_OUT_OF_RANGE)
            if not _matches_text_format(raw_val, spec_fmt):
                reasons.add(REASON_INVALID_TYPE_OR_DATE)

        # 4. Unmasked personal data (skip columns where spec expects PII, e.g. supplier_master)
        if col_name not in config.pii_allowed_columns:
            check_names = col_name in config.free_text_columns
            if _has_pii(raw_val, pii_mod, check_names=check_names):
                reasons.add(REASON_UNMASKED_PII)

    # Scan extra named columns and overflow extra_values for unmasked PII
    for col_name, val in row.items():
        if col_name not in columns_spec and col_name not in config.pii_allowed_columns:
            if _has_pii((val or "").strip(), pii_mod, check_names=True):
                reasons.add(REASON_UNMASKED_PII)

    for extra_val in extra_values:
        if _has_pii(extra_val.strip(), pii_mod, check_names=True):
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


def _escape_md_cell(text: str) -> str:
    """Escape pipes and backticks so values cannot break Markdown tables."""
    return text.replace("|", "\\|").replace("`", "'")


def _build_masked_examples(
    quarantined: list[QuarantinedRow],
    max_examples: int,
    pii_mod: Any,
    salt: str,
    config: QuarantineConfig,
    spec_columns: frozenset[str],
) -> list[dict[str, Any]]:
    """Build masked example rows for JSON/Markdown reports (including PII-allowed & extra cols)."""

    def mask_for_report(col: str, value: str) -> str:
        # Known personal data columns: hide the whole value, even if it is badly formatted
        if col in config.pii_allowed_columns:
            return _REDACTED if value.strip() else value
        # Same name check as _evaluate_row: free text and columns outside the spec
        check_names = col in config.free_text_columns or col not in spec_columns
        return _mask_cell(value, pii_mod, salt, check_names=check_names)

    examples: list[dict[str, Any]] = []
    for item in quarantined[:max_examples]:
        masked_row = {k: mask_for_report(k, v) for k, v in item.data.items()}
        if item.extra_values:
            masked_row["extra_values"] = " | ".join(
                _mask_cell(v, pii_mod, salt, check_names=True)
                for v in item.extra_values
            )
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
            row_json = _escape_md_cell(
                json.dumps(ex["row"], sort_keys=True, ensure_ascii=False)
            )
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

    stem = input_csv.stem
    clean_path = output_dir / f"{stem}.clean.csv"
    quarantine_path = output_dir / f"{stem}.quarantine.csv"
    report_json_path = output_dir / f"{stem}.reject_report.json"
    report_md_path = output_dir / f"{stem}.reject_report.md"

    # Remove stale outputs at the start of the run so crashes never leave old clean files
    for stale in (clean_path, quarantine_path, report_json_path, report_md_path):
        if stale.exists():
            stale.unlink()

    config = load_quarantine_config(Path(config_path), entity)
    salt = os.environ.get(config.pii_salt_env, "")
    if not salt:
        raise KeyError(
            f"Required environment variable '{config.pii_salt_env}' is not set."
        )

    spec = load_spec(Path(spec_path))
    columns_spec = _get_entity_columns(spec, entity)
    _check_code_formats(columns_spec, config)

    loader = pii_module_loader or _load_pii_module
    pii_mod = loader()
    canonical_patterns = _get_canonical_patterns(pii_mod)

    clean_rows: list[dict[str, str]] = []
    quarantined: list[QuarantinedRow] = []
    reason_counts: dict[str, int] = {}

    # utf-8-sig strips Excel UTF-8 BOM automatically
    with input_csv.open("r", encoding="utf-8-sig", newline="") as handle:
        # strict=True: an unclosed quote raises csv.Error instead of swallowing the rows after it
        reader = csv.DictReader(handle, strict=True)
        fieldnames = list(reader.fieldnames or [])
        if not fieldnames:
            raise ValueError(f"Input file '{input_csv.name}' is empty or missing a header.")

        required_cols = [
            col for col, rule in columns_spec.items() if rule.get("required", False)
        ]
        missing_headers = [col for col in required_cols if col not in fieldnames]
        if missing_headers:
            raise ValueError(
                f"Input file '{input_csv.name}' is missing required header column(s): "
                f"{', '.join(missing_headers)}"
            )

        for idx, raw_row in enumerate(reader, start=1):
            row, extra_vals, wrong_col_count = _sanitize_row(raw_row, fieldnames)
            reasons = _evaluate_row(
                row=row,
                columns_spec=columns_spec,
                config=config,
                canonical_patterns=canonical_patterns,
                pii_mod=pii_mod,
                wrong_column_count=wrong_col_count,
                extra_values=extra_vals,
            )
            if reasons:
                quarantined.append(
                    QuarantinedRow(
                        row_number=idx,
                        reason_codes=reasons,
                        data=row,
                        extra_values=extra_vals,
                    )
                )
                for code in reasons:
                    reason_counts[code] = reason_counts.get(code, 0) + 1
            else:
                clean_rows.append(row)

    total_rows = len(clean_rows) + len(quarantined)
    quarantine_share = (len(quarantined) / total_rows) if total_rows > 0 else 0.0
    threshold_breached = quarantine_share > config.max_quarantine_share
    status = "FAILED_THRESHOLD" if threshold_breached else "PASSED"

    if threshold_breached:
        final_clean_path: Path | None = None
    else:
        _write_csv(clean_path, fieldnames, clean_rows)
        final_clean_path = clean_path

    has_any_extra = any(item.extra_values for item in quarantined)
    base_fields = [f for f in fieldnames if f not in {"row_number", "reason_codes"}]
    quarantine_fieldnames = ["row_number", "reason_codes", *base_fields]
    if has_any_extra and "extra_values" not in quarantine_fieldnames:
        quarantine_fieldnames.append("extra_values")

    quarantine_csv_rows = []
    for item in quarantined:
        row_out = {
            **{k: v for k, v in item.data.items() if k in base_fields},
            "row_number": item.row_number,
            "reason_codes": "|".join(item.reason_codes),
        }
        if has_any_extra:
            row_out["extra_values"] = " | ".join(item.extra_values)
        quarantine_csv_rows.append(row_out)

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
            quarantined,
            config.max_examples,
            pii_mod,
            salt,
            config,
            frozenset(columns_spec),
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
