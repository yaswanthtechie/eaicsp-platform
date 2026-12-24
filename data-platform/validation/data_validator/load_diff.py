from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, Field

Severity = Literal["info", "warn", "fail"]


class ThresholdPair(BaseModel):
    warn: float = Field(ge=0.0)
    fail: float = Field(ge=0.0)


class NumericDiffConfig(BaseModel):
    mean_shift_pct: ThresholdPair = ThresholdPair(warn=10.0, fail=25.0)
    p95_shift_pct: ThresholdPair = ThresholdPair(warn=15.0, fail=30.0)
    out_of_range_margin_pct: float = Field(default=10.0, ge=0.0)
    out_of_range_severity: Severity = "fail"


class TextCodeDiffConfig(BaseModel):
    new_value_severity: Severity = "warn"
    disappeared_value_severity: Severity = "info"


class LoadDiffConfig(BaseModel):
    row_count_change_pct: ThresholdPair = ThresholdPair(warn=10.0, fail=25.0)
    null_rate_change_pct: ThresholdPair = ThresholdPair(warn=5.0, fail=15.0)
    numeric: NumericDiffConfig = NumericDiffConfig()
    text_codes: TextCodeDiffConfig = TextCodeDiffConfig()

    @classmethod
    def from_yaml(cls, path: str | Path) -> "LoadDiffConfig":
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        section = raw.get("load_diff", raw)
        return cls.model_validate(section)


class CheckResult(BaseModel):
    check_name: str
    column: str | None = None
    severity: Severity
    passed: bool
    previous_value: Any = None
    current_value: Any = None
    delta: float | None = None
    threshold: float | None = None
    message: str


