import concurrent.futures
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from jsonschema import Draft202012Validator
from sqlalchemy import create_engine, inspect

from app.core.config import settings
from app.main import app
from app.models.inventory import Inventory
from app.models.outbox import Outbox
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder
from app.models.stock_ledger import StockLedger
from app.models.stock_lot import ReservationLotAllocation, StockLot
from app.models.supplier import Supplier
from app.services.lot_service import emit_near_expiry_events
from app.services.multi_echelon_service import transfer_stock
from app.services.near_expiry_worker import run_near_expiry_scan_once
from app.services.reservation_service import (
    InsufficientAvailableStockError,
    confirm_reservation,
    release_reservation,
    reserve_stock,
)
from tests.conftest import TestingSessionLocal, test_engine

REPO_ROOT = Path(__file__).resolve().parents[3]
EXPIRING_SCHEMA_PATH = (
    REPO_ROOT / "contracts" / "events" / "inventory.stock.expiring.v1.json"
)
EXPIRING_EXAMPLE_PATH = (
    REPO_ROOT / "contracts" / "events" / "examples" / "inventory.stock.expiring.v1.json"
)


def _validate_expiring_schema(data: dict) -> None:
    schema = json.loads(EXPIRING_SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER
    ).validate(data)


def _assert_inventory_matches_lots(db, sku_id: str, warehouse_id: str) -> None:
    db.expire_all()
    inv = (
        db.query(Inventory).filter_by(sku_id=sku_id, warehouse_id=warehouse_id).first()
    )
    assert inv is not None
    lots = db.query(StockLot).filter_by(sku_id=sku_id, warehouse_id=warehouse_id).all()
    assert int(inv.quantity_on_hand) == sum(int(lot.quantity_on_hand) for lot in lots)
    assert int(inv.reserved_quantity or 0) == sum(
        int(lot.quantity_reserved or 0) for lot in lots
    )


def _seed_sku_env(
    db_session,
    *,
    sku_id: str = "SKU-000801",
    warehouse_id: str = "WH-BLR-01",
    po_id: str = "PO-2026-000801",
    tracks_expiry: bool = True,
    initial_qty: int = 0,
    po_qty: int = 200,
) -> tuple[Product, Inventory, PurchaseOrder]:
    product = Product(
        sku_id=sku_id,
        name=f"Perishable {sku_id}",
        category="ColdChain",
        unit_price=50.0,
        unit_cost=30.0,
        tracks_expiry=tracks_expiry,
    )
    inv = Inventory(
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        product_name=f"Perishable {sku_id}",
        category="ColdChain",
        quantity_on_hand=initial_qty,
        lead_time_days=4,
        safety_stock=10,
        version=1,
    )
    po = PurchaseOrder(
        po_id=po_id,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        supplier_id="SUP-00045",
        quantity=po_qty,
        unit_cost=30.0,
        expected_cost=30.0 * po_qty,
        status="acknowledged",
        approval_status="approved",
    )
    supplier = db_session.get(Supplier, "SUP-00045")
    if supplier is None:
        supplier = Supplier(
            supplier_id="SUP-00045",
            supplier_name="ColdChain Supplier",
            sku_id=sku_id,
            unit_cost=30.0,
            lead_time_days=4,
        )
        db_session.add(supplier)
    db_session.add_all([product, inv, po])
    db_session.commit()
    return product, inv, po


def test_migration_014_creates_lot_tables_and_product_tracks_expiry_default(tmp_path):
    db_file = tmp_path / "lot_migration.db"
    db_url = f"sqlite:///{db_file}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert "stock_lots" in tables
    assert "reservation_lot_allocations" in tables

    prod_cols = {c["name"] for c in inspector.get_columns("products")}
    assert "tracks_expiry" in prod_cols

    gr_cols = {c["name"] for c in inspector.get_columns("goods_receipt_items")}
    assert {"lot_id", "lot_number", "expiry_date"}.issubset(gr_cols)

    ledger_cols = {c["name"] for c in inspector.get_columns("stock_ledger")}
    assert {"lot_id", "lot_number"}.issubset(ledger_cols)


