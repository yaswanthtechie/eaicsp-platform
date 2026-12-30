"""Read-only contract coverage report for event schemas, code topics, and OpenAPI specs."""

from __future__ import annotations

import ast
import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from tools.event_checker import (
    FILENAME_RE,
    NON_EVENT_FILES,
    _load_registry,
    check_events,
    find_const,
)
from tools.yaml_loader import load_yaml

SCAN_ROOTS = ("services", "ml-services", "data-platform")
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    "tests",
    "test",
    ".pytest_cache",
    "dist",
    "build",
}
GATEWAY_CONFIG_REL = Path("services/api-gateway/app/core/config.py")

# Canonical dot-separated topic name with 2+ segments: e.g. sales.raw, platform.user.locked
TOPIC_RE = re.compile(r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+$")

IGNORED_EXTENSIONS = (
    ".py",
    ".json",
    ".yaml",
    ".yml",
    ".csv",
    ".txt",
    ".sql",
    ".dlq",
    ".pem",
    ".crt",
    ".key",
    ".log",
    ".md",
    ".html",
    ".xml",
    ".toml",
    ".ini",
    ".cfg",
)

PRODUCER_CALLS = {
    "produce",
    "produce_event",
    "publish",
    "publish_event",
    "send",
    "send_and_wait",
    "send_event",
    "emit",
    "emit_event",
}
CONSUMER_CALLS = {
    "subscribe",
    "kafkaconsumer",
    "aiokafkaconsumer",
}
NON_KAFKA_RECEIVERS = {
    "ws",
    "websocket",
    "socket",
    "sock",
    "mailer",
    "email",
    "mail",
    "smtp",
    "response",
    "resp",
    "logger",
    "log",
    "logging",
}

SCHEMA_ERROR_RULES = {
    "json_parse_error",
    "invalid_schema",
    "missing_envelope",
}
EXAMPLE_ERROR_RULES = {
    "json_parse_error",
    "envelope_validation",
    "example_schema_validation",
    "unresolved_ref",
    "orphan_example",
    "example_naming",
}


@dataclass
class VersionCoverage:
    version: str
    schema_file: str
    example_file: str
    example_status: str  # "valid" | "invalid" | "missing" | "unchecked"
    schema_status: str = "valid"  # "valid" | "invalid"
    schema_errors: list[str] = field(default_factory=list)
    example_errors: list[str] = field(default_factory=list)


@dataclass
class EventCoverage:
    event_type: str
    versions: list[VersionCoverage]
    producers: list[str]
    consumers: list[str]
    status: str  # "covered" | "no example" | "no producer" | "no consumer" | "unused" | "broken example" | "invalid schema"
    references: list[str] = field(default_factory=list)


@dataclass
class UncontractedTopic:
    topic: str
    producers: list[str]
    consumers: list[str]


@dataclass
class CoverageReport:
    events: list[EventCoverage]
    uncontracted_topics: list[UncontractedTopic]
    unmatched_openapi: list[str]
    warnings: list[str]
    errors: list[str]

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": {
                "event_types": len(self.events),
                "uncontracted_topics": len(self.uncontracted_topics),
                "unmatched_openapi": len(self.unmatched_openapi),
                "warnings": len(self.warnings),
                "errors": len(self.errors),
            },
            "events": [asdict(e) for e in self.events],
            "uncontracted_topics": [asdict(t) for t in self.uncontracted_topics],
            "unmatched_openapi": list(self.unmatched_openapi),
            "warnings": list(self.warnings),
            "errors": list(self.errors),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_markdown(self) -> str:
        lines: list[str] = []
        lines.append("## Contract Coverage Report")
        lines.append("")
        lines.append(
            "| Event Type | Versions | Examples | Producers | Consumers | References | Status |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")

        if self.events:
            for ev in self.events:
                versions_str = ", ".join(
                    f"{v.version} (invalid)" if v.schema_status == "invalid" else v.version
                    for v in ev.versions
                )
                examples_str = ", ".join(
                    f"{v.version}: {v.example_status}" for v in ev.versions
                )
                producers_str = ", ".join(f"`{p}`" for p in ev.producers) or "—"
                consumers_str = ", ".join(f"`{c}`" for c in ev.consumers) or "—"
                refs_str = ", ".join(f"`{r}`" for r in ev.references) or "—"
                lines.append(
                    f"| `{ev.event_type}` | {versions_str} | {examples_str} "
                    f"| {producers_str} | {consumers_str} | {refs_str} | **{ev.status}** |"
                )
        else:
            lines.append("| _None_ | — | — | — | — | — | — |")

        lines.append("")
        lines.append("### Topics in Code Without a Contract")
        if self.uncontracted_topics:
            for item in self.uncontracted_topics:
                locs = item.producers + item.consumers
                loc_str = ", ".join(f"`{loc}`" for loc in locs)
                lines.append(f"- `{item.topic}` ({loc_str})")
        else:
            lines.append("- None")

        lines.append("")
        lines.append("### OpenAPI Specs Without a Gateway `SERVICE_ROUTES` Match")
        if self.unmatched_openapi:
            for spec in self.unmatched_openapi:
                lines.append(f"- `{spec}`")
        else:
            lines.append("- None")

        if self.errors:
            lines.append("")
            lines.append("### Errors (Non-Zero Exit)")
            for err in self.errors:
                lines.append(f"- {err}")

        if self.warnings:
            lines.append("")
            lines.append("### Warnings")
            for warn in self.warnings:
                lines.append(f"- {warn}")

        return "\n".join(lines)


