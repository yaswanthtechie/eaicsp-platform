import logging
import time

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session

from app.core.auth import (
    require_permission,
    require_roles,
)
from app.core.config import settings
from app.database import get_db
from app.schemas.inventory import (
    BulkUpdateItem,
    BulkUploadResponse,
    DeleteResponse,
    DemandSpikeRequest,
    InventoryCreate,
    InventoryResponse,
    InventoryUpdate,
    LowStockResponse,
    MultiEchelonResponse,
    ReorderCheckResponse,
    ReorderPlanEntry,
    ReservationCreateRequest,
    ReservationResponse,
    SafetyStockResponse,
    SimulationResponse,
    StockAgeingReportResponse,
    TransferRecommendationResponse,
    WhatIfRequest,
    WhatIfResponse,
)
from app.schemas.master_data import (
    ProductListResponse,
    ProductResponse,
    WarehouseListResponse,
    WarehouseResponse,
)
from app.schemas.supplier_performance import (
    SupplierPerformanceResponse,
)
from app.services.cache_service import (
    get_all_inventory_generation,
    get_cached_all_inventory,
    get_cached_inventory,
    set_cached_all_inventory,
    set_cached_inventory,
)
from app.services.idempotency_service import (
    caller_scope,
    execute_idempotent,
)
from app.services.inventory_service import (
    bulk_update_inventory,
    bulk_upload_csv,
    create_inventory,
    decrement_stock,
    delete_inventory,
    get_all_inventory,
    get_inventory,
    get_low_stock_items,
    inventory_response,
    simulate_demand_spike,
    update_inventory,
    what_if_simulation,
)
from app.services.lot_service import LotValidationError
from app.services.master_data_service import (
    list_products,
    list_warehouses,
    parse_ids,
)
from app.services.multi_echelon_service import (
    fulfill_shortage,
)
from app.services.network_optimization_service import (
    optimize_network_safety_stock,
)
from app.services.reorder_service import (
    calculate_reorder_point,
    get_reorder_plan,
)
from app.services.reservation_service import (
    InsufficientAvailableStockError,
    ReservationExpiredError,
    ReservationNotFoundError,
    ReservationStateError,
    confirm_reservation,
    release_reservation,
    reserve_stock,
)
from app.services.safety_stock_service import (
    calculate_service_level_safety_stock,
)
from app.services.simulation_service import (
    simulate_demand_growth,
)
from app.services.stock_ageing_service import (
    get_stock_ageing_report,
)
from app.services.supplier_performance_service import (
    calculate_all_suppliers_performance,
    get_supplier_performance,
)
from app.services.transfer_recommendation_service import (
    generate_transfer_recommendations,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# =========================================================
# CREATE INVENTORY
# Permission: inventory:write
# =========================================================


@router.post(
    "",
    response_model=InventoryResponse,
    status_code=201,
    dependencies=[Depends(require_permission("inventory:write"))],
)
def create_inventory_route(
    inventory: InventoryCreate,
    db: Session = Depends(get_db),
):
    try:
        result = create_inventory(
            db=db,
            inventory=inventory,
        )

        if result is None:
            raise HTTPException(
                status_code=409,
                detail="SKU already exists in warehouse",
            )

        return inventory_response(
            inventory=result,
            db=db,
        )

    except HTTPException:
        raise

    except LotValidationError as exc:
        db.rollback()

        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# GET ALL INVENTORY
# Permission: inventory:read
# =========================================================


@router.get(
    "",
    response_model=list[InventoryResponse],
    dependencies=[Depends(require_permission("inventory:read"))],
)
def get_all_inventory_route(
    db: Session = Depends(get_db),
):
    cached = get_cached_all_inventory()
    if cached is not None:
        return cached

    read_gen = get_all_inventory_generation()
    items = get_all_inventory(db)
    result = [
        inventory_response(
            inventory=item,
            db=db,
        )
        for item in items
    ]
    set_cached_all_inventory(result, generation=read_gen)
    return result


# =========================================================
# REORDER PLAN
# Permission: inventory:read
# =========================================================


@router.get(
    "/reorder-plan",
    response_model=list[ReorderPlanEntry],
    dependencies=[Depends(require_permission("inventory:read"))],
)
def reorder_plan(
    db: Session = Depends(get_db),
):
    try:
        return get_reorder_plan(db=db)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid inventory data: {exc}",
        ) from exc


