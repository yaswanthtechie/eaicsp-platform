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


# ---------------------------------------------------------------------
# shipment delay incidents (R16-K4, migration 002)
# ---------------------------------------------------------------------


def test_migration_002_keeps_sales_incidents_and_its_downgrade_removes_shipment_ones(
    engine,
):

    command.downgrade(alembic_config(), "001_anomaly_incident_tables")

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO anomaly.incidents (incident_id, sku_id, warehouse_id, "
                "type, state, severity, first_seen, last_seen, anomaly_count, "
                "created_at, updated_at) VALUES ('INC-0123456789ab', 'SKU-000001', "
                "'WH-BLR-01', 'drop', 'open', 'low', '2026-03-01', '2026-03-01', "
                "1, now(), now())"
            )
        )

    command.upgrade(alembic_config(), "head")

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO anomaly.incidents (incident_id, carrier, "
                "type, state, severity, first_seen, last_seen, anomaly_count, "
                "created_at, updated_at) VALUES ('INC-ba9876543210', 'Blue Line', "
                "'shipment_delay', 'open', 'low', '2026-03-02', '2026-03-02', "
                "1, now(), now())"
            )
        )

    command.downgrade(alembic_config(), "001_anomaly_incident_tables")

    with engine.connect() as conn:
        ids = [
            r[0]
            for r in conn.execute(sa.text("SELECT incident_id FROM anomaly.incidents"))
        ]

    assert ids == ["INC-0123456789ab"]


def test_the_database_refuses_an_incomplete_incident_for_its_type(engine):

    for columns, values in (
        # a shipment delay with neither a carrier nor a lane
        ("type, warehouse_id", "'shipment_delay', 'WH-BLR-01'"),
        # a sales incident without a SKU
        ("type, warehouse_id", "'drop', 'WH-BLR-01'"),
        # a lane without a warehouse
        ("type, origin_city", "'shipment_delay', 'Pune'"),
    ):
        with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
            conn.execute(
                sa.text(
                    f"INSERT INTO anomaly.incidents (incident_id, {columns}, state, "
                    "severity, first_seen, last_seen, anomaly_count, created_at, "
                    f"updated_at) VALUES ('INC-0123456789ab', {values}, 'open', 'low', "
                    "'2026-03-01', '2026-03-01', 1, now(), now())"
                )
            )


def test_a_slow_carrier_is_one_incident_on_postgres_and_a_rerun_sends_nothing(engine):

    from datetime import timedelta

    from src import shipment_delay_batch as shipment_batch

    rows = []

    for w in range(40):
        for i in range(8):
            late = [0, 0, 1, 0, 2, 0, 0, 1][i] + (5 if 20 <= w < 25 else 0)
            actual = START + timedelta(weeks=w, days=i % 7)
            rows.append(
                {
                    "shipment_id": f"SH-{w:03d}{i:02d}",
                    "origin_city": "Hyderabad",
                    "destination_warehouse_code": "MUM-01",
                    "warehouse_id": "WH-BOM-01",
                    "carrier_name": "Blue Line",
                    "dispatch_date": (actual - timedelta(days=late + 4)).isoformat(),
                    "planned_delivery_date": (
                        actual - timedelta(days=late)
                    ).isoformat(),
                    "actual_delivery_date": actual.isoformat(),
                }
            )

    frame = pd.DataFrame(rows, dtype=str)
    out = Collect()

    first = shipment_batch.run(frame, incident_engine=engine, incident_publisher=out)
    second = shipment_batch.run(frame, incident_engine=engine, incident_publisher=out)

    with engine.connect() as conn:
        found = conn.execute(sa.select(store.incidents)).mappings().all()

    assert sorted(r["anomaly_count"] for r in found) == [5, 5]
    assert {r["type"] for r in found} == {"shipment_delay"}
    assert first["incident_tracking"]["opened"] == 2
    assert len(out.events) == 2
    assert second["incident_tracking"]["events_sent"] == 0


# ---------------------------------------------------------------------
# systemic incidents (R16-K6, migration 003)
# ---------------------------------------------------------------------

SYSTEMIC_INSERT = (
    "INSERT INTO anomaly.incidents (incident_id, warehouse_id, category, scope, "
    "direction, classification, member_count, type, state, severity, first_seen, "
    "last_seen, anomaly_count, created_at, updated_at) VALUES (:id, :warehouse, "
    ":category, :scope, :direction, :classification, :members, 'systemic', 'open', "
    "'high', '2026-03-01', '2026-03-01', 1, now(), now())"
)


