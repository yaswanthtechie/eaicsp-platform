import concurrent.futures
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from sqlalchemy import create_engine, inspect

from app.core.auth import verify_token
from app.main import app
from app.models.inventory import Inventory
from app.models.outbox import Outbox
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder
from app.models.sales_history import SalesHistory
from app.models.stock_ledger import StockLedger
from app.models.stock_return import StockReturn
from app.models.supplier import Supplier
from app.services.reorder_service import get_reorder_plan
from app.services.reservation_service import (
    InsufficientAvailableStockError,
    reserve_stock,
)
from app.services.supplier_performance_service import get_supplier_performance
from app.services.transfer_recommendation_service import (
    generate_transfer_recommendations,
)
from tests.conftest import TestingSessionLocal, _as_user

REPO_ROOT = Path(__file__).resolve().parents[3]
RETURNED_SCHEMA_PATH = (
    REPO_ROOT / "contracts" / "events" / "inventory.stock.returned.v1.json"
)
RETURNED_EXAMPLE_PATH = (
    REPO_ROOT / "contracts" / "events" / "examples" / "inventory.stock.returned.v1.json"
)


def _validate_returned_schema(data: dict) -> None:
    schema = json.loads(RETURNED_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    ).validate(data)


def _seed_return_env(
    db_session,
    *,
    sku_id: str = "SKU-000951",
    warehouse_id: str = "WH-BLR-01",
    po_id: str = "PO-2026-000951",
    supplier_id: str = "SUP-00045",
    qty_on_hand: int = 10,
    safety_stock: int = 10,
    avg_daily_demand: float = 2.0,
) -> tuple[Inventory, PurchaseOrder]:
    if db_session.get(Product, sku_id) is None:
        db_session.add(
            Product(
                sku_id=sku_id,
                name=f"Returnable {sku_id}",
                category="Electronics",
                unit_price=150.0,
                unit_cost=100.0,
                supplier_id=supplier_id,
            )
        )
    if db_session.get(Supplier, supplier_id) is None:
        db_session.add(
            Supplier(
                supplier_id=supplier_id,
                supplier_name="Quality Supplier",
                sku_id=sku_id,
                unit_cost=100.0,
                lead_time_days=5,
            )
        )
    inv = Inventory(
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        product_name=f"Returnable {sku_id}",
        category="Electronics",
        quantity_on_hand=qty_on_hand,
        reserved_quantity=0,
        quarantine_quantity=0,
        avg_daily_demand=avg_daily_demand,
        lead_time_days=5,
        safety_stock=safety_stock,
        version=1,
    )
    po = PurchaseOrder(
        po_id=po_id,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        supplier_id=supplier_id,
        quantity=20,
        unit_cost=100.0,
        expected_cost=2000.0,
        status="received",
        approval_status="approved",
        expected_date=date.today() + timedelta(days=5),
        received_date=date.today(),
    )
    db_session.add_all([inv, po])
    db_session.commit()
    return inv, po


def test_migration_016_creates_quarantine_and_stock_returns_table(tmp_path):
    db_file = tmp_path / "returns_mig.db"
    db_url = f"sqlite:///{db_file}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    inspector = inspect(engine)
    assert "stock_returns" in set(inspector.get_table_names())
    inv_cols = {c["name"] for c in inspector.get_columns("inventory")}
    assert "quarantine_quantity" in inv_cols


def test_returns_routes_registered_before_catchall_and_permissions(client, db_session):
    route_paths = [
        getattr(route, "path", "") for route in app.routes if hasattr(route, "path")
    ]
    returns_idx = route_paths.index("/api/v1/inventory/returns")
    disp_idx = route_paths.index("/api/v1/inventory/returns/{return_id}/disposition")
    catchall_idx = route_paths.index("/api/v1/inventory/{sku_id}/{warehouse_id}")
    assert returns_idx < catchall_idx
    assert disp_idx < catchall_idx

    _seed_return_env(db_session, sku_id="SKU-000951")

    # Missing Idempotency-Key -> rejected (422)
    missing_key = client.post(
        "/api/v1/inventory/returns",
        json={
            "sku_id": "SKU-000951",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "customer",
            "reason": "Damaged box",
        },
    )
    assert missing_key.status_code == 422

    # Invalid role (analyst has inventory:read only) -> 403 on POST /returns and disposition
    app.dependency_overrides[verify_token] = _as_user("analyst")
    forbidden_create = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-key-forbidden"},
        json={
            "sku_id": "SKU-000951",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "customer",
            "reason": "Damaged box",
        },
    )
    assert forbidden_create.status_code == 403

    forbidden_disp = client.post(
        "/api/v1/inventory/returns/RET-DOESNOTEXIST/disposition",
        json={"restock_quantity": 5},
    )
    assert forbidden_disp.status_code == 403

    # Restore warehouse_manager
    app.dependency_overrides[verify_token] = _as_user("warehouse_manager")


