# Inventory Service

FastAPI microservice for multi-echelon inventory management, automated purchase orders, FIFO valuation, compliance checks, approval workflows, and network optimization.

## Technology Stack

- **Runtime & Framework:** Python 3.11+, FastAPI, Pydantic v2
- **Persistence:** PostgreSQL, SQLAlchemy, Psycopg2
- **Testing & HTTP:** Pytest, HTTPX, Coverage

---

## Quick Start

From `services/inventory`:

```powershell
.\myenv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pytest -q
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

- **Swagger UI:** `http://localhost:8001/docs`
- **Platform Auth Service:** `http://localhost:8005`
- **Compliance Service:** `http://localhost:8003`

---

## 1. Multi-Echelon Inventory

Supports hierarchical distribution across warehouse tiers: **Central → Regional → Local**.

- **Reorder Point:** $\text{ROP} = (\text{Avg Daily Demand} \times \text{Lead Time}) + \text{Safety Stock}$
- **Core Features:** Low-stock detection, circular hierarchy validation, parent warehouse shortage fulfillment, and cross-warehouse stock transfers.
- **Key Endpoints:** `GET /api/v1/inventory/reorder-plan`, `POST /api/v1/inventory/transfer`, `POST /api/v1/inventory/multi-echelon/fulfill`

---

## 2. Demand-Driven Automatic Purchase Orders

When stock falls below the reorder point, a structured draft purchase order is generated for the lowest-cost compliant supplier:
- Calculates suggested order quantity and expected purchase cost.
- Checks supplier compliance before PO creation and prevents duplicate draft POs.
- **Manual Draft Endpoint:** `POST /api/v1/inventory/purchase-orders/draft` (Permission: `purchase_order:create`).

---

## 3. Inventory Valuation

Supports cost-layer based inventory valuation using FIFO and weighted average:
- Inbound stock received against purchase orders creates new FIFO cost layers.
- Outbound stock movements consume cost layers in FIFO sequence.
- **Valuation Endpoint:** `GET /api/v1/inventory/reports/inventory-value?method=fifo`

---

## 4. Optimistic Locking

Inventory records track an integer `version` column. Concurrent updates validate that the provided version matches the database version before committing, returning `409 Conflict` on version mismatch to prevent lost updates.

---

## 4b. Stock Reservations & Idempotency (R16-B3)

### Stock Reservation Lifecycle
- **Statuses:** `ACTIVE` → `COMMITTED` (confirmed and deducted from stock & FIFO layers), `RELEASED` (cancelled, releasing `reserved_quantity`), or `EXPIRED` (past `expires_at`).
- **Available Stock:** Calculated as `available_quantity = quantity_on_hand - reserved_quantity`. Active reservations cannot be consumed by `/decrement`, `/bulk-update`, `PUT /{sku_id}/{warehouse_id}`, or multi-echelon transfers. (Reorder, low-stock, and transfer checks continue to evaluate physical `quantity_on_hand`. In the reorder plan, `supplier_default` means the lead time used before per-SKU data existed — the inventory value.)
- **Row-Level Concurrency Protection:** All reservation mutations acquire PostgreSQL row locks via `.with_for_update()` in consistent **`Inventory` → `StockReservation` → `InventoryCostLayer`** order to prevent overselling, double release/confirm, and deadlocks. Row locks are used instead of an optimistic version column because a reservation must read and update an inventory row in one step, and a row lock makes concurrent requests wait instead of failing and retrying.
- **Reservation Expiration & Lazy Cleanup:** Configured via `RESERVATION_EXPIRATION_SECONDS` (default `900` seconds / 15 minutes) and `RESERVATION_MAX_TTL_SECONDS` (default `86400` seconds / 24 hours). No Redis TTL or external scheduler is required—expired `ACTIVE` holds are released lazily under row lock during `reserve_stock()`, `confirm_reservation()`, and stock deductions, ensuring `reserved_quantity` is decremented at most once.

### API Idempotency (`Idempotency-Key`)
- **Supported Endpoints:** `POST /api/v1/inventory/reservations`, `POST /api/v1/inventory/purchase-orders/draft`, and `POST /api/v1/inventory/goods-receipts`.
- **Behavior:** Optional `Idempotency-Key` header (omitting it preserves existing behavior). Stored in `idempotency_records` with `(idempotency_key, scope)` uniqueness, canonical request-body SHA-256 hash (no tokens/secrets stored), HTTP status, JSON response, and `expires_at`.
  - **Same key + same scope + same body:** Replays the original response without re-executing the operation.
  - **Same key + same scope + different body (or in-progress race):** Returns `409 Conflict`.
  - **Retention:** Configured via `IDEMPOTENCY_RETENTION_SECONDS` (default `86400` seconds / 24 hours); expired keys are purged lazily on reuse.

