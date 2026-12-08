import logging

import pytest

from app.models.inventory import Inventory
from app.models.product import Product
from app.models.supplier import Supplier, SupplierLeadTime
from app.routes.inventory import reorder_plan
from app.services.lead_time_service import (
    reset_invalid_lead_time_log_cache,
    resolve_supplier_lead_time,
)
from app.services.purchase_order_service import select_supplier
from app.services.reorder_service import build_reorder_context, calculate_reorder_point
from app.services.safety_stock_service import (
    calculate_lead_time_statistics,
    calculate_service_level_safety_stock,
)
from tests.conftest import seed_sales_history


@pytest.fixture(autouse=True)
def _clear_invalid_lead_time_log_cache():
    reset_invalid_lead_time_log_cache()
    yield
    reset_invalid_lead_time_log_cache()


def _seed_supplier_and_product(
    db_session,
    *,
    sku_id: str,
    supplier_id: str = "SUP-00801",
    supplier_lt: int = 12,
    unit_cost: float = 25.0,
    link_product: bool = True,
):
    sup = Supplier(
        supplier_id=supplier_id,
        supplier_name=f"Supplier {supplier_id}",
        sku_id=sku_id,
        unit_cost=unit_cost,
        lead_time_days=supplier_lt,
    )
    db_session.add(sup)
    if link_product:
        db_session.add(
            Product(
                sku_id=sku_id,
                name=f"Product {sku_id}",
                category="Hardware",
                unit_price=unit_cost * 2,
                unit_cost=unit_cost,
                supplier_id=supplier_id,
            )
        )
    db_session.commit()
    return sup


def test_resolve_valid_supplier_sku_lead_time(db_session):
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000801", supplier_id="SUP-00801", supplier_lt=14
    )
    db_session.add(
        SupplierLeadTime(
            supplier_id="SUP-00801",
            sku_id="SKU-000801",
            average_lead_time_days=4,
        )
    )
    db_session.commit()

    res = resolve_supplier_lead_time(
        db=db_session, supplier_id="SUP-00801", sku_id="SKU-000801"
    )
    assert res is not None
    assert res.lead_time_days == 4
    assert res.lead_time_source == "supplier_sku"


def test_resolve_missing_per_sku_record_uses_supplier_default(db_session):
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000802", supplier_id="SUP-00802", supplier_lt=11
    )

    res = resolve_supplier_lead_time(
        db=db_session, supplier_id="SUP-00802", sku_id="SKU-000802"
    )
    assert res is not None
    assert res.lead_time_days == 11
    assert res.lead_time_source == "supplier_default"


@pytest.mark.parametrize("bad_days", [0, -3])
def test_resolve_zero_or_negative_per_sku_lead_time_falls_back(db_session, bad_days):
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000803", supplier_id="SUP-00803", supplier_lt=9
    )
    db_session.add(
        SupplierLeadTime(
            supplier_id="SUP-00803",
            sku_id="SKU-000803",
            average_lead_time_days=bad_days,
        )
    )
    db_session.commit()

    res = resolve_supplier_lead_time(
        db=db_session, supplier_id="SUP-00803", sku_id="SKU-000803"
    )
    assert res is not None
    assert res.lead_time_days == 9
    assert res.lead_time_source == "supplier_default"


def test_invalid_lead_time_logged_only_once_per_pair(db_session, caplog):
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000804", supplier_id="SUP-00804", supplier_lt=8
    )
    db_session.add(
        SupplierLeadTime(
            supplier_id="SUP-00804",
            sku_id="SKU-000804",
            average_lead_time_days=0,
        )
    )
    db_session.commit()

    with caplog.at_level(logging.WARNING, logger="app.services.lead_time_service"):
        for _ in range(4):
            res = resolve_supplier_lead_time(
                db=db_session, supplier_id="SUP-00804", sku_id="SKU-000804"
            )
            assert res is not None and res.lead_time_days == 8

    warnings = [
        r
        for r in caplog.records
        if "SUP-00804" in r.message and "SKU-000804" in r.message
    ]
    assert len(warnings) == 1


def test_select_supplier_uses_per_sku_lead_time_and_preserves_rules(db_session):
    # Catalog-linked product prefers product.supplier_id + product.unit_cost
    _seed_supplier_and_product(
        db_session,
        sku_id="SKU-000805",
        supplier_id="SUP-00805",
        supplier_lt=15,
        unit_cost=30.0,
        link_product=True,
    )
    db_session.add(
        SupplierLeadTime(
            supplier_id="SUP-00805",
            sku_id="SKU-000805",
            average_lead_time_days=5,
        )
    )
    db_session.commit()

    chosen = select_supplier(db=db_session, sku_id="SKU-000805")
    assert chosen.supplier_id == "SUP-00805"
    assert chosen.unit_cost == 30.0
    assert chosen.lead_time_days == 5

    # Without catalog product, cheapest supplier is selected and per-SKU lead time applied
    db_session.add_all(
        [
            Supplier(
                supplier_id="SUP-00806",
                supplier_name="Expensive",
                sku_id="SKU-000806",
                unit_cost=50.0,
                lead_time_days=2,
            ),
            Supplier(
                supplier_id="SUP-00807",
                supplier_name="Cheapest",
                sku_id="SKU-000806",
                unit_cost=10.0,
                lead_time_days=20,
            ),
        ]
    )
    db_session.commit()
    db_session.add(
        SupplierLeadTime(
            supplier_id="SUP-00807",
            sku_id="SKU-000806",
            average_lead_time_days=6,
        )
    )
    db_session.commit()

    cheapest = select_supplier(db=db_session, sku_id="SKU-000806")
    assert cheapest.supplier_id == "SUP-00807"
    assert cheapest.unit_cost == 10.0
    assert cheapest.lead_time_days == 6


