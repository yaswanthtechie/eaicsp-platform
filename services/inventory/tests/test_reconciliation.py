import json
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker

from app.cli import main as cli_main
from app.core.auth import verify_token
from app.core.config import settings
from app.main import app
from app.models.goods_receipt import GoodsReceipt, GoodsReceiptItem
from app.models.inventory import Inventory
from app.models.outbox import Outbox
from app.models.purchase_order import PurchaseOrder
from app.models.reconciliation import ReconciliationRun
from app.models.stock_ledger import StockAdjustment, StockLedger
from app.models.stock_lot import StockLot
from app.models.stock_reservation import StockReservation
from app.services.reconciliation_service import run_reconciliation
from app.services.stock_ledger_service import apply_stock_change
from tests.conftest import TestingSessionLocal, _as_user, test_engine


def _seed_inv(
    db_session,
    *,
    sku_id: str = "SKU-000901",
    warehouse_id: str = "WH-BLR-01",
    qty: int = 0,
    reserved: int = 0,
) -> Inventory:
    inv = Inventory(
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        product_name=f"Widget {sku_id}",
        category="Hardware",
        quantity_on_hand=qty,
        reserved_quantity=reserved,
        lead_time_days=5,
        safety_stock=10,
        version=1,
    )
    db_session.add(inv)
    db_session.commit()
    db_session.refresh(inv)
    return inv


def test_migration_015_creates_reconciliation_runs_table(tmp_path):
    db_file = tmp_path / "reconcile_mig.db"
    db_url = f"sqlite:///{db_file}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert "reconciliation_runs" in set(inspector.get_table_names())
    cols = {c["name"] for c in inspector.get_columns("reconciliation_runs")}
    assert {
        "run_id",
        "mode",
        "status",
        "started_at",
        "finished_at",
        "duration_ms",
        "skus_checked",
        "mismatch_count",
        "stuck_outbox_count",
        "missing_ledger_count",
        "orphan_ledger_count",
        "repaired_count",
        "summary_json",
    }.issubset(cols)


def test_clean_data_gives_zero_mismatches(db_session):
    inv = _seed_inv(db_session, sku_id="SKU-000901", qty=0)
    db_session.add(
        PurchaseOrder(
            po_id="PO-2026-000901",
            sku_id="SKU-000901",
            warehouse_id="WH-BLR-01",
            supplier_id="SUP-00045",
            quantity=50,
            unit_cost=10.0,
            expected_cost=500.0,
            status="received",
            approval_status="approved",
        )
    )
    receipt = GoodsReceipt(
        receipt_id="GR-2026-000901",
        po_id="PO-2026-000901",
        supplier_id="SUP-00045",
        warehouse_id="WH-BLR-01",
        received_by="1",
        status="received",
    )
    gr_item = GoodsReceiptItem(
        receipt_id="GR-2026-000901",
        sku_id="SKU-000901",
        quantity_received=50,
        unit_cost=10.0,
    )
    db_session.add_all([receipt, gr_item])
    apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=50,
        reason="goods_receipt",
        reference="GR-2026-000901",
    )
    apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=-10,
        reason="decrement",
    )
    db_session.commit()

    summary = run_reconciliation(db=db_session, apply=False, triggered_by="pytest")
    assert summary.status == "COMPLETED"
    assert summary.mode == "dry_run"
    assert summary.skus_checked == 1
    assert summary.mismatch_count == 0
    assert summary.stuck_outbox_count == 0
    assert summary.missing_ledger_count == 0
    assert summary.orphan_ledger_count == 0
    assert summary.repaired_count == 0
    assert summary.mismatches == []


