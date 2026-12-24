import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.reconciliation_metrics import (
    REGISTRY,
    sync_reconciliation_metrics_from_db,
)

router = APIRouter(tags=["Observability"])


@router.get(
    "/metrics",
    summary="Prometheus metrics scrape endpoint",
    description="Exposes inventory reconciliation Prometheus gauges in text exposition format.",
    response_class=Response,
)
def get_metrics(request: Request, db: Session = Depends(get_db)) -> Response:
    expected = os.getenv("METRICS_BEARER_TOKEN", "")
    if expected:
        auth_header = request.headers.get("authorization", "")
        if not auth_header.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Invalid metrics token")
        sent = auth_header[len("Bearer ") :]
        if not secrets.compare_digest(sent.encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="Invalid metrics token")

    sync_reconciliation_metrics_from_db(db)
    data = generate_latest(REGISTRY)
    return Response(content=data, media_type=CONTENT_TYPE_LATEST)
