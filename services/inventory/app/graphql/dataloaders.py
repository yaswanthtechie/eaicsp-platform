from sqlalchemy.orm import Session
from strawberry.dataloader import DataLoader

from app.models.product import Product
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