### Running Reservation & Idempotency Tests
```powershell
# Unit, route, and migration tests (SQLite)
python -m pytest tests/test_stock_reservation_models.py tests/test_reservation_service.py tests/test_reservation_idempotency_api.py -v

# PostgreSQL concurrency integration tests (requires live PostgreSQL *_test DB)
$env:INTEGRATION_TEST = "1"
python -m pytest -o addopts= -m integration tests/test_reservation_service.py tests/test_reservation_idempotency_api.py -v
```

---

## 5. Authentication & Permissions

Integrates with Platform Auth Service (`http://localhost:8005`) for role-based access control:
- **Permissions:** `inventory:read`, `inventory:write`
- **Roles:** `warehouse_manager`, `procurement_manager`, `ceo`, `vp_operations`
- Service calls require `Authorization: Bearer <token>` and `X-Caller-Service: inventory-service`.

---

## 6. Compliance Integration

Automatic and manual draft purchase orders perform screening checks with the Compliance Service.

### Decision Handling

| Compliance Result | Automatic PO (Stock Movements) | Manual `POST /purchase-orders/draft` |
|---|---|---|
| `CLEAR` | Draft PO created | 201 Created, draft PO returned |
| `BLOCK` / `REVIEW` | Skipped, warning logged with decision & supplier | 409 Conflict with decision and reason |
| Service Unavailable | Skipped, warning logged, retried on next movement | 503 Service Unavailable |
| Invalid / Error Response | Skipped, warning logged, retried on next movement | 502 Bad Gateway |

**Failure Mode:** Fail closed on the PO, never on physical stock movements. Physical stock operations (sales, decrements, bulk uploads) always succeed and commit. Skipped reorders leave warning logs for manual follow-up.

**Known Gap:** `/api/v1/compliance/internal-check` is not yet exposed by the Compliance Service (which currently exposes `/screen`). Until implemented, automatic POs are safely skipped with visible warnings.

---

## 7. Automated PO Approval Workflow

Every new purchase order starts with `approval_status = "pending_vp_approval"` (the name is kept for DB compatibility) and waits for a procurement manager:
- **Approve Endpoint:** `POST /api/v1/inventory/purchase-orders/{po_id}/approve` (Role: `procurement_manager`). On approval, `inventory.po.approved` is written to the outbox in the same transaction. A non-existent PO returns `404`; a token without `user_id` returns `401`.
- **Receive Endpoint:** `POST /api/v1/inventory/purchase-orders/{po_id}/receive`. A PO can't be received until it's approved.

---

## 8. Supply-Network Optimization

Calculates network-level safety-stock recommendations across the multi-echelon hierarchy without modifying physical quantities.

### Safety-Stock Formula
```text
safety stock = max(baseline_safety_stock, ceil(z × σ_pooled × √lead_time))
target       = safety stock + ceil(downstream_demand × lead_time)
```
- $\sigma_{\text{pooled}} = \sqrt{\sum \sigma_i^2}$: Variances add across locations, providing risk-pooling benefits upstream.
- $z$: Set via `NETWORK_SERVICE_LEVEL_Z` (default `1.65` $\approx$ 95% cycle service level).
- Baseline configured `safety_stock` acts as an enforced floor.
- **Endpoint:** `GET /api/v1/inventory/network-optimization?days=30`

---

## 9. Forecast Contract — Contract First

Versioned contract v1 aligned to the Forecast Service's output:
- **Shape:** Monthly `{date, predicted, lower, upper}` points, `interval_level`, `model_version`, and `generated_at`.
- **Tolerant Reader:** `extra="ignore"` ensures additional fields (such as `latency_ms`) are ignored without breaking Inventory.

### Contract Gaps to Agree with Forecast Owner

| Field | Forecast Service Today | Why Inventory Needs It |
|---|---|---|
| `sku_id`, `warehouse_id` | Accepted in request, but forecast is aggregate | Reorder points are per SKU and warehouse |
| `generated_at` | Not returned | Stale forecasts must fall back to history |
| `interval_level` | Not returned | Required to convert prediction bands to standard deviation |
| `granularity`, `contract_version` | Not returned | Explicit units and contract versioning |