def _is_candidate_topic(value: str) -> bool:
    if not TOPIC_RE.match(value):
        return False
    if value.endswith(IGNORED_EXTENSIONS):
        return False
    return True


def _load_event_schemas_and_examples(
    contracts_dir: Path,
) -> tuple[dict[str, list[VersionCoverage]], list[str]]:
    """Reuse T1 event_checker registry and validation findings, including schema/orphan errors."""
    events_dir = contracts_dir / "events"
    if not events_dir.is_dir():
        return {}, []

    findings = check_events(str(contracts_dir))
    registry = _load_registry(str(events_dir))

    missing_examples: set[str] = set()
    schema_errors_by_file: dict[str, list[str]] = {}
    example_errors_by_file: dict[str, list[str]] = {}

    for f in findings:
        if f.rule == "missing_example":
            missing_examples.add(f.file)
        elif f.file.startswith("events/examples/") and f.rule in EXAMPLE_ERROR_RULES:
            example_errors_by_file.setdefault(f.file, []).append(
                f"{f.field}: [{f.rule}] {f.message}"
            )
        elif f.file.startswith("events/") and not f.file.startswith("events/examples/"):
            if f.rule in SCHEMA_ERROR_RULES:
                schema_errors_by_file.setdefault(f.file, []).append(
                    f"{f.field}: [{f.rule}] {f.message}"
                )

    grouped: dict[str, list[VersionCoverage]] = {}
    errors: list[str] = []

    for schema_file, s_errs in sorted(schema_errors_by_file.items()):
        errors.append(f"Schema `{schema_file}` error: " + "; ".join(s_errs))

    for ex_file, ex_errs in sorted(example_errors_by_file.items()):
        errors.append(f"Example `{ex_file}` failed validation: " + "; ".join(ex_errs))

    for filename in sorted(os.listdir(events_dir)):
        if not filename.endswith(".json") or filename in NON_EVENT_FILES:
            continue
        filepath = events_dir / filename
        if not filepath.is_file():
            continue

        match = FILENAME_RE.match(filename)
        try:
            schema = registry.contents(filename)
        except Exception:
            schema = None

        event_type = find_const(schema, "event_type") if isinstance(schema, dict) else None
        event_version = find_const(schema, "event_version") if isinstance(schema, dict) else None

        if not event_type and match:
            event_type = match.group("event_type")
        if not event_type:
            continue

        version_num = str(event_version or (match.group("version") if match else "1"))
        version_label = f"v{version_num}"

        rel_schema = f"events/{filename}"
        rel_example = f"events/examples/{filename}"
        s_errs = schema_errors_by_file.get(rel_schema, [])
        ex_errs = example_errors_by_file.get(rel_example, [])
        ex_exists = (events_dir / "examples" / filename).is_file()

        schema_status = "invalid" if s_errs else "valid"

        if schema_status == "invalid":
            if not ex_exists:
                ex_status = "missing"
            elif ex_errs:
                ex_status = "invalid"
            else:
                ex_status = "unchecked"
        elif rel_schema in missing_examples:
            ex_status = "missing"
        elif ex_errs:
            ex_status = "invalid"
        else:
            ex_status = "valid"

        grouped.setdefault(str(event_type), []).append(
            VersionCoverage(
                version=version_label,
                schema_file=rel_schema,
                example_file=rel_example,
                example_status=ex_status,
                schema_status=schema_status,
                schema_errors=s_errs,
                example_errors=ex_errs,
            )
        )

    for versions in grouped.values():
        versions.sort(
            key=lambda v: int(v.version.lstrip("v")) if v.version.lstrip("v").isdigit() else 0
        )

    return grouped, errors


# ---------------------------------------------------------------------------
# AST-based symbol & call-site scanner
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _ScopedExpr:
    expr: ast.expr
    scope_class: str | None
    scope_func: ast.AST | None


@dataclass(frozen=True)
class _ImportBinding:
    module: str | None
    name: str | None  # None for `import pkg.mod as alias`
    level: int


@dataclass
class _CallSite:
    role: str  # "producer" | "consumer"
    loc: str
    exprs: list[_ScopedExpr]


