"""PII detection, deterministic format-preserving masking, and CLI."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import os
import re
import string
import sys
from pathlib import Path
from typing import Any

import pandas as pd

# Reuse canonical ID patterns from data-platform/seed/ids.py
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SEED_DIR = _REPO_ROOT / "seed"
if _SEED_DIR.exists() and str(_SEED_DIR) not in sys.path:
    sys.path.insert(0, str(_SEED_DIR))

from ids import SKU_RE, SUP_RE, WH_RE  # noqa: E402

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. Allowlist (runs BEFORE any detector)
# ---------------------------------------------------------------------------
PO_RE = re.compile(r"^PO-\d{4}-\d{6}$")
SHP_RE = re.compile(r"^SHP-\d{4}-\d{6}$")
PRODUCT_CODE_RE = re.compile(r"^(?:PRD|ITEM|ORD)-[A-Z0-9-]+$")

ALLOWLIST_PATTERNS: tuple[re.Pattern[str], ...] = (
    SKU_RE,
    WH_RE,
    SUP_RE,
    PO_RE,
    SHP_RE,
    PRODUCT_CODE_RE,
)


def is_allowlisted(value: str) -> bool:
    """Return True if the entire trimmed value matches a canonical ID or PO/product code."""
    text = value.strip()
    if not text:
        return True
    return any(pattern.fullmatch(text) for pattern in ALLOWLIST_PATTERNS)


# ---------------------------------------------------------------------------
# 2. Detectors
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
INDIAN_MOBILE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?|0)?([6-9]\d{9})(?!\d)")
GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]{3}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
AADHAAR_RE = re.compile(r"(?<!\d)([2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4})(?!\d)")

# Free-text person name heuristics:
# 1) Title (Mr/Ms/Mrs/Dr) + 1-3 capitalised words
# 2) Context keyword ("contact", "called", etc.) + 2-3 capitalised words
_TITLE_NAME_RE = re.compile(
    r"\b(?:Mr|Ms|Mrs|Dr)\.?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b"
)
_CONTEXT_NAME_RE = re.compile(
    r"\b(?i:contact|called|spoke\s+to|attn|manager|owner|escalate\s+to)[:\s-]+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\b"
)

# Verhoeff checksum tables for Aadhaar validation
_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def verhoeff_valid(digits: str) -> bool:
    """Validate a numeric string using the Verhoeff checksum."""
    if not digits.isdigit():
        return False
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def _is_free_text_column(col_name: str, series: pd.Series) -> bool:
    """Identify columns eligible for free-text person name detection."""
    lower = col_name.lower()
    if any(k in lower for k in ("desc", "note", "comment", "contact", "name", "text", "remark")):
        return True
    non_null = series.dropna().astype(str)
    if non_null.empty:
        return False
    return bool((non_null.str.contains(r"\s", regex=True)).mean() >= 0.3)


def detect_in_value(
    value: str,
    *,
    check_names: bool = False,
    verify_aadhaar_checksum: bool = True,
) -> list[tuple[str, str]]:
    """Return list of (kind, matched_text) found in a single cell value."""
    if is_allowlisted(value):
        return []

    findings: list[tuple[str, str]] = []
    remaining = value

    # Order matters: GSTIN embeds a PAN, so match GSTIN first and strip it
    for m in GSTIN_RE.finditer(remaining):
        findings.append(("gstin", m.group(0)))
    remaining_no_gstin = GSTIN_RE.sub(" ", remaining)

    for m in EMAIL_RE.finditer(remaining_no_gstin):
        findings.append(("email", m.group(0)))

    for m in PAN_RE.finditer(remaining_no_gstin):
        findings.append(("pan", m.group(0)))

    for m in AADHAAR_RE.finditer(remaining_no_gstin):
        raw_match = m.group(1)
        digits = re.sub(r"[\s-]", "", raw_match)
        if not verify_aadhaar_checksum or verhoeff_valid(digits):
            findings.append(("aadhaar", raw_match))

    # Remove Aadhaar matches before checking 10-digit phones to avoid overlap
    remaining_no_aadhaar = AADHAAR_RE.sub(" ", remaining_no_gstin)
    for m in INDIAN_MOBILE_RE.finditer(remaining_no_aadhaar):
        findings.append(("phone", m.group(0)))

    if check_names:
        seen_names: set[str] = set()
        for regex in (_TITLE_NAME_RE, _CONTEXT_NAME_RE):
            for m in regex.finditer(remaining_no_gstin):
                candidate = m.group(1).strip()
                if candidate not in seen_names:
                    seen_names.add(candidate)
                    findings.append(("person_name", candidate))

    return findings


# ---------------------------------------------------------------------------
# 3. Deterministic Format-Preserving Masking
# ---------------------------------------------------------------------------
def _get_salt() -> bytes:
    """Read PII_MASK_SALT strictly from os.environ (fails loudly if missing)."""
    salt = os.environ["PII_MASK_SALT"]
    if not salt:
        raise ValueError("Environment variable PII_MASK_SALT must not be empty.")
    return salt.encode("utf-8")


def _hmac_bytes(value: str, kind: str) -> bytes:
    key = _get_salt()
    msg = f"{kind}:{value}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).digest()


def _letters_from_bytes(digest: bytes, start: int, count: int) -> str:
    alphabet = string.ascii_uppercase
    return "".join(alphabet[digest[(start + i) % len(digest)] % 26] for i in range(count))


def _digits_from_bytes(digest: bytes, start: int, count: int) -> str:
    return "".join(str(digest[(start + i) % len(digest)] % 10) for i in range(count))


def _alnum_from_bytes(digest: bytes, start: int, count: int) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(alphabet[digest[(start + i) % len(digest)] % 36] for i in range(count))


def mask(value: str, kind: str) -> str:
    """Deterministically mask a PII value while preserving its format."""
    digest = _hmac_bytes(value, kind)

    if kind == "email":
        local = digest[:4].hex()
        domain = digest[4:6].hex()
        return f"{local}@masked-{domain}.example"

    if kind == "phone":
        prefix_match = re.match(r"^(\+91[\s-]?|0)", value.strip())
        prefix = prefix_match.group(1) if prefix_match else ""
        first_digit = str(6 + (digest[0] % 4))  # stays 6-9
        rest = _digits_from_bytes(digest, 1, 9)
        return f"{prefix}{first_digit}{rest}"

    if kind == "pan":
        return (
            _letters_from_bytes(digest, 0, 5)
            + _digits_from_bytes(digest, 5, 4)
            + _letters_from_bytes(digest, 9, 1)
        )

    if kind == "aadhaar":
        first_digit = str(2 + (digest[0] % 8))  # stays 2-9
        rest = _digits_from_bytes(digest, 1, 11)
        raw = f"{first_digit}{rest}"
        if "-" in value:
            return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"
        if " " in value:
            return f"{raw[:4]} {raw[4:8]} {raw[8:]}"
        return raw

    if kind == "gstin":
        state = _digits_from_bytes(digest, 0, 2)
        pan_part = (
            _letters_from_bytes(digest, 2, 5)
            + _digits_from_bytes(digest, 7, 4)
            + _letters_from_bytes(digest, 11, 1)
        )
        suffix = _alnum_from_bytes(digest, 12, 3)
        return f"{state}{pan_part}{suffix}"

    if kind == "person_name":
        return f"Person_{digest[:4].hex()}"

    raise ValueError(f"Unsupported PII kind: {kind}")


def mask_cell(value: str, *, check_names: bool = False) -> str:
    """Replace all detected PII spans inside a single cell value with masked equivalents."""
    findings = detect_in_value(value, check_names=check_names)
    if not findings:
        return value

    masked_text = value
    # Replace longest matches first to avoid partial overlap issues
    for kind, match_str in sorted(findings, key=lambda x: len(x[1]), reverse=True):
        masked_text = masked_text.replace(match_str, mask(match_str, kind))
    return masked_text


# ---------------------------------------------------------------------------
# 4. DataFrame & File Scanning + Reporting
# ---------------------------------------------------------------------------
def scan_dataframe(df: pd.DataFrame, *, include_examples: bool = True) -> dict[str, Any]:
    """Scan a DataFrame and return a report with masked examples only."""
    total_rows = len(df)
    columns_report: dict[str, list[dict[str, Any]]] = {}

    for col in df.columns:
        series = df[col]
        check_names = _is_free_text_column(col, series)
        type_counts: dict[str, int] = {}
        type_row_counts: dict[str, int] = {}
        type_examples: dict[str, list[str]] = {}

        for raw_val in series.dropna().astype(str):
            findings = detect_in_value(raw_val, check_names=check_names)
            seen_in_row: set[str] = set()
            for kind, match_str in findings:
                type_counts[kind] = type_counts.get(kind, 0) + 1
                seen_in_row.add(kind)
                if include_examples:
                    examples = type_examples.setdefault(kind, [])
                    if len(examples) < 3:
                        masked_example = mask(match_str, kind)
                        if masked_example not in examples:
                            examples.append(masked_example)
            for kind in seen_in_row:
                type_row_counts[kind] = type_row_counts.get(kind, 0) + 1

        if type_counts:
            columns_report[col] = [
                {
                    "type": kind,
                    "count": count,
                    "row_share": round(type_row_counts[kind] / total_rows, 4) if total_rows > 0 else 0.0,
                    "masked_examples": type_examples.get(kind, []),
                }
                for kind, count in sorted(type_counts.items())
            ]

    return {
        "row_count": total_rows,
        "column_count": len(df.columns),
        "columns": columns_report,
    }

def _render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# PII Scan Report",
        "",
        f"- **Rows scanned:** {report['row_count']}",
        f"- **Columns scanned:** {report['column_count']}",
        "",
        "| Column | PII Type | Count | Row Share | Masked Examples |",
        "| --- | --- | ---: | ---: | --- |",
    ]
    for col, entries in report["columns"].items():
        for entry in entries:
            examples = ", ".join(entry["masked_examples"])
            lines.append(
                f"| `{col}` | `{entry['type']}` | {entry['count']} | "
                f"{entry['row_share']:.2%} | `{examples}` |"
            )
    if not report["columns"]:
        lines.append("| *(none)* | — | 0 | 0.00% | — |")
    return "\n".join(lines) + "\n"


def scan_file(path: str | Path, out_dir: str | Path | None = None) -> dict[str, Any]:
    """Scan a CSV file for PII and optionally write JSON and Markdown reports."""
    input_path = Path(path)
    df = pd.read_csv(input_path, dtype=str, keep_default_na=True)
    report = scan_dataframe(df)
    report["source_file"] = input_path.name

    if out_dir is not None:
        out_path = Path(out_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        stem = input_path.stem
        (out_path / f"{stem}_pii_scan_report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        (out_path / f"{stem}_pii_scan_report.md").write_text(
            _render_markdown(report), encoding="utf-8"
        )
        logger.info(
            "PII scan completed for %s: %d column(s) flagged.",
            input_path.name,
            len(report["columns"]),
        )

    return report


def mask_file(path: str | Path, out_file: str | Path) -> Path:
    """Mask PII in a CSV file and write to a new file. Refuses to overwrite input."""
    input_path = Path(path).resolve()
    output_path = Path(out_file).resolve()

    if input_path == output_path:
        raise ValueError("Refusing to overwrite input file: --out must differ from input path.")

    # Fail fast if salt is missing before touching disk
    _get_salt()

    df = pd.read_csv(input_path, dtype=str, keep_default_na=True)
    masked_df = df.copy()

    for col in masked_df.columns:
        check_names = _is_free_text_column(col, masked_df[col])
        masked_df[col] = masked_df[col].apply(
            lambda v: mask_cell(v, check_names=check_names) if pd.notna(v) else v
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    masked_df.to_csv(output_path, index=False)
    logger.info("Masked dataset written to %s.", output_path.name)
    return output_path


# ---------------------------------------------------------------------------
# 5. CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PII scanner and deterministic masker.")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_cmd = sub.add_parser("scan", help="Scan a CSV file and write JSON/Markdown reports.")
    scan_cmd.add_argument("file", help="Path to input CSV file.")
    scan_cmd.add_argument("--out", required=True, help="Directory to write report files.")

    mask_cmd = sub.add_parser("mask", help="Write a masked copy of a CSV file.")
    mask_cmd.add_argument("file", help="Path to input CSV file.")
    mask_cmd.add_argument("--out", required=True, help="Path to output masked CSV file.")

    args = parser.parse_args(argv)

    if args.command == "scan":
        scan_file(args.file, out_dir=args.out)
    elif args.command == "mask":
        mask_file(args.file, out_file=args.out)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())