def test_migration_014_backfills_existing_stock_and_allows_larger_reservation_after_receipt(
    tmp_path,
):
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    from app.models.goods_receipt import GoodsReceipt
    from app.models.stock_reservation import StockReservation
    from app.schemas.goods_receipt import GoodsReceiptCreate, GoodsReceiptItemCreate
    from app.services.goods_receipt_service import record_goods_receipt

    db_file = tmp_path / "backfill_014.db"
    db_url = f"sqlite:///{db_file}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "013_po_versions")

    engine = create_engine(db_url)
    SessionLocalTmp = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    with SessionLocalTmp() as db:
        db.execute(
            text(
                "INSERT INTO products "
                "(sku_id, name, category, is_active, unit_price, unit_cost, created_at) "
                "VALUES (:sku_id, :name, :cat, 1, 20.0, 10.0, :now)"
            ),
            {
                "sku_id": "SKU-000815",
                "name": "Legacy Stock Item",
                "cat": "DryGoods",
                "now": datetime.now(UTC).replace(tzinfo=None),
            },
        )
        db.execute(
            text(
                "INSERT INTO inventory "
                "(sku_id, warehouse_id, product_name, category, quantity_on_hand, "
                "reserved_quantity, lead_time_days, safety_stock, version) "
                "VALUES (:sku_id, :warehouse_id, :product_name, :category, :qty, :res, 5, 10, 1)"
            ),
            {
                "sku_id": "SKU-000815",
                "warehouse_id": "WH-BLR-01",
                "product_name": "Legacy Stock Item",
                "category": "DryGoods",
                "qty": 100,
                "res": 10,
            },
        )
        db.add(
            StockReservation(
                reservation_id="res-legacy-active-1",
                sku_id="SKU-000815",
                warehouse_id="WH-BLR-01",
                quantity=10,
                status="ACTIVE",
            )
        )
        db.add(
            PurchaseOrder(
                po_id="PO-2026-000815",
                sku_id="SKU-000815",
                warehouse_id="WH-BLR-01",
                supplier_id="SUP-00045",
                quantity=10,
                unit_cost=10.0,
                expected_cost=100.0,
                status="acknowledged",
                approval_status="approved",
            )
        )
        db.commit()

    # Upgrade to head (014) -> must backfill opening lot & ACTIVE reservation allocation
    command.upgrade(cfg, "head")

    with SessionLocalTmp() as db:
        opening_lot = db.query(StockLot).filter_by(sku_id="SKU-000815").one()
        assert opening_lot.expiry_date is None
        assert opening_lot.quantity_on_hand == 100
        assert opening_lot.quantity_reserved == 10

        alloc = (
            db.query(ReservationLotAllocation)
            .filter_by(reservation_id="res-legacy-active-1")
            .one()
        )
        assert alloc.lot_id == opening_lot.lot_id
        assert alloc.quantity == 10

        # Receive 10 units in a new dated lot
        future_exp = datetime.now(UTC).date() + timedelta(days=45)
        receipt = record_goods_receipt(
            db=db,
            data=GoodsReceiptCreate(
                po_id="PO-2026-000815",
                warehouse_id="WH-BLR-01",
                items=[
                    GoodsReceiptItemCreate(
                        sku_id="SKU-000815",
                        quantity_received=10,
                        lot_number="BATCH-NEW-10",
                        expiry_date=future_exp,
                    )
                ],
            ),
            received_by="1",
        )
        assert isinstance(receipt, GoodsReceipt)
        db.commit()

        # Reserving 50 (> the 10 units in the new lot) must succeed using new lot + opening lot
        res = reserve_stock(
            db=db,
            sku_id="SKU-000815",
            warehouse_id="WH-BLR-01",
            quantity=50,
        )
        assert res.quantity == 50
        _assert_inventory_matches_lots(db, "SKU-000815", "WH-BLR-01")

        # Releasing the pre-existing ACTIVE reservation also works cleanly
        release_reservation(db=db, reservation_id="res-legacy-active-1")
        _assert_inventory_matches_lots(db, "SKU-000815", "WH-BLR-01")

    engine.dispose()