def test_planted_drift_dry_run_and_idempotent_apply_repair(db_session):
    inv = _seed_inv(db_session, sku_id="SKU-000902", qty=0)
    last_entry = apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=50,
        reason="decrement",  # clean non-referenced movement
    )
    db_session.commit()

    # Plant drift directly in DB, bypassing apply_stock_change
    db_session.execute(
        text(
            "UPDATE inventory SET quantity_on_hand = 42, reserved_quantity = 3 "
            "WHERE sku_id = 'SKU-000902' AND warehouse_id = 'WH-BLR-01'"
        )
    )
    db_session.commit()

    # 1. Dry run detects mismatch with exact difference and last ledger entry, writes nothing
    ledger_count_before = db_session.query(StockLedger).count()
    dry = run_reconciliation(db=db_session, apply=False, triggered_by="pytest")
    assert dry.mismatch_count == 1
    assert dry.repaired_count == 0
    m = dry.mismatches[0]
    assert m["sku_id"] == "SKU-000902"
    assert m["warehouse_id"] == "WH-BLR-01"
    assert m["inventory_on_hand"] == 42
    assert m["ledger_sum"] == 50
    assert m["difference"] == -8
    assert m["inventory_reserved"] == 3
    assert m["active_reservations_sum"] == 0
    assert m["reserved_difference"] == 3
    assert m["last_ledger_entry"]["id"] == last_entry.id

    db_session.expire_all()
    assert db_session.query(StockLedger).count() == ledger_count_before
    inv_after_dry = db_session.query(Inventory).filter_by(sku_id="SKU-000902").one()
    assert inv_after_dry.quantity_on_hand == 42
    assert inv_after_dry.reserved_quantity == 3

    # 2. Apply aligns Inventory to ledger_sum (ledger is source of truth)
    repaired = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert repaired.mode == "apply"
    assert repaired.mismatch_count == 1
    assert repaired.repaired_count == 1

    db_session.expire_all()
    assert db_session.query(StockLedger).count() == ledger_count_before

    # Original ledger entry was never edited or deleted
    orig = db_session.query(StockLedger).filter_by(id=last_entry.id).one()
    assert orig.change == 50

    inv_after_repair = db_session.query(Inventory).filter_by(sku_id="SKU-000902").one()
    assert inv_after_repair.quantity_on_hand == 50
    assert inv_after_repair.reserved_quantity == 0

    # 3. Rerun right after repair finds zero mismatches; running repair twice changes nothing
    rerun = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert rerun.mismatch_count == 0
    assert rerun.repaired_count == 0
    assert db_session.query(StockLedger).count() == ledger_count_before


def test_negative_ledger_floor_writes_correcting_ledger_entry(db_session):
    _seed_inv(db_session, sku_id="SKU-000912", qty=10)
    db_session.add(
        StockLedger(
            sku_id="SKU-000912",
            warehouse_id="WH-BLR-01",
            change=-5,
            quantity_before=0,
            quantity_after=0,
            reason="decrement",
            changed_by="system",
            timestamp=datetime.now(UTC),
        )
    )
    db_session.commit()

    repaired = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert repaired.mismatch_count == 1
    assert repaired.repaired_count == 1

    db_session.expire_all()
    inv_after = db_session.query(Inventory).filter_by(sku_id="SKU-000912").one()
    assert inv_after.quantity_on_hand == 0

    rec_entry = (
        db_session.query(StockLedger)
        .filter_by(sku_id="SKU-000912", reason="reconciliation")
        .one()
    )
    assert rec_entry.reference == repaired.run_id
    assert rec_entry.change == 5
    assert rec_entry.quantity_before == -5
    assert rec_entry.quantity_after == 0

    rerun = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert rerun.mismatch_count == 0
    assert rerun.repaired_count == 0


def test_concurrent_apply_advisory_lock_refuses_second_run(
    client, db_session, monkeypatch
):
    from app.services import reconciliation_service
    from app.services.reconciliation_service import ReconciliationInProgressError

    monkeypatch.setattr(
        reconciliation_service, "_acquire_apply_lock", lambda _session: False
    )

    with pytest.raises(ReconciliationInProgressError, match="already in progress"):
        run_reconciliation(db=db_session, apply=True, triggered_by="pytest")

    resp = client.post("/api/v1/inventory/reconciliation/run?apply=true")
    assert resp.status_code == 409

    # Dry run does not require the apply advisory lock
    dry_resp = client.post("/api/v1/inventory/reconciliation/run?apply=false")
    assert dry_resp.status_code == 200


@pytest.mark.integration
def test_concurrent_apply_advisory_lock_postgres(client, db_session):
    if test_engine.dialect.name != "postgresql":
        pytest.skip("Integration test requires PostgreSQL")

    from app.services.reconciliation_service import _RECONCILIATION_ADVISORY_LOCK_ID

    db_session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_id)"),
        {"lock_id": _RECONCILIATION_ADVISORY_LOCK_ID},
    )
    resp = client.post("/api/v1/inventory/reconciliation/run?apply=true")
    assert resp.status_code == 409


