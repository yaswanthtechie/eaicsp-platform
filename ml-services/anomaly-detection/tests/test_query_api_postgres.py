"""
The query API on a real Postgres (R16-K5): reading never blocks or slows the
batch jobs, and a running job never blocks a read.

Needs a throwaway database (the test creates and drops the `anomaly` schema):
set ANOMALY_TEST_DATABASE_URL and run

    python -m pytest tests/test_query_api_postgres.py -o addopts= -m integration

Without the variable these tests are skipped.
"""

import os
import threading
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy as sa
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app import app
from src import config, incident_queries, query_auth, query_routes
from src.sales_incidents import IncidentSettings, track

URL = os.environ.get("ANOMALY_TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="ANOMALY_TEST_DATABASE_URL is not set"),
]

SERVICE_ROOT = Path(__file__).resolve().parents[1]
SETTINGS = IncidentSettings(max_gap_days=2, resolve_after_days=5, cooldown_days=5)
START = date(2026, 3, 1)


class Collect:
    def publish(self, event):
        pass


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setenv("ANOMALY_DATABASE_URL", URL)
    monkeypatch.chdir(SERVICE_ROOT)

    eng = sa.create_engine(URL)

    with eng.begin() as conn:
        conn.execute(sa.text('DROP SCHEMA IF EXISTS "anomaly" CASCADE'))

    command.upgrade(Config(str(SERVICE_ROOT / "alembic.ini")), "head")

    yield eng

    with eng.begin() as conn:
        conn.execute(sa.text('DROP SCHEMA IF EXISTS "anomaly" CASCADE'))

    eng.dispose()


@pytest.fixture
def reader():
    """The engine the API reads with: its own, never the batch job's."""

    eng = incident_queries.make_read_engine(URL)

    yield eng

    eng.dispose()


def anomalies(*days, sku="SKU-000001", kind="drop", severity="medium"):
    return pd.DataFrame(
        [
            {
                "product": sku,
                "warehouse": "WH-BLR-01",
                "direction": kind,
                "date": pd.Timestamp(START + timedelta(days=n)),
                "severity": severity,
            }
            for n in days
        ],
        columns=["product", "warehouse", "direction", "date", "severity"],
    )


def run_job(engine, items, as_of_day):
    return track(
        engine,
        items,
        pd.Timestamp(START + timedelta(days=as_of_day)),
        publisher=Collect(),
        settings=SETTINGS,
        now=datetime(2026, 4, 1, tzinfo=UTC),
    )


@pytest.fixture
def api(reader):
    app.dependency_overrides[query_routes.read_engine] = lambda: reader
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "service": "gateway-bff"
    }

    yield TestClient(app)

    app.dependency_overrides.clear()


def test_the_api_reads_what_the_job_wrote(engine, api):

    run_job(engine, anomalies(10, 11, 12, 13, 14), 14)
    run_job(engine, anomalies(20, sku="SKU-000002", kind="spike", severity="high"), 20)

    incidents = api.get("/api/v1/incidents").json()
    found = api.get("/api/v1/anomalies?sku_id=SKU-000001").json()
    detail = api.get(
        f"/api/v1/incidents/{incidents['items'][-1]['incident_id']}"
    ).json()

    assert incidents["total"] == 2
    # The spike is still open, the drop resolved on day 19: open first.
    assert [i["state"] for i in incidents["items"]] == ["open", "resolved"]
    assert found["total"] == 5
    assert found["items"][0]["day"] == (START + timedelta(days=14)).isoformat()
    assert detail["anomaly_count"] == 5 and len(detail["anomalies"]) == 5
    assert detail["created_at"].endswith(("Z", "+00:00"))


