from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, exists, func, or_, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database import SessionLocal
from app.models.goods_receipt import GoodsReceipt, GoodsReceiptItem
from app.models.inventory import Inventory
from app.models.outbox import Outbox
from app.models.reconciliation import ReconciliationRun
from app.models.stock_ledger import CycleCountTask, StockAdjustment, StockLedger
from app.models.stock_reservation import StockReservation
from app.services.cache_service import invalidate_inventory_cache
from app.services.reconciliation_metrics import update_reconciliation_metrics
from app.services.stock_ledger_service import record_reconciliation_entry

logger = logging.getLogger(__name__)

ADJUSTMENT_REASONS = ("count_variance", "damage", "loss", "found", "other")
_RECONCILIATION_ADVISORY_LOCK_ID = 510001


class ReconciliationInProgressError(RuntimeError):
    """Raised when an apply reconciliation run is attempted while another is running."""


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _db_utc_dt(db: Session, dt: datetime) -> datetime:
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "sqlite":
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt.astimezone(UTC)


def _serialize_dt(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    utc_dt = _as_utc(dt)
    return utc_dt.isoformat().replace("+00:00", "Z")


@dataclass
class ReconciliationSummary:
    run_id: str
    mode: str
    status: str
    started_at: datetime
    finished_at: datetime
    duration_ms: float
    skus_checked: int
    mismatch_count: int
    stuck_outbox_count: int
    missing_ledger_count: int
    orphan_ledger_count: int
    repaired_count: int
    triggered_by: str
    within_time_limit: bool
    mismatches: list[dict[str, Any]]
    stuck_outbox: list[dict[str, Any]]
    missing_ledger_entries: list[dict[str, Any]]
    orphan_ledger_entries: list[dict[str, Any]]

    def format_summary(self) -> str:
        return (
            f"Reconciliation {self.run_id} ({self.mode}, status={self.status}) "
            f"checked {self.skus_checked} SKU/warehouse pairs in {self.duration_ms:.2f} ms: "
            f"mismatches={self.mismatch_count}, stuck_outbox={self.stuck_outbox_count}, "
            f"missing_ledger={self.missing_ledger_count}, orphan_ledger={self.orphan_ledger_count}, "
            f"repaired={self.repaired_count}"
        )


def _find_mismatches(db: Session) -> tuple[int, list[dict[str, Any]]]:
    """Compare Inventory on-hand and reserved against ledger & active reservation sums via GROUP BY."""
    inv_rows = db.query(Inventory).all()
    inv_map: dict[tuple[str, str], Inventory] = {
        (row.sku_id, row.warehouse_id): row for row in inv_rows
    }

    ledger_sum_rows = (
        db.query(
            StockLedger.sku_id,
            StockLedger.warehouse_id,
            func.coalesce(func.sum(StockLedger.change), 0),
        )
        .group_by(StockLedger.sku_id, StockLedger.warehouse_id)
        .all()
    )
    ledger_sum_map: dict[tuple[str, str], int] = {
        (str(sku), str(wh)): int(total) for sku, wh, total in ledger_sum_rows
    }

    reserved_sum_rows = (
        db.query(
            StockReservation.sku_id,
            StockReservation.warehouse_id,
            func.coalesce(func.sum(StockReservation.quantity), 0),
        )
        .filter(StockReservation.status == "ACTIVE")
        .group_by(StockReservation.sku_id, StockReservation.warehouse_id)
        .all()
    )
    reserved_sum_map: dict[tuple[str, str], int] = {
        (str(sku), str(wh)): int(total) for sku, wh, total in reserved_sum_rows
    }

    max_id_subq = (
        db.query(func.max(StockLedger.id).label("max_id"))
        .group_by(StockLedger.sku_id, StockLedger.warehouse_id)
        .subquery()
    )
    last_ledger_rows = (
        db.query(StockLedger)
        .join(max_id_subq, StockLedger.id == max_id_subq.c.max_id)
        .all()
    )
    last_ledger_map: dict[tuple[str, str], StockLedger] = {
        (row.sku_id, row.warehouse_id): row for row in last_ledger_rows
    }

    all_keys = sorted(inv_map.keys() | ledger_sum_map.keys() | reserved_sum_map.keys())
    mismatches: list[dict[str, Any]] = []

    for key in all_keys:
        sku_id, warehouse_id = key
        inv = inv_map.get(key)
        inv_on_hand = int(inv.quantity_on_hand) if inv is not None else 0
        inv_reserved = int(inv.reserved_quantity or 0) if inv is not None else 0
        ledger_sum = ledger_sum_map.get(key, 0)
        active_reserved = reserved_sum_map.get(key, 0)

        on_hand_diff = inv_on_hand - ledger_sum
        reserved_diff = inv_reserved - active_reserved

        if on_hand_diff != 0 or reserved_diff != 0:
            last_entry = last_ledger_map.get(key)
            mismatches.append(
                {
                    "sku_id": sku_id,
                    "warehouse_id": warehouse_id,
                    "inventory_on_hand": inv_on_hand,
                    "ledger_sum": ledger_sum,
                    "difference": on_hand_diff,
                    "inventory_reserved": inv_reserved,
                    "active_reservations_sum": active_reserved,
                    "reserved_difference": reserved_diff,
                    "inventory_missing": inv is None,
                    "last_ledger_entry": (
                        {
                            "id": int(last_entry.id),
                            "change": int(last_entry.change),
                            "quantity_before": int(last_entry.quantity_before),
                            "quantity_after": int(last_entry.quantity_after),
                            "reason": last_entry.reason,
                            "reference": last_entry.reference,
                            "changed_by": last_entry.changed_by,
                            "timestamp": _serialize_dt(last_entry.timestamp),
                        }
                        if last_entry is not None
                        else None
                    ),
                }
            )

    return len(all_keys), mismatches


def _find_stuck_outbox_rows(
    db: Session,
    *,
    now: datetime,
    threshold_seconds: int,
) -> list[dict[str, Any]]:
    cutoff_utc = now - timedelta(seconds=threshold_seconds)
    cutoff_db = _db_utc_dt(db, cutoff_utc)

    rows = (
        db.query(Outbox)
        .filter(
            Outbox.status.in_(["PENDING", "FAILED", "DEAD"]),
            Outbox.created_at <= cutoff_db,
        )
        .order_by(Outbox.created_at.asc(), Outbox.id.asc())
        .all()
    )

    stuck: list[dict[str, Any]] = []
    for row in rows:
        created_utc = _as_utc(row.created_at)
        age_seconds = max(0, int((now - created_utc).total_seconds()))
        stuck.append(
            {
                "id": row.id,
                "event_type": row.event_type,
                "aggregate_type": row.aggregate_type,
                "aggregate_id": row.aggregate_id,
                "status": row.status,
                "retry_count": int(row.retry_count),
                "created_at": _serialize_dt(row.created_at),
                "age_seconds": age_seconds,
            }
        )
    return stuck


def _find_missing_ledger_entries(db: Session) -> list[dict[str, Any]]:
    """Find goods receipts, approved/applied adjustments, and confirmed reservations lacking a StockLedger row."""
    missing: list[dict[str, Any]] = []

    # 1. Goods receipt line items with no matching StockLedger row
    gr_ledger_exists = exists().where(
        and_(
            StockLedger.reason == "goods_receipt",
            StockLedger.reference == GoodsReceipt.receipt_id,
            StockLedger.sku_id == GoodsReceiptItem.sku_id,
            StockLedger.warehouse_id == GoodsReceipt.warehouse_id,
        )
    )
    missing_gr = (
        db.query(GoodsReceiptItem, GoodsReceipt)
        .join(GoodsReceipt, GoodsReceipt.receipt_id == GoodsReceiptItem.receipt_id)
        .filter(GoodsReceipt.status == "received", ~gr_ledger_exists)
        .order_by(GoodsReceipt.receipt_id.asc(), GoodsReceiptItem.id.asc())
        .all()
    )
    for item, receipt in missing_gr:
        missing.append(
            {
                "record_type": "goods_receipt",
                "record_id": receipt.receipt_id,
                "sku_id": item.sku_id,
                "warehouse_id": receipt.warehouse_id,
                "expected_delta": int(item.quantity_received),
            }
        )

    # 2. Applied / approved stock adjustments with no matching StockLedger row
    adj_ledger_exists = exists().where(
        or_(
            StockLedger.id == StockAdjustment.ledger_entry_id,
            and_(
                StockLedger.sku_id == StockAdjustment.sku_id,
                StockLedger.warehouse_id == StockAdjustment.warehouse_id,
                StockLedger.reason == StockAdjustment.reason,
                or_(
                    StockLedger.reference == StockAdjustment.adjustment_id,
                    StockLedger.reference == StockAdjustment.count_id,
                ),
            ),
        )
    )
    missing_adj = (
        db.query(StockAdjustment)
        .filter(
            StockAdjustment.status.in_(["APPLIED", "APPROVED"]),
            StockAdjustment.variance != 0,
            ~adj_ledger_exists,
        )
        .order_by(StockAdjustment.adjustment_id.asc())
        .all()
    )
    for adj in missing_adj:
        missing.append(
            {
                "record_type": "stock_adjustment",
                "record_id": adj.adjustment_id,
                "sku_id": adj.sku_id,
                "warehouse_id": adj.warehouse_id,
                "expected_delta": int(adj.variance),
            }
        )

    # 3. Confirmed (COMMITTED) reservations with no matching StockLedger row
    res_ledger_exists = exists().where(
        and_(
            StockLedger.reason == "reservation_confirm",
            StockLedger.reference == StockReservation.reservation_id,
        )
    )
    missing_res = (
        db.query(StockReservation)
        .filter(StockReservation.status == "COMMITTED", ~res_ledger_exists)
        .order_by(StockReservation.reservation_id.asc())
        .all()
    )
    for res in missing_res:
        missing.append(
            {
                "record_type": "stock_reservation",
                "record_id": res.reservation_id,
                "sku_id": res.sku_id,
                "warehouse_id": res.warehouse_id,
                "expected_delta": -int(res.quantity),
            }
        )

    return missing


def _find_orphan_ledger_entries(db: Session) -> list[dict[str, Any]]:
    """Find StockLedger entries pointing at missing source records or missing Inventory."""
    orphans_by_id: dict[int, dict[str, Any]] = {}

    def _add(entry: StockLedger, missing_target: str) -> None:
        if int(entry.id) not in orphans_by_id:
            orphans_by_id[int(entry.id)] = {
                "ledger_id": int(entry.id),
                "sku_id": entry.sku_id,
                "warehouse_id": entry.warehouse_id,
                "change": int(entry.change),
                "reason": entry.reason,
                "reference": entry.reference,
                "missing_target": missing_target,
                "timestamp": _serialize_dt(entry.timestamp),
            }

    # 1. goods_receipt entries without a matching GoodsReceipt
    gr_exists = exists().where(GoodsReceipt.receipt_id == StockLedger.reference)
    for entry in (
        db.query(StockLedger)
        .filter(
            StockLedger.reason == "goods_receipt",
            or_(StockLedger.reference.is_(None), ~gr_exists),
        )
        .all()
    ):
        _add(entry, "goods_receipt")

    # 2. reservation_confirm entries without a matching StockReservation
    res_exists = exists().where(
        StockReservation.reservation_id == StockLedger.reference
    )
    for entry in (
        db.query(StockLedger)
        .filter(
            StockLedger.reason == "reservation_confirm",
            or_(StockLedger.reference.is_(None), ~res_exists),
        )
        .all()
    ):
        _add(entry, "stock_reservation")

    # 3. adjustment reason entries without a matching CycleCountTask or StockAdjustment
    count_exists = exists().where(CycleCountTask.count_id == StockLedger.reference)
    adj_exists = exists().where(StockAdjustment.adjustment_id == StockLedger.reference)
    for entry in (
        db.query(StockLedger)
        .filter(
            StockLedger.reason.in_(ADJUSTMENT_REASONS),
            or_(StockLedger.reference.is_(None), and_(~count_exists, ~adj_exists)),
        )
        .all()
    ):
        _add(entry, "stock_adjustment_or_cycle_count")

    # 4. reconciliation / opening_balance entries without a matching ReconciliationRun
    rec_exists = exists().where(ReconciliationRun.run_id == StockLedger.reference)
    for entry in (
        db.query(StockLedger)
        .filter(
            StockLedger.reason.in_(("reconciliation", "opening_balance")),
            or_(StockLedger.reference.is_(None), ~rec_exists),
        )
        .all()
    ):
        _add(entry, "reconciliation_run")

    # 5. Any ledger entry whose (sku_id, warehouse_id) has no Inventory record
    inv_exists = exists().where(
        and_(
            Inventory.sku_id == StockLedger.sku_id,
            Inventory.warehouse_id == StockLedger.warehouse_id,
        )
    )
    for entry in db.query(StockLedger).filter(~inv_exists).all():
        _add(entry, "inventory")

    return [orphans_by_id[k] for k in sorted(orphans_by_id)]


def _acquire_apply_lock(session: Session) -> bool:
    """Acquire the PostgreSQL transaction-scoped advisory lock for apply runs."""
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        return bool(
            session.execute(
                text("SELECT pg_try_advisory_xact_lock(:lock_id)"),
                {"lock_id": _RECONCILIATION_ADVISORY_LOCK_ID},
            ).scalar()
        )
    return True


def run_reconciliation(
    db: Session | None = None,
    *,
    apply: bool = False,
    triggered_by: str = "cli",
    stuck_outbox_seconds: int | None = None,
) -> ReconciliationSummary:
    """
    Reconcile Inventory on-hand & reserved quantities against StockLedger & active
    reservations, check stuck outbox rows, missing ledger entries, and orphan ledger
    entries. Dry-run by default; with apply=True writes correcting 'reconciliation'
    ledger entries and aligns Inventory in the same transaction.
    """
    threshold = (
        settings.RECONCILE_STUCK_OUTBOX_SECONDS
        if stuck_outbox_seconds is None
        else int(stuck_outbox_seconds)
    )
    if threshold <= 0:
        raise ValueError("stuck_outbox_seconds must be greater than zero")

    own_session = db is None
    session = db or SessionLocal()

    run_id = f"REC-{uuid4().hex[:12].upper()}"
    mode = "apply" if apply else "dry_run"
    started_at = datetime.now(UTC)
    perf_start = time.perf_counter()

    run = ReconciliationRun(
        run_id=run_id,
        mode=mode,
        status="RUNNING",
        started_at=started_at,
        triggered_by=triggered_by,
        summary_json="{}",
    )

    try:
        if apply:
            if not _acquire_apply_lock(session):
                raise ReconciliationInProgressError(
                    "Another reconciliation apply run is already in progress"
                )

            session.add(run)
            session.flush()

        skus_checked, mismatches = _find_mismatches(session)
        stuck_outbox = _find_stuck_outbox_rows(
            session,
            now=started_at,
            threshold_seconds=threshold,
        )
        missing_ledger = _find_missing_ledger_entries(session)
        orphan_ledger = _find_orphan_ledger_entries(session)

        repaired_count = 0
        repaired_cache_keys: list[tuple[str, str, int]] = []

        if apply and mismatches:
            effective_mismatches: list[dict[str, Any]] = []
            for mismatch in mismatches:
                sku_id = mismatch["sku_id"]
                warehouse_id = mismatch["warehouse_id"]

                inv = (
                    session.query(Inventory)
                    .filter(
                        Inventory.sku_id == sku_id,
                        Inventory.warehouse_id == warehouse_id,
                    )
                    .with_for_update()
                    .first()
                )
                # Re-read ledger and active reservations under the row lock so
                # movements committed after _find_mismatches are never overwritten.
                ledger_row = (
                    session.query(
                        func.count(StockLedger.id),
                        func.coalesce(func.sum(StockLedger.change), 0),
                    )
                    .filter(
                        StockLedger.sku_id == sku_id,
                        StockLedger.warehouse_id == warehouse_id,
                    )
                    .one()
                )
                ledger_count = int(ledger_row[0] or 0)
                ledger_sum = int(ledger_row[1] or 0)
                active_reserved = int(
                    session.query(func.coalesce(func.sum(StockReservation.quantity), 0))
                    .filter(
                        StockReservation.sku_id == sku_id,
                        StockReservation.warehouse_id == warehouse_id,
                        StockReservation.status == "ACTIVE",
                    )
                    .scalar()
                    or 0
                )

                if inv is not None and ledger_count == 0:
                    # Seeded/existing Inventory with no ledger history yet: preserve
                    # on-hand (floored at 0) by writing an opening_balance entry.
                    target_on_hand = max(0, int(inv.quantity_on_hand))
                    entry_reason = "opening_balance"
                else:
                    # Ledger is source of truth once ledger history exists (or when
                    # no Inventory row exists); floor at 0.
                    target_on_hand = max(0, ledger_sum) if inv is not None else 0
                    entry_reason = "reconciliation"

                inv_on_hand = int(inv.quantity_on_hand) if inv is not None else 0
                inv_reserved = int(inv.reserved_quantity or 0) if inv is not None else 0
                needs_on_hand_fix = target_on_hand != ledger_sum or (
                    inv is not None and inv_on_hand != target_on_hand
                )
                needs_reserved_fix = inv is not None and inv_reserved != active_reserved

                if needs_on_hand_fix or needs_reserved_fix:
                    effective_mismatches.append(
                        {
                            **mismatch,
                            "inventory_on_hand": inv_on_hand,
                            "ledger_sum": ledger_sum,
                            "difference": inv_on_hand - ledger_sum,
                            "inventory_reserved": inv_reserved,
                            "active_reservations_sum": active_reserved,
                            "reserved_difference": inv_reserved - active_reserved,
                        }
                    )
                    record_reconciliation_entry(
                        db=session,
                        sku_id=sku_id,
                        warehouse_id=warehouse_id,
                        inventory=inv,
                        ledger_sum=ledger_sum,
                        target_on_hand=target_on_hand,
                        target_reserved=active_reserved if inv is not None else None,
                        run_id=run_id,
                        reason=entry_reason,
                        changed_by=triggered_by,
                        timestamp=datetime.now(UTC),
                    )
                    repaired_count += 1
                    if inv is not None:
                        repaired_cache_keys.append(
                            (sku_id, warehouse_id, int(inv.version))
                        )

            mismatches = effective_mismatches

        finished_at = datetime.now(UTC)
        duration_ms = round((time.perf_counter() - perf_start) * 1000.0, 3)
        within_time_limit = (
            duration_ms / 1000.0
        ) <= settings.RECONCILE_MAX_DURATION_SECONDS

        if not within_time_limit:
            logger.warning(
                "Reconciliation run %s exceeded time limit %.2fs (took %.3fs)",
                run_id,
                settings.RECONCILE_MAX_DURATION_SECONDS,
                duration_ms / 1000.0,
            )

        summary_payload = {
            "within_time_limit": within_time_limit,
            "max_duration_seconds": settings.RECONCILE_MAX_DURATION_SECONDS,
            "stuck_outbox_threshold_seconds": threshold,
            "mismatches": mismatches,
            "stuck_outbox": stuck_outbox,
            "missing_ledger_entries": missing_ledger,
            "orphan_ledger_entries": orphan_ledger,
        }

        run.status = "COMPLETED"
        run.finished_at = finished_at
        run.duration_ms = duration_ms
        run.skus_checked = skus_checked
        run.mismatch_count = len(mismatches)
        run.stuck_outbox_count = len(stuck_outbox)
        run.missing_ledger_count = len(missing_ledger)
        run.orphan_ledger_count = len(orphan_ledger)
        run.repaired_count = repaired_count
        run.summary_json = json.dumps(summary_payload)

        if not apply:
            session.add(run)

        session.commit()
        session.refresh(run)

        for sku_id, warehouse_id, version in repaired_cache_keys:
            invalidate_inventory_cache(sku_id, warehouse_id, version=version)

        update_reconciliation_metrics(run)

        return ReconciliationSummary(
            run_id=run.run_id,
            mode=run.mode,
            status=run.status,
            started_at=run.started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
            skus_checked=skus_checked,
            mismatch_count=len(mismatches),
            stuck_outbox_count=len(stuck_outbox),
            missing_ledger_count=len(missing_ledger),
            orphan_ledger_count=len(orphan_ledger),
            repaired_count=repaired_count,
            triggered_by=triggered_by,
            within_time_limit=within_time_limit,
            mismatches=mismatches,
            stuck_outbox=stuck_outbox,
            missing_ledger_entries=missing_ledger,
            orphan_ledger_entries=orphan_ledger,
        )

    except Exception as exc:
        session.rollback()
        logger.exception("Reconciliation run %s failed: %s", run_id, exc)
        raise
    finally:
        if own_session:
            session.close()


def _run_to_dict(run: ReconciliationRun) -> dict[str, Any]:
    details = json.loads(run.summary_json or "{}")
    return {
        "run_id": run.run_id,
        "mode": run.mode,
        "status": run.status,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_ms": run.duration_ms,
        "skus_checked": int(run.skus_checked),
        "mismatch_count": int(run.mismatch_count),
        "stuck_outbox_count": int(run.stuck_outbox_count),
        "missing_ledger_count": int(run.missing_ledger_count),
        "orphan_ledger_count": int(run.orphan_ledger_count),
        "repaired_count": int(run.repaired_count),
        "triggered_by": run.triggered_by,
        "within_time_limit": bool(details.get("within_time_limit", True)),
        "mismatches": details.get("mismatches", []),
        "stuck_outbox": details.get("stuck_outbox", []),
        "missing_ledger_entries": details.get("missing_ledger_entries", []),
        "orphan_ledger_entries": details.get("orphan_ledger_entries", []),
    }


def get_latest_reconciliation_run(db: Session) -> dict[str, Any] | None:
    """Return the latest ReconciliationRun summary and mismatches, or None if none exist."""
    run = (
        db.query(ReconciliationRun)
        .order_by(ReconciliationRun.started_at.desc(), ReconciliationRun.run_id.desc())
        .first()
    )
    if run is None:
        return None
    return _run_to_dict(run)