def test_return_receipt_isolates_quarantine_from_reservations_reorder_and_transfers(
    client, db_session
):
    _seed_return_env(
        db_session,
        sku_id="SKU-000952",
        warehouse_id="WH-BLR-01",
        po_id="PO-2026-000952",
        qty_on_hand=5,
        safety_stock=10,
        avg_daily_demand=4.0,
    )
    # Add destination warehouse below ROP so transfer recommendations run
    dest_inv = Inventory(
        sku_id="SKU-000952",
        warehouse_id="WH-BOM-01",
        product_name="Returnable SKU-000952",
        category="Electronics",
        quantity_on_hand=2,
        reserved_quantity=0,
        quarantine_quantity=0,
        avg_daily_demand=3.0,
        lead_time_days=5,
        safety_stock=10,
        version=1,
    )
    db_session.add(dest_inv)
    db_session.add(
        SalesHistory(
            sku_id="SKU-000952",
            warehouse_id="WH-BOM-01",
            sale_date=date.today() - timedelta(days=1),
            quantity_sold=3,
        )
    )
    db_session.commit()

    # Receive 200 units into quarantine -> sellable on-hand MUST stay 5
    resp = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-key-quarantine-1"},
        json={
            "sku_id": "SKU-000952",
            "warehouse_id": "WH-BLR-01",
            "quantity": 200,
            "source": "customer",
            "reason": "Inspection hold",
            "po_id": "PO-2026-000952",
        },
    )
    assert resp.status_code == 201
    ret_data = resp.json()
    assert ret_data["status"] == "QUARANTINED"
    assert ret_data["quantity"] == 200
    assert ret_data["supplier_id"] == "SUP-00045"

    db_session.expire_all()
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000952", warehouse_id="WH-BLR-01")
        .one()
    )
    assert inv.quantity_on_hand == 5
    assert inv.quarantine_quantity == 200
    assert inv.available_quantity == 5

    # Quarantined stock cannot be reserved
    with pytest.raises(InsufficientAvailableStockError):
        reserve_stock(db_session, "SKU-000952", "WH-BLR-01", quantity=6)

    # Reorder plan ignores quarantine (WH-BLR-01 still below ROP with 5 on-hand)
    plan = get_reorder_plan(db=db_session, warehouse_id="WH-BLR-01")
    assert len(plan) == 1
    assert plan[0]["sku_id"] == "SKU-000952"
    assert plan[0]["quantity_on_hand"] == 5

    # Transfer recommendations ignore quarantine (WH-BLR-01 has 5 on-hand, NOT 205 excess)
    recs = generate_transfer_recommendations(db=db_session, publish_events=False)
    for rec in recs:
        if rec["sku_id"] == "SKU-000952":
            assert rec.get("source_warehouse") != "WH-BLR-01"


