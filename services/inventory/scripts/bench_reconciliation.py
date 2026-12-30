"""Benchmark set-based stock-ledger reconciliation (dry-run and apply) on seeded Inventory without ledger rows."""

from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models as _models  # noqa: F401
from app.core.config import settings
from app.database import Base
from app.models.inventory import Inventory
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
                rows_loaded += 1
        db.commit()

        t0 = time.perf_counter()
        dry = run_reconciliation(db=db, apply=False, triggered_by="bench")
        dry_elapsed = time.perf_counter() - t0

        t1 = time.perf_counter()
        applied = run_reconciliation(db=db, apply=True, triggered_by="bench")
        apply_elapsed = time.perf_counter() - t1

        print(
            f"rows={rows_loaded} dry_run_s={dry_elapsed:.3f} (mismatches={dry.mismatch_count}, "
            f"within_limit={dry.within_time_limit}) apply_s={apply_elapsed:.3f} "
            f"(repaired={applied.repaired_count}, within_limit={applied.within_time_limit}) "
            f"limit_s={settings.RECONCILE_MAX_DURATION_SECONDS}"
        )


if __name__ == "__main__":
    main()
