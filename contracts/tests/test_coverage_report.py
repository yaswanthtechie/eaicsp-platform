import json
from pathlib import Path

from contract_check import main
from tools.coverage_report import build_coverage_report


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _envelope_schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "envelope.v1.json",
        "type": "object",
        "required": ["event_type", "event_version", "payload"],
        "properties": {
            "event_type": {"type": "string"},
            "event_version": {"type": "integer"},
            "payload": {"type": "object"},
        },
    }


def _event_schema(event_type: str, version: int, required_field: str = "id") -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "allOf": [
            {"$ref": "envelope.v1.json"},
            {
                "type": "object",
                "properties": {
                    "event_type": {"const": event_type},
                    "event_version": {"const": version},
                    "payload": {
                        "type": "object",
                        "required": [required_field],
                        "properties": {required_field: {"type": "string"}},
                    },
                },
            },
        ],
    }


def _build_fixture_repo(tmp_path: Path) -> Path:
    events_dir = tmp_path / "contracts" / "events"
    examples_dir = events_dir / "examples"
    openapi_dir = tmp_path / "contracts" / "openapi"

    _write_json(events_dir / "envelope.v1.json", _envelope_schema())

    # 1. Covered topic with multiple versions (v1 + v2)
    _write_json(
        events_dir / "inventory.stock.low.v1.json",
        _event_schema("inventory.stock.low", 1, "sku"),
    )
    _write_json(
        examples_dir / "inventory.stock.low.v1.json",
        {"event_type": "inventory.stock.low", "event_version": 1, "payload": {"sku": "SKU-1"}},
    )
    _write_json(
        events_dir / "inventory.stock.low.v2.json",
        _event_schema("inventory.stock.low", 2, "sku"),
    )
    _write_json(
        examples_dir / "inventory.stock.low.v2.json",
        {"event_type": "inventory.stock.low", "event_version": 2, "payload": {"sku": "SKU-2"}},
    )

    # 2. Unused schema (warning only)
    _write_json(
        events_dir / "compliance.audit.archived.v1.json",
        _event_schema("compliance.audit.archived", 1, "audit_id"),
    )
    _write_json(
        examples_dir / "compliance.audit.archived.v1.json",
        {
            "event_type": "compliance.audit.archived",
            "event_version": 1,
            "payload": {"audit_id": "A-1"},
        },
    )

    # 3. Producer-only topic ("no consumer" -> warning only)
    _write_json(
        events_dir / "forecast.batch.completed.v1.json",
        _event_schema("forecast.batch.completed", 1, "batch_id"),
    )
    _write_json(
        examples_dir / "forecast.batch.completed.v1.json",
        {
            "event_type": "forecast.batch.completed",
            "event_version": 1,
            "payload": {"batch_id": "B-1"},
        },
    )

    # Services code: producer & consumer for inventory.stock.low, producer for forecast.batch.completed
    prod_file = tmp_path / "services" / "inventory" / "app" / "services" / "events.py"
    prod_file.parent.mkdir(parents=True, exist_ok=True)
    prod_file.write_text(
        'def emit_low_stock(producer):\n'
        '    producer.produce("inventory.stock.low", event_type="inventory.stock.low")\n',
        encoding="utf-8",
    )

    cons_file = tmp_path / "services" / "inventory" / "app" / "services" / "stock_consumer.py"
    cons_file.write_text(
        'TOPICS = ["inventory.stock.low"]\n'
        'def start(consumer):\n'
        '    consumer.subscribe(TOPICS)\n',
        encoding="utf-8",
    )

    ml_prod = tmp_path / "ml-services" / "demand" / "app" / "publisher.py"
    ml_prod.parent.mkdir(parents=True, exist_ok=True)
    ml_prod.write_text(
        'EVENT = "forecast.batch.completed"\n'
        'def publish_batch(producer):\n'
        '    producer.publish(EVENT)\n',
        encoding="utf-8",
    )

    # Gateway config + OpenAPI specs
    gw_config = tmp_path / "services" / "api-gateway" / "app" / "core" / "config.py"
    gw_config.parent.mkdir(parents=True, exist_ok=True)
    gw_config.write_text(
        "class Settings:\n"
        "    SERVICE_ROUTES: dict[str, str] = {\n"
        '        "/api/v1/inventory": "http://localhost:8001",\n'
        "    }\n",
        encoding="utf-8",
    )

    openapi_dir.mkdir(parents=True, exist_ok=True)
    (openapi_dir / "inventory.yaml").write_text(
        "openapi: 3.1.0\npaths:\n  /api/v1/inventory/items: {}\n",
        encoding="utf-8",
    )
    (openapi_dir / "orphan-service.yaml").write_text(
        "openapi: 3.1.0\npaths:\n  /api/v1/orphan/ping: {}\n",
        encoding="utf-8",
    )

    return tmp_path


def test_fixture_repo_warnings_only_exit_zero(tmp_path: Path, capsys) -> None:
    repo = _build_fixture_repo(tmp_path)
    report = build_coverage_report(repo)

    by_type = {e.event_type: e for e in report.events}
    assert by_type["inventory.stock.low"].status == "covered"
    assert [v.version for v in by_type["inventory.stock.low"].versions] == ["v1", "v2"]
    assert by_type["compliance.audit.archived"].status == "unused"
    assert by_type["forecast.batch.completed"].status == "no consumer"
    assert report.uncontracted_topics == []
    assert report.unmatched_openapi == ["openapi/orphan-service.yaml"]
    assert report.has_errors is False

    rc = main(["coverage", "--repo-root", str(repo), "--format", "json"])
    assert rc == 0
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["summary"]["errors"] == 0


def test_topic_without_contract_triggers_nonzero_exit(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    rogue = repo / "data-platform" / "etl" / "rogue_producer.py"
    rogue.parent.mkdir(parents=True, exist_ok=True)
    rogue.write_text(
        'def send_rogue(producer):\n'
        '    producer.produce("rogue.topic.uncontracted")\n',
        encoding="utf-8",
    )

    report = build_coverage_report(repo)
    assert [t.topic for t in report.uncontracted_topics] == ["rogue.topic.uncontracted"]
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_broken_example_triggers_nonzero_exit(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    # Break v2 example by removing required "sku"
    _write_json(
        repo / "contracts" / "events" / "examples" / "inventory.stock.low.v2.json",
        {"event_type": "inventory.stock.low", "event_version": 2, "payload": {}},
    )

    report = build_coverage_report(repo)
    by_type = {e.event_type: e for e in report.events}
    assert by_type["inventory.stock.low"].status == "broken example"
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1
