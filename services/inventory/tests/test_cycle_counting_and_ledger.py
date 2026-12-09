import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncio
import jsonschema
import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from sqlalchemy import create_engine, inspect

from app.core.auth import require_roles
from app.main import app
from app.models.inventory import Inventory
from app.models.outbox import Outbox
from app.models.purchase_order import PurchaseOrder
from app.models.sales_history import SalesHistory
from app.models.stock_ledger import StockLedger
from app.routes.cycle_counting import (
    list_due_cycle_counts_route,
    list_stock_adjustments_route,
    read_stock_ledger_route,
    submit_cycle_count_route,
)
from app.routes.goods_receipts import create_goods_receipt
from app.schemas.cycle_counting import (
    CycleCountSubmitRequest,
)
from app.schemas.goods_receipt import GoodsReceiptCreate, GoodsReceiptItemCreate
from app.services.cycle_count_service import (
    approve_stock_adjustment,
    list_due_cycle_counts,
    reject_stock_adjustment,
    submit_cycle_count,
)
from app.services.reservation_service import (
    InsufficientAvailableStockError,
    reserve_stock,
)
from app.services.stock_ledger_service import apply_stock_change

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_DIR = Path(__file__).resolve().parents[1]


def _seed_inv(db_session, sku_id="SKU-000950", warehouse_id="WH-BLR-01", qty=100):
    inv = Inventory(
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        product_name=f"Product {sku_id}",
        category="Hardware",
        quantity_on_hand=qty,
        lead_time_days=5,
        safety_stock=10,
        version=1,
    )
    db_session.add(inv)
    db_session.commit()
    return inv


def test_only_stock_ledger_service_mutates_quantity_on_hand():
    """Prove no code outside stock_ledger_service.py mutates quantity_on_hand directly."""
    pattern = re.compile(r"\.quantity_on_hand\s*(?:\+|-)?=")
    offenders = []
    for path in (SERVICE_DIR / "app").rglob("*.py"):
        rel = path.relative_to(SERVICE_DIR).as_posix()
        if rel == "app/services/stock_ledger_service.py":
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                offenders.append(f"{rel}:{lineno}: {line.strip()}")
    assert not offenders, f"Direct quantity_on_hand mutations found: {offenders}"


def test_stock_ledger_is_append_only_and_writes_with_goods_receipt(db_session):
    inv = _seed_inv(db_session, sku_id="SKU-000951", qty=20)
    db_session.add(
        PurchaseOrder(
            po_id="PO-2026-000951",
            sku_id="SKU-000951",
            warehouse_id="WH-BLR-01",
            supplier_id="SUP-00951",
            quantity=30,
            unit_cost=10.0,
            expected_cost=300.0,
            status="acknowledged",
            approval_status="approved",
        )
    )
    db_session.commit()

    create_goods_receipt(
        data=GoodsReceiptCreate(
            po_id="PO-2026-000951",
            warehouse_id="WH-BLR-01",
            items=[
                GoodsReceiptItemCreate(
                    sku_id="SKU-000951", quantity_received=15, unit_cost=10.0
                )
            ],
        ),
        idempotency_key=None,
        db=db_session,
        auth={"user_id": 42, "role": "warehouse_manager"},
    )

    apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=-5,
        reason="decrement",
        changed_by="tester",
    )
    db_session.commit()

    ledger_page = read_stock_ledger_route(
        sku_id="SKU-000951",
        warehouse_id="WH-BLR-01",
        limit=1,
        offset=0,
        db=db_session,
    )
    assert ledger_page["total"] == 2
    assert len(ledger_page["items"]) == 1
    # Newest first: -5 decrement before +15 goods_receipt
    newest = ledger_page["items"][0]
    assert newest.change == -5
    assert newest.quantity_before == 35
    assert newest.quantity_after == 30
    assert newest.reason == "decrement"

    # Immutability: update and delete must fail
    newest.reason = "tampered"
    with pytest.raises(ValueError, match="immutable"):
        db_session.commit()
    db_session.rollback()

    row = db_session.query(StockLedger).filter_by(sku_id="SKU-000951").first()
    db_session.delete(row)
    with pytest.raises(ValueError, match="immutable"):
        db_session.commit()
    db_session.rollback()


