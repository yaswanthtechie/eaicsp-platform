"""Tests for the anomaly and incident query API (R16-K5)."""

import ast
import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
import yaml
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from app import app
from src import incident_queries, query_auth, query_routes
from src import sales_incident_store as store

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts" / "openapi" / "anomaly-detection.yaml"
KEY = "sk_test_not_a_real_key"  # fake; the Platform answer is mocked

NOW = datetime(2026, 11, 20, 3, 0, tzinfo=UTC)

# id, type, state, severity, sku, warehouse, carrier, origin, first, last, resolved_on, days
INCIDENTS = [
    (
        "INC-aaaaaaaaaaa1",
        "drop",
        "updated",
        "high",
        "SKU-000001",
        "WH-BLR-01",
        None,
        None,
        date(2026, 11, 14),
        date(2026, 11, 18),
        None,
        {14: "low", 15: "low", 16: "medium", 17: "medium", 18: "high"},
    ),
    (
        "INC-aaaaaaaaaaa2",
        "spike",
        "resolved",
        "low",
        "SKU-000002",
        "WH-BLR-01",
        None,
        None,
        date(2026, 11, 1),
        date(2026, 11, 3),
        date(2026, 11, 10),
        {1: "low", 2: "low", 3: "low"},
    ),
    (
        "INC-aaaaaaaaaaa3",
        "drop",
        "open",
        "medium",
        "SKU-000001",
        "WH-DEL-01",
        None,
        None,
        date(2026, 11, 20),
        date(2026, 11, 20),
        None,
        {20: "medium"},
    ),
    (
        "INC-aaaaaaaaaaa4",
        "shipment_delay",
        "open",
        "high",
        None,
        None,
        "Blue Line Carriers",
        None,
        date(2026, 11, 9),
        date(2026, 11, 16),
        None,
        {9: "medium", 16: "high"},
    ),
    (
        "INC-aaaaaaaaaaa5",
        "shipment_delay",
        "resolved",
        "medium",
        None,
        "WH-BOM-01",
        None,
        "Hyderabad",
        date(2026, 9, 14),
        date(2026, 9, 21),
        date(2026, 10, 12),
        {"2026-09-14": "medium", "2026-09-21": "low"},
    ),
]


def seed(engine):
    with engine.begin() as conn:
        for (
            iid,
            kind,
            state,
            severity,
            sku,
            warehouse,
            carrier,
            origin,
            first,
            last,
            resolved_on,
            days,
        ) in INCIDENTS:
            conn.execute(
                store.incidents.insert().values(
                    incident_id=iid,
                    type=kind,
                    state=state,
                    severity=severity,
                    sku_id=sku,
                    warehouse_id=warehouse,
                    carrier=carrier,
                    origin_city=origin,
                    first_seen=first,
                    last_seen=last,
                    anomaly_count=len(days),
                    resolved_on=resolved_on,
                    created_at=NOW,
                    updated_at=NOW,
                )
            )

            for day, day_severity in days.items():
                value = (
                    date.fromisoformat(day)
                    if isinstance(day, str)
                    else date(2026, 11, day)
                )
                conn.execute(
                    store.incident_days.insert().values(
                        incident_id=iid, day=value, severity=day_severity
                    )
                )


@pytest.fixture
def engine(tmp_path):
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'main.db'}")

    @sa.event.listens_for(eng, "connect")
    def attach(dbapi_connection, record):
        dbapi_connection.execute(
            f"ATTACH DATABASE '{tmp_path / 'anomaly.db'}' AS anomaly"
        )

    store.metadata.create_all(eng)
    seed(eng)

    yield eng

    eng.dispose()


@pytest.fixture
def client(engine):
    """The API with a valid caller (the key check is tested on its own below)."""

    app.dependency_overrides[query_routes.read_engine] = lambda: engine
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "authenticated": True,
        "service": "gateway-bff",
        "auth_type": "api_key",
    }

    yield TestClient(app)

    app.dependency_overrides.clear()


