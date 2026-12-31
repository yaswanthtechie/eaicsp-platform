import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from strawberry.fastapi import GraphQLRouter

# Imported for its side effect: registers every model on Base.metadata.
import app.models as _models  # noqa: F401
from app.core.config import settings
from app.database import engine
from app.graphql.context import get_graphql_context
from app.graphql.schema import schema as graphql_schema
from app.routes.cycle_counting import (
    router as cycle_counting_router,
)
from app.routes.goods_receipts import (
    router as goods_receipts_router,
)
from app.routes.inventory import (
    router as inventory_router,
)
from app.routes.lots import (
    router as lots_router,
)
from app.routes.metrics import (
    router as metrics_router,
)
from app.routes.optimization import (
    router as optimization_router,
)
from app.routes.purchase_orders import (
    router as purchase_order_router,
)
from app.routes.reconciliation import (
    router as reconciliation_router,
)
from app.routes.reports import (
    router as reports_router,
)
from app.routes.returns import (
    router as returns_router,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # NOTE: Manual Base.metadata.create_all() has been removed per specification.
    # All database schemas are managed strictly via Alembic migrations.

    # Start Outbox Relay background worker if enabled
    stop_relay_event = threading.Event()
    relay_thread = None

    if settings.ENABLE_OUTBOX_RELAY:
        from app.services.outbox_relay import run_relay_worker

        logger.info("Initializing background Outbox Relay worker thread...")
        relay_thread = threading.Thread(
            target=run_relay_worker,
            kwargs={
                "poll_interval": settings.OUTBOX_RELAY_INTERVAL_SECONDS,
                "stop_event": stop_relay_event,
            },
            daemon=True,
            name="outbox-relay-worker",
        )
        relay_thread.start()

    # Start scheduled Near-Expiry worker if enabled
    stop_expiry_event = threading.Event()
    expiry_thread = None

    if settings.ENABLE_NEAR_EXPIRY_WORKER:
        from app.services.near_expiry_worker import run_near_expiry_worker

        logger.info("Initializing background Near-Expiry worker thread...")
        expiry_thread = threading.Thread(
            target=run_near_expiry_worker,
            kwargs={
                "poll_interval": settings.NEAR_EXPIRY_CHECK_INTERVAL_SECONDS,
                "stop_event": stop_expiry_event,
            },
            daemon=True,
            name="near-expiry-worker",
        )
        expiry_thread.start()

    yield

    if stop_relay_event and relay_thread:
        stop_relay_event.set()
        relay_thread.join(timeout=3.0)

    if stop_expiry_event and expiry_thread:
        stop_expiry_event.set()
        expiry_thread.join(timeout=3.0)

    engine.dispose()


app = FastAPI(
    title="EAICSP Inventory Service API",
    version="1.0.0",
    description="API specification for EAICSP Inventory Service, including Round 15 Flow A and Flow B endpoints.",
    lifespan=lifespan,
)


# Newer FastAPI adds input/ctx to ValidationError and uses contentMediaType
# for file uploads; this normalizer keeps the generated schema matching
# contracts/openapi/inventory.yaml until the contract is additively updated.
def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    schema = get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        description=app.description,
        routes=app.routes,
    )
    schemas = schema.get("components", {}).get("schemas", {})
    if "ValidationError" in schemas:
        schemas["ValidationError"].get("properties", {}).pop("input", None)
        schemas["ValidationError"].get("properties", {}).pop("ctx", None)
    if "Body_bulk_upload_route_api_v1_inventory_bulk_upload_post" in schemas:
        file_prop = (
            schemas["Body_bulk_upload_route_api_v1_inventory_bulk_upload_post"]
            .get("properties", {})
            .get("file", {})
        )
        if "contentMediaType" in file_prop:
            file_prop.pop("contentMediaType", None)
            file_prop["format"] = "binary"
    app.openapi_schema = schema
    return app.openapi_schema


# Override FastAPI's openapi method with custom OpenAPI schema caching
app.openapi = custom_openapi  # type: ignore[method-assign]


@app.get("/health", tags=["Health"])
def health_check():
    """Healthcheck endpoint for Docker and orchestration probes."""
    return {"status": "ok", "service": "inventory-service"}


app.include_router(metrics_router)

# Specific routers must be registered before
# the inventory catch-all routes.
app.include_router(
    purchase_order_router,
)

app.include_router(
    reports_router,
    prefix="/api/v1/inventory",
)

app.include_router(
    optimization_router,
    prefix="/api/v1/inventory",
)

app.include_router(
    goods_receipts_router,
    prefix="/api/v1/inventory",
)

app.include_router(
    cycle_counting_router,
    prefix="/api/v1/inventory",
)

app.include_router(
    lots_router,
    prefix="/api/v1/inventory",
)

app.include_router(
    reconciliation_router,
    prefix="/api/v1/inventory",
)

app.include_router(
    returns_router,
    prefix="/api/v1/inventory",
)

graphql_router = GraphQLRouter(
    graphql_schema,
    context_getter=get_graphql_context,
    graphql_ide="graphiql" if settings.GRAPHQL_IDE_ENABLED else None,
)
app.include_router(
    graphql_router,
    prefix="/api/v1/inventory/graphql",
    tags=["GraphQL"],
)

app.include_router(
    inventory_router,
    prefix="/api/v1/inventory",
    tags=["Inventory"],
)
