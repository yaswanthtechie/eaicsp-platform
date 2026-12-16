"""Tests for the feedback label API (R16-K7). Synthetic data only."""

from datetime import date

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app import app
from src import config, feedback_store, product_classes, query_auth, query_routes
from src import sales_incident_store as store
from src.anomaly_ids import make_anomaly_id, parse_anomaly_id
from tests.test_query_api import seed

# Incident 1: SKU-000001 drop, days 14 to 18 November.
DROP = "ANM-aaaaaaaaaaa1-20261118"
DROP_2 = "ANM-aaaaaaaaaaa1-20261117"
SPIKE = "ANM-aaaaaaaaaaa2-20261101"
SHIPMENT = "ANM-aaaaaaaaaaa4-20261109"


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
def client(engine, monkeypatch):
    monkeypatch.delenv(config.PRODUCT_CLASS_FILE_ENV, raising=False)
    monkeypatch.delenv(config.PRODUCT_CLASS_COLUMN_ENV, raising=False)
    app.dependency_overrides[query_routes.read_engine] = lambda: engine
    app.dependency_overrides[query_routes.write_engine] = lambda: engine
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "authenticated": True,
        "service": "gateway-bff",
        "auth_type": "api_key",
    }

    yield TestClient(app)

    app.dependency_overrides.clear()


def label(client, anomaly_id, value, by="planner-1", **extra):
    return client.post(
        f"/api/v1/anomalies/{anomaly_id}/feedback",
        json={"label": value, "labelled_by": by, **extra},
    )


def test_the_anomaly_id_goes_both_ways():
    anomaly_id = make_anomaly_id("INC-aaaaaaaaaaa1", date(2026, 11, 18))

    assert anomaly_id == DROP
    assert parse_anomaly_id(anomaly_id) == ("INC-aaaaaaaaaaa1", date(2026, 11, 18))
    assert parse_anomaly_id("ANM-aaaaaaaaaaa1-20261399") is None
    assert parse_anomaly_id("INC-aaaaaaaaaaa1") is None


def test_the_anomaly_rows_carry_their_id(client):
    items = client.get("/api/v1/anomalies?limit=500").json()["items"]
    detail = client.get("/api/v1/incidents/INC-aaaaaaaaaaa1").json()

    assert len({i["anomaly_id"] for i in items}) == len(items)
    assert DROP in {i["anomaly_id"] for i in items}
    assert detail["anomalies"][0]["anomaly_id"] == DROP


def test_a_label_is_saved(client):
    response = label(client, DROP, "false_alarm", note="  stock count day ")

    assert response.status_code == 201
    assert response.json()["changed"] is True
    current = response.json()["current"]
    assert (current["label"], current["note"], current["labelled_by"]) == (
        "false_alarm",
        "stock count day",
        "planner-1",
    )
    assert current["revision"] == 1


def test_a_changed_label_keeps_the_history(client, engine):
    label(client, DROP, "false_alarm")
    response = label(client, DROP, "true_issue", by="planner-2", note="was real")

    assert response.status_code == 200
    body = client.get(f"/api/v1/anomalies/{DROP}/feedback").json()
    assert body["current"]["label"] == "true_issue"
    assert body["current"]["revision"] == 2
    assert [(h["revision"], h["label"], h["labelled_by"]) for h in body["history"]] == [
        (2, "true_issue", "planner-2"),
        (1, "false_alarm", "planner-1"),
    ]
    # One current label per anomaly.
    with engine.connect() as conn:
        assert (
            conn.execute(
                sa.select(sa.func.count()).select_from(feedback_store.feedback)
            ).scalar()
            == 1
        )


def test_the_same_label_again_changes_nothing(client):
    label(client, DROP, "expected", note="promo")
    again = label(client, DROP, "expected", note="promo")

    assert again.status_code == 200
    assert again.json()["changed"] is False
    history = client.get(f"/api/v1/anomalies/{DROP}/feedback").json()["history"]
    assert len(history) == 1


def test_the_label_keeps_what_it_is_about_and_the_calling_service(client, engine):
    label(client, DROP, "true_issue")

    with engine.connect() as conn:
        row = conn.execute(sa.select(feedback_store.feedback)).mappings().one()

    assert (row["incident_type"], row["sku_id"], row["warehouse_id"]) == (
        "drop",
        "SKU-000001",
        "WH-BLR-01",
    )
    assert row["day"] == date(2026, 11, 18)
    assert row["service"] == "gateway-bff"


def test_an_anomaly_without_a_label(client):
    body = client.get(f"/api/v1/anomalies/{DROP}/feedback").json()

    assert body == {"anomaly_id": DROP, "current": None, "history": []}


@pytest.mark.parametrize(
    "anomaly_id",
    [
        "ANM-ffffffffffff-20261118",
        "ANM-aaaaaaaaaaa1-20261201",
        "ANM-aaaaaaaaaaa1-20261399",
        "INC-aaaaaaaaaaa1",
        "nonsense",
    ],
)
def test_an_unknown_anomaly_is_404(client, anomaly_id):
    assert label(client, anomaly_id, "true_issue").status_code == 404
    assert client.get(f"/api/v1/anomalies/{anomaly_id}/feedback").status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"label": "maybe", "labelled_by": "p"},
        {"label": "true_issue"},
        {"label": "true_issue", "labelled_by": "   "},
        {"label": "true_issue", "labelled_by": "p" * 129},
        {"label": "true_issue", "labelled_by": "p", "note": "n" * 1001},
        {"label": "true_issue", "labelled_by": "p", "note": "a\x00b"},
        {"label": "true_issue", "labelled_by": "p", "notes": "typo"},
    ],
)
def test_a_bad_body_is_422_and_nothing_is_saved(client, body):
    assert (
        client.post(f"/api/v1/anomalies/{DROP}/feedback", json=body).status_code == 422
    )
    assert client.get(f"/api/v1/anomalies/{DROP}/feedback").json()["history"] == []


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", f"/api/v1/anomalies/{DROP}/feedback"),
        ("get", f"/api/v1/anomalies/{DROP}/feedback"),
        ("get", "/api/v1/anomalies/feedback/summary"),
    ],
)
def test_the_feedback_routes_need_the_service_key(engine, method, path):
    app.dependency_overrides[query_routes.read_engine] = lambda: engine
    app.dependency_overrides[query_routes.write_engine] = lambda: engine

    try:
        kwargs = (
            {"json": {"label": "true_issue", "labelled_by": "p"}}
            if method == "post"
            else {}
        )
        response = getattr(TestClient(app), method)(path, **kwargs)
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401

    with engine.connect() as conn:
        assert conn.execute(sa.select(feedback_store.feedback)).first() is None