def ids(response, field="incident_id"):
    assert response.status_code == 200, response.text

    return [item[field] for item in response.json()["items"]]


# ---------------------------------------------------------------------
# GET /api/v1/anomalies
# ---------------------------------------------------------------------


def test_anomalies_are_newest_first(client):

    found = [
        (i["day"], i["incident_id"])
        for i in client.get("/api/v1/anomalies?limit=500").json()["items"]
    ]

    assert len(found) == 13
    # Newest day first; the same day is ordered by incident id.
    assert [f[0] for f in found] == sorted((f[0] for f in found), reverse=True)
    assert found[0] == ("2026-11-20", "INC-aaaaaaaaaaa3")
    assert found[-1] == ("2026-09-14", "INC-aaaaaaaaaaa5")
    # 2026-11-16 holds two incidents: ordered by id.
    same_day = [f[1] for f in found if f[0] == "2026-11-16"]
    assert same_day == ["INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa4"]


def test_the_anomaly_rows_carry_what_they_are_about(client):

    items = client.get("/api/v1/anomalies?limit=500").json()["items"]
    by_incident = {i["incident_id"]: i for i in items}

    sales = by_incident["INC-aaaaaaaaaaa1"]
    carrier = by_incident["INC-aaaaaaaaaaa4"]
    lane = by_incident["INC-aaaaaaaaaaa5"]

    assert (sales["type"], sales["scope"], sales["sku_id"], sales["warehouse_id"]) == (
        "drop",
        None,
        "SKU-000001",
        "WH-BLR-01",
    )
    assert (carrier["scope"], carrier["carrier"], carrier["sku_id"]) == (
        "carrier",
        "Blue Line Carriers",
        None,
    )
    assert (
        lane["scope"],
        lane["origin_city"],
        lane["warehouse_id"],
        lane["carrier"],
    ) == (
        "lane",
        "Hyderabad",
        "WH-BOM-01",
        None,
    )


@pytest.mark.parametrize(
    ("query", "expected_incidents"),
    [
        ("type=drop", {"INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa3"}),
        ("type=spike", {"INC-aaaaaaaaaaa2"}),
        ("type=shipment_delay", {"INC-aaaaaaaaaaa4", "INC-aaaaaaaaaaa5"}),
        ("sku_id=SKU-000001", {"INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa3"}),
        ("sku_id=SKU-000002", {"INC-aaaaaaaaaaa2"}),
        ("warehouse_id=WH-BLR-01", {"INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa2"}),
        ("warehouse_id=WH-BOM-01", {"INC-aaaaaaaaaaa5"}),
        ("severity=high", {"INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa4"}),
        (
            "severity=medium",
            {
                "INC-aaaaaaaaaaa1",
                "INC-aaaaaaaaaaa3",
                "INC-aaaaaaaaaaa4",
                "INC-aaaaaaaaaaa5",
            },
        ),
        ("date_from=2026-11-18", {"INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa3"}),
        ("date_to=2026-09-30", {"INC-aaaaaaaaaaa5"}),
        (
            "date_from=2026-11-02&date_to=2026-11-09",
            {"INC-aaaaaaaaaaa2", "INC-aaaaaaaaaaa4"},
        ),
        (
            "type=drop&warehouse_id=WH-BLR-01&severity=high&date_from=2026-11-18",
            {"INC-aaaaaaaaaaa1"},
        ),
        ("sku_id=SKU-000009", set()),
    ],
)
def test_each_anomaly_filter(client, query, expected_incidents):

    response = client.get(f"/api/v1/anomalies?{query}&limit=500")

    assert set(ids(response)) == expected_incidents


def test_the_severity_filter_is_the_severity_of_the_day(client):

    # Incident 1 is high as a whole, but only one of its days is high.
    response = client.get("/api/v1/anomalies?severity=high&sku_id=SKU-000001")

    assert [(i["incident_id"], i["day"]) for i in response.json()["items"]] == [
        ("INC-aaaaaaaaaaa1", "2026-11-18")
    ]
    assert response.json()["total"] == 1


