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
        "def emit_low_stock(producer):\n"
        '    producer.produce("inventory.stock.low", value="ok")\n',
        encoding="utf-8",
    )

    cons_file = tmp_path / "services" / "inventory" / "app" / "services" / "stock_consumer.py"
    cons_file.write_text(
        'TOPICS = ["inventory.stock.low"]\n'
        "def start(consumer):\n"
        "    consumer.subscribe(TOPICS)\n",
        encoding="utf-8",
    )

    ml_prod = tmp_path / "ml-services" / "demand" / "app" / "publisher.py"
    ml_prod.parent.mkdir(parents=True, exist_ok=True)
    ml_prod.write_text(
        'EVENT = "forecast.batch.completed"\n'
        "def publish_batch(producer):\n"
        "    producer.publish(EVENT)\n",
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
        "def send_rogue(producer):\n"
        '    producer.produce("rogue.topic.uncontracted")\n',
        encoding="utf-8",
    )

    report = build_coverage_report(repo)
    assert [t.topic for t in report.uncontracted_topics] == ["rogue.topic.uncontracted"]
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_publish_event_and_two_part_topic_detected(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    auth = repo / "services" / "platform" / "app" / "services" / "auth_service.py"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text(
        "async def lock_user(bus):\n"
        '    await bus.publish_event("platform.user.locked", {"user_id": "1"})\n',
        encoding="utf-8",
    )

    prod_data = repo / "data-platform" / "validation" / "produce_test_data.py"
    prod_data.parent.mkdir(parents=True, exist_ok=True)
    prod_data.write_text(
        'RAW_TOPIC = "sales.raw"\n'
        "def send_raw(producer):\n"
        '    producer.produce(RAW_TOPIC, value="row")\n',
        encoding="utf-8",
    )

    report = build_coverage_report(repo)
    found = {t.topic: t for t in report.uncontracted_topics}
    assert "platform.user.locked" in found
    assert any("auth_service.py:2" in loc for loc in found["platform.user.locked"].producers)
    assert "sales.raw" in found
    assert any("produce_test_data.py:3" in loc for loc in found["sales.raw"].producers)
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_consumer_file_that_also_produces_assigns_roles_by_call(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    events_dir = repo / "contracts" / "events"
    examples_dir = events_dir / "examples"

    _write_json(
        events_dir / "supplierportal.shipment.dispatched.v1.json",
        _event_schema("supplierportal.shipment.dispatched", 1, "shipment_id"),
    )
    _write_json(
        examples_dir / "supplierportal.shipment.dispatched.v1.json",
        {
            "event_type": "supplierportal.shipment.dispatched",
            "event_version": 1,
            "payload": {"shipment_id": "S-1"},
        },
    )
    _write_json(
        events_dir / "eta.shipment.predicted.v1.json",
        _event_schema("eta.shipment.predicted", 1, "shipment_id"),
    )
    _write_json(
        examples_dir / "eta.shipment.predicted.v1.json",
        {
            "event_type": "eta.shipment.predicted",
            "event_version": 1,
            "payload": {"shipment_id": "S-1"},
        },
    )

    consumer_file = repo / "ml-services" / "eta-prediction" / "src" / "stream_consumer.py"
    consumer_file.parent.mkdir(parents=True, exist_ok=True)
    consumer_file.write_text(
        'INPUT_TOPIC = "supplierportal.shipment.dispatched"\n'
        'OUTPUT_TOPIC = "eta.shipment.predicted"\n'
        "def run(consumer, producer):\n"
        "    consumer.subscribe([INPUT_TOPIC])\n"
        '    producer.produce(OUTPUT_TOPIC, value="{}")\n',
        encoding="utf-8",
    )

    report = build_coverage_report(repo)
    by_type = {e.event_type: e for e in report.events}

    dispatched = by_type["supplierportal.shipment.dispatched"]
    assert dispatched.status == "no producer"
    assert dispatched.producers == []
    assert any("stream_consumer.py:4" in loc for loc in dispatched.consumers)

    predicted = by_type["eta.shipment.predicted"]
    assert predicted.status == "no consumer"
    assert predicted.consumers == []
    assert any("stream_consumer.py:5" in loc for loc in predicted.producers)


def test_comparison_only_file_is_reference_not_producer(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    events_dir = repo / "contracts" / "events"
    examples_dir = events_dir / "examples"

    _write_json(
        events_dir / "iot.anomaly.detected.v1.json",
        _event_schema("iot.anomaly.detected", 1, "sensor_id"),
    )
    _write_json(
        examples_dir / "iot.anomaly.detected.v1.json",
        {
            "event_type": "iot.anomaly.detected",
            "event_version": 1,
            "payload": {"sensor_id": "SN-1"},
        },
    )

    # Cross-file settings consumer in api-gateway
    gw_config = repo / "services" / "api-gateway" / "app" / "core" / "config.py"
    gw_config.write_text(
        "class Settings:\n"
        "    SERVICE_ROUTES: dict[str, str] = {\n"
        '        "/api/v1/inventory": "http://localhost:8001",\n'
        "    }\n"
        "    KAFKA_TOPICS: list[str] = [\n"
        '        "iot.anomaly.detected",\n'
        "    ]\n"
        "settings = Settings()\n",
        encoding="utf-8",
    )
    gw_consumer = (
        repo / "services" / "api-gateway" / "app" / "services" / "realtime" / "kafka_consumer.py"
    )
    gw_consumer.parent.mkdir(parents=True, exist_ok=True)
    gw_consumer.write_text(
        "from app.core.config import settings\n"
        "def start(consumer):\n"
        "    consumer.subscribe(settings.KAFKA_TOPICS)\n",
        encoding="utf-8",
    )

    severity_file = (
        repo / "services" / "api-gateway" / "app" / "services" / "realtime" / "severity.py"
    )
    severity_file.write_text(
        "def classify(event_type: str) -> str:\n"
        '    if event_type == "iot.anomaly.detected":\n'
        '        return "high"\n'
        '    return "low"\n',
        encoding="utf-8",
    )

    report = build_coverage_report(repo)
    anomaly = {e.event_type: e for e in report.events}["iot.anomaly.detected"]
    assert anomaly.producers == []
    assert any("kafka_consumer.py:3" in loc for loc in anomaly.consumers)
    assert any("severity.py:2" in loc for loc in anomaly.references)
    assert anomaly.status == "no producer"


def test_ordinary_kafka_config_and_logger_strings_ignored(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    kp = repo / "services" / "supplier-portal" / "app" / "services" / "kafka_producer.py"
    kp.parent.mkdir(parents=True, exist_ok=True)
    kp.write_text(
        "import logging\n"
        'logger = logging.getLogger("supplier_portal.kafka.producer")\n'
        "def make_producer(Producer):\n"
        "    return Producer({\n"
        '        "ssl.ca.location": "/etc/ssl/certs/ca.pem",\n'
        '        "queue.buffering.max.ms": 50,\n'
        "    })\n",
        encoding="utf-8",
    )

    report = build_coverage_report(repo)
    assert report.uncontracted_topics == []
    assert report.has_errors is False
    assert main(["coverage", "--repo-root", str(repo)]) == 0


def test_broken_example_triggers_nonzero_exit(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    _write_json(
        repo / "contracts" / "events" / "examples" / "inventory.stock.low.v2.json",
        {"event_type": "inventory.stock.low", "event_version": 2, "payload": {}},
    )

    report = build_coverage_report(repo)
    by_type = {e.event_type: e for e in report.events}
    assert by_type["inventory.stock.low"].status == "broken example"
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_invalid_json_schema_with_deleted_example_exits_nonzero(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    schema_path = repo / "contracts" / "events" / "inventory.stock.low.v1.json"
    schema_path.write_text("{not valid json", encoding="utf-8")
    (repo / "contracts" / "events" / "examples" / "inventory.stock.low.v1.json").unlink()

    report = build_coverage_report(repo)
    inv = {e.event_type: e for e in report.events}["inventory.stock.low"]
    v1 = [v for v in inv.versions if v.version == "v1"][0]
    assert v1.schema_status == "invalid"
    assert v1.example_status == "missing"
    assert inv.status == "invalid schema"
    assert any("json_parse_error" in err for err in report.errors)
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_invalid_json_schema_definition_exits_nonzero(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    _write_json(
        repo / "contracts" / "events" / "inventory.stock.low.v1.json",
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "not-a-real-json-schema-type",
        },
    )

    report = build_coverage_report(repo)
    assert any("invalid_schema" in err for err in report.errors)
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_missing_envelope_reports_error(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    (repo / "contracts" / "events" / "envelope.v1.json").unlink()

    report = build_coverage_report(repo)
    assert any("missing_envelope" in err for err in report.errors)
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_broken_orphan_example_reports_error(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    _write_json(
        repo / "contracts" / "events" / "examples" / "ghost.event.created.v1.json",
        {"payload": {}},
    )

    report = build_coverage_report(repo)
    assert any("ghost.event.created.v1.json" in err for err in report.errors)
    assert report.has_errors is True
    assert main(["coverage", "--repo-root", str(repo)]) == 1


def test_openapi_json_spec_checked_and_non_openapi_json_skipped(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    openapi_dir = repo / "contracts" / "openapi"
    _write_json(
        openapi_dir / "audit_contract.json",
        {
            "openapi": "3.1.0",
            "info": {"title": "Audit API", "version": "1.0.0"},
            "paths": {
                "/api/v1/audit/logs": {},
                "/api/v1/audit/exports": {},
            },
        },
    )
    _write_json(openapi_dir / "helper_metadata.json", {"owner": "platform"})

    report = build_coverage_report(repo)
    assert "openapi/audit_contract.json" in report.unmatched_openapi
    assert "openapi/helper_metadata.json" not in report.unmatched_openapi


def test_no_example_status_and_always_warn_when_missing_example(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    # Remove example for covered event -> status becomes "no example" + warning
    (repo / "contracts" / "events" / "examples" / "inventory.stock.low.v2.json").unlink()
    # Remove example for producer-only event -> status stays "no consumer", warning STILL emitted
    (repo / "contracts" / "events" / "examples" / "forecast.batch.completed.v1.json").unlink()

    report = build_coverage_report(repo)
    by_type = {e.event_type: e for e in report.events}
    assert by_type["inventory.stock.low"].status == "no example"
    assert by_type["forecast.batch.completed"].status == "no consumer"
    assert any("inventory.stock.low" in w and "missing" in w for w in report.warnings)
    assert any("forecast.batch.completed" in w and "missing" in w for w in report.warnings)


def test_unparseable_python_file_emits_warning(tmp_path: Path) -> None:
    repo = _build_fixture_repo(tmp_path)
    broken_py = repo / "services" / "inventory" / "app" / "services" / "broken.py"
    broken_py.write_text("def broken(:\n", encoding="utf-8")

    report = build_coverage_report(repo)
    assert any("broken.py" in w for w in report.warnings)


def test_wrong_repo_root_exits_two(tmp_path: Path, capsys) -> None:
    rc = main(["coverage", "--repo-root", str(tmp_path)])
    assert rc == 2
    assert "Events directory not found" in capsys.readouterr().err
