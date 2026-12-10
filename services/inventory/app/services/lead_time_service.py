import logging
import threading
from dataclasses import dataclass
from typing import Literal, Mapping

from sqlalchemy.orm import Session

from app.models.product import Product
from app.models.supplier import Supplier, SupplierLeadTime

logger = logging.getLogger(__name__)

LeadTimeSource = Literal["supplier_sku", "supplier_default"]

_logged_invalid_pairs: set[tuple[str, str]] = set()
_logged_invalid_pairs_lock = threading.Lock()


@dataclass(frozen=True)
class LeadTimeResolution:
    """Resolved lead time in days and its provenance."""

    lead_time_days: int
    lead_time_source: LeadTimeSource


def reset_invalid_lead_time_log_cache() -> None:
    """Clear the deduplication set for invalid per-SKU lead-time warnings (used in tests)."""
    with _logged_invalid_pairs_lock:
        _logged_invalid_pairs.clear()


def _log_invalid_pair_once(
    supplier_id: str,
    sku_id: str,
    raw_value: int | None,
) -> None:
    pair = (supplier_id, sku_id)
    with _logged_invalid_pairs_lock:
        if pair in _logged_invalid_pairs:
            return
        _logged_invalid_pairs.add(pair)
    logger.warning(
        "Invalid per-SKU lead time %r for supplier %s and SKU %s; "
        "falling back to supplier default.",
        raw_value,
        supplier_id,
        sku_id,
    )


def resolve_supplier_lead_time(
    db: Session,
    supplier_id: str | None,
    sku_id: str,
    default_lead_time_days: int | None = None,
    lead_times_by_pair: Mapping[tuple[str, str], SupplierLeadTime] | None = None,
    suppliers_by_id: Mapping[str, Supplier] | None = None,
) -> LeadTimeResolution | None:
    """
    Resolve lead time for a (supplier_id, sku_id) pair.

    Priority:
    1. Valid SupplierLeadTime.average_lead_time_days (> 0) -> 'supplier_sku'
    2. Supplier.lead_time_days (or provided default_lead_time_days) -> 'supplier_default'
    """
    if supplier_id:
        if lead_times_by_pair is not None:
            slt = lead_times_by_pair.get((supplier_id, sku_id))
        else:
            slt = (
                db.query(SupplierLeadTime)
                .filter(
                    SupplierLeadTime.supplier_id == supplier_id,
                    SupplierLeadTime.sku_id == sku_id,
                )
                .first()
            )

        if slt is not None:
            raw_days = slt.average_lead_time_days
            if raw_days is not None and int(raw_days) > 0:
                return LeadTimeResolution(
                    lead_time_days=int(raw_days),
                    lead_time_source="supplier_sku",
                )
            _log_invalid_pair_once(supplier_id, sku_id, raw_days)

        if default_lead_time_days is None:
            if suppliers_by_id is not None:
                supplier = suppliers_by_id.get(supplier_id)
            else:
                supplier = (
                    db.query(Supplier)
                    .filter(Supplier.supplier_id == supplier_id)
                    .first()
                )
            if supplier is not None:
                default_lead_time_days = supplier.lead_time_days

    if default_lead_time_days is not None and int(default_lead_time_days) > 0:
        return LeadTimeResolution(
            lead_time_days=int(default_lead_time_days),
            lead_time_source="supplier_default",
        )

    return None


def resolve_sku_lead_time(
    db: Session,
    sku_id: str,
    fallback_lead_time_days: int,
    products_by_sku: Mapping[str, Product] | None = None,
    suppliers_by_id: Mapping[str, Supplier] | None = None,
    cheapest_supplier_by_sku: Mapping[str, Supplier] | None = None,
    lead_times_by_pair: Mapping[tuple[str, str], SupplierLeadTime] | None = None,
) -> LeadTimeResolution:
    """
    Resolve lead time for a SKU using the same supplier selection order as select_supplier,
    falling back to fallback_lead_time_days ('supplier_default') if no supplier exists.
    """
    supplier: Supplier | None = None

    if products_by_sku is not None:
        product = products_by_sku.get(sku_id)
    else:
        product = db.query(Product).filter(Product.sku_id == sku_id).first()

    if product is not None and product.supplier_id:
        if suppliers_by_id is not None:
            supplier = suppliers_by_id.get(product.supplier_id)
        else:
            supplier = (
                db.query(Supplier)
                .filter(Supplier.supplier_id == product.supplier_id)
                .first()
            )

    if supplier is None:
        if cheapest_supplier_by_sku is not None:
            supplier = cheapest_supplier_by_sku.get(sku_id)
        else:
            supplier = (
                db.query(Supplier)
                .filter(Supplier.sku_id == sku_id)
                .order_by(Supplier.unit_cost.asc())
                .first()
            )

    if supplier is not None:
        resolved = resolve_supplier_lead_time(
            db=db,
            supplier_id=supplier.supplier_id,
            sku_id=sku_id,
            default_lead_time_days=fallback_lead_time_days,
            lead_times_by_pair=lead_times_by_pair,
            suppliers_by_id=suppliers_by_id,
        )
        if resolved is not None and resolved.lead_time_source == "supplier_sku":
            return resolved

    return LeadTimeResolution(
        lead_time_days=int(fallback_lead_time_days),
        lead_time_source="supplier_default",
    )