def test_split_disposition_validation_409_ledger_event_and_supplier_quality(
    client, db_session
):
    assert RETURNED_SCHEMA_PATH.exists()
    assert RETURNED_EXAMPLE_PATH.exists()
    _validate_returned_schema(
        json.loads(RETURNED_EXAMPLE_PATH.read_text(encoding="utf-8"))
    )

    _seed_return_env(
        db_session,
        sku_id="SKU-000953",
        warehouse_id="WH-BLR-01",
        po_id="PO-2026-000953",
        qty_on_hand=10,
    )

    # Receive 12 units into quarantine
    create_resp = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-key-disp-1"},
        json={
            "sku_id": "SKU-000953",
            "warehouse_id": "WH-BLR-01",
            "quantity": 12,
            "source": "customer",
            "reason": "Mixed condition return",
        },
    )
    assert create_resp.status_code == 201
    return_id = create_resp.json()["return_id"]

    # Incorrect total -> 422
    bad_total = client.post(
        f"/api/v1/inventory/returns/{return_id}/disposition",
        json={
            "restock_quantity": 5,
            "scrap_quantity": 2,
            "return_to_supplier_quantity": 0,
        },
    )
    assert bad_total.status_code == 422

    # return_to_supplier > 0 without po_id -> 422
    missing_po = client.post(
        f"/api/v1/inventory/returns/{return_id}/disposition",
        json={
            "restock_quantity": 7,
            "scrap_quantity": 2,
            "return_to_supplier_quantity": 3,
        },
    )
    assert missing_po.status_code == 422

    # Compliance officer has inventory:inspect and can execute split disposition
    app.dependency_overrides[verify_token] = _as_user("compliance_officer")
    disp_resp = client.post(
        f"/api/v1/inventory/returns/{return_id}/disposition",
        json={
            "restock_quantity": 7,
            "scrap_quantity": 2,
            "return_to_supplier_quantity": 3,
            "po_id": "PO-2026-000953",
            "notes": "Split inspection complete",
        },
    )
    assert disp_resp.status_code == 200
    disp_data = disp_resp.json()
    assert disp_data["status"] == "DISPOSED"
    assert disp_data["restocked_quantity"] == 7
    assert disp_data["scrapped_quantity"] == 2
    assert disp_data["returned_to_supplier_quantity"] == 3
    assert disp_data["disposition_po_id"] == "PO-2026-000953"
    assert disp_data["disposition_supplier_id"] == "SUP-00045"

    # Second disposition -> 409 Conflict
    second_disp = client.post(
        f"/api/v1/inventory/returns/{return_id}/disposition",
        json={
            "restock_quantity": 12,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
        },
    )
    assert second_disp.status_code == 409

    # Verify Inventory updated cleanly (10 + 7 restocked = 17, quarantine = 0)
    db_session.expire_all()
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000953", warehouse_id="WH-BLR-01")
        .one()
    )
    assert inv.quantity_on_hand == 17
    assert inv.quarantine_quantity == 0

    # Verify StockLedger entries
    ledger_rows = (
        db_session.query(StockLedger)
        .filter_by(sku_id="SKU-000953", reference=return_id)
        .order_by(StockLedger.id.asc())
        .all()
    )
    assert [(r.reason, r.change) for r in ledger_rows] == [
        ("return_received", 0),
        ("return_restocked", 7),
        ("return_scrapped", 0),
        ("return_to_supplier", 0),
    ]

    # Verify Outbox event validates against inventory.stock.returned v1 contract
    events = (
        db_session.query(Outbox)
        .filter_by(event_type="inventory.stock.returned", aggregate_id=return_id)
        .all()
    )
    assert len(events) == 1
    _validate_returned_schema(json.loads(events[0].payload))

    # Verify supplier performance counts supplier return against quality
    perf = get_supplier_performance(db=db_session, supplier_id="SUP-00045")
    assert perf is not None
    assert perf.return_count == 1
    assert perf.returned_units_count == 3
    assert perf.quality_rate_percent == 85.0  # (20 received - 3 returned) / 20 * 100


def test_return_idempotency_replay_and_concurrent_duplicates(client, db_session):
    _seed_return_env(db_session, sku_id="SKU-000954", po_id="PO-2026-000954")

    payload = {
        "sku_id": "SKU-000954",
        "warehouse_id": "WH-BLR-01",
        "quantity": 4,
        "source": "customer",
        "reason": "Wrong color",
    }
    r1 = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-idemp-key-1"},
        json=payload,
    )
    r2 = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-idemp-key-1"},
        json=payload,
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["return_id"] == r2.json()["return_id"]
    assert db_session.query(StockReturn).filter_by(sku_id="SKU-000954").count() == 1

    # Concurrent duplicate requests with the same Idempotency-Key never create duplicate returns
    def _send_concurrent(_idx: int):
        app.dependency_overrides[verify_token] = _as_user("warehouse_manager")
        with TestClient(app) as tc:
            return tc.post(
                "/api/v1/inventory/returns",
                headers={"Idempotency-Key": "ret-concurrent-key"},
                json=payload,
            ).status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        codes = [
            f.result() for f in [pool.submit(_send_concurrent, i) for i in range(2)]
        ]

    assert all(c in (201, 409) for c in codes)
    assert 201 in codes
    with TestingSessionLocal() as check_db:
        assert check_db.query(StockReturn).filter_by(sku_id="SKU-000954").count() == 2