def test_apply_rereads_fresh_ledger_sum_under_lock_and_skips_stale_mismatch(
    db_session, monkeypatch
):
    from app.services import reconciliation_service

    # Scenario A: a +100 receipt committed after _find_mismatches so DB now agrees (150 == 150)
    inv_synced = _seed_inv(db_session, sku_id="SKU-000913", qty=0)
    apply_stock_change(
        db=db_session,
        inventory=inv_synced,
        delta=150,
        reason="decrement",
    )
    # Scenario B: drift existed (142 vs 150) after +100 receipt, while stale snapshot says 50
    inv_drifted = _seed_inv(db_session, sku_id="SKU-000914", qty=0)
    apply_stock_change(
        db=db_session,
        inventory=inv_drifted,
        delta=150,
        reason="decrement",
    )
    db_session.commit()
    db_session.execute(
        text(
            "UPDATE inventory SET quantity_on_hand = 142 "
            "WHERE sku_id = 'SKU-000914' AND warehouse_id = 'WH-BLR-01'"
        )
    )
    db_session.commit()

    stale_mismatches = [
        {
            "sku_id": "SKU-000913",
            "warehouse_id": "WH-BLR-01",
            "inventory_on_hand": 50,
            "ledger_sum": 50,
            "difference": 0,
            "inventory_reserved": 0,
            "active_reservations_sum": 0,
            "reserved_difference": 0,
            "last_ledger_entry": None,
        },
        {
            "sku_id": "SKU-000914",
            "warehouse_id": "WH-BLR-01",
            "inventory_on_hand": 42,
            "ledger_sum": 50,
            "difference": -8,
            "inventory_reserved": 0,
            "active_reservations_sum": 0,
            "reserved_difference": 0,
            "last_ledger_entry": None,
        },
    ]
    monkeypatch.setattr(
        reconciliation_service,
        "_find_mismatches",
        lambda _db: (2, stale_mismatches),
    )

    repaired = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    # SKU-000913 is skipped (no longer mismatches); only SKU-000914 is repaired to fresh 150
    assert repaired.mismatch_count == 1
    assert repaired.repaired_count == 1

    db_session.expire_all()
    assert (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000913")
        .one()
        .quantity_on_hand
        == 150
    )
    assert (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000914")
        .one()
        .quantity_on_hand
        == 150
    )
    assert db_session.query(StockLedger).filter_by(reason="reconciliation").count() == 0


def test_opening_balance_created_for_seeded_inventory_without_ledger_history(
    db_session,
):
    _seed_inv(db_session, sku_id="SKU-000915", qty=500)
    assert db_session.query(StockLedger).filter_by(sku_id="SKU-000915").count() == 0

    repaired = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert repaired.mismatch_count == 1
    assert repaired.repaired_count == 1

    db_session.expire_all()
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000915").one()
    assert inv.quantity_on_hand == 500

    ob_entry = (
        db_session.query(StockLedger)
        .filter_by(sku_id="SKU-000915", reason="opening_balance")
        .one()
    )
    assert ob_entry.change == 500
    assert ob_entry.quantity_before == 0
    assert ob_entry.quantity_after == 500
    assert ob_entry.reference == repaired.run_id

    # Second apply finds zero mismatches and changes nothing
    rerun = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert rerun.mismatch_count == 0
    assert rerun.repaired_count == 0
    assert rerun.orphan_ledger_count == 0
    assert (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000915")
        .one()
        .quantity_on_hand
        == 500
    )
    assert db_session.query(StockLedger).filter_by(sku_id="SKU-000915").count() == 1


def test_metrics_requires_bearer_prefix_when_token_configured(client, monkeypatch):
    monkeypatch.setenv("METRICS_BEARER_TOKEN", "secret-metrics-token")

    assert client.get("/metrics").status_code == 401
    assert (
        client.get(
            "/metrics", headers={"Authorization": "secret-metrics-token"}
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/metrics", headers={"Authorization": "Bearer secret-metrics-token"}
        ).status_code
        == 200
    )


