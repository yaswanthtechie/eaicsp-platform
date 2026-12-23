"""
Explanations on a real Postgres (R16-K10): migration 006 up and down, the JSON
column, and rows stored before it.

Needs a throwaway database: set ANOMALY_TEST_DATABASE_URL and run

    python -m pytest tests/test_explanation_postgres.py -o addopts= -m integration

Without the variable these tests are skipped.
"""

import os
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy as sa
from alembic.config import Config

from alembic import command
from src import explanation as ex
from src import sales_incident_store as store
from src import sales_incidents as inc

URL = os.environ.get("ANOMALY_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="ANOMALY_TEST_DATABASE_URL is not set"),
]

SERVICE_ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 4, 1, 3, 0, tzinfo=UTC)
PREVIOUS = "005_shrinkage_incidents"


def alembic_config():
    return Config(str(SERVICE_ROOT / "alembic.ini"))


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setenv("ANOMALY_DATABASE_URL", URL)
    monkeypatch.chdir(SERVICE_ROOT)

    eng = sa.create_engine(URL)

    with eng.begin() as conn:
        conn.execute(sa.text('DROP SCHEMA IF EXISTS "anomaly" CASCADE'))

    command.upgrade(alembic_config(), "head")

    yield eng

    with eng.begin() as conn:
        conn.execute(sa.text('DROP SCHEMA IF EXISTS "anomaly" CASCADE'))

    eng.dispose()


def day(product, explanation=None):
    return pd.DataFrame(
        [
            {
                "product": product,
                "warehouse": "WH-BLR-01",
                "direction": "drop",
                "date": pd.Timestamp("2026-03-10"),
                "severity": "high",
                "explanation": explanation,
            }
        ]
    )


def text():
    return ex.dumps(
        ex.sales_day(
            direction="drop",
            quantity=0,
            expected=50,
            scale=16,
            z=-3.0,
            weeks=8,
            severity="high",
        )
    )


def track(engine, frame, **kwargs):
    return inc.track(engine, frame, pd.Timestamp("2026-03-10"), now=NOW, **kwargs)


def test_an_explanation_is_stored_with_the_day_and_the_incident_and_read_back(engine):
    summary = track(engine, day("SKU-000001", text()), require_explanation=True)

    assert summary["opened"] == 1

    with engine.connect() as conn:
        stored_day = conn.execute(sa.select(store.incident_days.c.explanation)).scalar()
        stored_incident = conn.execute(
            sa.select(store.incidents.c.explanation)
        ).scalar()
        # A JSON column: it can be queried inside.
        source = conn.execute(
            sa.text(
                "SELECT explanation -> 'context' ->> 'detector' FROM anomaly.incident_days"
            )
        ).scalar()

    assert stored_day == stored_incident == ex.loads(text())
    assert source == "sales_v1"


def test_rows_stored_without_one_read_back_as_null_and_are_not_touched(engine):
    track(engine, day("SKU-000002"))

    with engine.connect() as conn:
        assert (
            conn.execute(sa.select(store.incident_days.c.explanation)).scalar() is None
        )
        assert conn.execute(sa.select(store.incidents.c.explanation)).scalar() is None


def test_nothing_without_an_explanation_is_stored_when_it_is_required(engine):
    summary = track(engine, day("SKU-000003"), require_explanation=True)

    assert summary["skipped_explanations"] == 1

    with engine.connect() as conn:
        assert (
            conn.execute(sa.text("SELECT count(*) FROM anomaly.incidents")).scalar()
            == 0
        )


def test_migration_006_down_drops_the_columns_and_keeps_the_incidents(engine):
    track(engine, day("SKU-000001", text()))
    command.downgrade(alembic_config(), PREVIOUS)

    inspector = sa.inspect(engine)

    for table in ("incidents", "incident_days"):
        names = {c["name"] for c in inspector.get_columns(table, schema="anomaly")}

        assert "explanation" not in names and "gap" in names

    with engine.connect() as conn:
        assert (
            conn.execute(sa.text("SELECT count(*) FROM anomaly.incidents")).scalar()
            == 1
        )
        assert (
            conn.execute(sa.text("SELECT count(*) FROM anomaly.incident_days")).scalar()
            == 1
        )

    command.upgrade(alembic_config(), "head")

    with engine.connect() as conn:
        # The old row has no explanation after the way back up.
        assert conn.execute(sa.select(store.incidents.c.explanation)).scalar() is None

    track(engine, day("SKU-000004", text()))

    with engine.connect() as conn:
        assert (
            conn.execute(
                sa.text(
                    "SELECT count(*) FROM anomaly.incidents WHERE explanation IS NOT NULL"
                )
            ).scalar()
            == 1
        )


def test_the_migration_matches_the_table_definitions(engine):
    inspector = sa.inspect(engine)

    for table in (store.incidents, store.incident_days):
        found = {
            c["name"]: c["nullable"]
            for c in inspector.get_columns(table.name, schema="anomaly")
        }

        assert set(found) == {c.name for c in table.columns}
        assert found["explanation"] is True
