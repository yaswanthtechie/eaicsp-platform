from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

import pandas as pd
import yaml
from pydantic import BaseModel, Field

from data_validator.registry import DEFAULT_RULES_DIR, discover_rules
from data_validator.validator import ConfigRule, DataValidator, resolve_env_path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "configs" / "client_ingest_rules.yaml"

# Matches load_client_data.py ORDER (masters first, then transactional files)
FILE_ORDER: List[str] = [
    "product_master",
    "warehouse_master",
    "supplier_master",
    "carriers",
    "purchase_order_history",
    "sales_history",
    "inventory_snapshot",
    "supplier_lead_times",
    "supplier_incidents",
    "shipment_history",
]


class ClientIngestReport(BaseModel):
    passed: bool
    findings: List[Dict[str, Any]] = Field(default_factory=list)
    # client warehouse_code -> IATA code, e.g. {"MUM-01": "BOM"}
    warehouse_iata: Dict[str, str] = Field(default_factory=dict)


def _make_finding(
    file: str,
    row: Optional[int],
    column: Optional[str],
    value: Any,
    rule: str,
    message: str,
) -> Dict[str, Any]:
    return {
        "file": file,
        "row": row,
        "column": column,
        "value": None if pd.isna(value) else value,
        "rule": rule,
        "message": message,
    }


def _parse_allowed_values(col_type: str, fmt: str) -> Optional[List[str]]:
    if col_type == "boolean" or fmt.strip().lower() == "true/false":
        return ["true", "false"]
    if "|" in fmt:
        return [part.strip() for part in fmt.split("|") if part.strip()]
    if "/" in fmt and " " not in fmt.strip():
        return [part.strip() for part in fmt.split("/") if part.strip()]
    return None


def _build_rules_for_file(
    file_name: str,
    columns_spec: Dict[str, Dict[str, Any]],
    config: Dict[str, Any],
    findings: List[Dict[str, Any]],
) -> List[ConfigRule]:
    code_patterns: Dict[str, str] = config.get("code_patterns", {})
    rules: List[ConfigRule] = []

    for col_name, col_def in columns_spec.items():
        col_type = str(col_def.get("type", "string")).lower()
        required = bool(col_def.get("required", False))
        fmt = str(col_def.get("format", "") or "").strip()

        if required:
            rules.append(ConfigRule(
                name=f"{col_name}_not_null",
                field=col_name,
                type="not_null",
                severity="ERROR",
            ))

        # Configurable code patterns (any format containing '#')
        if "#" in fmt:
            if fmt not in code_patterns:
                findings.append(_make_finding(
                    file=file_name,
                    row=None,
                    column=col_name,
                    value=fmt,
                    rule="unknown_code_format",
                    message=f"Spec format '{fmt}' is not defined in code_patterns.",
                ))
            else:
                rules.append(ConfigRule(
                    name=f"{col_name}_code_pattern",
                    field=col_name,
                    type="regex",
                    pattern=code_patterns[fmt],
                    severity="ERROR",
                ))

        # Numeric range checks
        fmt_lower = fmt.lower()
        if col_type in ("integer", "decimal"):
            if "non-negative" in fmt_lower:
                rules.append(ConfigRule(
                    name=f"{col_name}_non_negative",
                    field=col_name,
                    type="range",
                    min=0,
                    severity="ERROR",
                ))
            elif "positive" in fmt_lower:
                min_val = 1 if col_type == "integer" else 0.000001
                rules.append(ConfigRule(
                    name=f"{col_name}_positive",
                    field=col_name,
                    type="range",
                    min=min_val,
                    severity="ERROR",
                ))
            elif "0 to 1" in fmt_lower:
                rules.append(ConfigRule(
                    name=f"{col_name}_unit_interval",
                    field=col_name,
                    type="range",
                    min=0.0,
                    max=1.0,
                    severity="ERROR",
                ))

        # Allowed-value checks (booleans, slash-lists, pipe-lists)
        allowed = _parse_allowed_values(col_type, fmt)
        if allowed:
            rules.append(ConfigRule(
                name=f"{col_name}_allowed_values",
                field=col_name,
                type="custom",
                function="check_allowed_values",
                allowed=allowed,
                case_insensitive=True,
                severity="ERROR",
            ))

    # Conditional rules from config for this file
    for idx, cond in enumerate(config.get("conditional_rules", [])):
        if cond.get("file") != file_name:
            continue
        when = cond["when"]
        when_field = when["field"]
        when_values = when["in"]

        if "require" in cond:
            target = cond["require"]
            rules.append(ConfigRule(
                name=f"conditional_require_{target}_{idx}",
                field=target,
                type="custom",
                function="check_conditional_required",
                when_field=when_field,
                when_values=when_values,
                case_insensitive=True,
                severity="ERROR",
            ))
        if "require_blank" in cond:
            target = cond["require_blank"]
            rules.append(ConfigRule(
                name=f"conditional_blank_{target}_{idx}",
                field=target,
                type="custom",
                function="check_conditional_blank",
                when_field=when_field,
                when_values=when_values,
                case_insensitive=True,
                severity="ERROR",
            ))

    return rules


