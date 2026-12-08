import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace


def test_non_kafka_startup_and_relay_di_work_without_confluent_kafka():
    """Fresh Python process with confluent_kafka blocked must import app.main and OutboxRelay."""
    service_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.setdefault("DATABASE_URL", "sqlite:///./inventory_unit.db")
    script = (
        "import sys; "
        "sys.modules['confluent_kafka'] = None; "
        "import app.services.kafka_producer as kp; "
        "import app.services.outbox_relay as relay_mod; "
        "import app.main as main_mod; "
        "from tests.fakes import InMemoryKafkaPublisher; "
        "assert main_mod.app is not None; "
        "assert kp.is_broker_error(RuntimeError('boom')) is True; "
        "pub = InMemoryKafkaPublisher(); "
        "relay = relay_mod.OutboxRelay(publisher=pub); "
        "assert relay.publisher is pub"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(service_dir),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout


def test_kafka_publisher_and_error_classification_when_dependency_available(
    monkeypatch,
):
    """When confluent_kafka is available, KafkaEventPublisher and classify_kafka_error work."""
    produced: list[dict] = []

    class FakeKafkaError:
        _MSG_TIMED_OUT = -192
        _TRANSPORT = -195
        _ALL_BROKERS_DOWN = -187
        _TIMED_OUT = -185
        _QUEUE_FULL = -184
        REQUEST_TIMED_OUT = 7
        LEADER_NOT_AVAILABLE = 5
        NOT_LEADER_FOR_PARTITION = 6
        BROKER_NOT_AVAILABLE = 8
        NOT_ENOUGH_REPLICAS = 19
        NETWORK_EXCEPTION = 13
        MSG_SIZE_TOO_LARGE = 10

        def __init__(self, code: int):
            self._code = code

        def code(self) -> int:
            return self._code

    class FakeKafkaException(Exception):
        pass

    class FakeProducer:
        def __init__(self, conf: dict):
            self.conf = conf

        def produce(self, topic, key, value, on_delivery=None):
            produced.append({"topic": topic, "key": key, "value": value})
            if on_delivery is not None:
                msg = SimpleNamespace(
                    topic=lambda: topic,
                    partition=lambda: 0,
                    offset=lambda: 1,
                )
                on_delivery(None, msg)

        def flush(self, timeout: float = 5.0) -> int:
            return 0

        def purge(self) -> None:
            return None

    fake_confluent = SimpleNamespace(
        KafkaError=FakeKafkaError,
        KafkaException=FakeKafkaException,
        Producer=FakeProducer,
    )
    monkeypatch.setitem(sys.modules, "confluent_kafka", fake_confluent)

    import app.services.kafka_producer as kp

    monkeypatch.setattr(kp, "_BROKER_ERROR_CODES", None)

    assert (
        kp.classify_kafka_error(FakeKafkaError(FakeKafkaError._MSG_TIMED_OUT))
        is kp.KafkaBrokerError
    )
    assert (
        kp.classify_kafka_error(FakeKafkaError(FakeKafkaError.MSG_SIZE_TOO_LARGE))
        is kp.KafkaEventError
    )

    pub = kp.KafkaEventPublisher(bootstrap_servers="localhost:9092")
    assert pub.publish("inventory.stock.low", "SKU-000123", '{"ok":true}') is True
    assert len(produced) == 1
    assert produced[0]["topic"] == "inventory.stock.low"