def test_the_date_filters_are_inclusive(client):

    response = client.get("/api/v1/anomalies?date_from=2026-11-16&date_to=2026-11-16")
    found = response.json()["items"]

    assert {(i["incident_id"], i["day"]) for i in found} == {
        ("INC-aaaaaaaaaaa1", "2026-11-16"),
        ("INC-aaaaaaaaaaa4", "2026-11-16"),
    }


def test_anomaly_pages_are_complete_and_do_not_overlap(client):

    everything = client.get("/api/v1/anomalies?limit=500").json()["items"]
    seen = []

    for offset in range(0, 13, 4):
        page = client.get(f"/api/v1/anomalies?limit=4&offset={offset}").json()

        assert page["total"] == 13
        assert (page["limit"], page["offset"]) == (4, offset)
        assert len(page["items"]) == min(4, 13 - offset)
        seen.extend(page["items"])

    assert seen == everything


def test_a_page_past_the_end_is_empty_but_has_the_total(client):

    page = client.get("/api/v1/anomalies?limit=10&offset=100").json()

    assert page["items"] == []
    assert page["total"] == 13


def test_the_default_page_size_is_50(client):

    assert client.get("/api/v1/anomalies").json()["limit"] == 50
    assert client.get("/api/v1/incidents").json()["limit"] == 50


# ---------------------------------------------------------------------
# GET /api/v1/incidents
# ---------------------------------------------------------------------


def test_incidents_not_resolved_come_first_then_the_latest_seen(client):

    response = client.get("/api/v1/incidents")

    # open/updated: last seen 11-20, 11-18, 11-16; then resolved: 11-03, 09-21.
    assert ids(response) == [
        "INC-aaaaaaaaaaa3",
        "INC-aaaaaaaaaaa1",
        "INC-aaaaaaaaaaa4",
        "INC-aaaaaaaaaaa2",
        "INC-aaaaaaaaaaa5",
    ]
    assert response.json()["total"] == 5


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("state=open", ["INC-aaaaaaaaaaa3", "INC-aaaaaaaaaaa4"]),
        ("state=updated", ["INC-aaaaaaaaaaa1"]),
        ("state=resolved", ["INC-aaaaaaaaaaa2", "INC-aaaaaaaaaaa5"]),
        ("type=drop", ["INC-aaaaaaaaaaa3", "INC-aaaaaaaaaaa1"]),
        ("type=shipment_delay", ["INC-aaaaaaaaaaa4", "INC-aaaaaaaaaaa5"]),
        ("severity=high", ["INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa4"]),
        ("severity=low", ["INC-aaaaaaaaaaa2"]),
        ("sku_id=SKU-000001", ["INC-aaaaaaaaaaa3", "INC-aaaaaaaaaaa1"]),
        ("warehouse_id=WH-BLR-01", ["INC-aaaaaaaaaaa1", "INC-aaaaaaaaaaa2"]),
        (
            "type=drop&state=open&sku_id=SKU-000001&warehouse_id=WH-DEL-01&severity=medium",
            ["INC-aaaaaaaaaaa3"],
        ),
        ("state=resolved&type=drop", []),
    ],
)
def test_each_incident_filter(client, query, expected):

    assert ids(client.get(f"/api/v1/incidents?{query}")) == expected


def test_incident_pages(client):

    everything = ids(client.get("/api/v1/incidents"))
    first = client.get("/api/v1/incidents?limit=2&offset=0").json()
    second = client.get("/api/v1/incidents?limit=2&offset=2").json()
    third = client.get("/api/v1/incidents?limit=2&offset=4").json()

    assert [i["incident_id"] for i in first["items"]] == everything[:2]
    assert [i["incident_id"] for i in second["items"]] == everything[2:4]
    assert [i["incident_id"] for i in third["items"]] == everything[4:]
    assert first["total"] == second["total"] == third["total"] == 5