def _coerce_numeric_columns(
    df: pd.DataFrame,
    file_name: str,
    columns_spec: Dict[str, Dict[str, Any]],
    findings: List[Dict[str, Any]],
) -> pd.DataFrame:
    df_out = df.copy()
    for col_name, col_def in columns_spec.items():
        if col_name not in df_out.columns:
            continue
        col_type = str(col_def.get("type", "string")).lower()
        if col_type not in ("integer", "decimal"):
            continue

        raw = df_out[col_name]
        non_blank = raw.notna() & (raw.astype(str).str.strip() != "")
        numeric = pd.to_numeric(raw, errors="coerce")
        bad_num = non_blank & numeric.isna()

        for row_idx in df_out.index[bad_num]:
            findings.append(_make_finding(
                file=file_name,
                row=int(row_idx) + 2,  # 1-based CSV line number (header = 1)
                column=col_name,
                value=raw.loc[row_idx],
                rule="invalid_number",
                message=f"Expected {col_type} in '{col_name}', got '{raw.loc[row_idx]}'.",
            ))
        df_out[col_name] = numeric
    return df_out


def validate_client_folder(
    folder: Union[str, Path],
    spec_path: Union[str, Path],
    env: str = "dev",
    config_path: Optional[Union[str, Path]] = None,
    rules_dir: Optional[Union[str, Path]] = None,
) -> ClientIngestReport:
    """Validate all 10 client CSVs against spec.yaml and the environment config."""
    discover_rules(rules_dir or DEFAULT_RULES_DIR)

    folder_path = Path(folder)
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = yaml.safe_load(f)

    resolved_cfg = resolve_env_path(config_path or DEFAULT_CONFIG_PATH, env=env)
    with open(resolved_cfg, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    spec_files: Dict[str, Dict[str, Any]] = spec.get("files", {})
    masters_cfg: Dict[str, List[str]] = config.get("masters", {})
    references_cfg: Dict[str, str] = config.get("references", {})
    ci_entities: Set[str] = set(config.get("case_insensitive_entities", []))
    city_to_iata: Dict[str, str] = config.get("warehouse_city_to_iata", {})

    findings: List[Dict[str, Any]] = []
    warehouse_iata: Dict[str, str] = {}
    master_keys: Dict[str, Set[str]] = {}
    ordered_files = [f for f in FILE_ORDER if f in spec_files] + [
        f for f in spec_files if f not in FILE_ORDER
    ]

    for file_name in ordered_files:
        csv_path = folder_path / f"{file_name}.csv"
        if not csv_path.exists():
            findings.append(_make_finding(
                file=file_name,
                row=None,
                column=None,
                value=str(csv_path),
                rule="missing_file",
                message=f"Required client CSV not found: {csv_path.name}",
            ))
            continue

        # Read as strings so codes stay strings and blanks become NaN
        df_raw = pd.read_csv(csv_path, dtype=str, keep_default_na=True)
        columns_spec = spec_files[file_name].get("columns", {})

        # 1. Header check (report missing columns instead of crashing)
        missing_cols = [c for c in columns_spec if c not in df_raw.columns]
        for col in missing_cols:
            findings.append(_make_finding(
                file=file_name,
                row=None,
                column=col,
                value=None,
                rule="missing_column",
                message=f"Column '{col}' required by spec is missing from {csv_path.name}.",
            ))

        # 2. Build & run per-file ConfigRules through existing DataValidator
        present_spec = {c: d for c, d in columns_spec.items() if c in df_raw.columns}
        df_typed = _coerce_numeric_columns(df_raw, file_name, present_spec, findings)
        rules = _build_rules_for_file(file_name, present_spec, config, findings)
        # Filter out conditional rules whose columns are missing
        rules = [
            r for r in rules
            if (not r.field or r.field in df_typed.columns)
            and (not (r.model_extra or {}).get("when_field") or r.model_extra["when_field"] in df_typed.columns)
        ]

        if rules and not df_typed.empty:
            # validator = DataValidator(rules, version=str(config.get("version", "unknown")))
            # validator.validate(df_typed)  # ensures full engine compatibility
            for rule in rules:
                bad_mask = rule.evaluate(df_typed)
                for row_idx in df_typed.index[bad_mask]:
                    findings.append(_make_finding(
                        file=file_name,
                        row=int(row_idx) + 2,
                        column=rule.field,
                        value=df_raw.loc[row_idx, rule.field] if rule.field else None,
                        rule=rule.name,
                        message=f"Row failed rule '{rule.name}' on column '{rule.field}'.",
                    ))

        # 3. Collect master keys for cross-file reference checks
        own_key_col: Optional[str] = None
        if file_name in masters_cfg:
            entity, key_col = masters_cfg[file_name]
            own_key_col = key_col
            if key_col in df_raw.columns:
                vals = df_raw[key_col].dropna().astype(str).str.strip()
                vals = vals[vals != ""]
                if entity in ci_entities:
                    master_keys[entity] = set(vals.str.casefold())
                else:
                    master_keys[entity] = set(vals)

        # 4. Cross-file reference checks (skip file's own master key column)
        for col_name, entity in references_cfg.items():
            if col_name == own_key_col or col_name not in df_raw.columns:
                continue
            valid_set = master_keys.get(entity)
            if valid_set is None:
                continue
            s = df_raw[col_name]
            non_blank = s.notna() & (s.astype(str).str.strip() != "")
            norm = s.astype(str).str.strip()
            if entity in ci_entities:
                norm = norm.str.casefold()
            bad_ref = non_blank & ~norm.isin(valid_set)
            for row_idx in df_raw.index[bad_ref]:
                findings.append(_make_finding(
                    file=file_name,
                    row=int(row_idx) + 2,
                    column=col_name,
                    value=s.loc[row_idx],
                    rule="unknown_reference",
                    message=f"Value '{s.loc[row_idx]}' in '{col_name}' does not exist in master entity '{entity}'.",
                ))

        # 5. Warehouse city -> IATA mapping (never derive from client code prefix)
        if file_name == "warehouse_master" and "city" in df_raw.columns:
            city_lookup = {k.strip().casefold(): v for k, v in city_to_iata.items()}
            for row_idx, city in df_raw["city"].items():
                if pd.isna(city) or not str(city).strip():
                    continue
                iata = city_lookup.get(str(city).strip().casefold())
                if iata is None:
                    findings.append(_make_finding(
                        file=file_name,
                        row=int(row_idx) + 2,
                        column="city",
                        value=city,
                        rule="unknown_warehouse_city",
                        message=f"City '{city}' is not in warehouse_city_to_iata config.",
                    ))
                    continue
                code = df_raw.at[row_idx, "warehouse_code"] if "warehouse_code" in df_raw.columns else None
                if code is not None and not pd.isna(code):
                    warehouse_iata[str(code).strip()] = iata

    return ClientIngestReport(
        passed=len(findings) == 0,
        findings=findings,
        warehouse_iata=warehouse_iata,
    )