class FileDiffReport(BaseModel):
    file_name: str
    current_path: str
    previous_path: str | None
    is_first_load: bool
    status: Literal["PASS", "FAIL"]
    counts: dict[str, int]
    checks: list[CheckResult]

    def to_json(self, indent: int = 2) -> str:
        return self.model_dump_json(indent=indent)

    def to_markdown(self) -> str:
        lines = [
            f"# Load Diff Report: `{self.file_name}`",
            "",
            f"- **Status:** `{self.status}`",
            f"- **First Load:** `{self.is_first_load}`",
            f"- **Current:** `{self.current_path}`",
            f"- **Previous:** `{self.previous_path or 'None'}`",
            f"- **Summary:** {self.counts['fail']} fail | {self.counts['warn']} warn | {self.counts['info']} info",
            "",
        ]

        if not self.checks:
            lines.append("No anomalies or changes detected.")
            return "\n".join(lines)

        lines.extend(
            [
                "| Severity | Check | Column | Previous | Current | Details |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for c in self.checks:
            col = c.column or "-"
            prev = "-" if c.previous_value is None else str(c.previous_value)
            curr = "-" if c.current_value is None else str(c.current_value)
            lines.append(
                f"| **{c.severity.upper()}** | `{c.check_name}` | `{col}` | {prev} | {curr} | {c.message} |"
            )
        return "\n".join(lines)


def load_spec(spec_path: str | Path) -> dict[str, Any]:
    """Load a read-only spec.yaml file."""
    with open(spec_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def get_spec_columns(
    spec: dict[str, Any], file_key: str | None = None
) -> dict[str, Any] | list[Any]:
    """Extract column definitions for a file_key from spec.yaml."""
    candidates = [file_key, f"{file_key}.csv"] if file_key else []
    for section_name in ("files", "entities"):
        section = spec.get(section_name)
        if isinstance(section, dict):
            for key in candidates:
                if key in section:
                    return (section[key] or {}).get("columns", {})
    return spec.get("columns", {})



def _extract_column_types(
    spec_path: str | Path | None, df: pd.DataFrame, file_key: str | None = None
) -> tuple[list[str], list[str]]:
    """
    Determine numeric and text/code columns from spec.yaml (read-only).
    Falls back to DataFrame dtypes if spec_path is not provided or uses an alternate schema layout.
    """
    numeric_cols: list[str] = []
    text_cols: list[str] = []

    if spec_path and Path(spec_path).exists():
        spec = load_spec(spec_path)
        columns_spec = get_spec_columns(spec, file_key=file_key)

        if isinstance(columns_spec, dict):
            for col_name, col_meta in columns_spec.items():
                if col_name not in df.columns:
                    continue
                col_type = str(
                    col_meta.get("type", "") if isinstance(col_meta, dict) else col_meta
                ).lower()
                if col_type in {"int", "integer", "float", "double", "decimal", "number", "numeric"}:
                    numeric_cols.append(col_name)
                elif col_type in {"str", "string", "text", "code", "category", "categorical"}:
                    text_cols.append(col_name)
        elif isinstance(columns_spec, list):
            for col_meta in columns_spec:
                if not isinstance(col_meta, dict):
                    continue
                col_name = col_meta.get("name")
                if not col_name or col_name not in df.columns:
                    continue
                col_type = str(col_meta.get("type", "")).lower()
                if col_type in {"int", "integer", "float", "double", "decimal", "number", "numeric"}:
                    numeric_cols.append(col_name)
                elif col_type in {"str", "string", "text", "code", "category", "categorical"}:
                    text_cols.append(col_name)

    # Fallback to pandas dtypes if spec yielded nothing
    if not numeric_cols and not text_cols:
        for col in df.columns:
            if pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col]):
                numeric_cols.append(col)
            else:
                text_cols.append(col)

    return numeric_cols, text_cols


def _pct_change(prev: float, curr: float) -> float:
    if prev == 0:
        return 0.0 if curr == 0 else 100.0
    return abs((curr - prev) / prev) * 100.0


def _evaluate_threshold(delta: float, thresholds: ThresholdPair) -> tuple[Severity | None, float | None]:
    if delta >= thresholds.fail:
        return "fail", thresholds.fail
    if delta >= thresholds.warn:
        return "warn", thresholds.warn
    return None, None


class LoadDiffer:
    def __init__(self, config: LoadDiffConfig, spec_path: str | Path | None = None) -> None:
        self.config = config
        self.spec_path = Path(spec_path) if spec_path else None

    def compare_files(
        self,
        current_path: str | Path,
        previous_path: str | Path | None = None,
    ) -> FileDiffReport:
        curr_p = Path(current_path)
        curr_df = pd.read_csv(curr_p)

        if previous_path is None:
            return self._first_load_report(curr_p, curr_df, previous_path)
        if not Path(previous_path).is_file():
            raise FileNotFoundError(f"Previous load not found: {previous_path}")

        prev_p = Path(previous_path)
        prev_df = pd.read_csv(prev_p)

        checks: list[CheckResult] = []
        numeric_cols, text_cols = _extract_column_types(self.spec_path, curr_df, file_key=curr_p.stem)

        # 1. Row count change %
        prev_rows, curr_rows = len(prev_df), len(curr_df)
        row_delta = _pct_change(float(prev_rows), float(curr_rows))
        sev, thresh = _evaluate_threshold(row_delta, self.config.row_count_change_pct)
        if sev:
            checks.append(
                CheckResult(
                    check_name="row_count_change_pct",
                    severity=sev,
                    passed=(sev != "fail"),
                    previous_value=prev_rows,
                    current_value=curr_rows,
                    delta=round(row_delta, 2),
                    threshold=thresh,
                    message=f"Row count changed by {row_delta:.2f}% ({prev_rows} -> {curr_rows}).",
                )
            )

        # 2. Null rate change per column
        shared_cols = [c for c in curr_df.columns if c in prev_df.columns]
        for col in shared_cols:
            prev_null = float(prev_df[col].isna().mean()) * 100.0 if prev_rows > 0 else 0.0
            curr_null = float(curr_df[col].isna().mean()) * 100.0 if curr_rows > 0 else 0.0
            null_delta = abs(curr_null - prev_null)
            sev, thresh = _evaluate_threshold(null_delta, self.config.null_rate_change_pct)
            if sev:
                checks.append(
                    CheckResult(
                        check_name="null_rate_change_pct",
                        column=col,
                        severity=sev,
                        passed=(sev != "fail"),
                        previous_value=round(prev_null, 2),
                        current_value=round(curr_null, 2),
                        delta=round(null_delta, 2),
                        threshold=thresh,
                        message=f"Null rate shifted by {null_delta:.2f}pp ({prev_null:.2f}% -> {curr_null:.2f}%).",
                    )
                )

        # 3. Numeric columns: mean shift, p95 shift, out-of-range margin
        for col in numeric_cols:
            if col not in prev_df.columns:
                continue
            if pd.api.types.is_bool_dtype(prev_df[col]) or pd.api.types.is_bool_dtype(curr_df[col]):
                continue
            prev_s = pd.to_numeric(prev_df[col], errors="coerce").dropna()
            curr_s = pd.to_numeric(curr_df[col], errors="coerce").dropna()
            if prev_s.empty or curr_s.empty:
                continue

            # Mean shift
            prev_mean, curr_mean = float(prev_s.mean()), float(curr_s.mean())
            mean_delta = _pct_change(prev_mean, curr_mean)
            sev, thresh = _evaluate_threshold(mean_delta, self.config.numeric.mean_shift_pct)
            if sev:
                checks.append(
                    CheckResult(
                        check_name="numeric_mean_shift_pct",
                        column=col,
                        severity=sev,
                        passed=(sev != "fail"),
                        previous_value=round(prev_mean, 4),
                        current_value=round(curr_mean, 4),
                        delta=round(mean_delta, 2),
                        threshold=thresh,
                        message=f"Mean shifted by {mean_delta:.2f}% ({prev_mean:.4f} -> {curr_mean:.4f}).",
                    )
                )

            # P95 shift
            prev_p95 = float(np.percentile(prev_s, 95))
            curr_p95 = float(np.percentile(curr_s, 95))
            p95_delta = _pct_change(prev_p95, curr_p95)
            sev, thresh = _evaluate_threshold(p95_delta, self.config.numeric.p95_shift_pct)
            if sev:
                checks.append(
                    CheckResult(
                        check_name="numeric_p95_shift_pct",
                        column=col,
                        severity=sev,
                        passed=(sev != "fail"),
                        previous_value=round(prev_p95, 4),
                        current_value=round(curr_p95, 4),
                        delta=round(p95_delta, 2),
                        threshold=thresh,
                        message=f"P95 shifted by {p95_delta:.2f}% ({prev_p95:.4f} -> {curr_p95:.4f}).",
                    )
                )

            # Out-of-range beyond previous [min, max] by > X%
            prev_min, prev_max = float(prev_s.min()), float(prev_s.max())
            span = prev_max - prev_min
            margin = (self.config.numeric.out_of_range_margin_pct / 100.0) * (
                span if span > 0 else abs(prev_max)
            )
            if margin == 0:
                margin = 1e-9  # constant 0 column: allow float noise, still flag real changes
            lower_bound = prev_min - margin
            upper_bound = prev_max + margin
            outliers = curr_s[(curr_s < lower_bound) | (curr_s > upper_bound)]
            if not outliers.empty:
                sev_oor = self.config.numeric.out_of_range_severity
                checks.append(
                    CheckResult(
                        check_name="numeric_out_of_range",
                        column=col,
                        severity=sev_oor,
                        passed=(sev_oor != "fail"),
                        previous_value=f"[{prev_min:.4f}, {prev_max:.4f}]",
                        current_value=f"[{float(curr_s.min()):.4f}, {float(curr_s.max()):.4f}]",
                        delta=float(len(outliers)),
                        threshold=self.config.numeric.out_of_range_margin_pct,
                        message=(
                            f"{len(outliers)} value(s) outside previous range "
                            f"[{prev_min:.4f}, {prev_max:.4f}] by more than "
                            f"{self.config.numeric.out_of_range_margin_pct}%."
                        ),
                    )
                )

        # 4. Text code columns: new & disappeared values
        for col in text_cols:
            if col not in prev_df.columns:
                continue
            prev_vals = set(prev_df[col].dropna().astype(str).unique())
            curr_vals = set(curr_df[col].dropna().astype(str).unique())

            new_vals = sorted(curr_vals - prev_vals)
            if new_vals:
                sev_new = self.config.text_codes.new_value_severity
                checks.append(
                    CheckResult(
                        check_name="text_code_new_values",
                        column=col,
                        severity=sev_new,
                        passed=(sev_new != "fail"),
                        previous_value=len(prev_vals),
                        current_value=new_vals[:10],
                        delta=float(len(new_vals)),
                        message=f"Found {len(new_vals)} new value(s): {', '.join(new_vals[:5])}.",
                    )
                )

            disappeared_vals = sorted(prev_vals - curr_vals)
            if disappeared_vals:
                sev_gone = self.config.text_codes.disappeared_value_severity
                checks.append(
                    CheckResult(
                        check_name="text_code_disappeared_values",
                        column=col,
                        severity=sev_gone,
                        passed=(sev_gone != "fail"),
                        previous_value=disappeared_vals[:10],
                        current_value=len(curr_vals),
                        delta=float(len(disappeared_vals)),
                        message=f"{len(disappeared_vals)} value(s) disappeared: {', '.join(disappeared_vals[:5])}.",
                    )
                )

        return self._build_report(curr_p, str(prev_p), is_first_load=False, checks=checks)

    def _first_load_report(
        self, curr_p: Path, curr_df: pd.DataFrame, previous_path: str | Path | None
    ) -> FileDiffReport:
        checks = [
            CheckResult(
                check_name="first_load_baseline",
                severity="info",
                passed=True,
                previous_value=None,
                current_value=len(curr_df),
                message="No previous load found; baseline recorded with no failures.",
            )
        ]
        return self._build_report(
            curr_p,
            str(previous_path) if previous_path else None,
            is_first_load=True,
            checks=checks,
        )

    @staticmethod
    def _build_report(
        curr_p: Path,
        prev_str: str | None,
        is_first_load: bool,
        checks: list[CheckResult],
    ) -> FileDiffReport:
        counts = {
            "fail": sum(1 for c in checks if c.severity == "fail"),
            "warn": sum(1 for c in checks if c.severity == "warn"),
            "info": sum(1 for c in checks if c.severity == "info"),
        }
        return FileDiffReport(
            file_name=curr_p.name,
            current_path=str(curr_p),
            previous_path=prev_str,
            is_first_load=is_first_load,
            status="FAIL" if counts["fail"] > 0 else "PASS",
            counts=counts,
            checks=checks,
        )