### Forecast Consumption Adapter (`forecast_adapter.py`)
1. Only use forecast if SKU and warehouse match.
2. Only use fresh forecast (`age <= FORECAST_MAX_AGE_DAYS`, default 35 days).
3. Only use forecast covering the target date.
4. Otherwise, fall back to historical rolling average demand and record fallback reason.

---

## 10. Database & Migration

- **Primary Models:** `Inventory` (composite key: `sku_id` + `warehouse_id`), `SalesHistory`, `Supplier`, `PurchaseOrder`, `InventoryCostLayer`.

### Upgrading an Existing Database (Round 10)
SQLAlchemy `create_all()` does not add columns to existing tables. For pre-Round-10 databases, run the one-off migration:
```powershell
python -m scripts.migrate_add_approval_status
```
Adds `approval_status` (VARCHAR NOT NULL DEFAULT 'approved') so existing draft POs remain receivable.

---

## 11. Testing

Run the test suite from `services/inventory`:
```powershell
python -m pytest -q
```
**Current Result: 202 passed, 13 skipped, 7 deselected** (222 total collected)

*(The 13 skipped tests in `test_auth_integration.py` require the live Platform Auth service on port 8005. All mock, unit, and business-logic integration tests pass 100%).*

---

## Round 12–13 Status (Milestones 1–3 Productionization)

| Milestone / Capability | Implementation Details | Status |
| ---------------------- | ---------------------- | ------ |
| M1 — Multi-Echelon & Schema Migrations | Dynamic Alembic migrations (`alembic upgrade head`), `approval_status` column support, zero manual `create_all()`. | Completed |
| M2 — Transactional Outbox & Kafka Publisher | Atomic outbox table writes on low stock and PO draft, fail-safe producer, background relay worker; events are dead-lettered (status = DEAD) after OUTBOX_MAX_RETRIES failed publishes. | Completed |
| M3 — Redis Cache-Aside & Graceful Degradation | Item & collection caching with TTL, auto-invalidation on stock transfers & mutations, fail-open to DB on Redis failure. | Completed |

---

## Docker Compose Quick Start

To spin up the complete environment including PostgreSQL, Redis, Kafka, the Inventory Service, and the Outbox Relay worker:

```bash
# 1. Ensure .env has POSTGRES_PASSWORD defined
cp .env.example .env
# Edit .env and supply your secure POSTGRES_PASSWORD

# 2. Build and run all services
docker compose -f docker-compose.dev.yml up --build -d

# 3. Check container health
docker compose -f docker-compose.dev.yml ps
```

The service container automatically runs `alembic upgrade head` on startup before launching Uvicorn, and exposes `/health` on port 8001.

Verify database tables created by migration on startup:
```bash
docker compose -f docker-compose.dev.yml exec postgres psql -U postgres -d inventory -c "\dt"
# lists: alembic_version, inventory, outbox, purchase_orders, sales_history, suppliers, inventory_cost_layers
```

---

## Transactional Outbox Relay Worker

The Outbox Relay continuously polls pending outbox events and dispatches them to Kafka (`inventory.stock.low`, `inventory.po.drafted`).

Run the relay worker standalone:

```powershell
python -m app.services.outbox_relay
```

In Docker Compose, this is automatically managed by the dedicated `outbox-relay` container.

---

## Running Tests

Unit tests (runs against local SQLite without live external brokers or Docker running):

```powershell
python -m pytest -q
```

Integration tests (requires docker compose dev stack running):

```powershell
# 1. Start background infrastructure
docker compose -f docker-compose.dev.yml up -d

# 2. Run integration suite (locking, migrations, real Redis, real Kafka)
python -m pytest -m integration -q
```

---

## Cache Performance Benchmark

To reproduce the latency numbers between uncached database reads and cached Redis reads:

```powershell
python scripts/benchmark_cache_latency.py --iterations 100
```

```text
======================================================================
BENCHMARK RESULTS SUMMARY
======================================================================
Metric                 Uncached (DB)        Cached (Redis)       Delta / Speedup
---------------------  -------------------  -------------------  ---------------
Average Latency:           0.66 ms             0.47 ms            1.4x faster
Min Latency:               0.48 ms             0.31 ms
Max Latency:               2.46 ms             2.13 ms
======================================================================
Conclusion: Redis caching provides approximately a 1.4x latency speedup.
======================================================================
```