def test_cycle_count_schedule_by_abc_class(db_session):
    today = datetime.now(UTC).date()
    # Seed 3 SKUs with different sales volumes -> A, B, C classes
    for sku, qty_sold in [("SKU-000952", 100), ("SKU-000953", 20), ("SKU-000954", 1)]:
        _seed_inv(db_session, sku_id=sku, qty=50)
        db_session.add(
            SalesHistory(
                sku_id=sku,
                warehouse_id="WH-BLR-01",
                sale_date=today - timedelta(days=1),
                quantity_sold=qty_sold,
            )
        )
    db_session.commit()

    due = list_due_cycle_counts(db=db_session, warehouse_id="WH-BLR-01")
    assert due["total"] == 3
    freqs = {t.abc_class: t.frequency_days for t in due["items"]}
    assert freqs.get("A") == 30
    assert freqs.get("C") == 180


def test_small_variance_applies_directly_and_emits_valid_event(db_session):
    _seed_inv(db_session, sku_id="SKU-000955", qty=100)
    due = list_due_cycle_counts(db=db_session, warehouse_id="WH-BLR-01")
    task = due["items"][0]

    # Variance = -4 (4 units, 4% -> within 10 units & 10% thresholds)
    res = submit_cycle_count_route(
        count_id=task.count_id,
        data=CycleCountSubmitRequest(counted_quantity=96, reason="count_variance"),
        db=db_session,
        auth={"user_id": 7, "role": "warehouse_manager"},
    )
    adj = res["adjustment"]
    assert adj is not None
    assert adj.status == "APPLIED"
    assert adj.requires_approval is False
    assert adj.variance == -4

    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000955").one()
    assert inv.quantity_on_hand == 96

    # Verify outbox event validates against inventory.stock.adjusted.v1.json & envelope.v1.json
    outbox_row = (
        db_session.query(Outbox).filter_by(event_type="inventory.stock.adjusted").one()
    )
    event_data = json.loads(outbox_row.payload)
    # Remove optional trace_id if None when checking strict envelope.v1.json
    if event_data.get("trace_id") is None:
        event_data.pop("trace_id", None)

    schema = json.loads(
        (REPO_ROOT / "contracts/events/inventory.stock.adjusted.v1.json").read_text(
            encoding="utf-8"
        )
    )
    envelope = json.loads(
        (REPO_ROOT / "contracts/events/envelope.v1.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(event_data, schema)
    jsonschema.validate(event_data, envelope)
    assert event_data["payload"]["quantity_before"] == 100
    assert event_data["payload"]["quantity_after"] == 96
    assert event_data["payload"]["adjusted_by"] == "7"


def test_large_variance_requires_warehouse_manager_approval_and_rejection_keeps_stock(
    db_session,
):
    _seed_inv(db_session, sku_id="SKU-000956", qty=100)
    _seed_inv(db_session, sku_id="SKU-000957", qty=100)
    due = list_due_cycle_counts(db=db_session, warehouse_id="WH-BLR-01")
    by_sku = {t.sku_id: t for t in due["items"]}

    # Large variance (-25 units / 25%) -> PENDING_APPROVAL, stock unchanged
    sub1 = submit_cycle_count(
        db=db_session,
        count_id=by_sku["SKU-000956"].count_id,
        counted_quantity=75,
        counted_by="counter-1",
        reason="damage",
    )
    adj1 = sub1["adjustment"]
    assert adj1.status == "PENDING_APPROVAL"
    assert (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000956")
        .one()
        .quantity_on_hand
        == 100
    )

    # Approve applies change and emits event
    approved = approve_stock_adjustment(
        db=db_session, adjustment_id=adj1.adjustment_id, approved_by="mgr-1"
    )
    assert approved.status == "APPROVED"
    assert (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000956")
        .one()
        .quantity_on_hand
        == 75
    )
    assert (
        db_session.query(Outbox)
        .filter_by(event_type="inventory.stock.adjusted")
        .count()
        == 1
    )

    # Second large variance -> reject leaves stock unchanged and emits no event
    sub2 = submit_cycle_count(
        db=db_session,
        count_id=by_sku["SKU-000957"].count_id,
        counted_quantity=70,
        counted_by="counter-1",
        reason="loss",
    )
    adj2 = sub2["adjustment"]
    rejected = reject_stock_adjustment(
        db=db_session,
        adjustment_id=adj2.adjustment_id,
        rejected_by="mgr-1",
        rejection_reason="Recount required",
    )
    assert rejected.status == "REJECTED"
    assert (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000957")
        .one()
        .quantity_on_hand
        == 100
    )
    assert (
        db_session.query(Outbox)
        .filter_by(event_type="inventory.stock.adjusted")
        .count()
        == 1
    )

    listed = list_stock_adjustments_route(
        warehouse_id="WH-BLR-01",
        sku_id=None,
        adjustment_status="REJECTED",
        reason=None,
        limit=50,
        offset=0,
        db=db_session,
    )
    assert listed["total"] == 1
    assert listed["items"][0].adjustment_id == adj2.adjustment_id


def test_only_warehouse_manager_can_approve_or_reject():
    checker = require_roles("warehouse_manager")
    loop = asyncio.new_event_loop()
    try:
        with pytest.raises(HTTPException) as exc_info:
            loop.run_until_complete(
                checker({"user_id": 9, "role": "procurement_manager"})
            )
        assert exc_info.value.status_code == 403
        result = loop.run_until_complete(
            checker({"user_id": 9, "role": "warehouse_manager"})
        )
        assert result["role"] == "warehouse_manager"
    finally:
        loop.close()


def test_count_respects_reservations_and_non_negative_stock(db_session):
    _seed_inv(db_session, sku_id="SKU-000958", qty=20)
    reserve_stock(
        db=db_session, sku_id="SKU-000958", warehouse_id="WH-BLR-01", quantity=12
    )
    due = list_due_cycle_counts(db=db_session, warehouse_id="WH-BLR-01")
    task = due["items"][0]

    # Counting 10 when 12 are reserved must be rejected
    with pytest.raises(InsufficientAvailableStockError):
        submit_cycle_count(
            db=db_session,
            count_id=task.count_id,
            counted_quantity=10,
            counted_by="counter-1",
        )

    # Counting 15 (>= 12 reserved; -5 units = 25% > 10% threshold -> PENDING_APPROVAL)
    res = submit_cycle_count(
        db=db_session,
        count_id=task.count_id,
        counted_quantity=15,
        counted_by="counter-1",
    )
    adj = res["adjustment"]
    assert adj.status == "PENDING_APPROVAL"
    approved = approve_stock_adjustment(
        db=db_session, adjustment_id=adj.adjustment_id, approved_by="mgr-1"
    )
    assert approved.status == "APPROVED"
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000958").one()
    assert inv.quantity_on_hand == 15
    assert inv.available_quantity == 3


def test_cycle_counting_routes_registered_before_catchall(db_session):
    openapi_paths = list(app.openapi()["paths"].keys())
    catchall_idx = openapi_paths.index("/api/v1/inventory/{sku_id}/{warehouse_id}")
    for path in (
        "/api/v1/inventory/ledger/{sku_id}/{warehouse_id}",
        "/api/v1/inventory/cycle-counts/due",
        "/api/v1/inventory/cycle-counts/{count_id}/submit",
        "/api/v1/inventory/adjustments",
        "/api/v1/inventory/adjustments/{adjustment_id}/approve",
        "/api/v1/inventory/adjustments/{adjustment_id}/reject",
    ):
        assert openapi_paths.index(path) < catchall_idx

    # Verify handlers resolve directly
    assert (
        list_due_cycle_counts_route(
            warehouse_id=None, as_of_date=None, limit=10, offset=0, db=db_session
        )["total"]
        == 0
    )
    assert (
        list_stock_adjustments_route(
            warehouse_id=None,
            sku_id=None,
            adjustment_status=None,
            reason=None,
            limit=10,
            offset=0,
            db=db_session,
        )["total"]
        == 0
    )


def test_inventory_stock_adjusted_example_validates_against_contract():
    schema = json.loads(
        (REPO_ROOT / "contracts/events/inventory.stock.adjusted.v1.json").read_text(
            encoding="utf-8"
        )
    )
    envelope = json.loads(
        (REPO_ROOT / "contracts/events/envelope.v1.json").read_text(encoding="utf-8")
    )
    example = json.loads(
        (
            REPO_ROOT / "contracts/events/examples/inventory.stock.adjusted.v1.json"
        ).read_text(encoding="utf-8")
    )
    jsonschema.validate(example, schema)
    jsonschema.validate(example, envelope)


def test_migration_012_upgrade_and_downgrade(tmp_path):
    db_file = tmp_path / "mig012.db"
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    command.upgrade(cfg, "head")
    eng = create_engine(f"sqlite:///{db_file}")
    tables = set(inspect(eng).get_table_names())
    assert {"stock_ledger", "cycle_count_tasks", "stock_adjustments"}.issubset(tables)
    eng.dispose()

    command.downgrade(cfg, "011_idempotency_records")
    eng2 = create_engine(f"sqlite:///{db_file}")
    tables_after = set(inspect(eng2).get_table_names())
    assert not (
        {"stock_ledger", "cycle_count_tasks", "stock_adjustments"} & tables_after
    )
    eng2.dispose()