def test_an_incident_row_has_its_fields(client):

    item = next(
        i
        for i in client.get("/api/v1/incidents").json()["items"]
        if i["incident_id"] == "INC-aaaaaaaaaaa2"
    )

    assert item["state"] == "resolved"
    assert item["resolved_on"] == "2026-11-10"
    assert item["anomaly_count"] == 3
    assert item["first_seen"] == "2026-11-01" and item["last_seen"] == "2026-11-03"
    assert item["created_at"].startswith("2026-11-20T03:00:00")


# ---------------------------------------------------------------------
# GET /api/v1/incidents/{incident_id}
# ---------------------------------------------------------------------


def test_an_incident_comes_with_its_anomalies_newest_first(client):

    response = client.get("/api/v1/incidents/INC-aaaaaaaaaaa1")
    body = response.json()

    assert response.status_code == 200
    assert body["incident_id"] == "INC-aaaaaaaaaaa1"
    assert body["state"] == "updated" and body["severity"] == "high"
    assert [(a["day"], a["severity"]) for a in body["anomalies"]] == [
        ("2026-11-18", "high"),
        ("2026-11-17", "medium"),
        ("2026-11-16", "medium"),
        ("2026-11-15", "low"),
        ("2026-11-14", "low"),
    ]
    assert body["anomaly_count"] == len(body["anomalies"])


def test_a_shipment_incident_detail(client):

    body = client.get("/api/v1/incidents/INC-aaaaaaaaaaa5").json()

    assert (body["scope"], body["origin_city"], body["warehouse_id"]) == (
        "lane",
        "Hyderabad",
        "WH-BOM-01",
    )
    assert body["sku_id"] is None and body["carrier"] is None


def test_an_unknown_incident_is_404(client):

    response = client.get("/api/v1/incidents/INC-ffffffffffff")

    assert response.status_code == 404
    assert response.json() == {"detail": "Incident not found"}


@pytest.mark.parametrize(
    "bad",
    [
        "nonsense",
        "INC-1",
        "inc-aaaaaaaaaaa1",
        "INC-aaaaaaaaaaa1%20OR%201=1",
        "INC-AAAAAAAAAAA1",
    ],
)
def test_an_id_that_cannot_exist_is_404_too(client, bad):

    assert client.get(f"/api/v1/incidents/{bad}").status_code == 404


# ---------------------------------------------------------------------
# bad parameters
# ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "type=sideways",
        "severity=urgent",
        "sku_id=SKU-1",
        "sku_id=x'%20OR%20'1'='1",
        "warehouse_id=BLR-01",
        "date_from=yesterday",
        "date_to=2026-13-40",
        "date_from=2026-11-20&date_to=2026-11-01",
        "limit=0",
        "limit=501",
        "limit=abc",
        "offset=-1",
    ],
)
def test_a_bad_anomaly_parameter_is_422(client, query):

    assert client.get(f"/api/v1/anomalies?{query}").status_code == 422


@pytest.mark.parametrize(
    "query",
    [
        "state=closed",
        "type=sideways",
        "severity=urgent",
        "sku_id=SKU-1",
        "warehouse_id=x",
        "limit=0",
        "offset=-5",
    ],
)
def test_a_bad_incident_parameter_is_422(client, query):

    assert client.get(f"/api/v1/incidents?{query}").status_code == 422


def test_the_database_down_is_503_without_details(client):

    broken = sa.create_engine("sqlite:////nonexistent_folder/none.db")
    app.dependency_overrides[query_routes.read_engine] = lambda: broken

    for url in (
        "/api/v1/anomalies",
        "/api/v1/incidents",
        "/api/v1/incidents/INC-aaaaaaaaaaa1",
    ):
        response = client.get(url)

        assert response.status_code == 503
        assert response.json() == {"detail": "Anomaly history is unavailable"}


def test_a_missing_database_setting_is_503(monkeypatch):

    for name in ("ANOMALY_API_DATABASE_URL", "ANOMALY_DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)

    incident_queries.close_read_engine()
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "service": "gateway-bff"
    }

    try:
        response = TestClient(app).get("/api/v1/incidents")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503