def test_product_tracks_expiry_defaults_false(db_session):
    prod = Product(
        sku_id="SKU-000800",
        name="Dry Goods",
        category="Hardware",
        unit_price=20.0,
        unit_cost=10.0,
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    assert prod.tracks_expiry is False


def test_goods_receipt_lot_and_expiry_validation(client, db_session):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000802",
        po_id="PO-2026-000802",
        tracks_expiry=True,
    )

    # Missing lot_number and expiry_date -> 422
    missing_both = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000802",
            "warehouse_id": "WH-BLR-01",
            "items": [{"sku_id": "SKU-000802", "quantity_received": 10}],
        },
    )
    assert missing_both.status_code == 422

    # Missing expiry_date only -> 422
    missing_expiry = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000802",
            "warehouse_id": "WH-BLR-01",
            "items": [
                {
                    "sku_id": "SKU-000802",
                    "quantity_received": 10,
                    "lot_number": "BATCH-01",
                }
            ],
        },
    )
    assert missing_expiry.status_code == 422

    # Past expiry -> 422
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    past_expiry = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000802",
            "warehouse_id": "WH-BLR-01",
            "items": [
                {
                    "sku_id": "SKU-000802",
                    "quantity_received": 10,
                    "lot_number": "BATCH-PAST",
                    "expiry_date": yesterday,
                }
            ],
        },
    )
    assert past_expiry.status_code == 422

    # Valid lot_number + future expiry -> 201
    future = (date.today() + timedelta(days=60)).isoformat()
    ok = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000802",
            "warehouse_id": "WH-BLR-01",
            "items": [
                {
                    "sku_id": "SKU-000802",
                    "quantity_received": 10,
                    "lot_number": "BATCH-VALID",
                    "expiry_date": future,
                }
            ],
        },
    )
    assert ok.status_code == 201
    body = ok.json()
    assert body["items"][0]["lot_number"] == "BATCH-VALID"
    assert body["items"][0]["expiry_date"] == future
    assert body["items"][0]["lot_id"] is not None
    _assert_inventory_matches_lots(db_session, "SKU-000802", "WH-BLR-01")

    # Non-perishable product allows nullable expiry_date
    _seed_sku_env(
        db_session,
        sku_id="SKU-000803",
        po_id="PO-2026-000803",
        tracks_expiry=False,
    )
    non_perishable = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000803",
            "warehouse_id": "WH-BLR-01",
            "items": [
                {
                    "sku_id": "SKU-000803",
                    "quantity_received": 15,
                    "lot_number": "NON-EXP-01",
                }
            ],
        },
    )
    assert non_perishable.status_code == 201
    assert non_perishable.json()["items"][0]["expiry_date"] is None
    _assert_inventory_matches_lots(db_session, "SKU-000803", "WH-BLR-01")


def test_fefo_order_split_across_lots_release_confirm_and_ledger(client, db_session):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000804",
        po_id="PO-2026-000804",
        tracks_expiry=True,
    )
    today = date.today()
    exp_near = today + timedelta(days=40)
    exp_mid = today + timedelta(days=60)
    exp_far = today + timedelta(days=90)

    # Receive in non-FEFO order so FEFO sorting is truly exercised:
    # Lot C (far expiry) -> Lot B (mid expiry) -> Lot A (earliest expiry) -> Lot A2 (same expiry as A, received later)
    for lot_num, qty, exp in [
        ("LOT-FAR", 10, exp_far),
        ("LOT-MID", 10, exp_mid),
        ("LOT-EARLY-1", 6, exp_near),
        ("LOT-EARLY-2", 6, exp_near),
    ]:
        r = client.post(
            "/api/v1/inventory/goods-receipts",
            json={
                "po_id": "PO-2026-000804",
                "warehouse_id": "WH-BLR-01",
                "items": [
                    {
                        "sku_id": "SKU-000804",
                        "quantity_received": qty,
                        "lot_number": lot_num,
                        "expiry_date": exp.isoformat(),
                    }
                ],
            },
        )
        assert r.status_code == 201
        _assert_inventory_matches_lots(db_session, "SKU-000804", "WH-BLR-01")

    # Reserve 15 units -> must split: LOT-EARLY-1 (6) + LOT-EARLY-2 (6) + LOT-MID (3)
    res1 = reserve_stock(
        db=db_session,
        sku_id="SKU-000804",
        warehouse_id="WH-BLR-01",
        quantity=15,
    )
    _assert_inventory_matches_lots(db_session, "SKU-000804", "WH-BLR-01")

    lots = {
        lot.lot_number: lot
        for lot in db_session.query(StockLot)
        .filter_by(sku_id="SKU-000804", warehouse_id="WH-BLR-01")
        .all()
    }
    assert lots["LOT-EARLY-1"].quantity_reserved == 6
    assert lots["LOT-EARLY-2"].quantity_reserved == 6
    assert lots["LOT-MID"].quantity_reserved == 3
    assert lots["LOT-FAR"].quantity_reserved == 0

    allocs = (
        db_session.query(ReservationLotAllocation)
        .filter_by(reservation_id=res1.reservation_id)
        .all()
    )
    assert len(allocs) == 3

    # Release and re-verify
    release_reservation(db=db_session, reservation_id=res1.reservation_id)
    _assert_inventory_matches_lots(db_session, "SKU-000804", "WH-BLR-01")
    db_session.expire_all()
    for lot in db_session.query(StockLot).filter_by(sku_id="SKU-000804").all():
        assert lot.quantity_reserved == 0

    # Reserve 15 again and confirm -> 3 StockLedger rows naming each allocated lot
    res2 = reserve_stock(
        db=db_session,
        sku_id="SKU-000804",
        warehouse_id="WH-BLR-01",
        quantity=15,
    )
    _assert_inventory_matches_lots(db_session, "SKU-000804", "WH-BLR-01")

    confirm_reservation(db=db_session, reservation_id=res2.reservation_id)
    _assert_inventory_matches_lots(db_session, "SKU-000804", "WH-BLR-01")

    confirm_ledgers = (
        db_session.query(StockLedger)
        .filter_by(
            sku_id="SKU-000804",
            warehouse_id="WH-BLR-01",
            reason="reservation_confirm",
            reference=res2.reservation_id,
        )
        .order_by(StockLedger.id.asc())
        .all()
    )
    assert [(e.lot_number, e.change) for e in confirm_ledgers] == [
        ("LOT-EARLY-1", -6),
        ("LOT-EARLY-2", -6),
        ("LOT-MID", -3),
    ]
    assert all(e.lot_id is not None for e in confirm_ledgers)

    # Stock issue (decrement) of 10 units splits remaining LOT-MID (7) + LOT-FAR (3)
    dec = client.post(
        "/api/v1/inventory/decrement",
        params={"sku_id": "SKU-000804", "warehouse_id": "WH-BLR-01", "quantity": 10},
    )
    assert dec.status_code == 200
    _assert_inventory_matches_lots(db_session, "SKU-000804", "WH-BLR-01")

    dec_ledgers = (
        db_session.query(StockLedger)
        .filter_by(sku_id="SKU-000804", warehouse_id="WH-BLR-01", reason="decrement")
        .order_by(StockLedger.id.asc())
        .all()
    )
    assert [(e.lot_number, e.change) for e in dec_ledgers] == [
        ("LOT-MID", -7),
        ("LOT-FAR", -3),
    ]