def test_list_returns_filters_and_pagination(client, db_session):
    _seed_return_env(
        db_session,
        sku_id="SKU-000955",
        warehouse_id="WH-BLR-01",
        po_id="PO-2026-000955",
        supplier_id="SUP-00045",
    )
    _seed_return_env(
        db_session,
        sku_id="SKU-000956",
        warehouse_id="WH-MUM-01",
        po_id="PO-2026-000956",
        supplier_id="SUP-00046",
    )

    r1 = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-list-1"},
        json={
            "sku_id": "SKU-000955",
            "warehouse_id": "WH-BLR-01",
            "quantity": 3,
            "source": "customer",
            "reason": "Defect A",
            "po_id": "PO-2026-000955",
        },
    )
    assert r1.status_code == 201
    r2 = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-list-2"},
        json={
            "sku_id": "SKU-000956",
            "warehouse_id": "WH-MUM-01",
            "quantity": 5,
            "source": "store",
            "reason": "Defect B",
            "po_id": "PO-2026-000956",
        },
    )
    assert r2.status_code == 201

    # Dispose r1
    d1 = client.post(
        f"/api/v1/inventory/returns/{r1.json()['return_id']}/disposition",
        json={
            "restock_quantity": 3,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
        },
    )
    assert d1.status_code == 200

    # Filter by status, warehouse, supplier, and pagination
    by_status = client.get("/api/v1/inventory/returns", params={"status": "DISPOSED"})
    assert by_status.status_code == 200
    assert by_status.json()["total"] == 1
    assert by_status.json()["items"][0]["return_id"] == r1.json()["return_id"]

    by_wh_sup = client.get(
        "/api/v1/inventory/returns",
        params={"warehouse_id": "WH-MUM-01", "supplier_id": "SUP-00046"},
    )
    assert by_wh_sup.status_code == 200
    assert by_wh_sup.json()["total"] == 1
    assert by_wh_sup.json()["items"][0]["return_id"] == r2.json()["return_id"]

    paginated = client.get(
        "/api/v1/inventory/returns", params={"limit": 1, "offset": 1}
    )
    assert paginated.status_code == 200
    assert paginated.json()["total"] == 2
    assert len(paginated.json()["items"]) == 1

    # Invalid filter rejected (422)
    bad_filter = client.get("/api/v1/inventory/returns", params={"status": "INVALID"})
    assert bad_filter.status_code == 422


