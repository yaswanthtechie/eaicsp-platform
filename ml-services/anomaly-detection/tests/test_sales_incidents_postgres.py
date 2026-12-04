"""
The incident tables on a real Postgres (R16-K3).

Needs a database the test may create and drop the `anomaly` schema in: set
ANOMALY_TEST_DATABASE_URL (a throwaway database, never a real one) and run

    python -m pytest tests/test_sales_incidents_postgres.py -o addopts= -m integration

Without the variable these tests are skipped. They run the Alembic migration,
check that it matches the table definitions the code uses, and run the same
scenarios as test_sales_incidents.py against Postgres.
"""

import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy as sa
from alembic.config import Config

from alembic import command
from src import sales_incident_store as store
from src.sales_incidents import IncidentSettings, track

URL = os.environ.get("ANOMALY_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="ANOMALY_TEST_DATABASE_URL is not set"),
]

SERVICE_ROOT = Path(__file__).resolve().parents[1]
SETTINGS = IncidentSettings(max_gap_days=2, resolve_after_days=5, cooldown_days=5)
START = date(2026, 3, 1)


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


def anomalies(*days, kind="drop", severity="medium"):
    return pd.DataFrame(
        [
            {
                "product": "SKU-000001",
                "warehouse": "WH-BLR-01",
                "direction": kind,
                "date": pd.Timestamp(START + timedelta(days=n)),
                "severity": severity,
            }
            for n in days
        ],
        columns=["product", "warehouse", "direction", "date", "severity"],
    )


class Collect:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


def run(engine, items, as_of, out):
    return track(
        engine,
        items,
        pd.Timestamp(START + timedelta(days=as_of)),
        publisher=out,
        settings=SETTINGS,
        now=datetime(2026, 4, 1, 3, 0, tzinfo=UTC),
    )


def test_the_migration_creates_the_schema_and_the_three_tables(engine):

    names = set(sa.inspect(engine).get_table_names(schema="anomaly"))

    assert {"incidents", "incident_days", "incident_events"} <= names
    # Alembic's own version table is in the schema too, not in public.
    assert "alembic_version" in names


def test_the_migration_matches_the_table_definitions_in_the_code(engine):

    # Raises when the models and the migration have drifted apart.
    command.check(alembic_config())


def test_the_migration_can_be_undone_and_applied_again(engine):

    command.downgrade(alembic_config(), "base")

    assert "incidents" not in sa.inspect(engine).get_table_names(schema="anomaly")

    command.upgrade(alembic_config(), "head")

    assert "incidents" in sa.inspect(engine).get_table_names(schema="anomaly")


def test_five_days_are_one_incident_and_a_rerun_sends_nothing(engine):

    out = Collect()
    items = anomalies(10, 11, 12, 13, 14)

    first = run(engine, items, 14, out)
    second = run(engine, items, 14, out)

    with engine.connect() as conn:
        rows = conn.execute(sa.select(store.incidents)).mappings().all()

    assert len(rows) == 1
    assert rows[0]["anomaly_count"] == 5
    assert first["opened"] == 1
    assert len(out.events) == 1
    assert second["events_sent"] == 0


def test_resolve_cooldown_and_high_severity_on_postgres(engine):

    out = Collect()
    run(engine, anomalies(10, 11, 12), 20, out)
    low = run(engine, anomalies(10, 11, 12, 18), 18, out)
    high = run(
        engine,
        pd.concat([anomalies(10, 11, 12), anomalies(18, severity="high")]),
        18,
        out,
    )

    with engine.connect() as conn:
        rows = conn.execute(sa.select(store.incidents)).mappings().all()

    # The first incident resolved on day 17; a low anomaly on day 18 is held by
    # the cooldown, a high one opens a new incident.
    assert low["suppressed_by_cooldown"] == 1
    assert high["opened"] == 1
    assert sorted(r["state"] for r in rows) == ["open", "resolved"]


def test_the_database_refuses_a_bad_state(engine):

    with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO anomaly.incidents (incident_id, sku_id, warehouse_id, "
                "type, state, severity, first_seen, last_seen, anomaly_count, "
                "created_at, updated_at) VALUES ('INC-0123456789ab', 'SKU-000001', "
                "'WH-BLR-01', 'drop', 'closed', 'low', '2026-03-01', '2026-03-01', "
                "1, now(), now())"
            )
        )