@dataclass
class _FileIndex:
    rel_path: str
    path: Path
    service_root: Path
    module_vars: dict[str, list[_ScopedExpr]] = field(default_factory=dict)
    class_vars: dict[str, dict[str, list[_ScopedExpr]]] = field(default_factory=dict)
    self_vars: dict[str, dict[str, list[_ScopedExpr]]] = field(default_factory=dict)
    func_vars: dict[ast.AST, dict[str, list[_ScopedExpr]]] = field(default_factory=dict)
    func_returns: dict[str, list[_ScopedExpr]] = field(default_factory=dict)
    imports: dict[str, _ImportBinding] = field(default_factory=dict)
    calls: list[_CallSite] = field(default_factory=list)
    string_literals: list[tuple[str, int]] = field(default_factory=list)


def _receiver_name(func_node: ast.expr) -> str | None:
    if not isinstance(func_node, ast.Attribute):
        return None
    owner = func_node.value
    if isinstance(owner, ast.Name):
        return owner.id.lstrip("_").lower()
    if isinstance(owner, ast.Attribute):
        return owner.attr.lstrip("_").lower()
    return None


def _extract_call_topic_exprs(node: ast.Call, role: str) -> list[ast.expr]:
    """Return only topic-bearing argument expressions from a producer/consumer call."""
    topic_kw_exprs = [
        kw.value for kw in node.keywords if kw.arg in ("topic", "topics")
    ]
    if topic_kw_exprs:
        return topic_kw_exprs

    if role == "producer":
        event_type_kw_exprs = [
            kw.value for kw in node.keywords if kw.arg == "event_type"
        ]
        if event_type_kw_exprs:
            return event_type_kw_exprs
        return [node.args[0]] if node.args else []

    # Consumer calls
    func_name = (
        node.func.id
        if isinstance(node.func, ast.Name)
        else node.func.attr
        if isinstance(node.func, ast.Attribute)
        else ""
    ).lower()
    if func_name == "subscribe":
        return [node.args[0]] if node.args else []
    return list(node.args)