def test_restocked_units_can_be_reserved_with_lots_without_lots_and_expiry_tracked(
    client, db_session
):
    from datetime import date

    from app.models.stock_lot import StockLot
    from app.services.reservation_service import reserve_stock

    # 1. SKU with existing lots: restock 5 onto 10 -> reserve 12 succeeds
    _seed_return_env(
        db_session,
        sku_id="SKU-000960",
        po_id="PO-2026-000960",
        qty_on_hand=10,
    )
    db_session.add(
        StockLot(
            sku_id="SKU-000960",
            warehouse_id="WH-BLR-01",
            lot_number="LOT-EX-960",
            quantity_on_hand=10,
            quantity_reserved=0,
        )
    )
    db_session.commit()

    r_lot = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-lot-960"},
        json={
            "sku_id": "SKU-000960",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "customer",
            "reason": "Unopened",
        },
    )
    assert r_lot.status_code == 201
    d_lot = client.post(
        f"/api/v1/inventory/returns/{r_lot.json()['return_id']}/disposition",
        json={
            "restock_quantity": 5,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
        },
    )
    assert d_lot.status_code == 200
    res_lot = reserve_stock(db_session, "SKU-000960", "WH-BLR-01", quantity=12)
    assert res_lot.status == "ACTIVE"

    # 2. SKU without lots: restock 5 onto 10 -> reserve 12 succeeds
    _seed_return_env(
        db_session,
        sku_id="SKU-000961",
        po_id="PO-2026-000961",
        qty_on_hand=10,
    )
    r_nolot = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-nolot-961"},
        json={
            "sku_id": "SKU-000961",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "store",
            "reason": "Overstock",
        },
    )
    assert r_nolot.status_code == 201
    d_nolot = client.post(
        f"/api/v1/inventory/returns/{r_nolot.json()['return_id']}/disposition",
        json={
            "restock_quantity": 5,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
        },
    )
    assert d_nolot.status_code == 200
    res_nolot = reserve_stock(db_session, "SKU-000961", "WH-BLR-01", quantity=12)
    assert res_nolot.status == "ACTIVE"

    # 3. Expiry-tracked SKU: missing lot/expiry -> 422; valid lot+expiry -> 200 and reservable
    _seed_return_env(
        db_session,
        sku_id="SKU-000962",
        po_id="PO-2026-000962",
        qty_on_hand=10,
    )
    prod = db_session.get(Product, "SKU-000962")
    assert prod is not None
    prod.tracks_expiry = True
    db_session.add(
        StockLot(
            sku_id="SKU-000962",
            warehouse_id="WH-BLR-01",
            lot_number="LOT-EX-962",
            expiry_date=date.today() + timedelta(days=30),
            quantity_on_hand=10,
            quantity_reserved=0,
        )
    )
    db_session.commit()

    r_exp = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-exp-962"},
        json={
            "sku_id": "SKU-000962",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "customer",
            "reason": "Cold-chain return",
        },
    )
    assert r_exp.status_code == 201
    ret_exp_id = r_exp.json()["return_id"]

    missing_lot = client.post(
        f"/api/v1/inventory/returns/{ret_exp_id}/disposition",
        json={
            "restock_quantity": 5,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
        },
    )
    assert missing_lot.status_code == 422

    future_exp = (date.today() + timedelta(days=45)).isoformat()
    ok_exp = client.post(
        f"/api/v1/inventory/returns/{ret_exp_id}/disposition",
        json={
            "restock_quantity": 5,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
            "lot_number": "LOT-RESTOCK-962",
            "expiry_date": future_exp,
        },
    )
    assert ok_exp.status_code == 200
    res_exp = reserve_stock(db_session, "SKU-000962", "WH-BLR-01", quantity=12)
    assert res_exp.status == "ACTIVE"


def test_list_returns_allows_inspect_only_role_and_validates_source_and_reason(
    client, db_session
):
    from app.core.auth import verify_token
    from app.main import app

    _seed_return_env(db_session, sku_id="SKU-000963", po_id="PO-2026-000963")

    # Invalid source -> 422
    bad_source = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-bad-src"},
        json={
            "sku_id": "SKU-000963",
            "warehouse_id": "WH-BLR-01",
            "quantity": 1,
            "source": "banana",
            "reason": "Damaged",
        },
    )
    assert bad_source.status_code == 422

    # Blank whitespace reason -> 422
    blank_reason = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-blank-reason"},
        json={
            "sku_id": "SKU-000963",
            "warehouse_id": "WH-BLR-01",
            "quantity": 1,
            "source": "customer",
            "reason": "   ",
        },
    )
    assert blank_reason.status_code == 422

    # Role with only inventory:inspect (no inventory:read) can GET /returns
    app.dependency_overrides[verify_token] = lambda: {
        "valid": True,
        "role": "compliance_officer",
        "user_id": 9,
        "email": "co@example.com",
        "permissions": ["inventory:inspect"],
    }
    resp = client.get("/api/v1/inventory/returns")
    assert resp.status_code == 200


