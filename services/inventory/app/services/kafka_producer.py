from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

from app.core.config import settings

if TYPE_CHECKING:
    from confluent_kafka import KafkaError

logger = logging.getLogger(__name__)


class KafkaPublishError(Exception):
    """Base exception for Kafka publish errors."""


class KafkaBrokerError(KafkaPublishError):
    """
    Raised when the Kafka broker is unreachable, down, or fails to acknowledge.
    Represents an infrastructure/network outage, NOT a defective event.
    """


class KafkaEventError(KafkaPublishError):
    """
    Raised when Kafka rejects an event due to payload defects (e.g. message too large).
    Represents a poison pill caused by the event itself.
    """


_BROKER_ERROR_CODES: set[int] | None = None


def _get_broker_error_codes() -> set[int]:
    """Lazily load confluent_kafka error codes so non-Kafka imports do not load cimpl."""
    global _BROKER_ERROR_CODES
    if _BROKER_ERROR_CODES is None:
        from confluent_kafka import KafkaError

        _BROKER_ERROR_CODES = {
            KafkaError._MSG_TIMED_OUT,
            KafkaError._TRANSPORT,
            KafkaError._ALL_BROKERS_DOWN,
            KafkaError._TIMED_OUT,
            KafkaError._QUEUE_FULL,
            KafkaError.REQUEST_TIMED_OUT,
            KafkaError.LEADER_NOT_AVAILABLE,
            KafkaError.NOT_LEADER_FOR_PARTITION,
            KafkaError.BROKER_NOT_AVAILABLE,
            KafkaError.NOT_ENOUGH_REPLICAS,
            KafkaError.NETWORK_EXCEPTION,
        }
    return _BROKER_ERROR_CODES


def classify_kafka_error(err: KafkaError) -> type[KafkaPublishError]:
    """Pick the exception class for a Kafka error, by its code (never its text)."""
    return (
        KafkaBrokerError if err.code() in _get_broker_error_codes() else KafkaEventError
    )


def is_broker_error(exc: Exception) -> bool:
    """
    True for a broker outage, False for a defect in the event itself.

    Anything we can't classify counts as an outage: it is retried forever but
    never dead-lettered, so an unexpected error can't silently lose an event.
    """
    return not isinstance(exc, KafkaEventError)


class KafkaEventPublisher:
    """
    Real Kafka publisher used by the outbox relay.

    There is deliberately NO in-memory fallback here:
    - if confluent-kafka is missing, the import above fails at startup;
    - if the broker does not acknowledge a message, publish() raises,
      so the relay leaves the event in the outbox and retries later.

    The test fake lives in tests/fakes.py.
    """

    def __init__(self, bootstrap_servers: Optional[str] = None):
        from confluent_kafka import Producer

        self.bootstrap_servers = bootstrap_servers or settings.KAFKA_BOOTSTRAP_SERVERS
        self._producer = Producer(
            {
                "bootstrap.servers": self.bootstrap_servers,
                "client.id": "inventory-outbox-relay",
                "acks": "all",
                "retries": 3,
                "socket.timeout.ms": 3000,
                "message.timeout.ms": 5000,
            }
        )

    def publish(self, topic: str, key: str, value: str) -> bool:
        """Publish one message and wait for Kafka's acknowledgement."""
        from confluent_kafka import KafkaException

        delivery_errors = []

        def _on_delivery(err, msg):
            if err is not None:
                delivery_errors.append(err)
            else:
                logger.info(
                    "Delivered to %s [%s] @ offset %s",
                    msg.topic(),
                    msg.partition(),
                    msg.offset(),
                )

        try:
            self._producer.produce(
                topic=topic,
                key=key.encode("utf-8") if key else None,
                value=value.encode("utf-8"),
                on_delivery=_on_delivery,
            )
        except KafkaException as exc:
            err = exc.args[0]
            raise classify_kafka_error(err)(
                f"Message rejected by Kafka: {err}"
            ) from exc
        except BufferError as exc:
            # Local queue full: the broker isn't draining it.
            raise KafkaBrokerError(f"Could not enqueue message: {exc}") from exc

        remaining = self._producer.flush(timeout=5.0)

        if remaining > 0:
            # Drop undelivered messages. Delivery stays at-least-once; consumers dedupe on event_id.
            try:
                self._producer.purge()
            except Exception:
                logger.warning(
                    "Failed to purge undelivered Kafka messages", exc_info=True
                )
            raise KafkaBrokerError(
                f"Kafka did not acknowledge {remaining} message(s) within 5s"
            )

        if delivery_errors:
            err = delivery_errors[0]
            raise classify_kafka_error(err)(f"Delivery failed: {err}")

        return True