> [!NOTE]
> **Cache-Aside Concurrency Limit & TTL**:
> Under cache-aside pattern, there exists a brief concurrent race window where a GET reads the DB, an update commits and invalidates the cache, and the earlier GET writes back the stale value. In this service, stale windows are strictly bounded by `REDIS_CACHE_TTL_SECONDS` (default: 300s, configurable down to 60s for high-velocity catalogs).
## 12. Main API Reference

| Method | Endpoint | Description | Access / Role |
|---|---|---|---|
| `GET` | `/api/v1/inventory` | List all inventory items | `inventory:read` |
| `POST` | `/api/v1/inventory` | Create new inventory item | `inventory:write` |
| `POST` | `/api/v1/inventory/decrement` | Decrement stock & FIFO layers | `inventory:write` |
| `GET` | `/api/v1/inventory/reorder-plan` | View SKU reorder status | `inventory:read` |
| `POST` | `/api/v1/inventory/transfer` | Warehouse-to-warehouse transfer | `inventory:write` |
| `GET` | `/api/v1/inventory/network-optimization` | Network safety-stock calculation | `inventory:read` |
| `POST` | `/api/v1/inventory/purchase-orders/draft` | Create draft purchase order | `purchase_order:create` |
| `POST` | `/api/v1/inventory/purchase-orders/{id}/approve` | Approve draft purchase order | `procurement_manager` |
| `POST` | `/api/v1/inventory/purchase-orders/{id}/receive` | Receive approved purchase order | `inventory:write` |
| `POST` | `/api/v1/inventory/what-if` | Run demand-spike simulation | `ceo` / `vp_operations` |
| `GET` | `/api/v1/inventory/reports/inventory-value` | Inventory valuation report (FIFO) | `inventory:read` |

---

## Round 14 Status (React to Supplier Compliance Changes)

| Milestone / Capability | Implementation Details | Status |
| ---------------------- | ---------------------- | ------ |
| Milestone — First Kafka Consumer | Consumes `compliance.supplier.status_changed` in consumer group `inventory-service`. Automatically puts open draft POs on hold with reason when supplier moves to blocked or "needs review", and releases them back to draft when cleared. | Completed |
| Idempotency & Offset Commit | Processed `event_id` stored in `processed_events` table; offset committed ONLY after DB write succeeds. Crash-before-commit is fully safe on restart. | Completed |
| Out-of-Order Event Handling | Monitored via `supplier_compliance_states` using `occurred_at`. Older events never regress newer state (e.g. older "blocked" arriving after "cleared" is safely skipped). | Completed |
| Dead-Letter Queue (DLQ) & Retry | Poison pills (unparseable JSON, unknown `event_version != 1`, missing fields) routed to `compliance.supplier.status_changed.dlq` with failure reason. If DLQ fails, message is retried without dropping. Transient failures rewind consumer and back off. | Completed |
| Scope-Restricted Release | Migration `005_po_hold_source` tracks `hold_source = 'compliance'` so CLEAR events only release compliance-placed holds. | Completed |
| Containerized Consumer | Added `compliance-consumer` service to `docker-compose.dev.yml` with healthcheck heartbeat. | Completed |
| Test Producer Script | Provided `scripts/publish_compliance_event.py` for isolated producer simulation. | Completed |

---

## Compliance Consumer Worker

Run the compliance event consumer standalone:

```powershell
python -m app.services.compliance_consumer
```

Publish test events using the test producer script:

```powershell
# Block supplier
python scripts/publish_compliance_event.py --supplier-name "ABC Supplies" --new-status BLOCK --reason "Sanctions list match"

# Clear supplier
python scripts/publish_compliance_event.py --supplier-name "ABC Supplies" --new-status CLEAR --reason "Cleared by compliance"
```

In Docker Compose, this is automatically managed by the dedicated `compliance-consumer` container.

### Event Format Published by Compliance Producer
```json
{
  "event_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "event_type": "compliance.supplier.status_changed",
  "event_version": 1,
  "occurred_at": "2026-10-09T10:00:00+00:00",
  "producer": "compliance-service",
  "payload": {
    "supplier_name": "ABC Supplies",
    "country": "India",
    "old_status": "CLEAR",
    "new_status": "BLOCK",
    "matched_list": ["OFAC"],
    "reason": "Strong compliance match found",
    "screening_run_id": "run-123"
  }
}
```