def test_expired_lots_are_never_allocated_for_reservations_or_issues(
    client, db_session
):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000805",
        po_id="PO-2026-000805",
        tracks_expiry=True,
    )
    today = date.today()

    # Receive 10 units with future date, then simulate passage of time by moving lot expiry to yesterday
    r1 = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000805",
            "warehouse_id": "WH-BLR-01",
            "items": [
                {
                    "sku_id": "SKU-000805",
                    "quantity_received": 10,
                    "lot_number": "LOT-EXPIRED",
                    "expiry_date": (today + timedelta(days=1)).isoformat(),
                }
            ],
        },
    )
    assert r1.status_code == 201
    r2 = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000805",
            "warehouse_id": "WH-BLR-01",
            "items": [
                {
                    "sku_id": "SKU-000805",
                    "quantity_received": 5,
                    "lot_number": "LOT-FRESH",
                    "expiry_date": (today + timedelta(days=45)).isoformat(),
                }
            ],
        },
    )
    assert r2.status_code == 201

    expired_lot = db_session.query(StockLot).filter_by(lot_number="LOT-EXPIRED").one()
    expired_lot.expiry_date = today - timedelta(days=1)
    db_session.commit()
    _assert_inventory_matches_lots(db_session, "SKU-000805", "WH-BLR-01")

    # Trying to reserve 8 units (15 on-hand total, but only 5 non-expired) must fail
    with pytest.raises(InsufficientAvailableStockError):
        reserve_stock(
            db=db_session,
            sku_id="SKU-000805",
            warehouse_id="WH-BLR-01",
            quantity=8,
        )
    _assert_inventory_matches_lots(db_session, "SKU-000805", "WH-BLR-01")

    # Trying to issue 6 units via decrement must return 409 Conflict
    dec_fail = client.post(
        "/api/v1/inventory/decrement",
        params={"sku_id": "SKU-000805", "warehouse_id": "WH-BLR-01", "quantity": 6},
    )
    assert dec_fail.status_code == 409
    _assert_inventory_matches_lots(db_session, "SKU-000805", "WH-BLR-01")

    # Issuing 4 units succeeds and strictly consumes LOT-FRESH (never LOT-EXPIRED)
    dec_ok = client.post(
        "/api/v1/inventory/decrement",
        params={"sku_id": "SKU-000805", "warehouse_id": "WH-BLR-01", "quantity": 4},
    )
    assert dec_ok.status_code == 200
    _assert_inventory_matches_lots(db_session, "SKU-000805", "WH-BLR-01")

    db_session.expire_all()
    assert (
        db_session.query(StockLot)
        .filter_by(lot_number="LOT-EXPIRED")
        .one()
        .quantity_on_hand
        == 10
    )
    assert (
        db_session.query(StockLot)
        .filter_by(lot_number="LOT-FRESH")
        .one()
        .quantity_on_hand
        == 1
    )