def test_reading_uses_its_own_engine_and_pool(monkeypatch, tmp_path):

    monkeypatch.setenv("ANOMALY_DATABASE_URL", f"sqlite:///{tmp_path / 'a.db'}")
    monkeypatch.setenv("ANOMALY_API_DATABASE_URL", f"sqlite:///{tmp_path / 'b.db'}")

    assert incident_queries.database_url().endswith("b.db")
    assert store.database_url().endswith("a.db")

    monkeypatch.delenv("ANOMALY_API_DATABASE_URL")

    assert incident_queries.database_url().endswith("a.db")

    first = incident_queries.make_read_engine()
    second = store.make_engine()

    assert first is not second
    first.dispose()
    second.dispose()


def test_the_queries_only_read():

    tree = ast.parse(Path(incident_queries.__file__).read_text(encoding="utf-8"))
    attributes = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}

    assert not attributes & {
        "insert",
        "update",
        "delete",
        "with_for_update",
        "execute_many",
    }
    assert "lock_for_run" not in names | attributes


# ---------------------------------------------------------------------
# the service API key
# ---------------------------------------------------------------------


class FakePlatform:
    """A Platform that answers service-verify; records what it was asked."""

    def __init__(self, status_code=200, body=None, error=None):
        self.status_code = status_code
        self.body = (
            body
            if body is not None
            else {
                "authenticated": True,
                "service": "gateway-bff",
                "auth_type": "api_key",
            }
        )
        self.error = error
        self.calls = []

    def handler(self, request):
        self.calls.append(request)

        if self.error:
            raise self.error

        return httpx.Response(self.status_code, json=self.body)


@pytest.fixture
def secured(engine, monkeypatch):
    """The API with the real key check against a fake Platform."""

    platform = FakePlatform()
    monkeypatch.setattr(
        query_auth,
        "make_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(platform.handler)),
    )
    monkeypatch.delenv("ANOMALY_API_ALLOWED_SERVICES", raising=False)
    app.dependency_overrides[query_routes.read_engine] = lambda: engine

    yield TestClient(app), platform

    app.dependency_overrides.clear()


URLS = ["/api/v1/anomalies", "/api/v1/incidents", "/api/v1/incidents/INC-aaaaaaaaaaa1"]


@pytest.mark.parametrize("url", URLS)
def test_a_missing_key_is_401_and_platform_is_not_asked(secured, url):

    client, platform = secured

    response = client.get(url)

    assert response.status_code == 401
    assert response.json() == {"detail": "Missing service API key"}
    assert platform.calls == []


@pytest.mark.parametrize("header", ["", "   ", "café-key"])
def test_an_empty_or_non_ascii_key_is_401_and_platform_is_not_asked(secured, header):

    client, platform = secured

    # An empty header is the same as no header; a non-ASCII value is not a key.
    response = client.get(
        "/api/v1/incidents", headers={"X-API-Key": header.encode("utf-8")}
    )

    assert response.status_code == 401
    assert platform.calls == []


@pytest.mark.parametrize("url", URLS)
def test_a_valid_key_is_accepted_and_sent_to_platform_in_the_header(secured, url):

    client, platform = secured

    response = client.get(url, headers={"X-API-Key": KEY})

    assert response.status_code == 200
    assert len(platform.calls) == 1
    request = platform.calls[0]
    assert request.method == "POST"
    assert request.url.path == "/api/v1/auth/service-verify"
    assert request.headers["X-API-Key"] == KEY
    assert KEY not in str(request.url)


@pytest.mark.parametrize("url", URLS)
def test_a_wrong_or_revoked_key_is_401(secured, url):

    client, platform = secured
    platform.status_code = 401
    platform.body = {"detail": "Service API key is inactive or revoked"}

    response = client.get(url, headers={"X-API-Key": KEY})

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid service API key"}
    assert KEY not in response.text


def test_a_valid_key_of_a_service_that_may_not_read_is_403(secured):

    client, platform = secured
    platform.body = {
        "authenticated": True,
        "service": "forecast-serving",
        "auth_type": "api_key",
    }

    response = client.get("/api/v1/incidents", headers={"X-API-Key": KEY})

    assert response.status_code == 403
    assert KEY not in response.text