def test_disposition_po_validation_and_received_qty_cap(client, db_session):
    _seed_return_env(
        db_session,
        sku_id="SKU-000964",
        po_id="PO-2026-000964",
        supplier_id="SUP-00045",
    )
    # Another supplier's draft PO for the same SKU
    db_session.add(
        Supplier(
            supplier_id="SUP-00099",
            supplier_name="Other Supplier",
            sku_id="SKU-000964",
            unit_cost=90.0,
            lead_time_days=5,
        )
    )
    db_session.add(
        PurchaseOrder(
            po_id="PO-2026-000999",
            sku_id="SKU-000964",
            warehouse_id="WH-BLR-01",
            supplier_id="SUP-00099",
            quantity=20,
            unit_cost=90.0,
            expected_cost=1800.0,
            status="draft",
            approval_status="draft",
        )
    )
    db_session.commit()

    r1 = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-po-val-1"},
        json={
            "sku_id": "SKU-000964",
            "warehouse_id": "WH-BLR-01",
            "quantity": 25,
            "source": "customer",
            "reason": "Broken batch",
            "po_id": "PO-2026-000964",
        },
    )
    assert r1.status_code == 201
    ret1_id = r1.json()["return_id"]

    # Overriding original po_id with a different PO -> 422
    mismatch_po = client.post(
        f"/api/v1/inventory/returns/{ret1_id}/disposition",
        json={
            "restock_quantity": 0,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 5,
            "po_id": "PO-2026-000999",
        },
    )
    assert mismatch_po.status_code == 422

    # Exceeding received quantity (20 on PO-2026-000964) -> 422
    over_cap = client.post(
        f"/api/v1/inventory/returns/{ret1_id}/disposition",
        json={
            "restock_quantity": 0,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 25,
        },
    )
    assert over_cap.status_code == 422

    # Return without original po_id trying to charge a draft PO -> 422
    r2 = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-po-val-2"},
        json={
            "sku_id": "SKU-000964",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "customer",
            "reason": "Damaged",
        },
    )
    assert r2.status_code == 201
    draft_po = client.post(
        f"/api/v1/inventory/returns/{r2.json()['return_id']}/disposition",
        json={
            "restock_quantity": 0,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 5,
            "po_id": "PO-2026-000999",
        },
    )
    assert draft_po.status_code == 422


def test_supplier_quality_unit_based_with_multiple_pos_and_partial_receipt(
    client, db_session
):
    from app.services.supplier_performance_service import get_supplier_performance

    _seed_return_env(
        db_session,
        sku_id="SKU-000965",
        po_id="PO-2026-000965",
        supplier_id="SUP-00077",
    )
    db_session.add(
        PurchaseOrder(
            po_id="PO-2026-000966",
            sku_id="SKU-000965",
            warehouse_id="WH-BLR-01",
            supplier_id="SUP-00077",
            quantity=20,
            unit_cost=100.0,
            expected_cost=2000.0,
            status="partially_received",
            approval_status="approved",
        )
    )
    db_session.commit()

    for idx in (1, 2):
        r = client.post(
            "/api/v1/inventory/returns",
            headers={"Idempotency-Key": f"ret-sup-qual-{idx}"},
            json={
                "sku_id": "SKU-000965",
                "warehouse_id": "WH-BLR-01",
                "quantity": 1,
                "source": "customer",
                "reason": "Minor defect",
                "po_id": "PO-2026-000965",
            },
        )
        assert r.status_code == 201
        d = client.post(
            f"/api/v1/inventory/returns/{r.json()['return_id']}/disposition",
            json={
                "restock_quantity": 0,
                "scrap_quantity": 0,
                "return_to_supplier_quantity": 1,
            },
        )
        assert d.status_code == 200

    # Two 20-unit POs (received + partially_received) = 40 units; 2 returned -> 95.0%
    perf = get_supplier_performance(db=db_session, supplier_id="SUP-00077")
    assert perf is not None
    assert perf.return_count == 2
    assert perf.returned_units_count == 2
    assert perf.quality_rate_percent == 95.0


def test_delete_inventory_with_quarantine_returns_409(client, db_session):
    _seed_return_env(
        db_session,
        sku_id="SKU-000967",
        po_id="PO-2026-000967",
        qty_on_hand=10,
    )
    r = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-del-409"},
        json={
            "sku_id": "SKU-000967",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "customer",
            "reason": "Quarantined",
        },
    )
    assert r.status_code == 201

    del_resp = client.delete("/api/v1/inventory/SKU-000967/WH-BLR-01")
    assert del_resp.status_code == 409