def test_a_read_does_not_block_a_job_that_writes(engine, reader):

    run_job(engine, anomalies(10, 11), 11)

    with incident_queries.ReadSnapshot(reader) as conn:
        before = conn.execute(
            sa.text("SELECT count(*) FROM anomaly.incident_days")
        ).scalar()

        started = time.monotonic()
        # A whole job (advisory lock, updates, new days, events) while the read is open.
        run_job(engine, anomalies(10, 11, 12, 13), 13)
        elapsed = time.monotonic() - started

        # The reader keeps its own consistent snapshot.
        during = conn.execute(
            sa.text("SELECT count(*) FROM anomaly.incident_days")
        ).scalar()

    assert elapsed < 5
    assert before == during == 2

    with incident_queries.ReadSnapshot(reader) as conn:
        assert (
            conn.execute(sa.text("SELECT count(*) FROM anomaly.incident_days")).scalar()
            == 4
        )


def test_a_job_in_the_middle_of_a_run_does_not_block_a_read(engine, api):

    run_job(engine, anomalies(10, 11), 11)

    job = engine.connect()
    job.execute(sa.text("SELECT pg_advisory_xact_lock(4010001)"))  # what a job holds
    job.execute(
        sa.text(
            "UPDATE anomaly.incidents SET state = 'resolved', severity = 'low' "
            "WHERE type = 'drop'"
        )
    )

    try:
        started = time.monotonic()
        incidents = api.get("/api/v1/incidents")
        anomalies_page = api.get("/api/v1/anomalies")
        elapsed = time.monotonic() - started

        assert incidents.status_code == anomalies_page.status_code == 200
        assert elapsed < 2
        # What the job has not committed is not visible.
        assert incidents.json()["items"][0]["state"] == "updated"
        assert incidents.json()["items"][0]["severity"] == "medium"
    finally:
        job.rollback()
        job.close()


def test_many_parallel_reads_while_a_job_runs(engine, api):

    run_job(engine, anomalies(10, 11), 11)
    codes = []
    done = threading.Event()

    def reads():
        while not done.is_set():
            codes.append(api.get("/api/v1/incidents?limit=5").status_code)

    threads = [threading.Thread(target=reads) for _ in range(4)]

    for t in threads:
        t.start()

    try:
        started = time.monotonic()

        for day in range(12, 18):
            run_job(engine, anomalies(*range(10, day + 1)), day)

        elapsed = time.monotonic() - started
    finally:
        done.set()

        for t in threads:
            t.join()

    assert elapsed < 20
    assert codes and set(codes) == {200}


def test_a_read_is_read_only_and_has_its_timeouts(engine, reader):

    with incident_queries.ReadSnapshot(reader) as conn:
        assert conn.execute(sa.text("SHOW transaction_read_only")).scalar() == "on"
        assert (
            conn.execute(sa.text("SHOW transaction_isolation")).scalar()
            == "repeatable read"
        )
        assert conn.execute(sa.text("SHOW statement_timeout")).scalar() == "5s"
        assert conn.execute(sa.text("SHOW lock_timeout")).scalar() == "500ms"

        with pytest.raises(sa.exc.InternalError):
            conn.execute(sa.text("DELETE FROM anomaly.incidents"))


def test_a_slow_read_is_stopped(engine, reader, monkeypatch):

    monkeypatch.setattr(config, "QUERY_API_STATEMENT_TIMEOUT_MS", 200)

    started = time.monotonic()

    with (
        pytest.raises(sa.exc.OperationalError),
        incident_queries.ReadSnapshot(reader) as conn,
    ):
        conn.execute(sa.text("SELECT pg_sleep(10)"))

    assert time.monotonic() - started < 3


def test_a_read_waiting_for_a_lock_gives_up(engine, reader):

    run_job(engine, anomalies(10), 10)

    locker = engine.connect()
    locker.execute(sa.text("LOCK TABLE anomaly.incidents IN ACCESS EXCLUSIVE MODE"))

    try:
        started = time.monotonic()

        with pytest.raises(sa.exc.OperationalError):
            incident_queries.list_incidents(reader)

        assert time.monotonic() - started < 3
    finally:
        locker.rollback()
        locker.close()


def test_reading_has_its_own_small_pool(engine, reader):

    assert reader.pool.size() == config.QUERY_API_POOL_SIZE == 3
    assert reader is not engine
