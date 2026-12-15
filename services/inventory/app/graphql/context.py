from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.auth import require_permission
from app.database import get_db
from app.graphql.dataloaders import (
    build_po_versions_loader,
    build_product_loader,
    build_warehouse_loader,
)


def require_graphql_read(user: dict[str, Any]) -> None:
    if "inventory:read" not in user.get("permissions", []):
        raise PermissionError("Forbidden: Insufficient permissions")


def require_internal_cost_access(user: dict[str, Any]) -> None:
    require_graphql_read(user)
    if user.get("role") == "supplier":
        raise PermissionError("Forbidden: Role cannot access internal cost fields")


async def get_graphql_context(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[dict[str, Any], Depends(require_permission("inventory:read"))],
) -> dict[str, Any]:
    """
    Build per-request GraphQL context with authenticated user, SQLAlchemy session,
    and request-scoped DataLoaders to prevent N+1 queries.
    """
    return {
        "request": request,
        "db": db,
        "user": user,
        "product_loader": build_product_loader(db),
        "warehouse_loader": build_warehouse_loader(db),
        "po_versions_loader": build_po_versions_loader(db),
    }
