"""Benchmark set-based stock-ledger reconciliation on current_stock.csv or synthetic 3,000 rows."""

from __future__ import annotations

import csv
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models as _models  # noqa: F401
from app.core.config import settings
from app.database import Base
from app.models.inventory import Inventory
from app.models.stock_ledger import StockLedger
from app.services.reconciliation_service import run_reconciliation

CSV_PATH = (
    Path(__file__).resolve().parents[3] / "data-platform" / "out" / "current_stock.csv"
)


def main() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        rows_loaded = 0
        if CSV_PATH.exists():
            with CSV_PATH.open("r", encoding="utf-8") as fh:
                for idx, row in enumerate(csv.DictReader(fh), start=1):
                    sku_id = row.get("sku_id") or f"SKU-{idx:06d}"
                    wh_id = row.get("warehouse_id") or "WH-BLR-01"
                    qty = int(float(row.get("quantity_on_hand") or 0))
                    db.add(
                        Inventory(
                            sku_id=sku_id,
                            warehouse_id=wh_id,
                            product_name=row.get("product_name") or f"Product {sku_id}",
                            category=row.get("category") or "General",
                            quantity_on_hand=qty,
                            lead_time_days=5,
                            safety_stock=10,
                            version=1,
                        )
                    )
                    db.add(
                        StockLedger(
                            sku_id=sku_id,
                            warehouse_id=wh_id,
                            change=qty,
                            quantity_before=0,
                            quantity_after=qty,
                            reason="decrement",
                            changed_by="bench",
                            timestamp=datetime.now(UTC),
                        )
                    )
                    rows_loaded += 1
        else:
            for idx in range(1, 3001):
                sku_id = f"SKU-{idx:06d}"
                wh_id = "WH-BLR-01"
                db.add(
                    Inventory(
                        sku_id=sku_id,
                        warehouse_id=wh_id,
                        product_name=f"Scale SKU {idx}",
                        category="Hardware",
                        quantity_on_hand=100,
                        lead_time_days=5,
                        safety_stock=10,
                        version=1,
                    )
                )
                db.add(
                    StockLedger(
                        sku_id=sku_id,
                        warehouse_id=wh_id,
                        change=100,
                        quantity_before=0,
                        quantity_after=100,
                        reason="decrement",
                        changed_by="bench",
                        timestamp=datetime.now(UTC),
                    )
                )
                rows_loaded += 1
        db.commit()

        t0 = time.perf_counter()
        summary = run_reconciliation(db=db, apply=False, triggered_by="bench")
        elapsed = time.perf_counter() - t0

        print(
            f"rows={rows_loaded} skus_checked={summary.skus_checked} "
            f"elapsed_s={elapsed:.3f} limit_s={settings.RECONCILE_MAX_DURATION_SECONDS} "
            f"within_limit={summary.within_time_limit}"
        )


if __name__ == "__main__":
    main()