def test_receiving_damage_moves_from_on_hand_and_enforces_unreserved_409(
    client, db_session
):
    from app.services.reservation_service import (
        InsufficientAvailableStockError,
        reserve_stock,
    )

    _seed_return_env(
        db_session,
        sku_id="SKU-000968",
        po_id="PO-2026-000968",
        qty_on_hand=20,
    )

    # 20 on hand, 5 receiving_damage -> 15 on hand, 5 in quarantine, ledger change=-5
    r = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-dmg-968"},
        json={
            "sku_id": "SKU-000968",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "receiving_damage",
            "reason": "Damaged during unloading",
            "po_id": "PO-2026-000968",
        },
    )
    assert r.status_code == 201
    ret_id = r.json()["return_id"]

    db_session.expire_all()
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000968").one()
    assert inv.quantity_on_hand == 15
    assert inv.quarantine_quantity == 5

    ledger = (
        db_session.query(StockLedger)
        .filter_by(sku_id="SKU-000968", reference=ret_id, reason="return_received")
        .one()
    )
    assert ledger.change == -5

    # Reserving 20 now fails because only 15 are on hand
    with pytest.raises(InsufficientAvailableStockError):
        reserve_stock(db_session, "SKU-000968", "WH-BLR-01", quantity=20)

    # Reserve 12 -> leaves 3 unreserved; reporting 5 more damaged returns 409
    reserve_stock(db_session, "SKU-000968", "WH-BLR-01", quantity=12)
    too_many = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-dmg-968-over"},
        json={
            "sku_id": "SKU-000968",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "receiving_damage",
            "reason": "More damage",
        },
    )
    assert too_many.status_code == 409

    # Restocking the 5 damaged units restores on-hand back to 20
    disp = client.post(
        f"/api/v1/inventory/returns/{ret_id}/disposition",
        json={
            "restock_quantity": 5,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
        },
    )
    assert disp.status_code == 200
    db_session.expire_all()
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000968").one()
    assert inv.quantity_on_hand == 20
    assert inv.quarantine_quantity == 0


def test_receiving_damage_with_lots_consumes_fefo_and_restocks_into_lots(
    client, db_session
):
    from datetime import date

    from app.models.stock_lot import StockLot

    _seed_return_env(
        db_session,
        sku_id="SKU-000969",
        po_id="PO-2026-000969",
        qty_on_hand=20,
    )
    lot1 = StockLot(
        sku_id="SKU-000969",
        warehouse_id="WH-BLR-01",
        lot_number="LOT-DMG-1",
        expiry_date=date.today() + timedelta(days=10),
        quantity_on_hand=8,
        quantity_reserved=0,
    )
    lot2 = StockLot(
        sku_id="SKU-000969",
        warehouse_id="WH-BLR-01",
        lot_number="LOT-DMG-2",
        expiry_date=date.today() + timedelta(days=30),
        quantity_on_hand=12,
        quantity_reserved=0,
    )
    db_session.add_all([lot1, lot2])
    db_session.commit()

    r = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-dmg-lot-969"},
        json={
            "sku_id": "SKU-000969",
            "warehouse_id": "WH-BLR-01",
            "quantity": 5,
            "source": "receiving_damage",
            "reason": "Carton crushed",
        },
    )
    assert r.status_code == 201
    ret_id = r.json()["return_id"]

    db_session.expire_all()
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000969").one()
    lots = db_session.query(StockLot).filter_by(sku_id="SKU-000969").all()
    assert inv.quantity_on_hand == 15
    assert inv.quarantine_quantity == 5
    assert sum(int(lot.quantity_on_hand) for lot in lots) == 15
    assert (
        db_session.query(StockLot)
        .filter_by(lot_number="LOT-DMG-1")
        .one()
        .quantity_on_hand
        == 3
    )

    disp = client.post(
        f"/api/v1/inventory/returns/{ret_id}/disposition",
        json={
            "restock_quantity": 5,
            "scrap_quantity": 0,
            "return_to_supplier_quantity": 0,
        },
    )
    assert disp.status_code == 200
    db_session.expire_all()
    inv = db_session.query(Inventory).filter_by(sku_id="SKU-000969").one()
    lots = db_session.query(StockLot).filter_by(sku_id="SKU-000969").all()
    assert inv.quantity_on_hand == 20
    assert sum(int(lot.quantity_on_hand) for lot in lots) == 20


def test_non_canonical_po_supplier_id_returns_422_at_receipt(client, db_session):
    _seed_return_env(
        db_session,
        sku_id="SKU-000970",
        po_id="PO-2026-000970",
        supplier_id="SUP-1",
    )

    resp = client.post(
        "/api/v1/inventory/returns",
        headers={"Idempotency-Key": "ret-old-sup"},
        json={
            "sku_id": "SKU-000970",
            "warehouse_id": "WH-BLR-01",
            "quantity": 2,
            "source": "customer",
            "reason": "Defective",
            "po_id": "PO-2026-000970",
        },
    )
    assert resp.status_code == 422