def test_stuck_outbox_missing_and_orphan_ledger_detection(db_session):
    inv = _seed_inv(db_session, sku_id="SKU-000903", qty=0)
    now = datetime.now(UTC).replace(tzinfo=None)

    # Stuck outbox (old PENDING and old FAILED) vs healthy (fresh PENDING and old PUBLISHED)
    db_session.add_all(
        [
            Outbox(
                id="outbox-stuck-pending",
                event_type="inventory.stock.low",
                aggregate_type="inventory",
                aggregate_id="SKU-000903:WH-BLR-01",
                payload=json.dumps({"ok": 1}),
                status="PENDING",
                created_at=now - timedelta(seconds=600),
            ),
            Outbox(
                id="outbox-stuck-failed",
                event_type="inventory.po.approved",
                aggregate_type="purchase_order",
                aggregate_id="PO-2026-000903",
                payload=json.dumps({"ok": 1}),
                status="FAILED",
                retry_count=3,
                created_at=now - timedelta(seconds=500),
            ),
            Outbox(
                id="outbox-fresh-pending",
                event_type="inventory.stock.low",
                aggregate_type="inventory",
                aggregate_id="SKU-000903:WH-BLR-01",
                payload=json.dumps({"ok": 1}),
                status="PENDING",
                created_at=now - timedelta(seconds=10),
            ),
            Outbox(
                id="outbox-old-published",
                event_type="inventory.stock.low",
                aggregate_type="inventory",
                aggregate_id="SKU-000903:WH-BLR-01",
                payload=json.dumps({"ok": 1}),
                status="PUBLISHED",
                created_at=now - timedelta(seconds=900),
                published_at=now - timedelta(seconds=895),
            ),
        ]
    )

    # Missing ledger entries:
    # 1) GoodsReceipt with no ledger row
    db_session.add(
        GoodsReceipt(
            receipt_id="GR-2026-000903",
            po_id="PO-2026-000903",
            supplier_id="SUP-00045",
            warehouse_id="WH-BLR-01",
            received_by="1",
            status="received",
        )
    )
    db_session.add(
        GoodsReceiptItem(
            receipt_id="GR-2026-000903",
            sku_id="SKU-000903",
            quantity_received=15,
            unit_cost=10.0,
        )
    )
    # 2) APPROVED StockAdjustment with no ledger row
    db_session.add(
        StockAdjustment(
            adjustment_id="ADJ-MISSING-001",
            sku_id="SKU-000903",
            warehouse_id="WH-BLR-01",
            system_quantity=10,
            counted_quantity=14,
            variance=4,
            variance_percent=40.0,
            reason="count_variance",
            status="APPROVED",
            requires_approval=True,
            requested_by="1",
            ledger_entry_id=None,
        )
    )
    # 3) COMMITTED StockReservation with no ledger row
    db_session.add(
        StockReservation(
            reservation_id="res-missing-ledger-1",
            sku_id="SKU-000903",
            warehouse_id="WH-BLR-01",
            quantity=5,
            status="COMMITTED",
        )
    )

    # Orphan ledger entries:
    # 1) goods_receipt pointing to nonexistent GR
    apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=20,
        reason="goods_receipt",
        reference="GR-2026-999999",
    )
    # 2) reservation_confirm pointing to nonexistent reservation
    apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=-5,
        reason="reservation_confirm",
        reference="nonexistent-res-999",
    )
    # 3) ledger entry for SKU with no Inventory row
    db_session.add(
        StockLedger(
            sku_id="SKU-000999",
            warehouse_id="WH-BLR-01",
            change=7,
            quantity_before=0,
            quantity_after=7,
            reason="decrement",
            changed_by="system",
            timestamp=now,
        )
    )
    db_session.commit()

    summary = run_reconciliation(
        db=db_session,
        apply=False,
        triggered_by="pytest",
        stuck_outbox_seconds=300,
    )
    assert {r["id"] for r in summary.stuck_outbox} == {
        "outbox-stuck-pending",
        "outbox-stuck-failed",
    }
    assert {
        (m["record_type"], m["record_id"]) for m in summary.missing_ledger_entries
    } == {
        ("goods_receipt", "GR-2026-000903"),
        ("stock_adjustment", "ADJ-MISSING-001"),
        ("stock_reservation", "res-missing-ledger-1"),
    }
    assert {
        (o["missing_target"], o["reference"]) for o in summary.orphan_ledger_entries
    } == {
        ("goods_receipt", "GR-2026-999999"),
        ("stock_reservation", "nonexistent-res-999"),
        ("inventory", None),
    }