def test_reorder_point_and_plan_include_lead_time_days_and_source(db_session):
    # SKU-000808: has per-SKU lead time (5 days) vs supplier default (15 days)
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000808", supplier_id="SUP-00808", supplier_lt=15
    )
    db_session.add(
        SupplierLeadTime(
            supplier_id="SUP-00808",
            sku_id="SKU-000808",
            average_lead_time_days=5,
        )
    )
    seed_sales_history("SKU-000808", "WH-BLR-01", daily_quantity=4, days=30)
    inv_sku_lt = Inventory(
        sku_id="SKU-000808",
        warehouse_id="WH-BLR-01",
        product_name="SKU LT Item",
        category="Hardware",
        quantity_on_hand=5,
        lead_time_days=15,
        safety_stock=10,
        version=1,
    )
    db_session.add(inv_sku_lt)

    # SKU-000809: missing per-SKU lead time -> keeps Inventory.lead_time_days (12, not supplier 7)
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000809", supplier_id="SUP-00809", supplier_lt=7
    )
    seed_sales_history("SKU-000809", "WH-BLR-01", daily_quantity=4, days=30)
    inv_default_lt = Inventory(
        sku_id="SKU-000809",
        warehouse_id="WH-BLR-01",
        product_name="Default LT Item",
        category="Hardware",
        quantity_on_hand=5,
        lead_time_days=12,
        safety_stock=10,
        version=1,
    )
    db_session.add(inv_default_lt)
    db_session.commit()

    ctx = build_reorder_context(db=db_session)
    calc_sku = calculate_reorder_point(db=db_session, inventory=inv_sku_lt, context=ctx)
    assert calc_sku["lead_time_days"] == 5
    assert calc_sku["lead_time_source"] == "supplier_sku"
    assert calc_sku["reorder_point"] == int(
        calc_sku["rolling_avg_demand"] * 5 + calc_sku["adjusted_safety_stock"]
    )

    calc_def = calculate_reorder_point(
        db=db_session, inventory=inv_default_lt, context=ctx
    )
    assert calc_def["lead_time_days"] == 12
    assert calc_def["lead_time_source"] == "supplier_default"
    assert calc_def["reorder_point"] == int(
        calc_def["rolling_avg_demand"] * 12 + calc_def["adjusted_safety_stock"]
    )

    plan = reorder_plan(db=db_session)
    by_sku = {entry["sku_id"]: entry for entry in plan}
    assert by_sku["SKU-000808"]["lead_time_days"] == 5
    assert by_sku["SKU-000808"]["lead_time_source"] == "supplier_sku"
    assert by_sku["SKU-000809"]["lead_time_days"] == 12
    assert by_sku["SKU-000809"]["lead_time_source"] == "supplier_default"


def test_safety_stock_uses_shared_lead_time_helper_with_fallback(db_session):
    # Path 1: SKU with zero per-SKU lead time falls back to Inventory.lead_time_days (3), not Supplier (11)
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000810", supplier_id="SUP-00810", supplier_lt=11
    )
    db_session.add(
        SupplierLeadTime(
            supplier_id="SUP-00810",
            sku_id="SKU-000810",
            average_lead_time_days=0,
        )
    )
    seed_sales_history("SKU-000810", "WH-BLR-01", daily_quantity=5, days=30)
    db_session.add(
        Inventory(
            sku_id="SKU-000810",
            warehouse_id="WH-BLR-01",
            product_name="SS Zero Fallback Item",
            category="Hardware",
            quantity_on_hand=20,
            lead_time_days=3,
            safety_stock=10,
            version=1,
        )
    )

    # Path 2: SKU with no per-SKU row falls back to Inventory.lead_time_days (4), not Supplier (15)
    _seed_supplier_and_product(
        db_session, sku_id="SKU-000811", supplier_id="SUP-00811", supplier_lt=15
    )
    seed_sales_history("SKU-000811", "WH-BLR-01", daily_quantity=5, days=30)
    db_session.add(
        Inventory(
            sku_id="SKU-000811",
            warehouse_id="WH-BLR-01",
            product_name="SS Missing Fallback Item",
            category="Hardware",
            quantity_on_hand=20,
            lead_time_days=4,
            safety_stock=10,
            version=1,
        )
    )
    db_session.commit()

    stats_zero = calculate_lead_time_statistics(
        db=db_session,
        sku_id="SKU-000810",
        warehouse_id="WH-BLR-01",
        supplier_id="SUP-00810",
    )
    assert stats_zero["avg_lead_time"] == 3.0
    assert stats_zero["lead_time_source"] == "inventory_lead_time"

    ss_zero = calculate_service_level_safety_stock(
        db=db_session,
        sku_id="SKU-000810",
        warehouse_id="WH-BLR-01",
        base_safety_stock=10,
        abc_class="C",
        fallback_abc_tier="C",
    )
    assert ss_zero["inputs_used"]["avg_lead_time_days"] == 3.0

    stats_missing = calculate_lead_time_statistics(
        db=db_session,
        sku_id="SKU-000811",
        warehouse_id="WH-BLR-01",
        supplier_id="SUP-00811",
    )
    assert stats_missing["avg_lead_time"] == 4.0
    assert stats_missing["lead_time_source"] == "inventory_lead_time"

    ss_missing = calculate_service_level_safety_stock(
        db=db_session,
        sku_id="SKU-000811",
        warehouse_id="WH-BLR-01",
        base_safety_stock=10,
        abc_class="C",
        fallback_abc_tier="C",
    )
    assert ss_missing["inputs_used"]["avg_lead_time_days"] == 4.0