class _FileASTIndexer(ast.NodeVisitor):
    def __init__(self, file_idx: _FileIndex) -> None:
        self.idx = file_idx
        self.class_stack: list[str] = []
        self.func_stack: list[ast.AST] = []

    def _current_class(self) -> str | None:
        return self.class_stack[-1] if self.class_stack else None

    def _current_func(self) -> ast.AST | None:
        return self.func_stack[-1] if self.func_stack else None

    def _record_binding(self, target: ast.expr, value: ast.expr) -> None:
        cur_class = self._current_class()
        cur_func = self._current_func()
        scoped = _ScopedExpr(value, cur_class, cur_func)

        if isinstance(target, ast.Name):
            if cur_func is not None:
                self.idx.func_vars.setdefault(cur_func, {}).setdefault(target.id, []).append(scoped)
            elif cur_class is not None:
                self.idx.class_vars.setdefault(cur_class, {}).setdefault(target.id, []).append(scoped)
            else:
                self.idx.module_vars.setdefault(target.id, []).append(scoped)
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
            if target.value.id == "self" and cur_class is not None:
                self.idx.self_vars.setdefault(cur_class, {}).setdefault(target.attr, []).append(scoped)
            elif target.value.id == "cls" and cur_class is not None:
                self.idx.class_vars.setdefault(cur_class, {}).setdefault(target.attr, []).append(scoped)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            local_name = alias.asname or alias.name.split(".")[0]
            module_name = alias.name if alias.asname else alias.name.split(".")[0]
            self.idx.imports[local_name] = _ImportBinding(
                module=module_name,
                name=None,
                level=0,
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            if alias.name == "*":
                continue
            local_name = alias.asname or alias.name
            self.idx.imports[local_name] = _ImportBinding(
                module=node.module,
                name=alias.name,
                level=node.level or 0,
            )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.class_stack.append(node.name)
        self.generic_visit(node)
        self.class_stack.pop()

    def _visit_func(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        cur_class = self._current_class()
        outer_func = self._current_func()
        # Bind default argument values in the enclosing scope
        pos_args = list(node.args.args)
        defaults = list(node.args.defaults)
        offset = len(pos_args) - len(defaults)
        for arg, default_expr in zip(pos_args[offset:], defaults):
            self.idx.func_vars.setdefault(node, {}).setdefault(arg.arg, []).append(
                _ScopedExpr(default_expr, cur_class, outer_func)
            )
        for arg, default_expr in zip(node.args.kwonlyargs, node.args.kw_defaults):
            if default_expr is not None:
                self.idx.func_vars.setdefault(node, {}).setdefault(arg.arg, []).append(
                    _ScopedExpr(default_expr, cur_class, outer_func)
                )

        self.func_stack.append(node)
        self.generic_visit(node)
        self.func_stack.pop()

    visit_FunctionDef = _visit_func
    visit_AsyncFunctionDef = _visit_func

    def visit_Return(self, node: ast.Return) -> None:
        cur_func = self._current_func()
        if node.value is not None and isinstance(
            cur_func, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            self.idx.func_returns.setdefault(cur_func.name, []).append(
                _ScopedExpr(node.value, self._current_class(), cur_func)
            )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._record_binding(target, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            self._record_binding(node.target, node.value)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self._record_binding(node.target, node.iter)
        self.generic_visit(node)

    visit_AsyncFor = visit_For

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str):
            val = node.value.strip()
            if val:
                self.idx.string_literals.append((val, getattr(node, "lineno", 1)))

    def visit_Call(self, node: ast.Call) -> None:
        func_name: str | None = None
        if isinstance(node.func, ast.Name):
            func_name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            func_name = node.func.attr

        if func_name is not None:
            fn_lower = func_name.lower()
            recv = _receiver_name(node.func)
            role: str | None = None
            if recv not in NON_KAFKA_RECEIVERS:
                if fn_lower in PRODUCER_CALLS:
                    role = "producer"
                elif fn_lower in CONSUMER_CALLS:
                    role = "consumer"

            if role is not None:
                raw_exprs = _extract_call_topic_exprs(node, role)
                if raw_exprs:
                    cur_class = self._current_class()
                    cur_func = self._current_func()
                    lineno = getattr(node, "lineno", 1)
                    self.idx.calls.append(
                        _CallSite(
                            role=role,
                            loc=f"{self.idx.rel_path}:{lineno}",
                            exprs=[
                                _ScopedExpr(e, cur_class, cur_func) for e in raw_exprs
                            ],
                        )
                    )

        self.generic_visit(node)


def _service_root_for(repo_root: Path, file_path: Path) -> Path:
    rel_parts = file_path.relative_to(repo_root).parts
    if len(rel_parts) >= 2:
        return repo_root / rel_parts[0] / rel_parts[1]
    return repo_root


def _resolve_module_file(
    src_file: _FileIndex,
    module: str | None,
    level: int,
    index_by_path: dict[Path, _FileIndex],
    repo_root: Path,
) -> _FileIndex | None:
    if level > 0:
        base = src_file.path.parent
        for _ in range(level - 1):
            base = base.parent
        target = base / Path(*module.split(".")) if module else base
        for candidate in (target.with_suffix(".py"), target / "__init__.py"):
            found = index_by_path.get(candidate.resolve())
            if found is not None:
                return found
        return None

    if not module:
        return None

    rel_mod = Path(*module.split("."))
    roots: list[Path] = []
    cur = src_file.path.parent
    while True:
        roots.append(cur)
        if cur == src_file.service_root or cur == repo_root or cur == cur.parent:
            break
        cur = cur.parent
    for extra in (
        src_file.service_root / "src",
        src_file.service_root / "etl",
        repo_root,
    ):
        if extra not in roots:
            roots.append(extra)

    for root in roots:
        target = root / rel_mod
        for candidate in (target.with_suffix(".py"), target / "__init__.py"):
            found = index_by_path.get(candidate.resolve())
            if found is not None:
                return found
    return None


def _lookup_name_bindings(
    name: str,
    file_idx: _FileIndex,
    scope_class: str | None,
    scope_func: ast.AST | None,
) -> list[_ScopedExpr]:
    if scope_func is not None:
        local = file_idx.func_vars.get(scope_func, {}).get(name)
        if local:
            return local
    if scope_class is not None:
        cls_var = file_idx.class_vars.get(scope_class, {}).get(name)
        if cls_var:
            return cls_var
    mod_var = file_idx.module_vars.get(name)
    if mod_var:
        return mod_var
    return []


def _resolve_object_target(
    scoped: _ScopedExpr,
    file_idx: _FileIndex,
    index_by_path: dict[Path, _FileIndex],
    repo_root: Path,
    visited: set[tuple[str, int, str, int]],
) -> tuple[_FileIndex, str | None] | None:
    """Resolve an expression to (target_file_index, class_name_or_None)."""
    key = (
        file_idx.rel_path,
        id(scoped.expr),
        scoped.scope_class or "",
        id(scoped.scope_func),
    )
    if key in visited:
        return None
    visited = visited | {key}

    expr = scoped.expr
    if isinstance(expr, ast.Name):
        if expr.id == "self" and scoped.scope_class is not None:
            return (file_idx, scoped.scope_class)
        if expr.id == "cls" and scoped.scope_class is not None:
            return (file_idx, scoped.scope_class)
        if expr.id in file_idx.class_vars:
            return (file_idx, expr.id)

        bindings = _lookup_name_bindings(
            expr.id, file_idx, scoped.scope_class, scoped.scope_func
        )
        for b in bindings:
            resolved = _resolve_object_target(b, file_idx, index_by_path, repo_root, visited)
            if resolved is not None:
                return resolved

        imp = file_idx.imports.get(expr.id)
        if imp is not None:
            if imp.name is None:
                mod_idx = _resolve_module_file(
                    file_idx, imp.module, imp.level, index_by_path, repo_root
                )
                if mod_idx is not None:
                    return (mod_idx, None)
            else:
                mod_idx = _resolve_module_file(
                    file_idx, imp.module, imp.level, index_by_path, repo_root
                )
                if mod_idx is not None:
                    if imp.name in mod_idx.class_vars:
                        return (mod_idx, imp.name)
                    for b in mod_idx.module_vars.get(imp.name, []):
                        resolved = _resolve_object_target(
                            b, mod_idx, index_by_path, repo_root, visited
                        )
                        if resolved is not None:
                            return resolved
                    if imp.name in mod_idx.func_returns:
                        for ret in mod_idx.func_returns[imp.name]:
                            resolved = _resolve_object_target(
                                ret, mod_idx, index_by_path, repo_root, visited
                            )
                            if resolved is not None:
                                return resolved
                else:
                    sub_mod = f"{imp.module}.{imp.name}" if imp.module else imp.name
                    sub_idx = _resolve_module_file(
                        file_idx, sub_mod, imp.level, index_by_path, repo_root
                    )
                    if sub_idx is not None:
                        return (sub_idx, None)

        for ret in file_idx.func_returns.get(expr.id, []):
            resolved = _resolve_object_target(ret, file_idx, index_by_path, repo_root, visited)
            if resolved is not None:
                return resolved

    elif isinstance(expr, ast.Call):
        return _resolve_object_target(
            _ScopedExpr(expr.func, scoped.scope_class, scoped.scope_func),
            file_idx,
            index_by_path,
            repo_root,
            visited,
        )

    elif isinstance(expr, ast.Attribute):
        parent = _resolve_object_target(
            _ScopedExpr(expr.value, scoped.scope_class, scoped.scope_func),
            file_idx,
            index_by_path,
            repo_root,
            visited,
        )
        if parent is not None:
            p_idx, p_cls = parent
            if p_cls is None:
                if expr.attr in p_idx.class_vars:
                    return (p_idx, expr.attr)
                for b in p_idx.module_vars.get(expr.attr, []):
                    resolved = _resolve_object_target(
                        b, p_idx, index_by_path, repo_root, visited
                    )
                    if resolved is not None:
                        return resolved
                for ret in p_idx.func_returns.get(expr.attr, []):
                    resolved = _resolve_object_target(
                        ret, p_idx, index_by_path, repo_root, visited
                    )
                    if resolved is not None:
                        return resolved
            else:
                attr_bindings = (
                    p_idx.self_vars.get(p_cls, {}).get(expr.attr)
                    or p_idx.class_vars.get(p_cls, {}).get(expr.attr)
                    or []
                )
                for b in attr_bindings:
                    resolved = _resolve_object_target(
                        b, p_idx, index_by_path, repo_root, visited
                    )
                    if resolved is not None:
                        return resolved

    return None


def _resolve_expr_strings(
    scoped: _ScopedExpr,
    file_idx: _FileIndex,
    index_by_path: dict[Path, _FileIndex],
    repo_root: Path,
    visited: set[tuple[str, int, str, int]],
    comp_bindings: dict[str, tuple[_ScopedExpr, _FileIndex]] | None = None,
) -> list[tuple[str, str, int]]:
    """Resolve an AST expression to (string_value, def_rel_path, def_lineno) tuples."""
    key = (
        file_idx.rel_path,
        id(scoped.expr),
        scoped.scope_class or "",
        id(scoped.scope_func),
    )
    if key in visited:
        return []
    visited = visited | {key}

    expr = scoped.expr
    results: list[tuple[str, str, int]] = []

    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        val = expr.value.strip()
        if val:
            results.append((val, file_idx.rel_path, getattr(expr, "lineno", 1)))
        return results

    if isinstance(expr, (ast.List, ast.Tuple, ast.Set)):
        for elt in expr.elts:
            results.extend(
                _resolve_expr_strings(
                    _ScopedExpr(elt, scoped.scope_class, scoped.scope_func),
                    file_idx,
                    index_by_path,
                    repo_root,
                    visited,
                    comp_bindings,
                )
            )
        return results

    if isinstance(expr, ast.IfExp):
        for branch in (expr.body, expr.orelse):
            results.extend(
                _resolve_expr_strings(
                    _ScopedExpr(branch, scoped.scope_class, scoped.scope_func),
                    file_idx,
                    index_by_path,
                    repo_root,
                    visited,
                    comp_bindings,
                )
            )
        return results

    if isinstance(expr, ast.BoolOp):
        for val_node in expr.values:
            results.extend(
                _resolve_expr_strings(
                    _ScopedExpr(val_node, scoped.scope_class, scoped.scope_func),
                    file_idx,
                    index_by_path,
                    repo_root,
                    visited,
                    comp_bindings,
                )
            )
        return results

    if isinstance(expr, ast.ListComp):
        local_comp = dict(comp_bindings or {})
        for gen in expr.generators:
            if isinstance(gen.target, ast.Name):
                local_comp[gen.target.id] = (
                    _ScopedExpr(gen.iter, scoped.scope_class, scoped.scope_func),
                    file_idx,
                )
        results.extend(
            _resolve_expr_strings(
                _ScopedExpr(expr.elt, scoped.scope_class, scoped.scope_func),
                file_idx,
                index_by_path,
                repo_root,
                visited,
                local_comp,
            )
        )
        return results

    if isinstance(expr, ast.Name):
        if comp_bindings and expr.id in comp_bindings:
            bound_expr, bound_file = comp_bindings[expr.id]
            return _resolve_expr_strings(
                bound_expr, bound_file, index_by_path, repo_root, visited, None
            )

        bindings = _lookup_name_bindings(
            expr.id, file_idx, scoped.scope_class, scoped.scope_func
        )
        for b in bindings:
            results.extend(
                _resolve_expr_strings(
                    b, file_idx, index_by_path, repo_root, visited, comp_bindings
                )
            )
        if results:
            return results

        imp = file_idx.imports.get(expr.id)
        if imp is not None and imp.name is not None:
            mod_idx = _resolve_module_file(
                file_idx, imp.module, imp.level, index_by_path, repo_root
            )
            if mod_idx is not None:
                for b in mod_idx.module_vars.get(imp.name, []):
                    results.extend(
                        _resolve_expr_strings(
                            b, mod_idx, index_by_path, repo_root, visited, None
                        )
                    )
        return results

    if isinstance(expr, ast.Attribute):
        parent = _resolve_object_target(
            _ScopedExpr(expr.value, scoped.scope_class, scoped.scope_func),
            file_idx,
            index_by_path,
            repo_root,
            set(),
        )
        if parent is not None:
            p_idx, p_cls = parent
            if p_cls is None:
                attr_bindings = p_idx.module_vars.get(expr.attr, [])
            else:
                attr_bindings = (
                    p_idx.self_vars.get(p_cls, {}).get(expr.attr)
                    or p_idx.class_vars.get(p_cls, {}).get(expr.attr)
                    or []
                )
            for b in attr_bindings:
                results.extend(
                    _resolve_expr_strings(b, p_idx, index_by_path, repo_root, visited, None)
                )
        return results

    if isinstance(expr, ast.Call):
        fn_name = (
            expr.func.id
            if isinstance(expr.func, ast.Name)
            else expr.func.attr
            if isinstance(expr.func, ast.Attribute)
            else ""
        )
        if isinstance(expr.func, ast.Attribute) and fn_name in ("strip", "lower", "lstrip", "rstrip"):
            return _resolve_expr_strings(
                _ScopedExpr(expr.func.value, scoped.scope_class, scoped.scope_func),
                file_idx,
                index_by_path,
                repo_root,
                visited,
                comp_bindings,
            )
        if fn_name in ("list", "tuple", "set", "str") and expr.args:
            return _resolve_expr_strings(
                _ScopedExpr(expr.args[0], scoped.scope_class, scoped.scope_func),
                file_idx,
                index_by_path,
                repo_root,
                visited,
                comp_bindings,
            )
        if fn_name == "Field":
            default_exprs = [kw.value for kw in expr.keywords if kw.arg == "default"]
            if not default_exprs and expr.args:
                default_exprs = [expr.args[0]]
            for d_expr in default_exprs:
                results.extend(
                    _resolve_expr_strings(
                        _ScopedExpr(d_expr, scoped.scope_class, scoped.scope_func),
                        file_idx,
                        index_by_path,
                        repo_root,
                        visited,
                        comp_bindings,
                    )
                )
            return results
        if fn_name in ("getenv", "get"):
            default_exprs = [kw.value for kw in expr.keywords if kw.arg == "default"]
            if not default_exprs and len(expr.args) >= 2:
                default_exprs = [expr.args[1]]
            for d_expr in default_exprs:
                results.extend(
                    _resolve_expr_strings(
                        _ScopedExpr(d_expr, scoped.scope_class, scoped.scope_func),
                        file_idx,
                        index_by_path,
                        repo_root,
                        visited,
                        comp_bindings,
                    )
                )
            return results

    if isinstance(expr, ast.Subscript) and isinstance(expr.slice, ast.Constant):
        dict_expr = _ScopedExpr(expr.value, scoped.scope_class, scoped.scope_func)
        if isinstance(expr.value, ast.Name):
            for b in _lookup_name_bindings(
                expr.value.id, file_idx, scoped.scope_class, scoped.scope_func
            ):
                if isinstance(b.expr, ast.Dict):
                    for k, v in zip(b.expr.keys, b.expr.values):
                        if (
                            isinstance(k, ast.Constant)
                            and k.value == expr.slice.value
                            and v is not None
                        ):
                            results.extend(
                                _resolve_expr_strings(
                                    _ScopedExpr(v, b.scope_class, b.scope_func),
                                    file_idx,
                                    index_by_path,
                                    repo_root,
                                    visited,
                                    comp_bindings,
                                )
                            )
        elif isinstance(dict_expr.expr, ast.Dict):
            for k, v in zip(dict_expr.expr.keys, dict_expr.expr.values):
                if (
                    isinstance(k, ast.Constant)
                    and k.value == expr.slice.value
                    and v is not None
                ):
                    results.extend(
                        _resolve_expr_strings(
                            _ScopedExpr(v, dict_expr.scope_class, dict_expr.scope_func),
                            file_idx,
                            index_by_path,
                            repo_root,
                            visited,
                            comp_bindings,
                        )
                    )
        return results

    return results


def _scan_code_for_topics(
    repo_root: Path,
    known_event_types: set[str],
) -> tuple[dict[str, list[str]], dict[str, list[str]], dict[str, list[str]], list[str]]:
    """Scan services/, ml-services/, data-platform/ read-only using AST call sites and resolution."""
    file_indices: list[_FileIndex] = []
    index_by_path: dict[Path, _FileIndex] = {}
    warnings: list[str] = []

    for root_name in SCAN_ROOTS:
        scan_dir = repo_root / root_name
        if not scan_dir.is_dir():
            continue

        for dirpath, dirnames, filenames in os.walk(scan_dir):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for filename in sorted(filenames):
                if not filename.endswith(".py"):
                    continue
                if filename.startswith("test_") or filename.endswith("_test.py"):
                    continue

                file_path = (Path(dirpath) / filename).resolve()
                rel_path = file_path.relative_to(repo_root).as_posix()
                try:
                    source = file_path.read_text(encoding="utf-8-sig")
                except (OSError, UnicodeDecodeError) as exc:
                    warnings.append(f"Could not read `{rel_path}`: {exc}")
                    continue

                try:
                    tree = ast.parse(source, filename=str(file_path))
                except SyntaxError as exc:
                    warnings.append(f"Could not parse `{rel_path}`: {exc}")
                    continue

                file_idx = _FileIndex(
                    rel_path=rel_path,
                    path=file_path,
                    service_root=_service_root_for(repo_root, file_path),
                )
                _FileASTIndexer(file_idx).visit(tree)
                file_indices.append(file_idx)
                index_by_path[file_path] = file_idx

    producers: dict[str, list[str]] = {}
    consumers: dict[str, list[str]] = {}
    references: dict[str, list[str]] = {}
    resolved_literal_locs: set[tuple[str, int]] = set()

    for file_idx in file_indices:
        for call in file_idx.calls:
            target = consumers if call.role == "consumer" else producers
            for scoped_expr in call.exprs:
                resolved = _resolve_expr_strings(
                    scoped_expr, file_idx, index_by_path, repo_root, set()
                )
                for val, def_rel_path, def_lineno in resolved:
                    if val not in known_event_types and not _is_candidate_topic(val):
                        continue
                    resolved_literal_locs.add((def_rel_path, def_lineno))
                    bucket = target.setdefault(val, [])
                    if call.loc not in bucket:
                        bucket.append(call.loc)

    # Known event literals that were never resolved to a producer or consumer call -> reference
    for file_idx in file_indices:
        for val, lineno in file_idx.string_literals:
            if val not in known_event_types:
                continue
            if (file_idx.rel_path, lineno) in resolved_literal_locs:
                continue
            loc = f"{file_idx.rel_path}:{lineno}"
            bucket = references.setdefault(val, [])
            if loc not in bucket:
                bucket.append(loc)

    return producers, consumers, references, warnings


# ---------------------------------------------------------------------------
# Gateway SERVICE_ROUTES & OpenAPI matching
# ---------------------------------------------------------------------------


def _extract_gateway_service_routes(repo_root: Path) -> tuple[dict[str, str], list[str]]:
    """Parse SERVICE_ROUTES from api-gateway config.py read-only via AST."""
    config_path = repo_root / GATEWAY_CONFIG_REL
    if not config_path.is_file():
        return {}, []

    try:
        source = config_path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(config_path))
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        return {}, [f"Could not parse `{GATEWAY_CONFIG_REL.as_posix()}`: {exc}"]

    for node in ast.walk(tree):
        target_name = None
        value_node = None

        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value_node = node.value
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            target_name = node.targets[0].id
            value_node = node.value

        if target_name == "SERVICE_ROUTES" and isinstance(value_node, ast.Dict):
            routes: dict[str, str] = {}
            for k, v in zip(value_node.keys, value_node.values):
                if (
                    isinstance(k, ast.Constant)
                    and isinstance(k.value, str)
                    and isinstance(v, ast.Constant)
                    and isinstance(v.value, str)
                ):
                    routes[k.value] = v.value
            return routes, []

    return {}, []


def _find_unmatched_openapi(
    contracts_dir: Path,
    service_routes: dict[str, str],
) -> tuple[list[str], list[str]]:
    """List OpenAPI .yaml/.yml/.json specs with no matching gateway SERVICE_ROUTES entry."""
    openapi_dir = contracts_dir / "openapi"
    if not openapi_dir.is_dir():
        return [], []

    route_prefixes = list(service_routes.keys())
    route_segments = {
        prefix.rstrip("/").split("/")[-1].lower().replace("_", "-")
        for prefix in route_prefixes
        if prefix.strip("/")
    }

    unmatched: list[str] = []
    warnings: list[str] = []

    for filename in sorted(os.listdir(openapi_dir)):
        if not filename.endswith((".yaml", ".yml", ".json")):
            continue
        filepath = openapi_dir / filename
        if not filepath.is_file():
            continue

        is_json = filename.endswith(".json")
        try:
            with open(filepath, "r", encoding="utf-8-sig") as f:
                spec = json.load(f) if is_json else load_yaml(f)
        except Exception as exc:
            warnings.append(f"Could not parse `openapi/{filename}`: {exc}")
            continue

        if is_json and not (isinstance(spec, dict) and "openapi" in spec):
            continue

        stem = Path(filename).stem.lower().replace("_", "-")
        normalized_stem = re.sub(r"(\.v\d+|-(service|api))$", "", stem)
        matched = normalized_stem in route_segments or stem in route_segments

        if not matched and isinstance(spec, dict) and isinstance(spec.get("paths"), dict):
            for api_path in spec["paths"].keys():
                if not isinstance(api_path, str):
                    continue
                if any(
                    api_path == prefix or api_path.startswith(prefix.rstrip("/") + "/")
                    for prefix in route_prefixes
                ):
                    matched = True
                    break

        if not matched:
            unmatched.append(f"openapi/{filename}")

    return unmatched, warnings


def build_coverage_report(
    repo_root: str | Path,
    contracts_dir: str | Path | None = None,
) -> CoverageReport:
    """Build the full read-only contract coverage report for a repository."""
    root_path = Path(repo_root).resolve()
    c_dir = Path(contracts_dir).resolve() if contracts_dir else (root_path / "contracts")

    grouped_schemas, errors = _load_event_schemas_and_examples(c_dir)
    known_event_types = set(grouped_schemas.keys())

    producers_map, consumers_map, references_map, scan_warnings = _scan_code_for_topics(
        root_path, known_event_types
    )

    events: list[EventCoverage] = []
    warnings: list[str] = list(scan_warnings)

    for event_type in sorted(grouped_schemas.keys()):
        versions = grouped_schemas[event_type]
        ev_producers = producers_map.get(event_type, [])
        ev_consumers = consumers_map.get(event_type, [])
        ev_refs = references_map.get(event_type, [])

        has_invalid_schema = any(v.schema_status == "invalid" for v in versions)
        has_invalid_example = any(v.example_status == "invalid" for v in versions)
        has_missing_example = any(v.example_status == "missing" for v in versions)

        if has_missing_example:
            warnings.append(
                f"Event `{event_type}` is missing one or more example files."
            )

        if has_invalid_schema:
            status = "invalid schema"
        elif has_invalid_example:
            status = "broken example"
        elif not ev_producers and not ev_consumers:
            status = "unused"
            warnings.append(
                f"Event `{event_type}` is unused (no producer or consumer found)."
            )
        elif not ev_producers:
            status = "no producer"
            warnings.append(f"Event `{event_type}` has no producer found in code.")
        elif not ev_consumers:
            status = "no consumer"
            warnings.append(f"Event `{event_type}` has no consumer found in code.")
        elif has_missing_example:
            status = "no example"
        else:
            status = "covered"

        events.append(
            EventCoverage(
                event_type=event_type,
                versions=versions,
                producers=ev_producers,
                consumers=ev_consumers,
                status=status,
                references=ev_refs,
            )
        )

    all_code_topics = sorted(set(producers_map.keys()) | set(consumers_map.keys()))
    uncontracted_topics: list[UncontractedTopic] = []
    for topic in all_code_topics:
        if topic not in known_event_types:
            t_prod = producers_map.get(topic, [])
            t_cons = consumers_map.get(topic, [])
            uncontracted_topics.append(
                UncontractedTopic(topic=topic, producers=t_prod, consumers=t_cons)
            )
            locs = ", ".join(t_prod + t_cons)
            errors.append(f"Topic `{topic}` used in code has no contract ({locs}).")

    service_routes, route_warnings = _extract_gateway_service_routes(root_path)
    warnings.extend(route_warnings)

    unmatched_openapi, openapi_warnings = _find_unmatched_openapi(c_dir, service_routes)
    warnings.extend(openapi_warnings)
    for spec in unmatched_openapi:
        warnings.append(
            f"OpenAPI spec `{spec}` has no matching service in gateway SERVICE_ROUTES."
        )

    return CoverageReport(
        events=events,
        uncontracted_topics=uncontracted_topics,
        unmatched_openapi=unmatched_openapi,
        warnings=warnings,
        errors=errors,
    )