def test_reconciliation_routes_auth_precedence_and_metrics(client, db_session):
    route_paths = [
        getattr(route, "path", "") for route in app.routes if hasattr(route, "path")
    ]
    latest_idx = route_paths.index("/api/v1/inventory/reconciliation/latest")
    run_idx = route_paths.index("/api/v1/inventory/reconciliation/run")
    catchall_idx = route_paths.index("/api/v1/inventory/{sku_id}/{warehouse_id}")
    assert latest_idx < catchall_idx
    assert run_idx < catchall_idx

    # No run yet -> 404
    not_found = client.get("/api/v1/inventory/reconciliation/latest")
    assert not_found.status_code == 404

    inv = _seed_inv(db_session, sku_id="SKU-000904", qty=0)
    apply_stock_change(db=db_session, inventory=inv, delta=30, reason="decrement")
    db_session.commit()
    db_session.execute(
        text(
            "UPDATE inventory SET quantity_on_hand = 25 "
            "WHERE sku_id = 'SKU-000904' AND warehouse_id = 'WH-BLR-01'"
        )
    )
    db_session.commit()

    # Dry run via API (warehouse_manager has inventory:write)
    dry_resp = client.post("/api/v1/inventory/reconciliation/run")
    assert dry_resp.status_code == 200
    dry_data = dry_resp.json()
    assert dry_data["mode"] == "dry_run"
    assert dry_data["mismatch_count"] == 1
    assert dry_data["repaired_count"] == 0

    # Analyst (inventory:read only) can read latest, cannot trigger run
    app.dependency_overrides[verify_token] = _as_user("analyst")
    latest_resp = client.get("/api/v1/inventory/reconciliation/latest")
    assert latest_resp.status_code == 200
    assert latest_resp.json()["run_id"] == dry_data["run_id"]

    forbidden_run = client.post("/api/v1/inventory/reconciliation/run")
    assert forbidden_run.status_code == 403

    # Restore warehouse_manager and apply repair via API
    app.dependency_overrides[verify_token] = _as_user("warehouse_manager")
    apply_resp = client.post(
        "/api/v1/inventory/reconciliation/run",
        params={"apply": True},
    )
    assert apply_resp.status_code == 200
    assert apply_resp.json()["mode"] == "apply"
    assert apply_resp.json()["repaired_count"] == 1

    # Prometheus /metrics exposes required gauges
    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    body = metrics_resp.text
    assert "inventory_reconciliation_mismatches 1.0" in body
    assert "inventory_reconciliation_stuck_outbox_rows 0.0" in body
    assert "inventory_reconciliation_last_run_duration_seconds " in body
    assert "inventory_reconciliation_last_run_timestamp_seconds " in body

    # Rerun reflects 0 mismatches on /metrics
    clean_resp = client.post("/api/v1/inventory/reconciliation/run")
    assert clean_resp.status_code == 200
    assert clean_resp.json()["mismatch_count"] == 0
    metrics_resp2 = client.get("/metrics")
    assert "inventory_reconciliation_mismatches 0.0" in metrics_resp2.text


def test_cli_reconcile_dry_run_and_apply(db_session, monkeypatch, capsys):
    inv = _seed_inv(db_session, sku_id="SKU-000905", qty=0)
    apply_stock_change(db=db_session, inventory=inv, delta=20, reason="decrement")
    db_session.commit()
    db_session.execute(
        text(
            "UPDATE inventory SET quantity_on_hand = 18 "
            "WHERE sku_id = 'SKU-000905' AND warehouse_id = 'WH-BLR-01'"
        )
    )
    db_session.commit()

    monkeypatch.setattr(
        "app.services.reconciliation_service.SessionLocal", TestingSessionLocal
    )

    rc_dry = cli_main(["reconcile"])
    assert rc_dry == 0
    out_dry = capsys.readouterr().out
    assert "dry_run" in out_dry
    assert "mismatches=1" in out_dry
    assert "repaired=0" in out_dry

    rc_apply = cli_main(["reconcile", "--apply"])
    assert rc_apply == 0
    out_apply = capsys.readouterr().out
    assert "apply" in out_apply
    assert "repaired=1" in out_apply

    latest = (
        db_session.query(ReconciliationRun)
        .order_by(ReconciliationRun.started_at.desc())
        .first()
    )
    assert latest is not None
    assert latest.triggered_by == "cli"