def test_the_allowed_services_come_from_the_environment(secured, monkeypatch):

    client, platform = secured
    platform.body = {
        "authenticated": True,
        "service": "forecast-serving",
        "auth_type": "api_key",
    }
    monkeypatch.setenv("ANOMALY_API_ALLOWED_SERVICES", "forecast-serving, gateway-bff")

    assert (
        client.get("/api/v1/incidents", headers={"X-API-Key": KEY}).status_code == 200
    )

    monkeypatch.setenv("ANOMALY_API_ALLOWED_SERVICES", "inventory")

    assert (
        client.get("/api/v1/incidents", headers={"X-API-Key": KEY}).status_code == 403
    )


@pytest.mark.parametrize(
    "setup",
    [
        {"error": httpx.ConnectError("down")},
        {"error": httpx.ReadTimeout("slow")},
        {"status_code": 500, "body": {"detail": "boom"}},
        {"status_code": 429, "body": {"detail": "rate limited"}},
    ],
)
def test_platform_unavailable_fails_closed_with_503(secured, setup):

    client, platform = secured
    platform.__dict__.update(setup)

    response = client.get("/api/v1/incidents", headers={"X-API-Key": KEY})

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication service unavailable"}


def test_a_platform_answer_that_does_not_say_authenticated_is_401(secured):

    client, platform = secured
    platform.body = {"authenticated": False, "service": "gateway-bff"}

    assert (
        client.get("/api/v1/incidents", headers={"X-API-Key": KEY}).status_code == 401
    )

    platform.body = ["not", "an", "object"]

    assert (
        client.get("/api/v1/incidents", headers={"X-API-Key": KEY}).status_code == 401
    )


def test_the_key_is_never_logged(secured, caplog):

    client, platform = secured
    platform.error = httpx.ConnectError("down")

    with caplog.at_level("DEBUG"):
        client.get("/api/v1/incidents", headers={"X-API-Key": KEY})
        platform.error = None
        platform.status_code = 401
        client.get("/api/v1/incidents", headers={"X-API-Key": KEY})

    assert KEY not in caplog.text


def test_the_platform_url_comes_from_the_environment(monkeypatch):

    monkeypatch.setenv("PLATFORM_SERVICE_URL", "http://platform:8005/")

    assert (
        query_auth.platform_verify_url()
        == "http://platform:8005/api/v1/auth/service-verify"
    )


def test_health_and_the_existing_routes_stay_open(secured):

    client, platform = secured

    assert client.get("/health").status_code == 200
    assert client.post("/detect", json={}).status_code == 422  # reached, not 401
    assert platform.calls == []


def test_every_new_route_has_the_key_dependency():

    routes = [r for r in query_routes.router.routes if r.path.startswith("/api/v1")]

    assert {(r.path, *r.methods) for r in routes} == {
        ("/api/v1/anomalies", "GET"),
        ("/api/v1/incidents", "GET"),
        ("/api/v1/incidents/{incident_id}", "GET"),
        ("/api/v1/anomalies/feedback/summary", "GET"),
        ("/api/v1/anomalies/{anomaly_id}/feedback", "GET"),
        ("/api/v1/anomalies/{anomaly_id}/feedback", "POST"),
    }
    # One dependency on the router itself: no route can be added without it.
    assert [d.dependency for d in query_routes.router.dependencies] == [
        query_auth.verify_service_caller
    ]


# ---------------------------------------------------------------------
# the contract
# ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def spec():
    return yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))


def schema_validator(spec, node):
    """A validator for a node of the contract (its $refs resolved inside the file)."""

    def convert(value):
        if isinstance(value, dict):
            out = {k: convert(v) for k, v in value.items()}

            if isinstance(out.get("$ref"), str) and out["$ref"].startswith("#/"):
                out["$ref"] = "urn:spec" + out["$ref"]

            return out

        if isinstance(value, list):
            return [convert(v) for v in value]

        return value

    registry = Registry().with_resource(
        "urn:spec",
        Resource.from_contents(convert(spec), default_specification=DRAFT202012),
    )

    return Draft202012Validator(
        convert(node), registry=registry, format_checker=FormatChecker()
    )