def test_transfer_preserves_lots_and_totals_match(client, db_session):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000806",
        warehouse_id="WH-BLR-01",
        po_id="PO-2026-000806",
        tracks_expiry=True,
    )
    dest = Inventory(
        sku_id="SKU-000806",
        warehouse_id="WH-MUM-01",
        product_name="Perishable SKU-000806",
        category="ColdChain",
        quantity_on_hand=0,
        lead_time_days=4,
        safety_stock=5,
        version=1,
    )
    db_session.add(dest)
    db_session.commit()

    exp1 = (date.today() + timedelta(days=40)).isoformat()
    exp2 = (date.today() + timedelta(days=80)).isoformat()
    for lot_num, qty, exp in [("LOT-T1", 4, exp1), ("LOT-T2", 8, exp2)]:
        r = client.post(
            "/api/v1/inventory/goods-receipts",
            json={
                "po_id": "PO-2026-000806",
                "warehouse_id": "WH-BLR-01",
                "items": [
                    {
                        "sku_id": "SKU-000806",
                        "quantity_received": qty,
                        "lot_number": lot_num,
                        "expiry_date": exp,
                    }
                ],
            },
        )
        assert r.status_code == 201

    transfer_stock(
        db=db_session,
        sku_id="SKU-000806",
        source_warehouse_id="WH-BLR-01",
        destination_warehouse_id="WH-MUM-01",
        quantity=6,
    )
    db_session.commit()

    _assert_inventory_matches_lots(db_session, "SKU-000806", "WH-BLR-01")
    _assert_inventory_matches_lots(db_session, "SKU-000806", "WH-MUM-01")

    dest_lots = (
        db_session.query(StockLot)
        .filter_by(sku_id="SKU-000806", warehouse_id="WH-MUM-01")
        .order_by(StockLot.expiry_date.asc())
        .all()
    )
    assert [(lot.lot_number, lot.quantity_on_hand) for lot in dest_lots] == [
        ("LOT-T1", 4),
        ("LOT-T2", 2),
    ]


def test_lot_routes_precedence_pagination_and_near_expiry_report(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "NEAR_EXPIRY_DAYS", 30)

    route_paths = [
        getattr(route, "path", "") for route in app.routes if hasattr(route, "path")
    ]
    lots_idx = route_paths.index("/api/v1/inventory/lots")
    near_exp_idx = route_paths.index("/api/v1/inventory/reports/near-expiry")
    catchall_idx = route_paths.index("/api/v1/inventory/{sku_id}/{warehouse_id}")
    assert lots_idx < catchall_idx
    assert near_exp_idx < catchall_idx

    _seed_sku_env(
        db_session,
        sku_id="SKU-000807",
        po_id="PO-2026-000807",
        tracks_expiry=True,
    )
    today = date.today()
    for lot_num, days_out in [
        ("LOT-EXP-10", 10),
        ("LOT-EXP-25", 25),
        ("LOT-EXP-90", 90),
    ]:
        r = client.post(
            "/api/v1/inventory/goods-receipts",
            json={
                "po_id": "PO-2026-000807",
                "warehouse_id": "WH-BLR-01",
                "items": [
                    {
                        "sku_id": "SKU-000807",
                        "quantity_received": 10,
                        "lot_number": lot_num,
                        "expiry_date": (today + timedelta(days=days_out)).isoformat(),
                    }
                ],
            },
        )
        assert r.status_code == 201

    # Paginated lots endpoint
    p1 = client.get(
        "/api/v1/inventory/lots",
        params={
            "sku_id": "SKU-000807",
            "warehouse_id": "WH-BLR-01",
            "limit": 2,
            "offset": 0,
        },
    )
    assert p1.status_code == 200
    b1 = p1.json()
    assert b1["total"] == 3
    assert [i["lot_number"] for i in b1["items"]] == ["LOT-EXP-10", "LOT-EXP-25"]

    p2 = client.get(
        "/api/v1/inventory/lots",
        params={
            "sku_id": "SKU-000807",
            "warehouse_id": "WH-BLR-01",
            "limit": 2,
            "offset": 2,
        },
    )
    assert p2.status_code == 200
    assert [i["lot_number"] for i in p2.json()["items"]] == ["LOT-EXP-90"]

    # Near-expiry report defaults to config NEAR_EXPIRY_DAYS (30)
    rep = client.get(
        "/api/v1/inventory/reports/near-expiry", params={"limit": 1, "offset": 0}
    )
    assert rep.status_code == 200
    rep_body = rep.json()
    assert rep_body["days_window"] == 30
    assert rep_body["total"] == 2
    assert len(rep_body["items"]) == 1
    assert rep_body["items"][0]["lot_number"] == "LOT-EXP-10"

    # Explicit days override
    rep_15 = client.get("/api/v1/inventory/reports/near-expiry", params={"days": 15})
    assert rep_15.status_code == 200
    assert rep_15.json()["days_window"] == 15
    assert [i["lot_number"] for i in rep_15.json()["items"]] == ["LOT-EXP-10"]