def test_reconciliation_uses_set_based_queries_and_meets_time_limit(db_session):
    items = [
        Inventory(
            sku_id=f"SKU-{idx:06d}",
            warehouse_id="WH-BLR-01",
            product_name=f"Scale SKU {idx}",
            category="Hardware",
            quantity_on_hand=100,
            lead_time_days=5,
            safety_stock=10,
            version=1,
        )
        for idx in range(1, 201)
    ]
    ledgers = [
        StockLedger(
            sku_id=f"SKU-{idx:06d}",
            warehouse_id="WH-BLR-01",
            change=100,
            quantity_before=0,
            quantity_after=100,
            reason="decrement",
            changed_by="system",
            timestamp=datetime.now(UTC),
        )
        for idx in range(1, 201)
    ]
    db_session.add_all(items)
    db_session.add_all(ledgers)
    db_session.commit()

    select_queries: list[str] = []

    def _capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            select_queries.append(statement)

    event.listen(test_engine, "before_cursor_execute", _capture)
    try:
        summary = run_reconciliation(db=db_session, apply=False, triggered_by="bench")
    finally:
        event.remove(test_engine, "before_cursor_execute", _capture)

    assert summary.skus_checked == 200
    assert summary.mismatch_count == 0
    assert summary.within_time_limit is True
    assert (summary.duration_ms / 1000.0) <= settings.RECONCILE_MAX_DURATION_SECONDS
    # Constant number of set-based SQL queries regardless of SKU count (never 1 per SKU)
    assert len(select_queries) <= 15


@pytest.mark.parametrize("delta, expected", [(-10, 490), (100, 600)])
def test_seeded_stock_with_movements_keeps_opening_balance(db_session, delta, expected):
    inv = _seed_inv(db_session, sku_id="SKU-000916", qty=500)
    apply_stock_change(db=db_session, inventory=inv, delta=delta, reason="decrement")
    db_session.commit()

    assert run_reconciliation(db=db_session, apply=True).repaired_count == 1
    db_session.expire_all()
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000916").one()
    assert inv.quantity_on_hand == expected
    opening = db_session.query(StockLedger).filter_by(reason="opening_balance").one()
    assert opening.change == 500

    rerun = run_reconciliation(db=db_session, apply=True)
    assert (rerun.mismatch_count, rerun.repaired_count) == (0, 0)


def _plant_drift(db_session, *, ledger: int, on_hand: int, reserved: int = 0) -> None:
    inv = _seed_inv(db_session, sku_id="SKU-000917", qty=0)
    apply_stock_change(db=db_session, inventory=inv, delta=ledger, reason="decrement")
    inv.quantity_on_hand = on_hand
    inv.reserved_quantity = reserved
    db_session.commit()


def _assert_left_for_review(db_session, reason: str, on_hand: int) -> None:
    ledger_rows = db_session.query(StockLedger).count()
    result = run_reconciliation(db=db_session, apply=True)
    assert result.repaired_count == 0
    assert [m["review_reason"] for m in result.mismatches] == [reason]
    db_session.expire_all()
    assert db_session.query(StockLedger).count() == ledger_rows
    assert db_session.query(Inventory).one().quantity_on_hand == on_hand
    assert run_reconciliation(db=db_session).mismatch_count == 1


