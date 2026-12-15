from sqlalchemy.orm import Session
from strawberry.dataloader import DataLoader

from app.models.product import Product
from app.models.purchase_order import PurchaseOrderVersion
from app.models.warehouse import Warehouse


def build_product_loader(db: Session) -> DataLoader[str, Product | None]:
    async def _load_products(sku_ids: list[str]) -> list[Product | None]:
        unique_ids = list(dict.fromkeys(sku_ids))
        if not unique_ids:
            return [None for _ in sku_ids]
        rows = db.query(Product).filter(Product.sku_id.in_(unique_ids)).all()
        by_id = {row.sku_id: row for row in rows}
        return [by_id.get(sku_id) for sku_id in sku_ids]

    return DataLoader(load_fn=_load_products)


def build_warehouse_loader(db: Session) -> DataLoader[str, Warehouse | None]:
    async def _load_warehouses(warehouse_ids: list[str]) -> list[Warehouse | None]:
        unique_ids = list(dict.fromkeys(warehouse_ids))
        if not unique_ids:
            return [None for _ in warehouse_ids]
        rows = db.query(Warehouse).filter(Warehouse.warehouse_id.in_(unique_ids)).all()
        by_id = {row.warehouse_id: row for row in rows}
        return [by_id.get(wh_id) for wh_id in warehouse_ids]

    return DataLoader(load_fn=_load_warehouses)


def build_po_versions_loader(
    db: Session,
) -> DataLoader[str, list[PurchaseOrderVersion]]:
    async def _load_versions(po_ids: list[str]) -> list[list[PurchaseOrderVersion]]:
        unique_ids = list(dict.fromkeys(po_ids))
        if not unique_ids:
            return [[] for _ in po_ids]
        rows = (
            db.query(PurchaseOrderVersion)
            .filter(PurchaseOrderVersion.po_id.in_(unique_ids))
            .order_by(PurchaseOrderVersion.po_id, PurchaseOrderVersion.version)
            .all()
        )
        by_po: dict[str, list[PurchaseOrderVersion]] = {}
        for row in rows:
            by_po.setdefault(row.po_id, []).append(row)
        return [by_po.get(po_id, []) for po_id in po_ids]

    return DataLoader(load_fn=_load_versions)