### Not Done / Limitations
- **Supplier Lookup by Name:** Suppliers are resolved by trimmed, case-insensitive name matching against `suppliers.supplier_name` until the compliance event envelope carries `supplier_id` directly (supported as fallback).
- **External Integration Testing:** Full test suite runs with deterministic in-memory fakes; real-broker testing relies on running Docker Compose.
- **Hold Source Scoping:** Only purchase orders placed on hold by compliance (`hold_source = 'compliance'`) are released by a `CLEAR` event to protect future non-compliance holds.

---

## 13. Completion Status

### Original Milestones
| Milestone | Status |
|---|---|
| M1 — Multi-Echelon Inventory | Completed |
| M2 — Automatic Draft PO | Completed |
| M3 — Inventory Valuation | Completed |
| M4 — Optimistic Locking | Completed |
| M5 — Permissions and Authentication | Completed |

### Round 9–11 Work
| Requirement | Status |
|---|---|
| Compliance integration pattern | Completed |
| Compliance failure handling | Completed (fail closed on PO, never on stock movement) |
| Real Compliance Service call | Partial (Client ready; `/internal-check` not yet in Compliance) |
| Automated PO approval workflow | Completed (threshold, VP approval, missing PO 404) |
| Supply-network optimization | Completed ($z \cdot \sigma \cdot \sqrt{L}$ with risk pooling) |
| Forecast contract v1 | Completed (schema + adapter matching forecast output) |
| Forecast Service HTTP wiring | Not started (contract-first by design) |

### Round 12–13 Work
| Requirement | Status |
|---|---|
| Transactional Outbox & Relay | Completed (`inventory.stock.low`, `inventory.po.drafted`) |
| Redis Cache-Aside & Graceful Degradation | Completed |
| Schema Migrations | Completed (`001` - `003`) |

### Round 14 Work
| Requirement | Status |
|---|---|
| First Kafka Consumer (`compliance.supplier.status_changed`) | Completed |
| Hold/Release POs based on compliance status | Completed |
| Idempotency via `processed_events` | Completed |
| Commit offset only after DB write | Completed |
| Out-of-order event protection (`occurred_at`) | Completed |
| Dead-Letter Queue & Transient Retry | Completed |
| Full unit test suite (no Docker needed) | 226 passed, 14 skipped, 7 deselected |

## Loading the shared seed

```bash
alembic upgrade head
cd ../../data-platform && python -m seed.generate --out out/ && cd -
python scripts/load_seed.py # or: --seed-dir PATH, --wipe to reset
```

The load runs in one transaction, so it either fully succeeds or changes nothing. Re-running it is safe and doesn't duplicate rows.

### Client Staging Import (`python -m app.cli import-client-data`)

A new client supplier must exist in Inventory's `suppliers` table (seed data or Supplier Portal sync) before its lead times are imported; otherwise the whole import is rejected.

`supplier_lead_times` keeps one row per `(supplier_id, sku_id)`. A newer `effective_date` replaces the previous lead time; history is not kept.

## GraphQL API (Read-Only)

Inventory exposes a read-only Strawberry GraphQL endpoint at `/api/v1/inventory/graphql` (exported schema: `contracts/openapi/inventory.graphql`).

- **Auth & field-level rules:** Requires `inventory:read` (`Authorization: Bearer <token>`). Internal cost fields (`unitCost`, `expectedCost`, `stockValue`) are blocked for `supplier` callers.
- **Safety limits:** `GRAPHQL_MAX_DEPTH` (default `6`) and `GRAPHQL_MAX_COMPLEXITY` (default `100`). Introspection is limited by `GRAPHQL_MAX_DEPTH`. Clients and codegen use the exported schema at `contracts/openapi/inventory.graphql`.
- **N+1 protection:** Nested `product`, `warehouse`, and `versions` lookups use request-scoped DataLoaders.

### Example Queries