def test_repair_below_active_reservations_is_left_for_review(db_session):
    _plant_drift(db_session, ledger=30, on_hand=100, reserved=50)
    db_session.add(
        StockReservation(
            reservation_id="RES-000917",
            sku_id="SKU-000917",
            warehouse_id="WH-BLR-01",
            quantity=50,
            status="ACTIVE",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    db_session.commit()
    _assert_left_for_review(db_session, "below_active_reservations", 100)


def test_repair_that_disagrees_with_lots_is_left_for_review(db_session):
    _plant_drift(db_session, ledger=70, on_hand=50)
    db_session.add(
        StockLot(
            sku_id="SKU-000917",
            warehouse_id="WH-BLR-01",
            lot_number="LOT-000917",
            quantity_on_hand=50,
            quantity_reserved=0,
        )
    )
    db_session.commit()
    _assert_left_for_review(db_session, "lot_total_mismatch", 50)


def test_ledger_stock_without_inventory_row_is_left_for_review(db_session):
    db_session.add(
        StockLedger(
            sku_id="SKU-000918",
            warehouse_id="WH-BLR-01",
            change=80,
            quantity_before=0,
            quantity_after=80,
            reason="opening_stock",
            changed_by="1",
        )
    )
    db_session.commit()

    result = run_reconciliation(db=db_session, apply=True)
    assert result.repaired_count == 0
    assert result.mismatches[0]["review_reason"] == "inventory_missing"
    assert db_session.query(StockLedger).count() == 1


def test_api_run_records_user_id_not_email(client, db_session):
    _seed_inv(db_session, sku_id="SKU-000919", qty=5)
    app.dependency_overrides[verify_token] = lambda: {
        "user_id": 7,
        "email": "someone@example.com",
        "role": "warehouse_manager",
        "permissions": ["inventory:read", "inventory:write"],
    }
    resp = client.post("/api/v1/inventory/reconciliation/run?apply=true")
    assert resp.status_code == 200
    assert resp.json()["triggered_by"] == "7"
    assert db_session.query(StockLedger).one().changed_by == "7"


def test_apply_query_count_does_not_grow_per_sku(db_session):
    for idx in range(100):
        _seed_inv(db_session, sku_id=f"SKU-{idx:06d}", qty=10)

    selects = []

    def count_selects(_conn, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(test_engine, "before_cursor_execute", count_selects)
    try:
        assert run_reconciliation(db=db_session, apply=True).repaired_count == 100
    finally:
        event.remove(test_engine, "before_cursor_execute", count_selects)
    assert len(selects) < 40


@pytest.mark.parametrize("recreate_qty", [0, 100])
def test_delete_and_recreate_inventory_does_not_resurrect_old_stock(
    db_session, recreate_qty
):
    from app.schemas.inventory import InventoryCreate
    from app.services.inventory_service import create_inventory, delete_inventory

    sku_id = f"SKU-00092{recreate_qty}"
    create_inventory(
        db=db_session,
        inventory=InventoryCreate(
            sku_id=sku_id,
            product_name="Deletable Item",
            warehouse_id="WH-BLR-01",
            category="General",
            quantity_on_hand=50,
            lead_time_days=5,
            safety_stock=10,
            warehouse_type="local",
        ),
    )
    assert delete_inventory(db=db_session, sku_id=sku_id, warehouse_id="WH-BLR-01")
    assert (
        db_session.query(StockLot)
        .filter_by(sku_id=sku_id, warehouse_id="WH-BLR-01")
        .count()
        == 0
    )

    create_inventory(
        db=db_session,
        inventory=InventoryCreate(
            sku_id=sku_id,
            product_name="Deletable Item",
            warehouse_id="WH-BLR-01",
            category="General",
            quantity_on_hand=recreate_qty,
            lead_time_days=5,
            safety_stock=10,
            warehouse_type="local",
        ),
    )

    repaired = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert repaired.repaired_count == 0
    assert repaired.mismatch_count == 0

    db_session.expire_all()
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id=sku_id, warehouse_id="WH-BLR-01")
        .one()
    )
    assert inv.quantity_on_hand == recreate_qty


def test_missing_ledger_entry_prevents_repair_and_flags_review_reason(db_session):
    inv = _seed_inv(db_session, sku_id="SKU-000921", qty=0)
    apply_stock_change(db=db_session, inventory=inv, delta=50, reason="decrement")
    inv.quantity_on_hand = 65
    db_session.add(
        StockAdjustment(
            adjustment_id="ADJ-MISSING-921",
            sku_id="SKU-000921",
            warehouse_id="WH-BLR-01",
            system_quantity=50,
            counted_quantity=65,
            variance=15,
            variance_percent=30.0,
            reason="found",
            status="APPLIED",
            requires_approval=True,
            requested_by="1",
            approved_by="1",
            ledger_entry_id=None,
            created_at=datetime.now(UTC),
        )
    )
    db_session.commit()

    result = run_reconciliation(db=db_session, apply=True, triggered_by="pytest")
    assert result.repaired_count == 0
    assert [m["review_reason"] for m in result.mismatches] == ["missing_ledger_entry"]

    db_session.expire_all()
    assert (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000921")
        .one()
        .quantity_on_hand
        == 65
    )


def _import_stock(db_session, qty: int) -> None:
    from app.services.client_import_service import (
        StagingDataset,
        import_staging_dataset,
    )

    row = {
        "sku_id": "SKU-000001",
        "warehouse_id": "WH-BLR-01",
        "quantity_on_hand": str(qty),
        "reorder_point": "30",
        "safety_stock": "10",
        "snapshot_date": "2026-11-10",
    }
    import_staging_dataset(
        db_session, StagingDataset(inventory_snapshots=[row]), dry_run=False
    )
    db_session.commit()


def _delete_item(db_session) -> None:
    from app.services.inventory_service import delete_inventory

    assert delete_inventory(
        db=db_session, sku_id="SKU-000001", warehouse_id="WH-BLR-01"
    )


@pytest.mark.parametrize("sold", [0, 10])
def test_delete_then_import_keeps_imported_stock(db_session, sold):
    from tests.test_client_data_readiness import _seed_master_data

    _seed_master_data(db_session)
    _import_stock(db_session, 500)
    _delete_item(db_session)
    _import_stock(db_session, 500)
    if sold:
        inv = db_session.query(Inventory).filter_by(sku_id="SKU-000001").one()
        apply_stock_change(
            db=db_session, inventory=inv, delta=-sold, reason="decrement"
        )
        db_session.commit()

    run_reconciliation(db=db_session, apply=True)
    db_session.expire_all()
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000001").one()
    assert inv.quantity_on_hand == 500 - sold
    assert run_reconciliation(db=db_session, apply=True).mismatch_count == 0


def test_deleted_item_leaves_no_mismatch_or_orphan(db_session):
    from tests.test_client_data_readiness import _seed_master_data

    _seed_master_data(db_session)
    _import_stock(db_session, 500)
    _delete_item(db_session)

    result = run_reconciliation(db=db_session, apply=True)
    assert (result.mismatch_count, result.orphan_ledger_count) == (0, 0)


def test_delete_closes_ledger_with_current_quantity(db_session):
    inv = _seed_inv(db_session, sku_id="SKU-000001", qty=0)
    apply_stock_change(db=db_session, inventory=inv, delta=50, reason="decrement")
    db_session.commit()
    db_session.refresh(inv)

    # Another session receives 100 after this session has loaded the row.
    with sessionmaker(bind=test_engine)() as other:
        row = other.query(Inventory).filter_by(sku_id="SKU-000001").one()
        apply_stock_change(db=other, inventory=row, delta=100, reason="decrement")
        other.commit()

    assert inv.quantity_on_hand == 50
    _delete_item(db_session)
    assert sum(e.change for e in db_session.query(StockLedger)) == 0


def test_delete_after_confirmed_reservation_leaves_no_orphan(db_session):
    from app.services.inventory_service import delete_inventory

    # SQLite only cascades the delete to stock_reservations with foreign keys on.
    def enable_foreign_keys(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    is_sqlite = test_engine.dialect.name == "sqlite"
    if is_sqlite:
        event.listen(test_engine, "connect", enable_foreign_keys)
    try:
        inv = _seed_inv(db_session, sku_id="SKU-000922", qty=0)
        apply_stock_change(
            db=db_session, inventory=inv, delta=50, reason="initial_stock"
        )
        db_session.add(
            StockReservation(
                reservation_id="RES-DELETED-922",
                sku_id="SKU-000922",
                warehouse_id="WH-BLR-01",
                quantity=5,
                status="COMMITTED",
            )
        )
        apply_stock_change(
            db=db_session,
            inventory=inv,
            delta=-5,
            reason="reservation_confirm",
            reference="RES-DELETED-922",
        )
        db_session.commit()

        assert delete_inventory(
            db=db_session, sku_id="SKU-000922", warehouse_id="WH-BLR-01"
        )
        assert db_session.query(StockReservation).count() == 0

        result = run_reconciliation(db=db_session, apply=True)
        assert (result.mismatch_count, result.orphan_ledger_count) == (0, 0)
    finally:
        if is_sqlite:
            event.remove(test_engine, "connect", enable_foreign_keys)
