from datetime import date, datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event

from app.core.auth import verify_token
from app.core.config import settings
from app.database import get_db
from app.graphql.schema import schema as graphql_schema
from app.main import app
from app.models.inventory import Inventory
from app.models.product import Product
from app.models.purchase_order import PurchaseOrder, PurchaseOrderVersion
from app.models.sales_history import SalesHistory
from app.models.stock_ledger import StockLedger
from app.models.supplier import Supplier
from app.models.warehouse import Warehouse
from tests.conftest import TestingSessionLocal, _as_user, override_get_db, test_engine

GRAPHQL_URL = "/api/v1/inventory/graphql"


def _seed_sample_data():
    db = TestingSessionLocal()
    try:
        wh1 = Warehouse(
            warehouse_id="WH-BLR-01",
            name="Bengaluru Hub",
            city="Bengaluru",
            state="KA",
            country="IN",
            pincode="560001",
            capacity_units=5000,
            warehouse_type="regional",
        )
        wh2 = Warehouse(
            warehouse_id="WH-MUM-01",
            name="Mumbai Hub",
            city="Mumbai",
            state="MH",
            country="IN",
            pincode="400001",
            capacity_units=5000,
            warehouse_type="regional",
        )
        p1 = Product(
            sku_id="SKU-000101",
            name="Industrial Bearing",
            category="hardware",
            unit_price=180.0,
            unit_cost=120.0,
        )
        p2 = Product(
            sku_id="SKU-000102",
            name="Hydraulic Valve",
            category="hydraulics",
            unit_price=350.0,
            unit_cost=250.0,
        )
        sup = Supplier(
            supplier_id="SUP-00001",
            supplier_name="Acme Components",
            sku_id="SKU-000101",
            unit_cost=120.0,
            lead_time_days=5,
        )
        inv1 = Inventory(
            sku_id="SKU-000101",
            warehouse_id="WH-BLR-01",
            product_name="Industrial Bearing",
            category="hardware",
            quantity_on_hand=20,
            reserved_quantity=5,
            reorder_point=30,
            safety_stock=10,
            lead_time_days=5,
            avg_daily_demand=4.0,
        )
        inv2 = Inventory(
            sku_id="SKU-000102",
            warehouse_id="WH-MUM-01",
            product_name="Hydraulic Valve",
            category="hydraulics",
            quantity_on_hand=100,
            reserved_quantity=0,
            reorder_point=15,
            safety_stock=5,
            lead_time_days=5,
            avg_daily_demand=1.0,
        )
        po1 = PurchaseOrder(
            po_id="PO-2026-000101",
            sku_id="SKU-000101",
            warehouse_id="WH-BLR-01",
            supplier_id="SUP-00001",
            quantity=50,
            unit_cost=120.0,
            expected_cost=6000.0,
            status="draft",
            approval_status="approved",
        )
        po2 = PurchaseOrder(
            po_id="PO-2026-000102",
            sku_id="SKU-000102",
            warehouse_id="WH-MUM-01",
            supplier_id="SUP-00001",
            quantity=25,
            unit_cost=250.0,
            expected_cost=6250.0,
            status="received",
            approval_status="approved",
        )
        sale = SalesHistory(
            sku_id="SKU-000101",
            warehouse_id="WH-BLR-01",
            sale_date=date(2025, 1, 1),
            quantity_sold=2,
        )
        ledger = StockLedger(
            sku_id="SKU-000101",
            warehouse_id="WH-BLR-01",
            change=10,
            quantity_before=10,
            quantity_after=20,
            reason="goods_receipt",
            reference="GR-0001",
            changed_by="warehouse_manager",
            timestamp=datetime.now(timezone.utc),
        )
        db.add_all([wh1, wh2, p1, p2, sup, inv1, inv2, po1, po2, sale, ledger])
        db.commit()
    finally:
        db.close()


def test_graphql_route_registered_before_catchall():
    route_paths = list(app.openapi()["paths"].keys())
    graphql_idx = next(
        i for i, p in enumerate(route_paths) if p.startswith(GRAPHQL_URL)
    )
    catchall_idx = next(
        i
        for i, p in enumerate(route_paths)
        if p == "/api/v1/inventory/{sku_id}/{warehouse_id}"
    )
    assert graphql_idx < catchall_idx


def test_graphql_exported_schema_matches_app():
    contract_path = (
        Path(__file__).resolve().parents[3]
        / "contracts"
        / "openapi"
        / "inventory.graphql"
    )
    assert contract_path.exists()
    assert (
        contract_path.read_text(encoding="utf-8")
        == graphql_schema.as_str().rstrip() + "\n"
    )


