import json
from datetime import date
from pathlib import Path

import jsonschema
import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.core.auth import verify_token
from app.database import get_db
from app.main import app
from app.models.inventory import Inventory
from app.models.outbox import Outbox
from app.models.purchase_order import PurchaseOrder
from app.routes.goods_receipts import create_goods_receipt
from app.routes.purchase_orders import (
    amend_purchase_order_endpoint,
    cancel_purchase_order_endpoint,
)
from app.schemas.goods_receipt import GoodsReceiptCreate, GoodsReceiptItemCreate
from app.schemas.purchase_order import (
    PurchaseOrderAmendRequest,
    PurchaseOrderCancelRequest,
)
from app.services.po_amendment_service import (
    amend_purchase_order,
    cancel_purchase_order,
    get_purchase_order_version,
    list_purchase_order_versions,
)
from tests.conftest import TestingSessionLocal, _as_user, override_get_db

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_DIR = Path(__file__).resolve().parents[1]


def _seed_po_and_inventory(
    db_session,
    *,
    po_id: str = "PO-2026-000801",
    sku_id: str = "SKU-000851",
    quantity: int = 100,
    unit_cost: float = 100.0,
    status: str = "draft",
    approval_status: str = "approved",
    expected_date: date | None = date(2026, 12, 20),
):
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id=sku_id, warehouse_id="WH-BLR-01")
        .first()
    )
    if inv is None:
        inv = Inventory(
            sku_id=sku_id,
            warehouse_id="WH-BLR-01",
            product_name=f"Product {sku_id}",
            category="Hardware",
            quantity_on_hand=10,
            lead_time_days=5,
            safety_stock=5,
            version=1,
        )
        db_session.add(inv)
    po = PurchaseOrder(
        po_id=po_id,
        sku_id=sku_id,
        warehouse_id="WH-BLR-01",
        supplier_id="SUP-00851",
        quantity=quantity,
        unit_cost=unit_cost,
        expected_cost=quantity * unit_cost,
        status=status,
        approval_status=approval_status,
        expected_date=expected_date,
    )
    db_session.add(po)
    db_session.commit()
    return po


