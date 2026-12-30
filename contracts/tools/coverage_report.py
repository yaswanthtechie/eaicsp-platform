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

# Canonical dot-separated topic name: e.g. inventory.stock.low, iot.anomaly.detected
TOPIC_RE = re.compile(r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*){2,}$")

# Non-topic dotted prefixes commonly seen in Python code and logger names
IGNORED_TOPIC_PREFIXES = (
    "app.",
    "api_gateway.",
    "services.",
    "contracts.",
    "data_platform.",
    "data_validator.",
    "sqlalchemy.",
    "pydantic.",
    "fastapi.",
    "uvicorn.",
    "logging.",
    "pytest.",
    "jsonschema.",
    "http.",
    "https.",
    "localhost.",
    "confluent_kafka.",
)

# Common librdkafka / confluent-kafka client config keys (not Kafka topics)
KAFKA_CONFIG_KEYS = {
    "auto.offset.reset",
    "enable.auto.commit",
    "enable.auto.offset.store",
    "enable.partition.eof",
    "message.timeout.ms",
    "session.timeout.ms",
    "socket.timeout.ms",
    "max.poll.interval.ms",
    "heartbeat.interval.ms",
    "request.timeout.ms",
    "delivery.timeout.ms",
    "metadata.max.age.ms",
    "fetch.wait.max.ms",
    "linger.ms",
}

PRODUCER_HINTS = (
    "produce(",
    "publish(",
    "send(",
    "send_and_wait(",
    "emit(",
    "event_type",
    "producer",
    "kafkaproducer",
)
CONSUMER_HINTS = (
    "subscribe(",
    "consume(",
    "consumer",
    "kafkaconsumer",
    "kafka_topics",
    "consume_topics",
    "topics=",
)
EXAMPLE_ERROR_RULES = {
    "json_parse_error",
    "envelope_validation",
    "example_schema_validation",
    "unresolved_ref",
}


@dataclass
class VersionCoverage:
    version: str
    schema_file: str
    example_file: str
    example_status: str  # "valid" | "invalid" | "missing"
    example_errors: list[str] = field(default_factory=list)


@dataclass
class EventCoverage:
    event_type: str
    versions: list[VersionCoverage]
    producers: list[str]
    consumers: list[str]
    status: str  # "covered" | "no example" | "no producer" | "no consumer" | "unused" | "broken example"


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
            "| Event Type | Versions | Examples | Producers | Consumers | Status |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- |")

        if self.events:
            for ev in self.events:
                versions_str = ", ".join(v.version for v in ev.versions)
                examples_str = ", ".join(
                    f"{v.version}: {v.example_status}" for v in ev.versions
                )
                producers_str = ", ".join(f"`{p}`" for p in ev.producers) or "—"
                consumers_str = ", ".join(f"`{c}`" for c in ev.consumers) or "—"
                lines.append(
                    f"| `{ev.event_type}` | {versions_str} | {examples_str} "
                    f"| {producers_str} | {consumers_str} | **{ev.status}** |"
                )
        else:
            lines.append("| _None_ | — | — | — | — | — |")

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


def _load_event_schemas_and_examples(
    contracts_dir: Path,
) -> tuple[dict[str, list[VersionCoverage]], list[str]]:
    """Reuse T1 event_checker registry and validation findings."""
    events_dir = contracts_dir / "events"
    if not events_dir.is_dir():
        return {}, []

    findings = check_events(str(contracts_dir))
    registry = _load_registry(str(events_dir))

    missing_examples: set[str] = set()
    example_errors_by_file: dict[str, list[str]] = {}
    for f in findings:
        if f.rule == "missing_example":
            missing_examples.add(f.file)
        elif f.file.startswith("events/examples/") and f.rule in EXAMPLE_ERROR_RULES:
            example_errors_by_file.setdefault(f.file, []).append(
                f"{f.field}: {f.message}"
            )

    grouped: dict[str, list[VersionCoverage]] = {}
    errors: list[str] = []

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
        ex_errs = example_errors_by_file.get(rel_example, [])

        if rel_schema in missing_examples:
            ex_status = "missing"
        elif ex_errs:
            ex_status = "invalid"
            errors.append(
                f"Example `{rel_example}` failed validation against `{rel_schema}`: "
                + "; ".join(ex_errs)
            )
        else:
            ex_status = "valid"

        grouped.setdefault(str(event_type), []).append(
            VersionCoverage(
                version=version_label,
                schema_file=rel_schema,
                example_file=rel_example,
                example_status=ex_status,
                example_errors=ex_errs,
            )
        )

    for versions in grouped.values():
        versions.sort(
            key=lambda v: int(v.version.lstrip("v")) if v.version.lstrip("v").isdigit() else 0
        )

    return grouped, errors


def _classify_role(file_path: Path, context_text: str) -> str:
    """Classify a topic reference as producer or consumer from filename and nearby code."""
    name_lower = file_path.name.lower()
    ctx_lower = context_text.lower()

    if "consumer" in name_lower:
        return "consumer"
    if "producer" in name_lower:
        return "producer"

    has_consumer = any(hint in ctx_lower for hint in CONSUMER_HINTS)
    has_producer = any(hint in ctx_lower for hint in PRODUCER_HINTS)

    if has_consumer and not has_producer:
        return "consumer"
    if has_producer and not has_consumer:
        return "producer"
    if has_consumer:
        return "consumer"
    return "producer"


def _has_kafka_context(file_path: Path, context_text: str) -> bool:
    name_lower = file_path.name.lower()
    if "consumer" in name_lower or "producer" in name_lower or "kafka" in name_lower:
        return True
    ctx_lower = context_text.lower()
    return any(h in ctx_lower for h in PRODUCER_HINTS) or any(
        h in ctx_lower for h in CONSUMER_HINTS
    )