def test_graphql_products_and_warehouses_pagination(client):
    _seed_sample_data()
    query = """
    query {
      products(limit: 1, offset: 1) {
        skuId
        name
        category
        unitCost
      }
      warehouses(limit: 1, offset: 0) {
        warehouseId
        city
        warehouseType
      }
    }
    """
    resp = client.post(GRAPHQL_URL, json={"query": query})
    assert resp.status_code == 200
    body = resp.json()
    assert "errors" not in body
    assert len(body["data"]["products"]) == 1
    assert body["data"]["products"][0]["skuId"] == "SKU-000102"
    assert len(body["data"]["warehouses"]) == 1
    assert body["data"]["warehouses"][0]["warehouseId"] == "WH-BLR-01"


def test_graphql_stock_levels_and_purchase_orders_filters(client):
    _seed_sample_data()
    query = """
    query {
      stockLevels(warehouseId: "WH-BLR-01", skuIds: ["SKU-000101"]) {
        skuId
        warehouseId
        quantityOnHand
        reservedQuantity
        product {
          name
        }
        warehouse {
          city
        }
      }
      purchaseOrders(status: "draft", supplierId: "SUP-00001") {
        poId
        skuId
        quantity
        unitCost
        expectedCost
        status
      }
    }
    """
    resp = client.post(GRAPHQL_URL, json={"query": query})
    assert resp.status_code == 200
    body = resp.json()
    assert "errors" not in body
    levels = body["data"]["stockLevels"]
    assert len(levels) == 1
    assert levels[0]["quantityOnHand"] == 20
    assert levels[0]["product"]["name"] == "Industrial Bearing"
    assert levels[0]["warehouse"]["city"] == "Bengaluru"
    pos = body["data"]["purchaseOrders"]
    assert len(pos) == 1
    assert pos[0]["poId"] == "PO-2026-000101"


def test_graphql_reorder_plan_stock_ageing_and_stock_ledger(client):
    _seed_sample_data()
    db = TestingSessionLocal()
    try:
        db.add(
            SalesHistory(
                sku_id="SKU-000102",
                warehouse_id="WH-MUM-01",
                sale_date=date.today(),
                quantity_sold=5,
            )
        )
        db.commit()
    finally:
        db.close()

    query = """
    query {
      reorderPlan(warehouseId: "WH-BLR-01", limit: 10) {
        skuId
        warehouseId
        leadTimeDays
        leadTimeSource
      }
      stockAgeing(bucket: "180+", limit: 10) {
        skuId
        warehouseId
        bucket
        stockValue
        recommendation
      }
      stockLedger(skuId: "SKU-000101", warehouseId: "WH-BLR-01", limit: 10) {
        skuId
        warehouseId
        change
        quantityBefore
        quantityAfter
        reason
      }
    }
    """
    resp = client.post(GRAPHQL_URL, json={"query": query})
    assert resp.status_code == 200
    body = resp.json()
    assert "errors" not in body
    assert len(body["data"]["reorderPlan"]) == 1
    assert body["data"]["reorderPlan"][0]["skuId"] == "SKU-000101"
    assert len(body["data"]["stockAgeing"]) == 1
    assert body["data"]["stockAgeing"][0]["skuId"] == "SKU-000101"
    assert body["data"]["stockLedger"][0]["reason"] == "goods_receipt"