def test_inventory_stock_expiring_contract_report_readonly_and_worker_emits_once(
    client, db_session, monkeypatch
):
    # Validate published example against Draft 2020-12 JSON Schema
    assert EXPIRING_SCHEMA_PATH.exists()
    assert EXPIRING_EXAMPLE_PATH.exists()
    _validate_expiring_schema(
        json.loads(EXPIRING_EXAMPLE_PATH.read_text(encoding="utf-8"))
    )

    monkeypatch.setattr(settings, "NEAR_EXPIRY_DAYS", 30)
    _seed_sku_env(
        db_session,
        sku_id="SKU-000808",
        po_id="PO-2026-000808",
        tracks_expiry=True,
    )

    today = datetime.now(UTC).date()
    # Receive a lot 200 days from expiry (outside 30-day configured window -> no event)
    r = client.post(
        "/api/v1/inventory/goods-receipts",
        json={
            "po_id": "PO-2026-000808",
            "warehouse_id": "WH-BLR-01",
            "items": [
                {
                    "sku_id": "SKU-000808",
                    "quantity_received": 20,
                    "lot_number": "LOT-WINDOW-TEST",
                    "expiry_date": (today + timedelta(days=200)).isoformat(),
                }
            ],
        },
    )
    assert r.status_code == 201
    assert (
        db_session.query(Outbox)
        .filter_by(event_type="inventory.stock.expiring")
        .count()
        == 0
    )

    # Calling GET /reports/near-expiry?days=365 is read-only and MUST NOT emit or suppress events
    rep = client.get("/api/v1/inventory/reports/near-expiry", params={"days": 365})
    assert rep.status_code == 200
    assert rep.json()["total"] == 1
    assert (
        db_session.query(Outbox)
        .filter_by(event_type="inventory.stock.expiring")
        .count()
        == 0
    )
    lot = db_session.query(StockLot).filter_by(lot_number="LOT-WINDOW-TEST").one()
    assert lot.near_expiry_notified_at is None

    # Scheduled worker scan before entering 30-day window sends nothing
    assert run_near_expiry_scan_once(db=db_session) == 0

    # Advance evaluation date into the configured 30-day window (175 days later -> 25 days left)
    crossed_date = today + timedelta(days=175)
    emitted_first = emit_near_expiry_events(db=db_session, as_of_date=crossed_date)
    assert emitted_first == 1

    events = (
        db_session.query(Outbox).filter_by(event_type="inventory.stock.expiring").all()
    )
    assert len(events) == 1
    payload = json.loads(events[0].payload)
    _validate_expiring_schema(payload)
    assert payload["payload"]["window_days"] == 30

    # Re-running scan emits NO duplicates
    emitted_second = emit_near_expiry_events(
        db=db_session, as_of_date=crossed_date + timedelta(days=1)
    )
    assert emitted_second == 0
    assert (
        db_session.query(Outbox)
        .filter_by(event_type="inventory.stock.expiring")
        .count()
        == 1
    )


def test_sequential_reservations_cannot_over_allocate_lot(db_session):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000809",
        po_id="PO-2026-000809",
        tracks_expiry=True,
    )
    lot = StockLot(
        sku_id="SKU-000809",
        warehouse_id="WH-BLR-01",
        lot_number="LOT-LAST-5",
        expiry_date=datetime.now(UTC).date() + timedelta(days=20),
        quantity_on_hand=0,
        quantity_reserved=0,
    )
    db_session.add(lot)
    db_session.flush()
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000809", warehouse_id="WH-BLR-01")
        .one()
    )
    from app.services.stock_ledger_service import apply_stock_change

    apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=5,
        reason="goods_receipt",
        lot=lot,
    )
    db_session.commit()

    r1 = reserve_stock(db_session, "SKU-000809", "WH-BLR-01", quantity=3)
    assert r1.status == "ACTIVE"

    with pytest.raises(InsufficientAvailableStockError):
        reserve_stock(db_session, "SKU-000809", "WH-BLR-01", quantity=3)

    _assert_inventory_matches_lots(db_session, "SKU-000809", "WH-BLR-01")


@pytest.mark.integration
def test_parallel_reservations_for_last_units_of_lot_postgres(db_session):
    if test_engine.dialect.name != "postgresql":
        pytest.skip("Integration test requires PostgreSQL")

    sku_id = "SKU-000890"
    warehouse_id = "WH-BLR-01"
    _seed_sku_env(
        db_session,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        po_id="PO-2026-000890",
        tracks_expiry=True,
    )
    lot = StockLot(
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        lot_number="LOT-RACE-01",
        expiry_date=date.today() + timedelta(days=20),
        quantity_on_hand=0,
        quantity_reserved=0,
    )
    db_session.add(lot)
    db_session.flush()
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id=sku_id, warehouse_id=warehouse_id)
        .one()
    )
    from app.services.stock_ledger_service import apply_stock_change

    apply_stock_change(
        db=db_session,
        inventory=inv,
        delta=5,
        reason="goods_receipt",
        lot=lot,
    )
    db_session.commit()

    def _try_reserve(_idx: int):
        session = TestingSessionLocal()
        try:
            res = reserve_stock(session, sku_id, warehouse_id, quantity=3)
            return ("ok", res.reservation_id)
        except InsufficientAvailableStockError:
            return ("insufficient", None)
        finally:
            session.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [
            f.result() for f in [pool.submit(_try_reserve, i) for i in range(2)]
        ]

    assert sorted(o[0] for o in outcomes) == ["insufficient", "ok"]
    _assert_inventory_matches_lots(db_session, sku_id, warehouse_id)


