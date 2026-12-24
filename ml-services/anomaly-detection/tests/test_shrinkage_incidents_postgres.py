"""
Shrinkage incidents on a real Postgres (R16-K9): migration 005 up and down,
the table checks, and the same 3-day scenario as test_shrinkage_incidents.py.

Needs a throwaway database: set ANOMALY_TEST_DATABASE_URL and run

    python -m pytest tests/test_shrinkage_incidents_postgres.py -o addopts= -m integration

Without the variable these tests are skipped.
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
from src import sales_incidents as inc

URL = os.environ.get("ANOMALY_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="ANOMALY_TEST_DATABASE_URL is not set"),
]

SERVICE_ROOT = Path(__file__).resolve().parents[1]
SETTINGS = inc.IncidentSettings(max_gap_days=2, resolve_after_days=5, cooldown_days=5)
START = date(2026, 3, 1)
NOW = datetime(2026, 4, 1, 3, 0, tzinfo=UTC)
PREVIOUS = "004_anomaly_feedback"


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


class Collect:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


def shrinkage(*losses, product="SKU-000001"):
    """losses: (day number, gap) pairs; the stock before each loss is 200."""

    return pd.DataFrame(
        [
            {
                "product": product,
                "warehouse": "WH-BLR-01",
                "date": pd.Timestamp(START + timedelta(days=n)),
                "severity": "medium",
                "gap": gap,
                "gap_pct": round(gap / 200, 4),
                "expected": 200,
                "actual": 200 - gap,
            }
            for n, gap in losses
        ],
        columns=[
            "product",
            "warehouse",
            "date",
            "severity",
            "gap",
            "gap_pct",
            "expected",
            "actual",
        ],
    )


def run(engine, items, as_of, out):
    return inc.track(
        engine,
        items,
        pd.Timestamp(START + timedelta(days=as_of)),
        publisher=out,
        settings=SETTINGS,
        now=NOW,
        family=inc.SHRINKAGE,
    )


def incident_rows(engine):
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(sa.select(store.incidents)).mappings()]


def test_a_three_day_shrinkage_opens_updates_and_resolves_and_a_rerun_is_a_noop(engine):
    out = Collect()

    for today, losses in (
        (1, [(1, 30)]),
        (2, [(1, 30), (2, 30)]),
        (3, [(1, 30), (2, 30), (3, 30)]),
    ):
        run(engine, shrinkage(*losses), today, out)

    run(engine, shrinkage(), 9, out)

    assert [e["payload"]["state"] for e in out.events] == [
        "open",
        "updated",
        "updated",
        "resolved",
    ]

    (row,) = incident_rows(engine)

    assert row["type"] == "shrinkage" and row["anomaly_count"] == 3
    assert (row["gap"], row["expected_on_hand"], row["actual_on_hand"]) == (
        30,
        200,
        170,
    )

    before = (incident_rows(engine), list(out.events))
    run(engine, shrinkage((1, 30), (2, 30), (3, 30)), 3, out)
    run(engine, shrinkage(), 9, out)

    assert (incident_rows(engine), out.events) == before

    with engine.connect() as conn:
        assert (
            conn.execute(
                sa.text("SELECT count(*) FROM anomaly.incident_events")
            ).scalar()
            == 4
        )
        assert (
            conn.execute(
                sa.text(
                    "SELECT count(*) FROM anomaly.incident_events WHERE status <> 'published'"
                )
            ).scalar()
            == 0
        )


def test_the_database_refuses_a_shrinkage_incident_without_its_numbers(engine):
    full = {
        "incident_id": "INC-aaaaaaaaaaaa",
        "type": "shrinkage",
        "sku_id": "SKU-000001",
        "warehouse_id": "WH-BLR-01",
        "state": "open",
        "severity": "low",
        "first_seen": START,
        "last_seen": START,
        "anomaly_count": 1,
        "gap": 10,
        "gap_pct": 0.06,
        "expected_on_hand": 160,
        "actual_on_hand": 150,
        "created_at": NOW,
        "updated_at": NOW,
    }

    with engine.begin() as conn:
        conn.execute(sa.insert(store.incidents).values(**full))

    bad = [
        {"gap": None},
        {"gap": -1},
        {"gap_pct": 1.5},
        {"expected_on_hand": None},
        {"actual_on_hand": -2},
        {"sku_id": None},
        {"warehouse_id": None},
    ]

    for n, change in enumerate(bad):
        values = {**full, **change, "incident_id": f"INC-bbbbbbbbbb{n:02d}"}

        with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
            conn.execute(sa.insert(store.incidents).values(**values))


def test_migration_005_down_removes_shrinkage_and_keeps_the_other_incidents(engine):
    out = Collect()
    inc.track(
        engine,
        pd.DataFrame(
            [
                {
                    "product": "SKU-000002",
                    "warehouse": "WH-BLR-01",
                    "direction": "drop",
                    "date": pd.Timestamp(START),
                    "severity": "low",
                }
            ]
        ),
        pd.Timestamp(START),
        publisher=out,
        settings=SETTINGS,
        now=NOW,
    )
    run(engine, shrinkage((1, 30)), 1, out)

    command.downgrade(alembic_config(), PREVIOUS)

    columns = {
        c["name"] for c in sa.inspect(engine).get_columns("incidents", schema="anomaly")
    }
    day_columns = {
        c["name"]
        for c in sa.inspect(engine).get_columns("incident_days", schema="anomaly")
    }
    new = {"gap", "gap_pct", "expected_on_hand", "actual_on_hand"}

    assert not new & columns and not new & day_columns

    with engine.connect() as conn:
        assert conn.execute(
            sa.text("SELECT type FROM anomaly.incidents")
        ).scalars().all() == ["drop"]
        assert (
            conn.execute(sa.text("SELECT count(*) FROM anomaly.incident_days")).scalar()
            == 1
        )

    # The old constraint is back: shrinkage is refused again.
    with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO anomaly.incidents (incident_id, type, sku_id, warehouse_id, state, severity,"
                " first_seen, last_seen, anomaly_count, created_at, updated_at) VALUES ('INC-cccccccccccc', 'shrinkage', 'SKU-000001',"
                " 'WH-BLR-01', 'open', 'low', '2026-03-01', '2026-03-01', 1, now(), now())"
            )
        )

    command.upgrade(alembic_config(), "head")
    run(engine, shrinkage((1, 30)), 1, out)

    assert sorted(r["type"] for r in incident_rows(engine)) == ["drop", "shrinkage"]


def test_the_migration_matches_the_table_definitions(engine):
    inspector = sa.inspect(engine)

    for table in (store.incidents, store.incident_days):
        found = {
            c["name"]: (str(c["type"]).split("(")[0], c["nullable"])
            for c in inspector.get_columns(table.name, schema="anomaly")
        }
        assert set(found) == {c.name for c in table.columns}

        for column in table.columns:
            assert found[column.name][1] == column.nullable, column.name