def test_only_the_feedback_services_may_label(client, monkeypatch):
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "authenticated": True,
        "service": "supplier-portal",
        "auth_type": "api_key",
    }

    assert label(client, DROP, "false_alarm").status_code == 403
    # It can still read.
    assert client.get(f"/api/v1/anomalies/{DROP}/feedback").json()["history"] == []

    monkeypatch.setenv(config.FEEDBACK_ALLOWED_SERVICES_ENV, "supplier-portal")
    assert label(client, DROP, "false_alarm").status_code == 201


def test_the_summary_counts_and_precision(client, tmp_path, monkeypatch):
    products = tmp_path / "products.csv"
    products.write_text(
        "sku_id,category,abc_class\nSKU-000001,Cleaning,A\nSKU-000002,Stationery,C\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(config.PRODUCT_CLASS_FILE_ENV, str(products))

    label(client, DROP, "true_issue")
    label(client, DROP_2, "false_alarm")
    # Changed: only the current label is counted.
    label(client, DROP_2, "expected")
    label(client, SPIKE, "false_alarm")
    label(client, SHIPMENT, "true_issue")

    body = client.get("/api/v1/anomalies/feedback/summary").json()

    assert body["class_column"] == "category"
    assert [
        (i["detector"], i["product_class"], i["counts"], i["total"], i["precision"])
        for i in body["items"]
    ] == [
        (
            "sales",
            "Cleaning",
            {"true_issue": 1, "expected": 1, "false_alarm": 0},
            2,
            0.5,
        ),
        (
            "sales",
            "Stationery",
            {"true_issue": 0, "expected": 0, "false_alarm": 1},
            1,
            0.0,
        ),
        (
            "shipment_delay",
            None,
            {"true_issue": 1, "expected": 0, "false_alarm": 0},
            1,
            1.0,
        ),
    ]
    one = client.get(
        "/api/v1/anomalies/feedback/summary?detector=sales&product_class=Stationery"
    ).json()
    assert [i["total"] for i in one["items"]] == [1]

    monkeypatch.setenv(config.PRODUCT_CLASS_COLUMN_ENV, "abc_class")
    by_abc = client.get("/api/v1/anomalies/feedback/summary?detector=sales").json()
    assert [i["product_class"] for i in by_abc["items"]] == ["A", "C"]


def test_the_summary_without_a_product_file(client):
    label(client, DROP, "true_issue")

    items = client.get("/api/v1/anomalies/feedback/summary").json()["items"]

    assert [(i["product_class"], i["total"]) for i in items] == [("unknown", 1)]


def test_an_unreadable_product_file_is_503(client, monkeypatch, tmp_path):
    monkeypatch.setenv(config.PRODUCT_CLASS_FILE_ENV, str(tmp_path / "missing.csv"))

    assert client.get("/api/v1/anomalies/feedback/summary").status_code == 503


def test_expected_can_be_left_out_of_precision():
    counts = {"true_issue": 1, "expected": 2, "false_alarm": 1}

    assert feedback_store.precision(counts, expected_counts_against=True) == 0.25
    assert feedback_store.precision(counts, expected_counts_against=False) == 0.5
    assert (
        feedback_store.precision(
            {"true_issue": 0, "expected": 2, "false_alarm": 0},
            expected_counts_against=False,
        )
        is None
    )


def test_the_class_file_is_read_again_when_it_changes(tmp_path):
    products = tmp_path / "p.csv"
    products.write_text("product_code,category\nP1,A\nP2,\n", encoding="utf-8")
    assert product_classes.load_classes(products, "category") == {"P1": "A"}

    products.write_text("product_code,category\nP1,Bee\n", encoding="utf-8")
    assert product_classes.load_classes(products, "category") == {"P1": "Bee"}

    with pytest.raises(ValueError):
        product_classes.load_classes(products, "xyz_class")


def test_a_database_problem_is_503_without_details(client):
    broken = sa.create_engine("sqlite:///:memory:")
    app.dependency_overrides[query_routes.write_engine] = lambda: broken

    response = label(client, DROP, "true_issue")

    assert response.status_code == 503
    assert "anomaly." not in response.text


def test_writes_never_use_the_read_only_url(monkeypatch):
    monkeypatch.setenv("ANOMALY_API_DATABASE_URL", "sqlite:///read_only.db")
    monkeypatch.setenv("ANOMALY_DATABASE_URL", "sqlite:///jobs.db")
    monkeypatch.delenv(config.FEEDBACK_DATABASE_ENV, raising=False)

    assert feedback_store.database_url() == "sqlite:///jobs.db"

    monkeypatch.setenv(config.FEEDBACK_DATABASE_ENV, "sqlite:///writer.db")
    assert feedback_store.database_url() == "sqlite:///writer.db"