def test_expired_reservation_releases_lot_allocations_and_keeps_totals_synced(
    client, db_session
):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000810",
        po_id="PO-2026-000810",
        tracks_expiry=True,
    )
    today = date.today()
    for lot_num, days_out in [("LOT-EXP-A", 20), ("LOT-EXP-B", 40)]:
        r = client.post(
            "/api/v1/inventory/goods-receipts",
            json={
                "po_id": "PO-2026-000810",
                "warehouse_id": "WH-BLR-01",
                "items": [
                    {
                        "sku_id": "SKU-000810",
                        "quantity_received": 5,
                        "lot_number": lot_num,
                        "expiry_date": (today + timedelta(days=days_out)).isoformat(),
                    }
                ],
            },
        )
        assert r.status_code == 201

    res = reserve_stock(db_session, "SKU-000810", "WH-BLR-01", quantity=8)
    _assert_inventory_matches_lots(db_session, "SKU-000810", "WH-BLR-01")

    # Expire the reservation
    res.expires_at = datetime.now(UTC) - timedelta(seconds=5)
    db_session.commit()

    # Subsequent reservation triggers lazy expiry and releases lot allocations
    res2 = reserve_stock(db_session, "SKU-000810", "WH-BLR-01", quantity=7)
    assert res2.status == "ACTIVE"
    _assert_inventory_matches_lots(db_session, "SKU-000810", "WH-BLR-01")

    lots = {
        lot.lot_number: lot
        for lot in db_session.query(StockLot).filter_by(sku_id="SKU-000810").all()
    }
    assert lots["LOT-EXP-A"].quantity_reserved == 5
    assert lots["LOT-EXP-B"].quantity_reserved == 2


def test_near_expiry_worker_enabled_and_interval_configured_by_default():
    from app.core.config import Settings

    default_settings = Settings(
        _env_file=None,
        DATABASE_URL="sqlite:///./inventory_unit.db",
    )
    assert default_settings.ENABLE_NEAR_EXPIRY_WORKER is True
    assert default_settings.NEAR_EXPIRY_CHECK_INTERVAL_SECONDS == 3600.0
    assert default_settings.NEAR_EXPIRY_CHECK_INTERVAL_SECONDS > 0
    assert settings.ENABLE_NEAR_EXPIRY_WORKER is True
    assert settings.NEAR_EXPIRY_CHECK_INTERVAL_SECONDS > 0


def test_put_positive_update_expiry_tracked_without_expiry_returns_422_and_creates_no_lot(
    client, db_session
):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000811",
        po_id="PO-2026-000811",
        tracks_expiry=True,
        initial_qty=0,
    )

    resp = client.put(
        "/api/v1/inventory/SKU-000811/WH-BLR-01",
        json={"quantity_on_hand": 10, "version": 1},
    )
    assert resp.status_code == 422
    assert db_session.query(StockLot).filter_by(sku_id="SKU-000811").count() == 0
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000811", warehouse_id="WH-BLR-01")
        .one()
    )
    assert inv.quantity_on_hand == 0


def test_put_positive_update_expiry_tracked_with_valid_expiry_succeeds(
    client, db_session
):
    _seed_sku_env(
        db_session,
        sku_id="SKU-000812",
        po_id="PO-2026-000812",
        tracks_expiry=True,
        initial_qty=0,
    )
    expiry = datetime.now(UTC).date() + timedelta(days=45)

    resp = client.put(
        "/api/v1/inventory/SKU-000812/WH-BLR-01",
        json={
            "quantity_on_hand": 12,
            "version": 1,
            "lot_number": "LOT-PUT-01",
            "expiry_date": expiry.isoformat(),
        },
    )
    assert resp.status_code == 200
    assert resp.json()["quantity_on_hand"] == 12
    lot = (
        db_session.query(StockLot)
        .filter_by(sku_id="SKU-000812", lot_number="LOT-PUT-01")
        .one()
    )
    assert lot.expiry_date == expiry
    assert lot.quantity_on_hand == 12
    _assert_inventory_matches_lots(db_session, "SKU-000812", "WH-BLR-01")


