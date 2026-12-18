from datetime import UTC

from prometheus_client import CollectorRegistry, Gauge
from sqlalchemy.orm import Session

from app.models.reconciliation import ReconciliationRun

REGISTRY = CollectorRegistry(auto_describe=False)

RECONCILIATION_MISMATCH_COUNT = Gauge(
    "inventory_reconciliation_mismatches",
    "Number of SKU/warehouse inventory vs ledger mismatches in the latest reconciliation run.",
    registry=REGISTRY,
)

RECONCILIATION_STUCK_OUTBOX_COUNT = Gauge(
    "inventory_reconciliation_stuck_outbox_rows",
    "Number of outbox rows stuck unpublished past threshold in the latest reconciliation run.",
    registry=REGISTRY,
)

RECONCILIATION_MISSING_LEDGER_COUNT = Gauge(
    "inventory_reconciliation_missing_ledger_entries",
    "Number of stock-changing records missing a stock ledger entry in the latest reconciliation run.",
    registry=REGISTRY,
)

RECONCILIATION_ORPHAN_LEDGER_COUNT = Gauge(
    "inventory_reconciliation_orphan_ledger_entries",
    "Number of stock ledger entries pointing at missing source records in the latest reconciliation run.",
    registry=REGISTRY,
)

RECONCILIATION_LAST_RUN_DURATION_SECONDS = Gauge(
    "inventory_reconciliation_last_run_duration_seconds",
    "Duration in seconds of the latest completed stock reconciliation run.",
    registry=REGISTRY,
)

RECONCILIATION_LAST_RUN_TIMESTAMP_SECONDS = Gauge(
    "inventory_reconciliation_last_run_timestamp_seconds",
    "Unix epoch timestamp in seconds when the latest reconciliation run finished.",
    registry=REGISTRY,
)


def update_reconciliation_metrics(run: ReconciliationRun) -> None:
    """Update Prometheus gauges from a ReconciliationRun record."""
    RECONCILIATION_MISMATCH_COUNT.set(int(run.mismatch_count or 0))
    RECONCILIATION_STUCK_OUTBOX_COUNT.set(int(run.stuck_outbox_count or 0))
    RECONCILIATION_MISSING_LEDGER_COUNT.set(int(run.missing_ledger_count or 0))
    RECONCILIATION_ORPHAN_LEDGER_COUNT.set(int(run.orphan_ledger_count or 0))
    RECONCILIATION_LAST_RUN_DURATION_SECONDS.set(
        round(float(run.duration_ms or 0.0) / 1000.0, 6)
    )
    ts_dt = run.finished_at or run.started_at
    if ts_dt is not None:
        if ts_dt.tzinfo is None:
            ts_dt = ts_dt.replace(tzinfo=UTC)
        RECONCILIATION_LAST_RUN_TIMESTAMP_SECONDS.set(ts_dt.timestamp())


def sync_reconciliation_metrics_from_db(db: Session) -> None:
    """Refresh Prometheus gauges from the latest completed reconciliation run in DB."""
    latest = (
        db.query(ReconciliationRun)
        .filter(ReconciliationRun.status == "COMPLETED")
        .order_by(ReconciliationRun.started_at.desc(), ReconciliationRun.run_id.desc())
        .first()
    )
    if latest is not None:
        update_reconciliation_metrics(latest)
