"""Tests for GET /api/v1/analytics/client-kpis (#370).

ClickHouse and Postgres are mocked. Every payload is checked against
contracts/openapi/analytics-client-kpis.yaml.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
import pytest
import yaml

from app.core.config import settings
from app.main import app
from app.services.analytics import client_kpi_service

CONTRACT = Path(__file__).resolve().parents[3] / "contracts" / "openapi" / "analytics-client-kpis.yaml"
URL = "/api/v1/analytics/client-kpis"
RUN_ID = "6f1c2a9e-4b7d-4c1e-9a53-2f0d8e7b1c44"


def _schemas() -> dict[str, Any]:
    return yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["components"]["schemas"]


def assert_matches_contract(payload: dict[str, Any], schema_name: str = "ClientKpiResponse") -> None:
    schemas = _schemas()
    schema = {**schemas[schema_name], "components": {"schemas": schemas}}
    errors = [f"{list(e.path)}: {e.message}" for e in Draft202012Validator(schema).iter_errors(payload)]
    assert errors == []


class Result:
    def __init__(self, rows: list[Any]):
        self.result_rows = rows


STOCK_ROWS = [
    ("SKU-000123", "WH-BLR-01", 2.5),
    ("SKU-000456", "WH-DEL-01", 6.1),
    ("BAD-ID", "WH-DEL-01", 1.0),
]


def clickhouse(
    stock_anchor=((10, date(2026, 11, 23)),),
    stock_rows=tuple(STOCK_ROWS),
    supplier_rows=((date(2026, 11, 1), 73, 80), (date(2026, 10, 1), 71, 80)),
    sales_anchor=((140, date(2026, 11, 23)),),
    sales_rows=((4210, 3988),),
):
    client = MagicMock()

    def query(sql: str, parameters: dict[str, Any] | None = None):
        if "max(snapshot_date)" in sql:
            return Result(list(stock_anchor))
        if "client_stock_cover" in sql:
            return Result(list(stock_rows))
        if "client_supplier_on_time" in sql:
            return Result(list(supplier_rows))
        if "max(sale_date)" in sql:
            return Result(list(sales_anchor))
        if "client_daily_sales" in sql:
            return Result(list(sales_rows))
        raise AssertionError(f"unexpected query: {sql}")

    client.query.side_effect = query
    return client


def postgres(row):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = row
    return conn


@contextmanager
def api(ch_client, pg_conn):
    with patch.object(client_kpi_service, "get_clickhouse_client", return_value=ch_client), \
         patch.object(client_kpi_service, "get_postgres_connection", return_value=pg_conn), \
         TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_contract_examples_match_schema():
    spec = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    examples = spec["paths"][URL]["get"]["responses"]["200"]["content"]["application/json"]["examples"]
    assert set(examples) == {"trusted", "not_trusted", "no_load_yet"}
    for example in examples.values():
        assert_matches_contract(example["value"])


def test_normal_response():
    ch = clickhouse()
    pg = postgres((RUN_ID, datetime(2026, 11, 24, 8, 2, 41), True, None))
    with api(ch, pg) as client:
        resp = client.get(URL)

    assert resp.status_code == 200
    body = resp.json()
    assert_matches_contract(body)
    assert body["load"] == {
        "run_id": RUN_ID,
        "load_date": "2026-11-24",
        "loaded_at": "2026-11-24T08:02:41",
        "trusted": True,
        "reason": None,
    }
    stock = body["kpis"]["stock_cover"]
    assert stock["snapshot_date"] == "2026-11-23"
    assert stock["count_under_threshold"] == 2
    assert stock["items"] == [
        {"sku_id": "SKU-000123", "warehouse_id": "WH-BLR-01", "days": 2.5},
        {"sku_id": "SKU-000456", "warehouse_id": "WH-DEL-01", "days": 6.1},
    ]
    assert body["kpis"]["supplier_on_time"] == {
        "this_month": "2026-11-01",
        "this_month_pct": 91.25,
        "last_month": "2026-10-01",
        "last_month_pct": 88.75,
    }
    assert body["kpis"]["units_sold"] == {
        "period_end": "2026-11-23",
        "last_7_days": 4210,
        "previous_7_days": 3988,
    }
    pg.close.assert_called_once()
    ch.close.assert_called_once()


def test_query_windows_are_anchored_to_latest_dates():
    ch = clickhouse()
    with api(ch, postgres((RUN_ID, datetime(2026, 11, 24), True, None))) as client:
        assert client.get(URL).status_code == 200

    params = [c.kwargs.get("parameters") for c in ch.query.call_args_list if c.kwargs.get("parameters")]
    assert {"snapshot_date": "2026-11-23", "threshold": 7} in params
    assert {"last_start": "2026-11-17", "prev_start": "2026-11-10", "end": "2026-11-23"} in params


def test_not_trusted_returns_reason_and_values():
    reason = "Referential check failed: 42 sales rows reference unknown products"
    with api(clickhouse(), postgres((RUN_ID, datetime(2026, 11, 24), False, reason))) as client:
        resp = client.get(URL)

    assert resp.status_code == 200
    body = resp.json()
    assert_matches_contract(body)
    assert body["load"]["trusted"] is False
    assert body["load"]["reason"] == reason
    assert body["kpis"]["units_sold"]["last_7_days"] == 4210


def test_quality_step_not_finished_is_not_trusted():
    with api(clickhouse(), postgres((RUN_ID, datetime(2026, 11, 24), None, None))) as client:
        body = client.get(URL).json()

    assert_matches_contract(body)
    assert body["load"]["trusted"] is False
    assert body["load"]["reason"] == "Quality checks have not finished for this load."


def test_no_load_yet_returns_empty_values_without_touching_clickhouse():
    ch = clickhouse()
    with api(ch, postgres(None)) as client:
        resp = client.get(URL)

    assert resp.status_code == 200
    body = resp.json()
    assert_matches_contract(body)
    assert body["load"] is None
    assert body["kpis"] == {
        "stock_cover": {"threshold_days": 7, "snapshot_date": None, "count_under_threshold": 0, "items": []},
        "supplier_on_time": {"this_month": None, "this_month_pct": None, "last_month": None, "last_month_pct": None},
        "units_sold": {"period_end": None, "last_7_days": None, "previous_7_days": None},
    }
    ch.query.assert_not_called()


def test_report_table_missing_counts_as_no_load():
    class UndefinedTable(Exception):
        sqlstate = "42P01"

    pg = postgres(None)
    pg.cursor.return_value.__enter__.return_value.execute.side_effect = UndefinedTable("no table")
    with api(clickhouse(), pg) as client:
        resp = client.get(URL)

    assert resp.status_code == 200
    assert resp.json()["load"] is None


def test_empty_clickhouse_tables_after_a_load():
    ch = clickhouse(stock_anchor=((0, date(1970, 1, 1)),), supplier_rows=(), sales_anchor=((0, date(1970, 1, 1)),))
    with api(ch, postgres((RUN_ID, datetime(2026, 11, 24), True, None))) as client:
        body = client.get(URL).json()

    assert_matches_contract(body)
    assert body["kpis"]["stock_cover"]["snapshot_date"] is None
    assert body["kpis"]["supplier_on_time"]["this_month_pct"] is None
    assert body["kpis"]["units_sold"]["last_7_days"] is None


def test_last_month_missing_or_zero_received_is_null():
    ch = clickhouse(supplier_rows=((date(2026, 11, 1), 0, 0), (date(2026, 9, 1), 50, 60)))
    with api(ch, postgres((RUN_ID, datetime(2026, 11, 24), True, None))) as client:
        body = client.get(URL).json()

    assert body["kpis"]["supplier_on_time"] == {
        "this_month": "2026-11-01",
        "this_month_pct": None,
        "last_month": "2026-10-01",
        "last_month_pct": None,
    }


def test_clickhouse_down_returns_clear_503():
    ch = MagicMock()
    ch.query.side_effect = RuntimeError("Connection refused to clickhouse:8123 password=secret")
    with api(ch, postgres((RUN_ID, datetime(2026, 11, 24), True, None))) as client:
        resp = client.get(URL)

    assert resp.status_code == 503
    body = resp.json()
    assert_matches_contract(body, "ErrorResponse")
    assert body == {
        "error_code": "SERVICE_UNAVAILABLE",
        "message": "Downstream analytical store (ClickHouse) is temporarily unavailable.",
        "details": None,
    }
    assert "Traceback" not in resp.text
    assert "secret" not in resp.text


def test_postgres_down_returns_clear_503():
    ch = clickhouse()
    with patch.object(client_kpi_service, "get_clickhouse_client", return_value=ch), \
         patch.object(client_kpi_service, "get_postgres_connection", side_effect=OSError("timeout")), \
         TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get(URL)

    assert resp.status_code == 503
    assert resp.json()["message"] == "Client load report store (Postgres) is temporarily unavailable."
    assert "Traceback" not in resp.text
    ch.query.assert_not_called()


def test_database_url_unset_returns_503():
    with patch.object(settings, "CLIENT_INGEST_DATABASE_URL", None), \
         TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get(URL)

    assert resp.status_code == 503
    assert resp.json()["error_code"] == "SERVICE_UNAVAILABLE"


@pytest.mark.parametrize("headers, detail", [
    ({}, "Not authenticated"),
    ({"Authorization": "Basic 12345"}, "Invalid or expired token"),
])
def test_same_auth_as_other_analytics_routes(headers, detail):
    ch = clickhouse()
    pg = postgres(None)
    with patch.object(settings, "AUTH_PRECHECK_ENABLED", True), api(ch, pg) as client:
        resp = client.get(URL, headers=headers)

    assert resp.status_code == 401
    assert resp.json() == {"detail": detail}
    pg.cursor.assert_not_called()
    ch.query.assert_not_called()
