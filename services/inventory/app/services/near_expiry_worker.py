import logging
import time

from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.lot_service import emit_near_expiry_events

logger = logging.getLogger(__name__)


def run_near_expiry_scan_once(db: Session) -> int:
    """Run one near-expiry scan using configured NEAR_EXPIRY_DAYS."""
    return emit_near_expiry_events(db=db, commit=True)


def run_near_expiry_worker(
    poll_interval: float | None = None,
    stop_event=None,
) -> None:
    """
    Scheduled worker loop that periodically scans for lots crossing
    settings.NEAR_EXPIRY_DAYS and emits inventory.stock.expiring events.
    """
    from app.database import SessionLocal

    interval = (
        settings.NEAR_EXPIRY_CHECK_INTERVAL_SECONDS
        if poll_interval is None
        else float(poll_interval)
    )
    logger.info("Starting Near-Expiry Worker (poll_interval=%s s)...", interval)

    while True:
        if stop_event is not None and stop_event.is_set():
            logger.info("Stopping Near-Expiry Worker...")
            break

        db = SessionLocal()
        try:
            emitted = run_near_expiry_scan_once(db=db)
            if emitted > 0:
                logger.info(
                    "Near-expiry scan emitted %d inventory.stock.expiring event(s)",
                    emitted,
                )
        except Exception as exc:  # noqa: BLE001 - background worker must survive cycle failures
            logger.error("Near-expiry worker error: %s", exc)
        finally:
            db.close()

        if stop_event is not None:
            stop_event.wait(interval)
        else:
            time.sleep(interval)