def test_amend_creates_version_2_with_version_1_intact_and_valid_event(db_session):
    _seed_po_and_inventory(db_session, po_id="PO-2026-000801", quantity=100)

    # Small value delta (10 * 100 = 1000 <= 5000 threshold) -> stays approved
    amended = amend_purchase_order(
        db=db_session,
        po_id="PO-2026-000801",
        quantity=110,
        expected_date=date(2026, 12, 25),
        reason="Minor demand uptick",
        changed_by="7",
    )
    assert amended.version == 2
    assert amended.quantity == 110
    assert amended.expected_date == date(2026, 12, 25)
    assert amended.approval_status == "approved"

    versions = list_purchase_order_versions(db=db_session, po_id="PO-2026-000801")
    assert [v.version for v in versions] == [1, 2]

    v1 = get_purchase_order_version(db=db_session, po_id="PO-2026-000801", version=1)
    assert v1.quantity == 100
    assert v1.expected_date == date(2026, 12, 20)
    assert v1.reason == "initial"

    v2 = get_purchase_order_version(db=db_session, po_id="PO-2026-000801", version=2)
    assert v2.quantity == 110
    assert v2.changed_by == "7"
    assert v2.reason == "Minor demand uptick"

    outbox_row = (
        db_session.query(Outbox).filter_by(event_type="inventory.po.amended").one()
    )
    event_data = json.loads(outbox_row.payload)
    if event_data.get("trace_id") is None:
        event_data.pop("trace_id", None)
    schema = json.loads(
        (REPO_ROOT / "contracts/events/inventory.po.amended.v1.json").read_text(
            encoding="utf-8"
        )
    )
    envelope = json.loads(
        (REPO_ROOT / "contracts/events/envelope.v1.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(event_data, schema)
    jsonschema.validate(event_data, envelope)
    assert event_data["payload"]["old_quantity"] == 100
    assert event_data["payload"]["new_quantity"] == 110


def test_amend_below_received_and_fully_received_po_rejected(db_session):
    _seed_po_and_inventory(
        db_session, po_id="PO-2026-000802", sku_id="SKU-000852", quantity=50
    )
    create_goods_receipt(
        data=GoodsReceiptCreate(
            po_id="PO-2026-000802",
            warehouse_id="WH-BLR-01",
            items=[
                GoodsReceiptItemCreate(
                    sku_id="SKU-000852", quantity_received=30, unit_cost=100.0
                )
            ],
        ),
        idempotency_key=None,
        db=db_session,
        auth={"user_id": 2, "role": "warehouse_manager"},
    )

    with pytest.raises(ValueError, match="already received"):
        amend_purchase_order(
            db=db_session,
            po_id="PO-2026-000802",
            quantity=20,
            expected_date=None,
            reason="Cut below received",
            changed_by="7",
        )

    _seed_po_and_inventory(
        db_session,
        po_id="PO-2026-000803",
        sku_id="SKU-000853",
        quantity=40,
        status="received",
    )
    with pytest.raises(ValueError, match="fully received"):
        amend_purchase_order(
            db=db_session,
            po_id="PO-2026-000803",
            quantity=50,
            expected_date=None,
            reason="Too late",
            changed_by="7",
        )


def test_large_amendment_requires_procurement_manager_reapproval(db_session):
    _seed_po_and_inventory(
        db_session,
        po_id="PO-2026-000804",
        sku_id="SKU-000854",
        quantity=100,
        unit_cost=100.0,
    )
    # Delta = 100 * 100 = 10,000 > 5,000 threshold -> requires re-approval.
    # Flow A uses "pending_vp_approval" as the status checked by
    # POST /api/v1/inventory/purchase-orders/{po_id}/approve (procurement_manager).
    amended = amend_purchase_order(
        db=db_session,
        po_id="PO-2026-000804",
        quantity=200,
        expected_date=None,
        reason="Bulk expansion",
        changed_by="7",
    )
    assert amended.approval_status == "pending_vp_approval"
    assert amended.version == 2

    app.dependency_overrides[get_db] = override_get_db
    try:
        app.dependency_overrides[verify_token] = _as_user("warehouse_manager")
        with TestClient(app) as wm_client:
            denied = wm_client.post(
                "/api/v1/inventory/purchase-orders/PO-2026-000804/approve"
            )
            assert denied.status_code == 403

        app.dependency_overrides[verify_token] = _as_user("procurement_manager")
        with TestClient(app) as pm_client:
            approved = pm_client.post(
                "/api/v1/inventory/purchase-orders/PO-2026-000804/approve"
            )
            assert approved.status_code == 200
            assert approved.json()["approval_status"] == "approved"
    finally:
        app.dependency_overrides.clear()


def test_partial_and_full_cancel_with_valid_event(db_session):
    # Partial receipt (40 of 100 received), then cancel -> cancels 60, status='partially_received'
    _seed_po_and_inventory(
        db_session, po_id="PO-2026-000805", sku_id="SKU-000855", quantity=100
    )
    create_goods_receipt(
        data=GoodsReceiptCreate(
            po_id="PO-2026-000805",
            warehouse_id="WH-BLR-01",
            items=[
                GoodsReceiptItemCreate(
                    sku_id="SKU-000855", quantity_received=40, unit_cost=100.0
                )
            ],
        ),
        idempotency_key=None,
        db=db_session,
        auth={"user_id": 2, "role": "warehouse_manager"},
    )
    partial_cancelled = cancel_purchase_order(
        db=db_session,
        po_id="PO-2026-000805",
        reason="Remaining units no longer needed",
        cancelled_by="7",
    )
    assert partial_cancelled.status == "partially_received"
    assert partial_cancelled.quantity == 40
    assert partial_cancelled.version == 2

    outbox_row = (
        db_session.query(Outbox).filter_by(event_type="inventory.po.cancelled").one()
    )
    event_data = json.loads(outbox_row.payload)
    if event_data.get("trace_id") is None:
        event_data.pop("trace_id", None)
    schema = json.loads(
        (REPO_ROOT / "contracts/events/inventory.po.cancelled.v1.json").read_text(
            encoding="utf-8"
        )
    )
    envelope = json.loads(
        (REPO_ROOT / "contracts/events/envelope.v1.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(event_data, schema)
    jsonschema.validate(event_data, envelope)
    assert event_data["payload"]["old_quantity"] == 100
    assert event_data["payload"]["new_quantity"] == 40
    assert event_data["payload"]["cancelled_quantity"] == 60

    # Full cancel (0 received) -> status='cancelled'
    _seed_po_and_inventory(
        db_session, po_id="PO-2026-000806", sku_id="SKU-000856", quantity=25
    )
    full_cancelled = cancel_purchase_order(
        db=db_session,
        po_id="PO-2026-000806",
        reason="Order withdrawn",
        cancelled_by="7",
    )
    assert full_cancelled.status == "cancelled"


def test_goods_receipt_after_partial_cancel_is_rejected(db_session):
    _seed_po_and_inventory(
        db_session, po_id="PO-2026-000809", sku_id="SKU-000859", quantity=100
    )
    create_goods_receipt(
        data=GoodsReceiptCreate(
            po_id="PO-2026-000809",
            warehouse_id="WH-BLR-01",
            items=[
                GoodsReceiptItemCreate(
                    sku_id="SKU-000859", quantity_received=40, unit_cost=100.0
                )
            ],
        ),
        idempotency_key=None,
        db=db_session,
        auth={"user_id": 2, "role": "warehouse_manager"},
    )
    cancel_purchase_order(
        db=db_session,
        po_id="PO-2026-000809",
        reason="Close remaining unreceived balance",
        cancelled_by="7",
    )
    with pytest.raises(HTTPException) as exc_info:
        create_goods_receipt(
            data=GoodsReceiptCreate(
                po_id="PO-2026-000809",
                warehouse_id="WH-BLR-01",
                items=[
                    GoodsReceiptItemCreate(
                        sku_id="SKU-000859", quantity_received=10, unit_cost=100.0
                    )
                ],
            ),
            idempotency_key=None,
            db=db_session,
            auth={"user_id": 2, "role": "warehouse_manager"},
        )
    assert exc_info.value.status_code == 400


def test_amend_and_cancel_idempotency_keys(db_session):
    _seed_po_and_inventory(
        db_session, po_id="PO-2026-000807", sku_id="SKU-000857", quantity=50
    )
    req = PurchaseOrderAmendRequest(
        quantity=60,
        expected_date=date(2026, 12, 22),
        reason="Idempotent amend",
    )
    auth = {"user_id": 7, "role": "procurement_manager"}
    first = amend_purchase_order_endpoint(
        po_id="PO-2026-000807",
        data=req,
        idempotency_key="amend-key-1",
        db=db_session,
        auth=auth,
    )
    second = amend_purchase_order_endpoint(
        po_id="PO-2026-000807",
        data=req,
        idempotency_key="amend-key-1",
        db=db_session,
        auth=auth,
    )
    assert first.version == 2
    assert second.status_code == 200
    assert json.loads(bytes(second.body).decode("utf-8"))["version"] == 2
    assert (
        db_session.query(Outbox).filter_by(event_type="inventory.po.amended").count()
        == 1
    )

    cancel_req = PurchaseOrderCancelRequest(reason="Idempotent cancel")
    c1 = cancel_purchase_order_endpoint(
        po_id="PO-2026-000807",
        data=cancel_req,
        idempotency_key="cancel-key-1",
        db=db_session,
        auth=auth,
    )
    c2 = cancel_purchase_order_endpoint(
        po_id="PO-2026-000807",
        data=cancel_req,
        idempotency_key="cancel-key-1",
        db=db_session,
        auth=auth,
    )
    assert c1.status == "cancelled"
    assert c2.status_code == 200
    assert json.loads(bytes(c2.body).decode("utf-8"))["status"] == "cancelled"
    assert (
        db_session.query(Outbox).filter_by(event_type="inventory.po.cancelled").count()
        == 1
    )


def test_po_amendment_routes_registered_before_catchall():
    openapi_paths = list(app.openapi()["paths"].keys())
    catchall_idx = openapi_paths.index("/api/v1/inventory/{sku_id}/{warehouse_id}")
    for path in (
        "/api/v1/inventory/purchase-orders/{po_id}/amend",
        "/api/v1/inventory/purchase-orders/{po_id}/cancel",
        "/api/v1/inventory/purchase-orders/{po_id}/versions",
        "/api/v1/inventory/purchase-orders/{po_id}/versions/{version}",
    ):
        assert openapi_paths.index(path) < catchall_idx

    db = TestingSessionLocal()
    try:
        _seed_po_and_inventory(
            db, po_id="PO-2026-000808", sku_id="SKU-000858", quantity=30
        )
    finally:
        db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[verify_token] = _as_user("procurement_manager")
    try:
        with TestClient(app) as pm_client:
            amend_resp = pm_client.post(
                "/api/v1/inventory/purchase-orders/PO-2026-000808/amend",
                json={"quantity": 35, "reason": "Route check"},
            )
            assert amend_resp.status_code == 200
            assert amend_resp.json()["version"] == 2

            versions_resp = pm_client.get(
                "/api/v1/inventory/purchase-orders/PO-2026-000808/versions"
            )
            assert versions_resp.status_code == 200
            assert len(versions_resp.json()) == 2

            missing_ver_resp = pm_client.get(
                "/api/v1/inventory/purchase-orders/PO-2026-000808/versions/99"
            )
            assert missing_ver_resp.status_code == 404
            assert "PO-2026-000808" in missing_ver_resp.json()["detail"]
            assert missing_ver_resp.json()["detail"] != "Not found"

            cancel_resp = pm_client.post(
                "/api/v1/inventory/purchase-orders/PO-2026-000808/cancel",
                json={"reason": "Route check cancel"},
            )
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["status"] == "cancelled"
    finally:
        app.dependency_overrides.clear()


def test_po_amended_and_cancelled_examples_validate_against_contracts():
    envelope = json.loads(
        (REPO_ROOT / "contracts/events/envelope.v1.json").read_text(encoding="utf-8")
    )
    for name in ("inventory.po.amended.v1.json", "inventory.po.cancelled.v1.json"):
        schema = json.loads(
            (REPO_ROOT / "contracts/events" / name).read_text(encoding="utf-8")
        )
        example = json.loads(
            (REPO_ROOT / "contracts/events/examples" / name).read_text(encoding="utf-8")
        )
        jsonschema.validate(example, schema)
        jsonschema.validate(example, envelope)


def test_migration_013_po_versions_upgrade_and_downgrade(tmp_path):
    db_file = tmp_path / "mig013_po.db"
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    command.upgrade(cfg, "head")
    eng = create_engine(f"sqlite:///{db_file}")
    insp = inspect(eng)
    assert "purchase_order_versions" in set(insp.get_table_names())
    assert "version" in {c["name"] for c in insp.get_columns("purchase_orders")}
    eng.dispose()

    command.downgrade(cfg, "012_stock_ledger_cycle_count")
    eng2 = create_engine(f"sqlite:///{db_file}")
    insp2 = inspect(eng2)
    assert "purchase_order_versions" not in set(insp2.get_table_names())
    assert "version" not in {c["name"] for c in insp2.get_columns("purchase_orders")}
    eng2.dispose()