def systemic_values(**changes):
    values = {
        "id": "INC-b41e7f03a9d6",
        "warehouse": "WH-BOM-01",
        "category": None,
        "scope": "warehouse",
        "direction": "drop",
        "classification": "business_event",
        "members": 44,
    }
    values.update(changes)

    return values


def test_the_database_refuses_an_incomplete_systemic_incident(engine):

    with engine.begin() as conn:
        conn.execute(sa.text(SYSTEMIC_INSERT), systemic_values())
        conn.execute(
            sa.text(SYSTEMIC_INSERT),
            systemic_values(
                id="INC-0000000000c1",
                warehouse=None,
                category="Grocery",
                scope="category",
            ),
        )

    for bad in (
        {"classification": "outage"},
        {"direction": "flat"},
        {"members": None},
        {"members": -1},
        {"scope": "lane"},
        {"category": "Grocery"},  # a warehouse incident has no category
        {"warehouse": None},
        {"scope": "category", "category": None},
        {"scope": "category", "category": "Grocery"},  # still has a warehouse
    ):
        with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
            conn.execute(
                sa.text(SYSTEMIC_INSERT), systemic_values(id="INC-0000000000d2", **bad)
            )


def test_deleting_a_systemic_incident_unlinks_the_sku_days_and_keeps_them(engine):

    out = Collect()
    run(engine, anomalies(1, 2), 2, out)

    with engine.begin() as conn:
        conn.execute(sa.text(SYSTEMIC_INSERT), systemic_values())
        conn.execute(
            sa.text(
                "UPDATE anomaly.incident_days SET systemic_incident_id = 'INC-b41e7f03a9d6'"
            )
        )

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "DELETE FROM anomaly.incidents WHERE incident_id = 'INC-b41e7f03a9d6'"
            )
        )

    with engine.connect() as conn:
        rows = conn.execute(
            sa.text("SELECT systemic_incident_id FROM anomaly.incident_days")
        ).all()

    assert rows == [(None,), (None,)]


def test_a_link_to_an_incident_that_does_not_exist_is_refused(engine):

    run(engine, anomalies(1), 1, Collect())

    with pytest.raises(sa.exc.IntegrityError), engine.begin() as conn:
        conn.execute(
            sa.text(
                "UPDATE anomaly.incident_days SET systemic_incident_id = 'INC-ffffffffffff'"
            )
        )


def test_migration_003_keeps_older_incidents_and_its_downgrade_removes_systemic_ones(
    engine,
):

    run(engine, anomalies(1, 2), 2, Collect())

    with engine.begin() as conn:
        conn.execute(sa.text(SYSTEMIC_INSERT), systemic_values())
        conn.execute(
            sa.text(
                "UPDATE anomaly.incident_days SET systemic_incident_id = 'INC-b41e7f03a9d6'"
            )
        )

    command.downgrade(alembic_config(), "002_shipment_delay_incidents")

    with engine.connect() as conn:
        ids = [
            r[0]
            for r in conn.execute(sa.text("SELECT incident_id FROM anomaly.incidents"))
        ]
        day_columns = {
            r[0]
            for r in conn.execute(
                sa.text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'anomaly' AND table_name = 'incident_days'"
                )
            )
        }
        days = conn.execute(
            sa.text("SELECT count(*) FROM anomaly.incident_days")
        ).scalar()

    assert len(ids) == 1 and ids != ["INC-b41e7f03a9d6"]
    assert day_columns == {"incident_id", "day", "severity"}
    assert days == 2

    command.upgrade(alembic_config(), "head")


def test_the_job_on_a_real_database_suppresses_and_links(engine, tmp_path):

    from src import sales_anomaly_batch as batch
    from tests.test_systemic_anomaly import PLANTS, build

    sales, _ = build(PLANTS)
    sales_out, incident_out = Collect(), Collect()
    ledger = batch.PublishedLedger(tmp_path / "ledger.jsonl")

    from tests.test_systemic_anomaly import CATEGORIES

    summary = batch.run(
        sales,
        sales_out,
        ledger,
        incident_engine=engine,
        incident_publisher=incident_out,
        categories=CATEGORIES,
    )
    ledger.close()

    assert summary["systemic"]["found"] == 7
    assert summary["suppressed"] > 40

    with engine.connect() as conn:
        linked = conn.execute(
            sa.text(
                "SELECT count(*) FROM anomaly.incident_days WHERE systemic_incident_id IS NOT NULL"
            )
        ).scalar()
        systemic = conn.execute(
            sa.text("SELECT count(*) FROM anomaly.incidents WHERE type = 'systemic'")
        ).scalar()

    assert linked >= summary["suppressed"]
    assert systemic == 5
