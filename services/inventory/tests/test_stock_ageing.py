from datetime import date, timedelta

import pytest

from app.models.inventory import Inventory
from app.models.product import Product
from app.models.sales_history import SalesHistory
from app.routes.inventory import router as inventory_router
from app.routes.inventory import stock_ageing_route
from app.services.stock_ageing_service import (
    classify_ageing_bucket,
    get_stock_ageing_report,
)


@pytest.mark.parametrize(
    ("days", "expected_bucket"),
    [
        (0, "0-30"),
        (30, "0-30"),
        (31, "31-90"),
        (90, "31-90"),
        (91, "91-180"),
        (180, "91-180"),
        (181, "180+"),
        (None, "180+"),
    ],
)
def test_ageing_bucket_boundaries(days, expected_bucket):
    assert classify_ageing_bucket(days) == expected_bucket


def test_dead_stock_flag_and_recommendations(db_session):
    today = date(2026, 12, 8)

    # SKU-000901: dead stock in WH-BLR-01 (no sale in 120 days), but WH-BOM-01 actively sells it -> transfer
    db_session.add(
        Product(
            sku_id="SKU-000901",
            name="Transferable Valve",
            category="Hardware",
            unit_price=200.0,
            unit_cost=100.0,
        )
    )
    db_session.add_all(
        [
            Inventory(
                sku_id="SKU-000901",
                warehouse_id="WH-BLR-01",
                product_name="Transferable Valve",
                category="Hardware",
                quantity_on_hand=25,
                lead_time_days=5,
                safety_stock=5,
                version=1,
            ),
            Inventory(
                sku_id="SKU-000901",
                warehouse_id="WH-BOM-01",
                product_name="Transferable Valve",
                category="Hardware",
                quantity_on_hand=10,
                lead_time_days=5,
                safety_stock=5,
                version=1,
            ),
        ]
    )
    db_session.add_all(
        [
            SalesHistory(
                sku_id="SKU-000901",
                warehouse_id="WH-BLR-01",
                sale_date=today - timedelta(days=120),
                quantity_sold=2,
            ),
            SalesHistory(
                sku_id="SKU-000901",
                warehouse_id="WH-BOM-01",
                sale_date=date.today() - timedelta(days=2),
                quantity_sold=30,
            ),
        ]
    )

    # SKU-000902: dead stock (100 days), no other warehouse sells it -> stop_reordering
    db_session.add(
        Product(
            sku_id="SKU-000902",
            name="Obsolete Gasket",
            category="Hardware",
            unit_price=50.0,
            unit_cost=20.0,
        )
    )
    db_session.add(
        Inventory(
            sku_id="SKU-000902",
            warehouse_id="WH-DEL-01",
            product_name="Obsolete Gasket",
            category="Hardware",
            quantity_on_hand=15,
            lead_time_days=5,
            safety_stock=2,
            version=1,
        )
    )
    db_session.add(
        SalesHistory(
            sku_id="SKU-000902",
            warehouse_id="WH-DEL-01",
            sale_date=today - timedelta(days=100),
            quantity_sold=1,
        )
    )

    # SKU-000903: slow-moving (45 days, 31-90 bucket, not dead stock) -> review
    db_session.add(
        Product(
            sku_id="SKU-000903",
            name="Slow Sensor",
            category="Electronics",
            unit_price=80.0,
            unit_cost=40.0,
        )
    )
    db_session.add(
        Inventory(
            sku_id="SKU-000903",
            warehouse_id="WH-DEL-01",
            product_name="Slow Sensor",
            category="Electronics",
            quantity_on_hand=10,
            lead_time_days=5,
            safety_stock=2,
            version=1,
        )
    )
    db_session.add(
        SalesHistory(
            sku_id="SKU-000903",
            warehouse_id="WH-DEL-01",
            sale_date=today - timedelta(days=45),
            quantity_sold=2,
        )
    )
    db_session.commit()

    report = get_stock_ageing_report(db=db_session, as_of_date=today)
    by_pair = {(r["sku_id"], r["warehouse_id"]): r for r in report["items"]}

    blr_901 = by_pair[("SKU-000901", "WH-BLR-01")]
    assert blr_901["days_since_last_sale"] == 120
    assert blr_901["bucket"] == "91-180"
    assert blr_901["is_dead_stock"] is True
    assert blr_901["stock_value"] == 2500.0
    assert blr_901["recommendation"] == "transfer"
    assert "WH-BOM-01" in blr_901["recommendation_reason"]

    del_902 = by_pair[("SKU-000902", "WH-DEL-01")]
    assert del_902["is_dead_stock"] is True
    assert del_902["recommendation"] == "stop_reordering"
    assert del_902["stock_value"] == 300.0

    del_903 = by_pair[("SKU-000903", "WH-DEL-01")]
    assert del_903["bucket"] == "31-90"
    assert del_903["is_dead_stock"] is False
    assert del_903["recommendation"] == "review"