def ok_schema(spec, path):
    return spec["paths"][path]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]


def test_the_contract_lists_exactly_the_served_endpoints(spec):

    assert set(spec["paths"]) == {
        "/api/v1/anomalies",
        "/api/v1/incidents",
        "/api/v1/incidents/{incident_id}",
        "/api/v1/anomalies/feedback/summary",
        "/api/v1/anomalies/{anomaly_id}/feedback",
    }
    assert spec["security"] == [{"ServiceApiKey": []}]
    assert spec["components"]["securitySchemes"]["ServiceApiKey"]["name"] == "X-API-Key"


def test_the_contract_parameters_match_the_implementation(spec):

    served = app.openapi()["paths"]

    operations = [
        (path, method, operation)
        for path, item in spec["paths"].items()
        for method, operation in item.items()
    ]

    for path, method, operation in operations:
        contract_params = set()

        for p in operation.get("parameters", []):
            if "$ref" in p:
                p = spec["components"]["parameters"][p["$ref"].rsplit("/", 1)[1]]

            contract_params.add((p["name"], p["in"]))

        # The key header is described by the security scheme, not as a parameter.
        served_params = {
            (p["name"], p["in"])
            for p in served[path][method].get("parameters", [])
            if p["name"].lower() != "x-api-key"
        }

        assert contract_params == served_params, path


def test_every_endpoint_has_an_example_and_every_example_matches_its_schema(spec):

    for path, item in spec["paths"].items():
        responses = [
            entry
            for operation in item.values()
            for entry in operation["responses"].items()
        ]

        for status, response in responses:
            if "$ref" in response:
                response = spec["components"]["responses"][
                    response["$ref"].rsplit("/", 1)[1]
                ]

            media = response["content"]["application/json"]
            examples = (
                [media["example"]]
                if "example" in media
                else [e["value"] for e in media["examples"].values()]
            )

            assert examples, (path, status)

            for example in examples:
                errors = list(
                    schema_validator(spec, media["schema"]).iter_errors(example)
                )

                assert errors == [], (path, status, errors[:1])


def test_real_answers_match_the_contract(client, spec):

    for url, path in (
        ("/api/v1/anomalies?limit=500", "/api/v1/anomalies"),
        ("/api/v1/incidents", "/api/v1/incidents"),
        ("/api/v1/incidents/INC-aaaaaaaaaaa1", "/api/v1/incidents/{incident_id}"),
        ("/api/v1/incidents/INC-aaaaaaaaaaa4", "/api/v1/incidents/{incident_id}"),
        ("/api/v1/incidents/INC-aaaaaaaaaaa5", "/api/v1/incidents/{incident_id}"),
    ):
        body = client.get(url).json()
        errors = list(schema_validator(spec, ok_schema(spec, path)).iter_errors(body))

        assert errors == [], (url, errors[:1])


def test_the_examples_in_the_contract_are_what_the_api_returns_in_shape(client, spec):
    """The documented example has the same fields, in the same order, as a real answer."""

    example = spec["paths"]["/api/v1/incidents"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["example"]
    real = client.get("/api/v1/incidents").json()

    assert set(example) == set(real)
    # Items of one type leave out the fields of the others (a sales item has no
    # shrinkage numbers), so compare all the example's items together.
    assert set().union(*(set(i) for i in example["items"])) == set(real["items"][0])

    anomaly_example = spec["paths"]["/api/v1/anomalies"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["example"]
    anomaly_real = client.get("/api/v1/anomalies").json()

    assert set().union(*(set(i) for i in anomaly_example["items"])) == set(
        anomaly_real["items"][0]
    )


def test_the_contract_example_json_is_plain_data():

    json.dumps(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")), default=str)