def test_bulk_positive_update_expiry_tracked_without_expiry_raises_and_rolls_back(
    db_session,
):
    from app.schemas.inventory import BulkUpdateItem
    from app.services.inventory_service import bulk_update_inventory

    _seed_sku_env(
        db_session,
        sku_id="SKU-000813",
        po_id="PO-2026-000813",
        tracks_expiry=False,
        initial_qty=10,
    )
    _seed_sku_env(
        db_session,
        sku_id="SKU-000814",
        po_id="PO-2026-000814",
        tracks_expiry=True,
        initial_qty=0,
    )

    with pytest.raises(ValueError, match="expiry_date is required"):
        bulk_update_inventory(
            db=db_session,
            updates=[
                BulkUpdateItem(
                    sku_id="SKU-000813",
                    warehouse_id="WH-BLR-01",
                    quantity_delta=5,
                ),
                BulkUpdateItem(
                    sku_id="SKU-000814",
                    warehouse_id="WH-BLR-01",
                    quantity_delta=5,
                ),
            ],
        )

    db_session.expire_all()
    inv_non_expiry = (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000813", warehouse_id="WH-BLR-01")
        .one()
    )
    assert inv_non_expiry.quantity_on_hand == 10
    assert db_session.query(StockLot).filter_by(sku_id="SKU-000814").count() == 0


def test_bulk_positive_update_expiry_tracked_with_valid_expiry_succeeds(db_session):
    from app.schemas.inventory import BulkUpdateItem
    from app.services.inventory_service import bulk_update_inventory

    _seed_sku_env(
        db_session,
        sku_id="SKU-000815",
        po_id="PO-2026-000815",
        tracks_expiry=True,
        initial_qty=0,
    )
    expiry = datetime.now(UTC).date() + timedelta(days=60)

    updated = bulk_update_inventory(
        db=db_session,
        updates=[
            BulkUpdateItem(
                sku_id="SKU-000815",
                warehouse_id="WH-BLR-01",
                quantity_delta=8,
                lot_number="LOT-BULK-01",
                expiry_date=expiry,
            )
        ],
    )
    assert len(updated) == 1
    assert updated[0].quantity_on_hand == 8
    lot = (
        db_session.query(StockLot)
        .filter_by(sku_id="SKU-000815", lot_number="LOT-BULK-01")
        .one()
    )
    assert lot.expiry_date == expiry
    assert lot.quantity_on_hand == 8
    _assert_inventory_matches_lots(db_session, "SKU-000815", "WH-BLR-01")


def test_put_and_bulk_positive_update_non_expiry_tracked_unchanged(client, db_session):
    from app.schemas.inventory import BulkUpdateItem
    from app.services.inventory_service import bulk_update_inventory

    _seed_sku_env(
        db_session,
        sku_id="SKU-000816",
        po_id="PO-2026-000816",
        tracks_expiry=False,
        initial_qty=10,
    )

    resp = client.put(
        "/api/v1/inventory/SKU-000816/WH-BLR-01",
        json={"quantity_on_hand": 15, "version": 1},
    )
    assert resp.status_code == 200
    assert resp.json()["quantity_on_hand"] == 15

    updated = bulk_update_inventory(
        db=db_session,
        updates=[
            BulkUpdateItem(
                sku_id="SKU-000816",
                warehouse_id="WH-BLR-01",
                quantity_delta=5,
            )
        ],
    )
    assert updated[0].quantity_on_hand == 20


def test_cycle_count_positive_adjustment_rejected_for_expiry_tracked_sku(db_session):
    from app.models.stock_ledger import CycleCountTask
    from app.services.cycle_count_service import submit_cycle_count

    _seed_sku_env(
        db_session,
        sku_id="SKU-000817",
        po_id="PO-2026-000817",
        tracks_expiry=True,
        initial_qty=0,
    )
    task = CycleCountTask(
        count_id="CNT-LOT-001",
        sku_id="SKU-000817",
        warehouse_id="WH-BLR-01",
        abc_class="A",
        frequency_days=30,
        due_date=datetime.now(UTC).date(),
        status="PENDING",
    )
    db_session.add(task)
    db_session.commit()

    with pytest.raises(ValueError, match="expiry_date"):
        submit_cycle_count(
            db=db_session,
            count_id="CNT-LOT-001",
            counted_quantity=5,
            reason="found",
            counted_by="warehouse-manager",
        )

    assert db_session.query(StockLot).filter_by(sku_id="SKU-000817").count() == 0
    inv = (
        db_session.query(Inventory)
        .filter_by(sku_id="SKU-000817", warehouse_id="WH-BLR-01")
        .one()
    )
    assert inv.quantity_on_hand == 0