```graphql
# Stock levels with nested product & warehouse
query StockByWarehouse {
  stockLevels(warehouseId: "WH-BLR-01", skuIds: ["SKU-000101"], limit: 10, offset: 0) {
    skuId
    warehouseId
    quantityOnHand
    reservedQuantity
    product {
      name
      category
    }
    warehouse {
      city
      warehouseType
    }
  }
}

# Open purchase orders with supplier & warehouse
query OpenPurchaseOrders {
  purchaseOrders(status: "draft", limit: 20, offset: 0) {
    poId
    skuId
    supplierId
    quantity
    unitCost
    expectedCost
    status
  }
}

# Reorder plan, stock ageing, and stock ledger
query OperationalInsights {
  reorderPlan(warehouseId: "WH-BLR-01", limit: 10) {
    skuId
    reorderPoint
    recommendedOrderQuantity
    leadTimeDays
    leadTimeSource
  }
  stockAgeing(bucket: "180+", limit: 10) {
    skuId
    warehouseId
    daysSinceLastSale
    isDeadStock
    recommendation
  }
  stockLedger(skuId: "SKU-000101", warehouseId: "WH-BLR-01", limit: 10) {
    id
    change
    quantityBefore
    quantityAfter
    reason
  }
}
```

## Lot & Expiry Tracking (FEFO, R16-B10)

- **Product flag:** `products.tracks_expiry` defaults to `false`.
- **Goods receipts:** `lot_number` and `expiry_date` are required (`422`) when `tracks_expiry=true`; past `expiry_date` is always rejected (`422`). Non-perishable receipts without an explicit `lot_number` are assigned a generated `LOT-<receipt_id>` (or `LOT-<receipt_id>-<line>` for multi-line receipts) with `expiry_date = NULL`.
- **FEFO allocation:** Reservations and stock issues allocate across non-expired lots earliest `expiry_date` first, then oldest `received_at`, splitting across lots when needed. Expired lots are never allocated.
- **Endpoints & worker:** `GET /api/v1/inventory/lots` and read-only `GET /api/v1/inventory/reports/near-expiry` (`days` defaults to `NEAR_EXPIRY_DAYS`). The scheduled near-expiry worker (`ENABLE_NEAR_EXPIRY_WORKER`) emits `inventory.stock.expiring` once per lot using `NEAR_EXPIRY_DAYS`.

## Stock Ledger Reconciliation & Repair (R16-B11)

- **CLI & API:** `python -m app.cli reconcile [--apply]`, `GET /api/v1/inventory/reconciliation/latest` (`inventory:read`), and `POST /api/v1/inventory/reconciliation/run` (`inventory:write`, `apply=false` by default).
- **Dry-run audit trail:** Even dry runs (`apply=false`) record a `reconciliation_runs` row (`mode="dry_run"`) for observability while making zero changes to `inventory` or `stock_ledger`.
- **Repair semantics:** With `--apply` / `apply=true`, `StockLedger` is the source of truth once ledger history exists. For seeded/existing `Inventory` rows with no `opening_balance` entry yet (either zero ledger rows or a positive `quantity_before` on the first ledger entry), repair records an `opening_balance` entry (`max(0, on_hand)` or `max(0, ledger_sum + first_quantity_before)`). Rows where repair would break invariants or lack an `Inventory` record are left untouched with `review_reason` (`inventory_missing`, `missing_ledger_entry`, `below_active_reservations`, or `lot_total_mismatch`) and continue to be reported on subsequent runs until resolved manually. All apply runs execute in 500-SKU batches under a PostgreSQL advisory lock (`409` if another apply run is active).
- **Deleted items:** Deleting an item writes an `inventory_deleted` ledger entry and removes its lots. Reconciliation counts only ledger entries written after the last `inventory_deleted` entry, so stock created or imported later starts fresh.

## Returns & Quarantine (R16-B12)

- **Receipt (`POST /api/v1/inventory/returns`):** Requires `inventory:write` and a mandatory `Idempotency-Key`. Accepts `source` in `{"customer", "store", "receiving_damage"}` and non-blank `reason`. Places returned units into `inventory.quarantine_quantity` without increasing sellable `quantity_on_hand`.
- **Listing (`GET /api/v1/inventory/returns`):** Accepts `inventory:read` or `inventory:inspect` with `status`, `warehouse_id`, `supplier_id`, and pagination.
- **Inspection & Disposition (`POST /api/v1/inventory/returns/{return_id}/disposition`):** Requires `inventory:inspect`. One-time atomic split across `restock_quantity`, `scrap_quantity`, and `return_to_supplier_quantity` (`409` on repeat). Restocking adds to lots when the SKU has lots or `tracks_expiry=true` (requiring `lot_number` and `expiry_date` for expiry-tracked SKUs). `return_to_supplier_quantity > 0` requires a received/partially-received PO matching any original `po_id` and capped at received units. Emits `inventory.stock.returned` v1 via the outbox.