# =========================================================
# TRANSFER RECOMMENDATIONS
# Permission: inventory:read
# =========================================================


@router.get(
    "/transfer-recommendations",
    response_model=list[TransferRecommendationResponse],
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get inter-warehouse transfer recommendations (R16-B2)",
    description=(
        "Evaluates SKUs below reorder point and recommends inter-warehouse transfers "
        "when available from warehouses with excess stock cover via configured lanes. "
        "Recommends transfer if it arrives before a new PO and costs less than the "
        "configured share of PO cost; otherwise recommends a purchase order."
    ),
    responses={
        200: {"description": "List of transfer / replenishment recommendations"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
@router.get(
    "/transfers/recommendations",
    response_model=list[TransferRecommendationResponse],
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get inter-warehouse transfer recommendations (alias)",
    include_in_schema=False,
)
def transfer_recommendations_route(
    db: Session = Depends(get_db),
):
    try:
        return generate_transfer_recommendations(db=db, publish_events=False)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid transfer data: {exc}",
        ) from exc


@router.post(
    "/transfer-recommendations/publish",
    response_model=list[TransferRecommendationResponse],
    dependencies=[Depends(require_permission("inventory:write"))],
    summary="Publish inventory.transfer.recommended events (R16-B2)",
    description=(
        "Same recommendations as the GET endpoint, and records one "
        "inventory.transfer.recommended event per transfer per day in the outbox."
    ),
    responses={
        200: {"description": "Recommendations; transfer events recorded in the outbox"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
def publish_transfer_recommendations_route(
    db: Session = Depends(get_db),
):
    try:
        return generate_transfer_recommendations(db=db, publish_events=True)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"Invalid transfer data: {exc}",
        ) from exc


# =========================================================
# STOCK AGEING & DEAD STOCK REPORT (R16-B6)
# Permission: inventory:read
# =========================================================


@router.get(
    "/stock-ageing",
    response_model=StockAgeingReportResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get stock ageing and dead-stock report (R16-B6)",
    description=(
        "Returns per-SKU, per-warehouse ageing metrics (days since last sale, "
        "stock cover days, stock value), ageing bucket totals, dead-stock flags, "
        "and actionable recommendations (transfer, stop_reordering, or review)."
    ),
    responses={
        200: {
            "description": "Paginated stock ageing report with bucket totals",
            "content": {
                "application/json": {
                    "example": {
                        "items": [
                            {
                                "sku_id": "SKU-000123",
                                "product_name": "Industrial Valve",
                                "warehouse_id": "WH-BLR-01",
                                "quantity_on_hand": 40,
                                "unit_cost": 120.0,
                                "stock_value": 4800.0,
                                "last_sale_date": "2026-07-01",
                                "days_since_last_sale": 160,
                                "stock_cover_days": None,
                                "bucket": "91-180",
                                "is_dead_stock": True,
                                "recommendation": "transfer",
                                "recommendation_reason": (
                                    "Warehouse WH-BOM-01 has active demand (3.0/day); "
                                    "transfer stock from WH-BLR-01."
                                ),
                            }
                        ],
                        "total": 1,
                        "limit": 50,
                        "offset": 0,
                        "bucket_totals": [
                            {
                                "bucket": "0-30",
                                "item_count": 0,
                                "total_units": 0,
                                "total_value": 0.0,
                                "missing_cost_count": 0,
                            },
                            {
                                "bucket": "31-90",
                                "item_count": 0,
                                "total_units": 0,
                                "total_value": 0.0,
                                "missing_cost_count": 0,
                            },
                            {
                                "bucket": "91-180",
                                "item_count": 1,
                                "total_units": 40,
                                "total_value": 4800.0,
                                "missing_cost_count": 0,
                            },
                            {
                                "bucket": "180+",
                                "item_count": 0,
                                "total_units": 0,
                                "total_value": 0.0,
                                "missing_cost_count": 0,
                            },
                        ],
                        "missing_cost_count": 0,
                        "dead_stock_count": 1,
                    }
                }
            },
        },
        400: {"description": "Invalid filter parameter"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
def stock_ageing_route(
    warehouse_id: str | None = Query(default=None),
    bucket: str | None = Query(default=None),
    dead_stock_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    try:
        return get_stock_ageing_report(
            db=db,
            warehouse_id=warehouse_id,
            bucket=bucket,
            dead_stock_only=dead_stock_only,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# LOW STOCK
# Permission: inventory:read
# =========================================================


@router.get(
    "/low-stock",
    response_model=list[LowStockResponse],
    dependencies=[Depends(require_permission("inventory:read"))],
)
def low_stock_route(
    db: Session = Depends(get_db),
):
    try:
        return get_low_stock_items(db)

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# SUPPLIER ON-TIME DELIVERY PERFORMANCE (R15 / #325)
# Permission: inventory:read
# =========================================================


@router.get(
    "/suppliers/performance",
    response_model=list[SupplierPerformanceResponse],
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get supplier on-time delivery performance",
)
def get_all_suppliers_performance_route(
    supplier_id: str | None = None,
    db: Session = Depends(get_db),
):
    return calculate_all_suppliers_performance(db, supplier_id=supplier_id)


@router.get(
    "/suppliers/{supplier_id}/performance",
    response_model=SupplierPerformanceResponse,
    responses={404: {"description": "Supplier not found"}},
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get supplier on-time delivery performance by supplier ID",
)
def get_supplier_performance_route(
    supplier_id: str,
    db: Session = Depends(get_db),
):
    perf = get_supplier_performance(db, supplier_id=supplier_id)
    if perf is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Supplier '{supplier_id}' not found",
        )
    return perf


# =========================================================
# PRODUCTS & WAREHOUSES MASTER DATA (R15 / #353 / #354)
# Permission: inventory:read
# =========================================================

# Largest OFFSET the database accepts (signed 64-bit integer).
MAX_OFFSET = 2**63 - 1


def _ids_validation_error(exc: ValueError) -> RequestValidationError:
    """Same 422 body as every other query validation error in the contract."""
    return RequestValidationError(
        [{"type": "value_error", "loc": ("query", "ids"), "msg": str(exc)}]
    )


@router.get(
    "/products",
    response_model=ProductListResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get list of products",
    description="Retrieve a paginated list of products with optional canonical ID filtering.",
    responses={
        200: {
            "description": "List of products with total count",
            "content": {
                "application/json": {
                    "example": {
                        "items": [
                            {
                                "sku_id": "SKU-000001",
                                "name": "Product 1",
                                "category": "Electronics",
                                "unit_of_measure": "PCS",
                            }
                        ],
                        "total": 1,
                    }
                }
            },
        },
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
def get_products_route(
    limit: int = Query(
        default=500,
        ge=1,
        le=1000,
        description="Maximum number of products to return",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        le=MAX_OFFSET,
        description="Number of products to skip",
    ),
    ids: str | None = Query(
        default=None,
        description=(
            "Optional comma-separated list of canonical SKU IDs, at most 1000. "
            "Results are still paged by limit and offset."
        ),
    ),
    db: Session = Depends(get_db),
):
    try:
        id_list = parse_ids(ids)
    except ValueError as exc:
        raise _ids_validation_error(exc) from exc
    items, total = list_products(db, ids=id_list, limit=limit, offset=offset)
    return ProductListResponse(
        items=[ProductResponse.model_validate(item) for item in items],
        total=total,
    )


@router.get(
    "/warehouses",
    response_model=WarehouseListResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get list of warehouses",
    description="Retrieve a paginated list of warehouses with optional canonical ID filtering.",
    responses={
        200: {
            "description": "List of warehouses with total count",
            "content": {
                "application/json": {
                    "example": {
                        "items": [
                            {
                                "warehouse_id": "WH-BLR-01",
                                "name": "Bangalore Warehouse",
                                "city": "Bangalore",
                                "state": "Karnataka",
                                "country": "India",
                            }
                        ],
                        "total": 1,
                    }
                }
            },
        },
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
    },
)
def get_warehouses_route(
    limit: int = Query(
        default=500,
        ge=1,
        le=1000,
        description="Maximum number of warehouses to return",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        le=MAX_OFFSET,
        description="Number of warehouses to skip",
    ),
    ids: str | None = Query(
        default=None,
        description=(
            "Optional comma-separated list of canonical warehouse IDs, at most 1000. "
            "Results are still paged by limit and offset."
        ),
    ),
    db: Session = Depends(get_db),
):
    try:
        id_list = parse_ids(ids)
    except ValueError as exc:
        raise _ids_validation_error(exc) from exc
    items, total = list_warehouses(db, ids=id_list, limit=limit, offset=offset)
    return WarehouseListResponse(
        items=[WarehouseResponse.model_validate(item) for item in items],
        total=total,
    )


# =========================================================
# BULK UPLOAD
# Roles:
# warehouse_manager OR procurement_manager
# =========================================================


@router.post(
    "/bulk-upload",
    response_model=BulkUploadResponse,
)
def bulk_upload_route(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    auth=Depends(
        require_roles(
            "warehouse_manager",
            "procurement_manager",
        )
    ),
):
    start_time = time.perf_counter()

    try:
        result = bulk_upload_csv(
            db=db,
            file=file,
        )

        elapsed_seconds = time.perf_counter() - start_time

        return {
            **result,
            "elapsed_seconds": round(
                elapsed_seconds,
                4,
            ),
        }

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# BULK UPDATE
# Roles:
# warehouse_manager OR procurement_manager
# =========================================================


@router.post(
    "/bulk-update",
)
def bulk_update_route(
    updates: list[BulkUpdateItem],
    db: Session = Depends(get_db),
    auth=Depends(
        require_roles(
            "warehouse_manager",
            "procurement_manager",
        )
    ),
):
    try:
        result = bulk_update_inventory(
            updates=updates,
            db=db,
        )

        return [
            inventory_response(
                inventory=item,
                db=db,
            )
            for item in result
        ]

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


# =========================================================
# WHAT-IF SIMULATION
# Roles:
# ceo OR vp_operations
# =========================================================


@router.post(
    "/what-if",
    response_model=WhatIfResponse,
)
async def what_if_route(
    request: WhatIfRequest,
    db: Session = Depends(get_db),
    auth=Depends(
        require_roles(
            "ceo",
            "vp_operations",
        )
    ),
):
    try:
        return what_if_simulation(
            db=db,
            spike_percent=request.spike_percent,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# DEMAND GROWTH SIMULATION
# Permission: inventory:read
# =========================================================


@router.get(
    "/simulate",
    dependencies=[Depends(require_permission("inventory:read"))],
)
def simulate_inventory(
    growth_percent: float = 30.0,
    db: Session = Depends(get_db),
):
    if growth_percent < 0:
        raise HTTPException(
            status_code=400,
            detail="Growth percentage cannot be negative",
        )

    try:
        return simulate_demand_growth(
            db=db,
            growth_percent=growth_percent,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# DECREMENT INVENTORY
# Permission: inventory:write
#
# M3:
# Consume FIFO cost layers whenever stock leaves.
#
# Important:
# Missing cost layers must not block physical stock
# movement. They only affect valuation accuracy.
# =========================================================


@router.post(
    "/decrement",
    dependencies=[Depends(require_permission("inventory:write"))],
)
def decrement_inventory_route(
    sku_id: str,
    warehouse_id: str,
    quantity: int,
    db: Session = Depends(get_db),
):
    item = decrement_stock(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
        quantity=quantity,
    )
    return inventory_response(inventory=item, db=db)


# =========================================================
# REORDER CHECK
# Permission: inventory:read
# =========================================================


@router.get(
    "/{sku_id}/{warehouse_id}/reorder-check",
    response_model=ReorderCheckResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
)
def reorder_check_route(
    sku_id: str,
    warehouse_id: str,
    db: Session = Depends(get_db),
):
    inventory = get_inventory(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
    )

    if inventory is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory not found",
        )

    try:
        calculation = calculate_reorder_point(
            db=db,
            inventory=inventory,
        )

        reorder_point = calculation["reorder_point"]

        needs_reorder = inventory.quantity_on_hand < reorder_point

        suggested_order_qty = max(
            reorder_point - inventory.quantity_on_hand,
            0,
        )

        return {
            "sku_id": inventory.sku_id,
            "current_qty": inventory.quantity_on_hand,
            "reorder_point": reorder_point,
            "needs_reorder": needs_reorder,
            "suggested_order_qty": suggested_order_qty,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# DEMAND SPIKE SIMULATION
# Permission: inventory:read
# =========================================================


@router.post(
    "/{sku_id}/{warehouse_id}/simulate",
    response_model=SimulationResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
)
def simulate_route(
    sku_id: str,
    warehouse_id: str,
    request: DemandSpikeRequest,
    db: Session = Depends(get_db),
):
    try:
        result = simulate_demand_spike(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            demand_spike_percent=(request.demand_spike_percent),
        )

        if result is None:
            raise HTTPException(
                status_code=404,
                detail="Inventory not found",
            )

        return result

    except HTTPException:
        raise

    except LotValidationError as exc:
        db.rollback()

        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# SAFETY STOCK (SERVICE LEVEL)
# Permission: inventory:read
# =========================================================


@router.get(
    "/{sku_id}/{warehouse_id}/safety-stock",
    response_model=SafetyStockResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get service-level safety stock",
    description=(
        "Calculates safety stock from demand and lead-time variability with target "
        "service level based on ABC-XYZ classification. Falls back to configured/current "
        "safety stock if history is insufficient."
    ),
    responses={
        200: {"description": "Service-level safety stock calculation result"},
        400: {"description": "Invalid parameters"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Inventory not found"},
    },
)
@router.get(
    "/safety-stock/{sku_id}/{warehouse_id}",
    response_model=SafetyStockResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
    summary="Get service-level safety stock (alias)",
    include_in_schema=False,
)
def get_safety_stock_route(
    sku_id: str,
    warehouse_id: str,
    weeks: int | None = Query(
        default=None,
        ge=2,
        le=104,
        description="Optional demand history window in weeks (min 2, max 104 weeks)",
    ),
    db: Session = Depends(get_db),
):
    if weeks is not None and weeks * 7 < settings.SAFETY_STOCK_MIN_DEMAND_DAYS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Requested weeks={weeks} ({weeks * 7} days) is less than the "
                f"minimum demand history days ({settings.SAFETY_STOCK_MIN_DEMAND_DAYS})"
            ),
        )

    inventory = get_inventory(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
    )

    if inventory is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory not found",
        )

    try:
        return calculate_service_level_safety_stock(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            weeks=weeks,
        )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# STOCK RESERVATIONS (R16-B3)
# Permission: inventory:write
# =========================================================


@router.post(
    "/reservations",
    response_model=ReservationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a stock reservation (R16-B3)",
    description=(
        "Reserves available inventory for a SKU and warehouse. Supports optional "
        "Idempotency-Key header for safe retries."
    ),
    responses={
        201: {"description": "Stock reservation created"},
        400: {"description": "Invalid reservation request"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Inventory not found"},
        409: {
            "description": "Insufficient available stock or Idempotency-Key conflict with different request body"
        },
    },
)
def create_reservation_route(
    data: ReservationCreateRequest,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        description="Optional idempotency key for safe request retries.",
    ),
    db: Session = Depends(get_db),
    auth=Depends(require_permission("inventory:write")),
):
    try:
        return execute_idempotent(
            db=db,
            idempotency_key=idempotency_key,
            scope=caller_scope("POST:/api/v1/inventory/reservations", auth),
            request_payload=data,
            success_status_code=status.HTTP_201_CREATED,
            action=lambda: reserve_stock(
                db=db,
                sku_id=data.sku_id,
                warehouse_id=data.warehouse_id,
                quantity=data.quantity,
                ttl_seconds=data.ttl_seconds,
                commit=False,
            ),
            serialize=lambda res: ReservationResponse.model_validate(res),
        )
    except ReservationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except InsufficientAvailableStockError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/reservations/{reservation_id}/release",
    response_model=ReservationResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_permission("inventory:write"))],
    summary="Release an active stock reservation (R16-B3)",
    responses={
        200: {"description": "Stock reservation released"},
        400: {"description": "Invalid reservation ID"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Reservation or inventory not found"},
        409: {"description": "Reservation is not active and cannot be released"},
    },
)
def release_reservation_route(
    reservation_id: str,
    db: Session = Depends(get_db),
):
    try:
        return release_reservation(db=db, reservation_id=reservation_id)
    except ReservationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ReservationStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/reservations/{reservation_id}/confirm",
    response_model=ReservationResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_permission("inventory:write"))],
    summary="Confirm an active stock reservation (R16-B3)",
    responses={
        200: {"description": "Stock reservation confirmed and inventory deducted"},
        400: {"description": "Invalid reservation ID"},
        401: {"description": "Missing or invalid token"},
        403: {"description": "Insufficient permissions"},
        404: {"description": "Reservation or inventory not found"},
        409: {
            "description": "Reservation expired, invalid state, or insufficient stock"
        },
    },
)
def confirm_reservation_route(
    reservation_id: str,
    db: Session = Depends(get_db),
):
    try:
        return confirm_reservation(db=db, reservation_id=reservation_id)
    except ReservationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except (
        ReservationExpiredError,
        ReservationStateError,
        InsufficientAvailableStockError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


# =========================================================
# UPDATE INVENTORY
# Permission: inventory:write
# =========================================================


@router.put(
    "/{sku_id}/{warehouse_id}",
    response_model=InventoryResponse,
    dependencies=[Depends(require_permission("inventory:write"))],
)
def update_inventory_route(
    sku_id: str,
    warehouse_id: str,
    inventory: InventoryUpdate,
    db: Session = Depends(get_db),
):
    try:
        result = update_inventory(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            inventory=inventory,
        )

        if result is None:
            raise HTTPException(
                status_code=404,
                detail="Inventory not found",
            )

        return result

    except HTTPException:
        raise

    except LotValidationError as exc:
        db.rollback()

        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# MULTI-ECHELON FULFILLMENT
# Permission: inventory:write
# =========================================================


@router.post(
    "/multi-echelon/fulfill",
    response_model=MultiEchelonResponse,
    dependencies=[Depends(require_permission("inventory:write"))],
)
def multi_echelon_fulfill_route(
    sku_id: str,
    warehouse_id: str,
    required_quantity: int,
    db: Session = Depends(get_db),
):
    if required_quantity <= 0:
        raise HTTPException(
            status_code=400,
            detail="Required quantity must be greater than zero",
        )

    try:
        return fulfill_shortage(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            required_quantity=required_quantity,
        )

    except ValueError as exc:
        db.rollback()

        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# GET SINGLE INVENTORY
# Permission: inventory:read
# =========================================================


@router.get(
    "/{sku_id}/{warehouse_id}",
    response_model=InventoryResponse,
    dependencies=[Depends(require_permission("inventory:read"))],
)
def get_inventory_route(
    sku_id: str,
    warehouse_id: str,
    db: Session = Depends(get_db),
):
    cached = get_cached_inventory(sku_id=sku_id, warehouse_id=warehouse_id)
    if cached is not None:
        return cached

    item = get_inventory(
        db=db,
        sku_id=sku_id,
        warehouse_id=warehouse_id,
    )

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Inventory not found",
        )

    try:
        response_data = inventory_response(
            inventory=item,
            db=db,
        )
        set_cached_inventory(
            sku_id=sku_id,
            warehouse_id=warehouse_id,
            data=response_data,
        )
        return response_data

    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


# =========================================================
# DELETE INVENTORY
# Permission: inventory:write
# =========================================================


@router.delete(
    "/{sku_id}/{warehouse_id}",
    response_model=DeleteResponse,
    dependencies=[Depends(require_permission("inventory:write"))],
)
def delete_inventory_route(
    sku_id: str,
    warehouse_id: str,
    db: Session = Depends(get_db),
):
    try:
        deleted = delete_inventory(
            db=db,
            sku_id=sku_id,
            warehouse_id=warehouse_id,
        )

        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="Inventory not found",
            )

        return {"message": "Inventory deleted successfully"}

    except HTTPException:
        raise

    except Exception:
        db.rollback()
        raise


@router.get(
    "/network-optimization",
)
def network_optimization(
    days: int = 30,
    db: Session = Depends(get_db),
    auth=Depends(require_permission("inventory:read")),
):
    try:
        return optimize_network_safety_stock(
            db=db,
            days=days,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