def _is_candidate_topic(value: str) -> bool:
    if not TOPIC_RE.match(value):
        return False
    if value in KAFKA_CONFIG_KEYS:
        return False
    if value.startswith(IGNORED_TOPIC_PREFIXES):
        return False
    if value.endswith((".py", ".json", ".yaml", ".yml", ".csv", ".txt", ".sql", ".dlq")):
        return False
    return True


def _scan_code_for_topics(
    repo_root: Path,
    known_event_types: set[str],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Scan services/, ml-services/, data-platform/ read-only for topic references."""
    producers: dict[str, list[str]] = {}
    consumers: dict[str, list[str]] = {}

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

                file_path = Path(dirpath) / filename
                try:
                    source = file_path.read_text(encoding="utf-8-sig")
                except (OSError, UnicodeDecodeError):
                    continue

                try:
                    tree = ast.parse(source, filename=str(file_path))
                except SyntaxError:
                    continue

                lines = source.splitlines()
                rel_path = file_path.relative_to(repo_root).as_posix()

                for node in ast.walk(tree):
                    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                        continue
                    val = node.value.strip()
                    if not val:
                        continue

                    lineno = getattr(node, "lineno", 1)
                    start = max(0, lineno - 15)
                    end = min(len(lines), lineno + 3)
                    context = "\n".join(lines[start:end])

                    is_known = val in known_event_types
                    if not is_known:
                        if not _is_candidate_topic(val):
                            continue
                        if not _has_kafka_context(file_path, context):
                            continue

                    role = _classify_role(file_path, context)
                    loc = f"{rel_path}:{lineno}"
                    target = consumers if role == "consumer" else producers
                    bucket = target.setdefault(val, [])
                    if loc not in bucket:
                        bucket.append(loc)

    return producers, consumers


def _extract_gateway_service_routes(repo_root: Path) -> dict[str, str]:
    """Parse SERVICE_ROUTES from api-gateway config.py read-only via AST."""
    config_path = repo_root / GATEWAY_CONFIG_REL
    if not config_path.is_file():
        return {}

    try:
        source = config_path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(config_path))
    except (OSError, UnicodeDecodeError, SyntaxError):
        return {}

    for node in ast.walk(tree):
        target_name = None
        value_node = None

        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value_node = node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(
            node.targets[0], ast.Name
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
            return routes

    return {}


def _find_unmatched_openapi(contracts_dir: Path, service_routes: dict[str, str]) -> list[str]:
    """List OpenAPI files in contracts/openapi/ with no matching gateway SERVICE_ROUTES entry."""
    openapi_dir = contracts_dir / "openapi"
    if not openapi_dir.is_dir():
        return []

    route_prefixes = list(service_routes.keys())
    route_segments = {
        prefix.rstrip("/").split("/")[-1].lower().replace("_", "-")
        for prefix in route_prefixes
        if prefix.strip("/")
    }

    unmatched: list[str] = []
    for filename in sorted(os.listdir(openapi_dir)):
        if not filename.endswith((".yaml", ".yml")):
            continue
        filepath = openapi_dir / filename
        if not filepath.is_file():
            continue

        stem = Path(filename).stem.lower().replace("_", "-")
        # Strip common suffixes like "-service", "-api", ".v1"
        normalized_stem = re.sub(r"(\.v\d+|-(service|api))$", "", stem)

        matched = normalized_stem in route_segments or stem in route_segments

        if not matched:
            try:
                with open(filepath, "r", encoding="utf-8-sig") as f:
                    spec = load_yaml(f)
            except Exception:
                spec = None

            if isinstance(spec, dict) and isinstance(spec.get("paths"), dict):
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

    return unmatched


def build_coverage_report(
    repo_root: str | Path,
    contracts_dir: str | Path | None = None,
) -> CoverageReport:
    """Build the full read-only contract coverage report for a repository."""
    root_path = Path(repo_root).resolve()
    c_dir = Path(contracts_dir).resolve() if contracts_dir else (root_path / "contracts")

    grouped_schemas, errors = _load_event_schemas_and_examples(c_dir)
    known_event_types = set(grouped_schemas.keys())

    producers_map, consumers_map = _scan_code_for_topics(root_path, known_event_types)

    events: list[EventCoverage] = []
    warnings: list[str] = []

    for event_type in sorted(grouped_schemas.keys()):
        versions = grouped_schemas[event_type]
        ev_producers = producers_map.get(event_type, [])
        ev_consumers = consumers_map.get(event_type, [])

        has_invalid_example = any(v.example_status == "invalid" for v in versions)
        has_missing_example = any(v.example_status == "missing" for v in versions)

        if has_invalid_example:
            status = "broken example"
        elif not ev_producers and not ev_consumers:
            status = "unused"
            warnings.append(f"Event `{event_type}` is unused (no producer or consumer found).")
        elif not ev_producers:
            status = "no producer"
            warnings.append(f"Event `{event_type}` has no producer found in code.")
        elif not ev_consumers:
            status = "no consumer"
            warnings.append(f"Event `{event_type}` has no consumer found in code.")
        elif has_missing_example:
            status = "no example"
            warnings.append(f"Event `{event_type}` is missing one or more example files.")
        else:
            status = "covered"

        events.append(
            EventCoverage(
                event_type=event_type,
                versions=versions,
                producers=ev_producers,
                consumers=ev_consumers,
                status=status,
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

    service_routes = _extract_gateway_service_routes(root_path)
    unmatched_openapi = _find_unmatched_openapi(c_dir, service_routes)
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