def test_missing_unit_cost_is_empty_and_counted(db_session):
    today = date(2026, 12, 8)
    # SKU-000904 has no Product row -> unit_cost and stock_value must be None, never guessed
    db_session.add(
        Inventory(
            sku_id="SKU-000904",
            warehouse_id="WH-BLR-01",
            product_name="Uncosted Part",
            category="Hardware",
            quantity_on_hand=12,
            lead_time_days=4,
            safety_stock=2,
            version=1,
        )
    )
    db_session.commit()

    report = get_stock_ageing_report(db=db_session, as_of_date=today)
    assert report["missing_cost_count"] == 1
    assert report["dead_stock_count"] == 1
    item = report["items"][0]
    assert item["sku_id"] == "SKU-000904"
    assert item["unit_cost"] is None
    assert item["stock_value"] is None
    assert item["bucket"] == "180+"

    bucket_180 = next(b for b in report["bucket_totals"] if b["bucket"] == "180+")
    assert bucket_180["missing_cost_count"] == 1
    assert bucket_180["total_units"] == 12
    assert bucket_180["total_value"] == 0.0


def test_stock_ageing_filters_and_pagination(db_session):
    today = date(2026, 12, 8)
    db_session.add(
        Product(
            sku_id="SKU-000905",
            name="Fresh Item",
            category="Hardware",
            unit_price=30.0,
            unit_cost=10.0,
        )
    )
    db_session.add(
        Inventory(
            sku_id="SKU-000905",
            warehouse_id="WH-BLR-01",
            product_name="Fresh Item",
            category="Hardware",
            quantity_on_hand=20,
            lead_time_days=3,
            safety_stock=5,
            version=1,
        )
    )
    db_session.add(
        SalesHistory(
            sku_id="SKU-000905",
            warehouse_id="WH-BLR-01",
            sale_date=today - timedelta(days=5),
            quantity_sold=5,
        )
    )
    db_session.add(
        Inventory(
            sku_id="SKU-000906",
            warehouse_id="WH-BOM-01",
            product_name="Dead Item",
            category="Hardware",
            quantity_on_hand=8,
            lead_time_days=3,
            safety_stock=2,
            version=1,
        )
    )
    db_session.commit()

    dead_only = get_stock_ageing_report(
        db=db_session, dead_stock_only=True, as_of_date=today
    )
    assert dead_only["total"] == 1
    assert dead_only["items"][0]["sku_id"] == "SKU-000906"

    wh_filtered = get_stock_ageing_report(
        db=db_session, warehouse_id="WH-BLR-01", bucket="0-30", as_of_date=today
    )
    assert wh_filtered["total"] == 1
    assert wh_filtered["items"][0]["sku_id"] == "SKU-000905"
    assert wh_filtered["items"][0]["recommendation"] is None

    paged = get_stock_ageing_report(db=db_session, limit=1, offset=1, as_of_date=today)
    assert paged["total"] == 2
    assert len(paged["items"]) == 1


def test_stock_ageing_route_registered_before_catchall(db_session):
    route_paths = [getattr(r, "path", None) for r in inventory_router.routes]
    ageing_idx = route_paths.index("/stock-ageing")
    catchall_idx = route_paths.index("/{sku_id}/{warehouse_id}")
    assert ageing_idx < catchall_idx

    res = stock_ageing_route(
        warehouse_id=None,
        bucket=None,
        dead_stock_only=False,
        limit=50,
        offset=0,
        db=db_session,
    )
    assert "items" in res
    assert "bucket_totals" in res