def test_graphql_read_only_rejects_mutations(client):
    resp = client.post(
        GRAPHQL_URL,
        json={"query": 'mutation { updateStock(skuId: "SKU-000101") { skuId } }'},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "errors" in body
    assert "mutation" in body["errors"][0]["message"].lower()


def test_graphql_requires_inventory_read_permission(client_raw):
    unauth = client_raw.post(GRAPHQL_URL, json={"query": "{ products { skuId } }"})
    assert unauth.status_code == 401

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[verify_token] = _as_user("compliance_officer")
    with TestClient(app) as c:
        forbidden = c.post(GRAPHQL_URL, json={"query": "{ products { skuId } }"})
    app.dependency_overrides.clear()
    assert forbidden.status_code == 403


def test_graphql_blocks_internal_cost_fields_for_supplier_role():
    _seed_sample_data()

    async def _supplier_with_read():
        return {
            "valid": True,
            "role": "supplier",
            "user_id": 99,
            "email": "supplier@example.com",
            "permissions": ["inventory:read", "supplier:read"],
        }

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[verify_token] = _supplier_with_read
    with TestClient(app) as c:
        resp = c.post(
            GRAPHQL_URL,
            json={"query": "{ products { skuId unitCost } }"},
        )
    app.dependency_overrides.clear()
    assert resp.status_code == 200
    body = resp.json()
    assert "errors" in body
    assert "Forbidden" in body["errors"][0]["message"]


def test_graphql_enforces_depth_and_complexity_limits(client, monkeypatch):
    _seed_sample_data()
    monkeypatch.setattr(settings, "GRAPHQL_MAX_DEPTH", 2)
    deep_resp = client.post(
        GRAPHQL_URL,
        json={"query": "{ stockLevels { product { skuId } } }"},
    )
    assert deep_resp.status_code == 200
    assert "depth" in deep_resp.json()["errors"][0]["message"].lower()

    monkeypatch.setattr(settings, "GRAPHQL_MAX_DEPTH", 6)
    monkeypatch.setattr(settings, "GRAPHQL_MAX_COMPLEXITY", 2)
    complex_resp = client.post(
        GRAPHQL_URL,
        json={"query": "{ products { skuId name category unitCost } }"},
    )
    assert complex_resp.status_code == 200
    assert "complexity" in complex_resp.json()["errors"][0]["message"].lower()


def test_graphql_rejects_deep_introspection_query(client):
    deep_introspection = """
    query {
      __schema {
        types {
          fields {
            type {
              ofType {
                ofType {
                  name
                }
              }
            }
          }
        }
      }
    }
    """
    resp = client.post(GRAPHQL_URL, json={"query": deep_introspection})
    assert resp.status_code == 200
    body = resp.json()
    assert "errors" in body
    assert "depth" in body["errors"][0]["message"].lower()


def test_graphql_50_purchase_orders_uses_dataloader_without_n_plus_one(client):
    db = TestingSessionLocal()
    try:
        warehouses = [
            Warehouse(
                warehouse_id=f"WH-TST-0{i}",
                name=f"Warehouse {i}",
                city=f"City {i}",
                state="KA",
                country="IN",
                pincode="560001",
                capacity_units=5000,
                warehouse_type="regional",
            )
            for i in range(1, 6)
        ]
        products = [
            Product(
                sku_id=f"SKU-00020{i}",
                name=f"Product {i}",
                category="hardware",
                unit_price=150.0 + i,
                unit_cost=100.0 + i,
            )
            for i in range(10)
        ]
        sup = Supplier(
            supplier_id="SUP-00002",
            supplier_name="Bulk Supplier",
            sku_id="SKU-000200",
            unit_cost=100.0,
            lead_time_days=4,
        )
        pos = [
            PurchaseOrder(
                po_id=f"PO-2026-0010{idx:02d}",
                sku_id=f"SKU-00020{idx % 10}",
                warehouse_id=f"WH-TST-0{(idx % 5) + 1}",
                supplier_id="SUP-00002",
                quantity=10 + idx,
                unit_cost=100.0,
                expected_cost=1000.0,
                status="draft",
                approval_status="approved",
            )
            for idx in range(50)
        ]
        versions = [
            PurchaseOrderVersion(
                po_id=po.po_id,
                version=v,
                sku_id=po.sku_id,
                warehouse_id=po.warehouse_id,
                supplier_id=po.supplier_id,
                quantity=po.quantity + v,
                unit_cost=100.0,
                expected_cost=1000.0,
                status="draft",
                approval_status="approved",
                changed_by="test-user",
                reason="amendment" if v > 1 else "created",
            )
            for po in pos
            for v in (1, 2)
        ]
        db.add_all([*warehouses, *products, sup, *pos])
        db.flush()
        db.add_all(versions)
        db.commit()
    finally:
        db.close()

    queries: list[str] = []

    def _capture_sql(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    event.listen(test_engine, "before_cursor_execute", _capture_sql)
    try:
        resp = client.post(
            GRAPHQL_URL,
            json={
                "query": """
                query {
                  purchaseOrders(limit: 50) {
                    poId
                    skuId
                    warehouseId
                    product {
                      skuId
                      name
                    }
                    warehouse {
                      warehouseId
                      city
                    }
                    versions {
                      version
                      quantity
                      reason
                    }
                  }
                }
                """
            },
        )
    finally:
        event.remove(test_engine, "before_cursor_execute", _capture_sql)

    assert resp.status_code == 200
    body = resp.json()
    assert "errors" not in body
    assert len(body["data"]["purchaseOrders"]) == 50
    for po in body["data"]["purchaseOrders"]:
        assert [v["version"] for v in po["versions"]] == [1, 2]
    assert len(queries) <= 5
