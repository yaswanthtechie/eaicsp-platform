"""
Feedback labels on a real Postgres (R16-K7): the migration, the constraints,
the history and two planners labelling at once.

Needs a throwaway database (the test creates and drops the `anomaly` schema):
set ANOMALY_TEST_DATABASE_URL and run

    python -m pytest tests/test_feedback_postgres.py -o addopts= -m integration
"""

import os
import threading
from datetime import timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config

from alembic import command
from src import feedback_store, incident_queries
from src.anomaly_ids import make_anomaly_id
from src.sales_incidents import track
from tests.test_query_api_postgres import SETTINGS, START, Collect, anomalies

URL = os.environ.get("ANOMALY_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="ANOMALY_TEST_DATABASE_URL is not set"),
]

SERVICE_ROOT = Path(__file__).resolve().parents[1]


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


@pytest.fixture
def anomaly_id(engine):
    """One stored anomaly day, written by the real incident tracking."""

    track(
        engine,
        anomalies(0),
        START,
        publisher=Collect(),
        settings=SETTINGS,
    )

    with engine.connect() as conn:
        incident_id = conn.execute(
            sa.text("SELECT incident_id FROM anomaly.incidents")
        ).scalar()

    return make_anomaly_id(incident_id, START)


def save(engine, anomaly_id, label, by="p1", note=None):
    return feedback_store.save_feedback(
        engine, anomaly_id, label=label, note=note, labelled_by=by
    )


def tables(engine):
    return set(sa.inspect(engine).get_table_names(schema="anomaly"))


def test_migration_004_up_and_down_leaves_the_incidents(engine, anomaly_id):
    assert {"feedback", "feedback_history"} <= tables(engine)

    command.downgrade(alembic_config(), "003_systemic_incidents")
    assert not {"feedback", "feedback_history"} & tables(engine)

    with engine.connect() as conn:
        assert (
            conn.execute(sa.text("SELECT count(*) FROM anomaly.incident_days")).scalar()
            == 1
        )

    command.upgrade(alembic_config(), "head")
    assert {"feedback", "feedback_history"} <= tables(engine)


def test_the_migration_matches_the_table_definitions(engine):
    inspector = sa.inspect(engine)

    for table in (feedback_store.feedback, feedback_store.feedback_history):
        found = {
            c["name"]: (str(c["type"]).split("(")[0], c["nullable"])
            for c in inspector.get_columns(table.name, schema="anomaly")
        }
        assert set(found) == {c.name for c in table.columns}

        for column in table.columns:
            assert found[column.name][1] == column.nullable, column.name


def test_a_label_and_its_history(engine, anomaly_id):
    assert save(engine, anomaly_id, "false_alarm")["created"]
    assert save(engine, anomaly_id, "true_issue", by="p2")["current"]["revision"] == 2

    reader = incident_queries.make_read_engine(URL)

    try:
        found = feedback_store.get_feedback(reader, anomaly_id)
        labels = feedback_store.current_labels(reader)
    finally:
        reader.dispose()

    assert [h["label"] for h in found["history"]] == ["true_issue", "false_alarm"]
    assert found["current"]["labelled_at"].tzinfo is not None
    assert [(row["label"], row["day"]) for row in labels] == [("true_issue", START)]


def test_labels_survive_the_incidents_being_removed(engine, anomaly_id):
    save(engine, anomaly_id, "true_issue")

    with engine.begin() as conn:
        conn.execute(sa.text("DELETE FROM anomaly.incidents"))

    assert feedback_store.get_feedback(engine, anomaly_id)["current"] is not None
    # But a new label needs the anomaly to exist.
    assert save(engine, anomaly_id, "expected") is None


def test_the_database_refuses_an_unknown_label(engine, anomaly_id):
    with pytest.raises(sa.exc.IntegrityError):
        save(engine, anomaly_id, "maybe")


def test_many_writers_at_once_keep_one_label_and_every_version(engine, anomaly_id):
    errors = []

    def write(n):
        try:
            save(engine, anomaly_id, "true_issue", by=f"planner-{n}")
        except Exception as error:  # noqa: BLE001 - collected for the assert
            errors.append(error)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(8)]

    for thread in threads:
        thread.start()

    for thread in threads:
        thread.join()

    assert errors == []
    found = feedback_store.get_feedback(engine, anomaly_id)
    assert [h["revision"] for h in found["history"]] == list(range(8, 0, -1))
    assert found["current"]["revision"] == 8


def test_a_running_job_does_not_block_a_label(engine, anomaly_id):
    with engine.connect() as job:
        transaction = job.begin()
        job.execute(sa.text("SELECT pg_advisory_xact_lock(4010001)"))
        job.execute(sa.text("UPDATE anomaly.incidents SET updated_at = updated_at"))

        try:
            assert save(engine, anomaly_id, "true_issue")["created"]
        finally:
            transaction.rollback()


def test_a_later_day_has_its_own_label(engine, anomaly_id):
    track(
        engine,
        anomalies(0, 1),
        START + timedelta(days=1),
        publisher=Collect(),
        settings=SETTINGS,
    )
    save(engine, anomaly_id, "true_issue")
    other = anomaly_id[:-8] + f"{START + timedelta(days=1):%Y%m%d}"
    save(engine, other, "false_alarm")

    assert sorted(r["label"] for r in feedback_store.current_labels(engine)) == [
        "false_alarm",
        "true_issue",
    ]
