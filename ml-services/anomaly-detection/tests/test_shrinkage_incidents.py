"""Stock shrinkage in the incident pipeline (R16-K9). Synthetic data only."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app import app
from src import config, feedback_store, incident_queries, query_auth, query_routes
from src import sales_incident_store as store
from src import sales_incidents as inc
from src import stock_shrinkage as shrink
from src.sales_incident_events import incident_payload
from tests.test_sales_incidents import (
    Collect,
    sqlite_engine,
    validator,  # noqa: F401
)

SKU = "SKU-000001"
OTHER = "SKU-000002"
WH = "WH-BLR-01"
FIRST = date(2026, 3, 1)
NOW = datetime(2026, 4, 1, 3, 0, tzinfo=UTC)

# Small, explicit numbers so every test reads on its own.
SETTINGS = inc.IncidentSettings(max_gap_days=2, resolve_after_days=5, cooldown_days=5)


def iso(n):
    return (FIRST + timedelta(days=n)).isoformat()


def stock(days, losses, products=(SKU, OTHER), start=200, sold=2, wh=WH):
    """
    Daily snapshots for days 0..days-1 and what sold. losses = {(product, day):
    units that disappear on that day}. Every product sells `sold` a day and
    nothing is received, so a day with no loss is balanced exactly.
    """

    on_hand = {p: start for p in products}
    snapshots, sales = [], []

    for n in range(days):
        for p in products:
            if n > 0:
                on_hand[p] -= sold + losses.get((p, n), 0)
                sales.append(
                    {
                        "sale_date": iso(n),
                        "product_code": p,
                        "warehouse_code": wh,
                        "quantity_sold": str(sold),
                    }
                )

            snapshots.append(
                {
                    "snapshot_date": iso(n),
                    "product_code": p,
                    "warehouse_code": wh,
                    "quantity_on_hand": str(on_hand[p]),
                }
            )

    orders = pd.DataFrame(
        columns=[
            "product_code",
            "warehouse_code",
            "received_date",
            "quantity_ordered",
            "po_status",
        ]
    )

    return pd.DataFrame(snapshots).astype(str), pd.DataFrame(sales).astype(str), orders


# A 3-day shrinkage of SKU-000001 on days 4, 5 and 6 (medium, medium, high).
THREE_DAYS = {(SKU, 4): 30, (SKU, 5): 30, (SKU, 6): 60}


def upto(frame, column, day):
    return frame[frame[column] <= iso(day)].reset_index(drop=True)


def run_day(engine, inventory, sales, orders, today, publisher=None, **kwargs):
    """The run of one day: the files hold the data up to `today`; check the latest window."""

    publisher = publisher if publisher is not None else Collect()
    result = shrink.check_windows(
        upto(inventory, "snapshot_date", today),
        upto(sales, "sale_date", today),
        orders,
        kwargs.pop("windows", 1),
    )
    kwargs.setdefault("now", NOW)
    summary = inc.track(
        engine,
        shrink.incident_anomalies(result.flags),
        result.end,
        publisher=publisher,
        settings=kwargs.pop("settings", SETTINGS),
        family=inc.SHRINKAGE,
        **kwargs,
    )

    return summary, publisher


@pytest.fixture
def engine(tmp_path):
    eng = sqlite_engine(tmp_path)

    yield eng

    eng.dispose()


def incidents_in(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(store.incidents).order_by(store.incidents.c.first_seen)
        ).mappings()

        return [dict(r) for r in rows]


def days_in(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(store.incident_days).order_by(store.incident_days.c.day)
        ).mappings()

        return [dict(r) for r in rows]


def states(publisher):
    return [e["payload"]["state"] for e in publisher.events]


# ---------------------------------------------------------------------
# flags become anomaly days
# ---------------------------------------------------------------------


def test_flagged_windows_become_anomaly_days_dated_the_end_snapshot():
    inventory, sales, orders = stock(10, THREE_DAYS)
    result = shrink.check_windows(inventory, sales, orders, 9)
    days = shrink.incident_anomalies(result.flags).sort_values("date")

    assert list(days["product"]) == [SKU, SKU, SKU]
    assert list(days["date"].dt.date) == [FIRST + timedelta(days=n) for n in (4, 5, 6)]
    assert list(days["severity"]) == ["medium", "medium", "high"]
    assert list(days["gap"]) == [30, 30, 60]
    assert list(days["expected"] - days["actual"]) == [30, 30, 60]


def test_only_the_latest_window_is_checked_by_default():
    inventory, sales, orders = stock(10, THREE_DAYS)
    latest = shrink.check_windows(inventory, sales, orders)

    assert (latest.start, latest.end) == (pd.Timestamp(iso(8)), pd.Timestamp(iso(9)))
    assert latest.flags.empty
    assert shrink.snapshot_windows(inventory, 3)[0][0] == pd.Timestamp(iso(6))

    with pytest.raises(ValueError, match="at least 1"):
        shrink.snapshot_windows(inventory, 0)

    with pytest.raises(ValueError, match="two snapshot dates"):
        shrink.snapshot_windows(inventory[inventory["snapshot_date"] == iso(0)])


def test_the_merged_result_adds_the_counts_and_keeps_every_flag():
    inventory, sales, orders = stock(10, THREE_DAYS)
    merged = shrink.check_windows(inventory, sales, orders, 9)

    assert (merged.start, merged.end) == (pd.Timestamp(iso(0)), pd.Timestamp(iso(9)))
    assert merged.checked == 9 * 2
    assert len(merged.flags) == 3


def test_a_window_only_uses_the_data_up_to_its_end_date():
    inventory, sales, orders = stock(10, THREE_DAYS)
    short = shrink.check(
        upto(inventory, "snapshot_date", 6),
        upto(sales, "sale_date", 6),
        orders,
        iso(5),
        iso(6),
    )
    full = shrink.check(inventory, sales, orders, iso(5), iso(6))

    pd.testing.assert_frame_equal(short.flags, full.flags)


# ---------------------------------------------------------------------
# lifecycle: open, update, resolve; cooldown; re-run
# ---------------------------------------------------------------------


def test_a_three_day_shrinkage_is_one_incident_that_opens_updates_and_resolves(engine):
    inventory, sales, orders = stock(16, THREE_DAYS)
    out = Collect()

    for today in range(3, 16):
        run_day(engine, inventory, sales, orders, today, publisher=out)

    assert states(out) == ["open", "updated", "updated", "resolved"]

    (incident,) = incidents_in(engine)

    assert incident["type"] == "shrinkage"
    assert (incident["sku_id"], incident["warehouse_id"]) == (SKU, WH)
    assert incident["anomaly_count"] == 3
    assert incident["severity"] == "high"
    assert incident["first_seen"] == FIRST + timedelta(days=4)
    assert incident["last_seen"] == FIRST + timedelta(days=6)
    assert incident["state"] == "resolved"
    # The incident says what its latest day said.
    assert (
        incident["gap"],
        incident["expected_on_hand"],
        incident["actual_on_hand"],
    ) == (60, 128, 68)
    assert incident["gap_pct"] == pytest.approx(60 / 128, abs=1e-4)

    # Every day keeps its own numbers.
    assert [d["gap"] for d in days_in(engine)] == [30, 30, 60]


def test_the_events_carry_the_numbers_of_the_latest_day(engine):
    inventory, sales, orders = stock(10, THREE_DAYS)
    out = Collect()

    for today in range(3, 10):
        run_day(engine, inventory, sales, orders, today, publisher=out)

    first, second, third = (e["payload"] for e in out.events[:3])

    assert (first["state"], first["gap"], first["anomaly_count"]) == ("open", 30, 1)
    assert (second["state"], second["gap"], second["anomaly_count"]) == (
        "updated",
        30,
        2,
    )
    assert (third["gap"], third["severity"], third["anomaly_count"]) == (60, "high", 3)
    assert {"gap", "gap_pct", "expected_on_hand", "actual_on_hand"} <= set(third)
    assert all(e["payload"]["type"] == "shrinkage" for e in out.events)


def test_a_backfill_of_all_windows_gives_the_same_incident_as_day_by_day(
    engine, tmp_path
):
    inventory, sales, orders = stock(16, THREE_DAYS)
    daily = Collect()

    for today in range(3, 16):
        run_day(engine, inventory, sales, orders, today, publisher=daily)

    (tmp_path / "second").mkdir()
    other = sqlite_engine(tmp_path / "second")
    backfill = Collect()
    run_day(other, inventory, sales, orders, 15, publisher=backfill, windows=15)

    (a,), (b,) = incidents_in(engine), incidents_in(other)

    assert a["incident_id"] == b["incident_id"]
    assert (a["anomaly_count"], a["first_seen"], a["last_seen"], a["state"]) == (
        b["anomaly_count"],
        b["first_seen"],
        b["last_seen"],
        b["state"],
    )
    # A run that covers the days sends the net change once, as resolved.
    assert states(backfill) == ["resolved"]
    other.dispose()


def test_a_rerun_of_the_same_window_changes_nothing_and_sends_nothing(engine):
    inventory, sales, orders = stock(10, THREE_DAYS)
    out = Collect()

    for today in range(3, 10):
        run_day(engine, inventory, sales, orders, today, publisher=out)

    before = (incidents_in(engine), days_in(engine), list(out.events))

    for _ in range(2):
        summary, _again = run_day(engine, inventory, sales, orders, 9, publisher=out)

        assert summary["opened"] == summary["updated"] == 0
        assert summary["events_created"] == summary["events_sent"] == 0

    # The same window of an earlier day, and a longer window over old days.
    run_day(engine, inventory, sales, orders, 7, publisher=out)
    run_day(engine, inventory, sales, orders, 9, publisher=out, windows=9)

    assert (incidents_in(engine), days_in(engine), list(out.events)) == before
    assert len({e["event_id"] for e in out.events}) == len(out.events)


def test_a_failed_delivery_is_sent_again_with_the_same_event_id(engine):
    inventory, sales, orders = stock(10, THREE_DAYS)

    class Broken:
        def publish(self, event):
            raise RuntimeError("broker down")

    with pytest.raises(RuntimeError):
        run_day(engine, inventory, sales, orders, 4, publisher=Broken())

    with engine.connect() as conn:
        (pending,) = store.pending_events(conn)

    ok = Collect()
    run_day(engine, inventory, sales, orders, 4, publisher=ok)

    assert [e["event_id"] for e in ok.events] == [pending["event_id"]]


@pytest.mark.parametrize(
    ("cooldown", "expected"),
    [(8, ["open", "resolved"]), (0, ["open", "resolved", "open", "resolved"])],
)
def test_the_cooldown_comes_from_config(engine, monkeypatch, cooldown, expected):
    # A second, smaller loss 5 days after the first incident resolved.
    inventory, sales, orders = stock(20, {(SKU, 4): 30, (SKU, 14): 20})
    monkeypatch.setattr(config, "SHRINKAGE_INCIDENT_MAX_GAP_DAYS", 2)
    monkeypatch.setattr(config, "SHRINKAGE_INCIDENT_RESOLVE_AFTER_DAYS", 5)
    monkeypatch.setattr(config, "SHRINKAGE_INCIDENT_COOLDOWN_DAYS", cooldown)
    out = Collect()

    for today in range(3, 20):
        run_day(
            engine,
            inventory,
            sales,
            orders,
            today,
            publisher=out,
            settings=inc.shrinkage_settings(),
        )

    assert states(out) == expected


def test_the_settings_are_the_shrinkage_numbers_of_the_config():
    settings = inc.shrinkage_settings()

    assert settings.max_gap_days == config.SHRINKAGE_INCIDENT_MAX_GAP_DAYS
    assert settings.resolve_after_days == config.SHRINKAGE_INCIDENT_RESOLVE_AFTER_DAYS
    assert settings.cooldown_days == config.SHRINKAGE_INCIDENT_COOLDOWN_DAYS


def test_two_products_are_two_incidents_and_shrinkage_never_resolves_sales_ones(engine):
    losses = {(SKU, 4): 30, (OTHER, 5): 30}
    inventory, sales, orders = stock(8, losses)
    out = Collect()

    # A sales incident that a shrinkage run must leave alone.
    inc.track(
        engine,
        pd.DataFrame(
            [
                {
                    "product": SKU,
                    "warehouse": WH,
                    "direction": "drop",
                    "date": pd.Timestamp(iso(1)),
                    "severity": "low",
                }
            ]
        ),
        pd.Timestamp(iso(1)),
        settings=SETTINGS,
        now=NOW,
    )

    for today in range(3, 8):
        run_day(engine, inventory, sales, orders, today, publisher=out)

    kinds = {(i["sku_id"], i["type"]) for i in incidents_in(engine)}

    assert kinds == {(SKU, "drop"), (SKU, "shrinkage"), (OTHER, "shrinkage")}
    assert [i["state"] for i in incidents_in(engine) if i["type"] == "drop"] == ["open"]


def test_the_ids_are_stable_and_do_not_clash_with_sales_incidents():
    from src.sales_incident_events import make_incident_id

    a = make_incident_id(SKU, WH, "shrinkage", FIRST)

    assert a == make_incident_id(SKU, WH, "shrinkage", FIRST)
    assert a != make_incident_id(SKU, WH, "drop", FIRST)
    assert a != make_incident_id(SKU, WH, "shrinkage", FIRST + timedelta(days=1))


def test_a_dry_run_changes_nothing_and_sends_nothing(engine):
    inventory, sales, orders = stock(10, THREE_DAYS)
    summary, out = run_day(engine, inventory, sales, orders, 4, dry_run=True)

    assert summary["opened"] == 1 and summary["events_created"] == 1
    assert out.events == [] and incidents_in(engine) == []


# ---------------------------------------------------------------------
# canonical ids and bad numbers
# ---------------------------------------------------------------------


def flags(**override):
    row = {
        "product": SKU,
        "warehouse": WH,
        "date": pd.Timestamp(iso(4)),
        "severity": "medium",
        "gap": 30,
        "gap_pct": 0.1765,
        "expected": 170,
        "actual": 140,
    }

    return pd.DataFrame([{**row, **override}])


@pytest.mark.parametrize(
    "bad",
    [
        {"product": "sku-1"},
        {"product": "P-1"},
        {"warehouse": "Bangalore"},
        {"warehouse": "WH-BLR-1"},
        {"gap": None},
        {"gap": 2.5},
        {"gap": -3},
        {"gap_pct": 1.5},
        {"gap_pct": float("nan")},
        {"expected": "many"},
        {"severity": "urgent"},
    ],
)
def test_a_row_that_cannot_be_an_incident_is_skipped_and_counted(engine, bad):
    good = flags(product=OTHER)
    both = pd.concat([flags(**bad), good], ignore_index=True)
    summary = inc.track(
        engine,
        both,
        pd.Timestamp(iso(4)),
        settings=SETTINGS,
        now=NOW,
        family=inc.SHRINKAGE,
    )

    assert summary["skipped_ids"] == 1
    assert summary["opened"] == 1
    assert [i["sku_id"] for i in incidents_in(engine)] == [OTHER]


def test_only_canonical_ids_reach_the_events(engine):
    inventory, sales, orders = stock(
        8, {(SKU, 4): 30, ("P-9", 4): 30}, products=(SKU, "P-9")
    )
    _, out = run_day(engine, inventory, sales, orders, 4)

    assert [e["payload"]["sku_id"] for e in out.events] == [SKU]


# ---------------------------------------------------------------------
# the event contract
# ---------------------------------------------------------------------


def test_every_shrinkage_event_validates_against_the_contract(engine, validator):  # noqa: F811
    inventory, sales, orders = stock(16, THREE_DAYS)
    out = Collect()

    for today in range(3, 16):
        run_day(engine, inventory, sales, orders, today, publisher=out)

    assert len(out.events) == 4

    for event in out.events:
        assert list(validator.iter_errors(event)) == []


def test_the_contract_example_for_shrinkage_is_valid_and_the_old_example_still_is(
    validator,  # noqa: F811
):
    events = Path(__file__).resolve().parents[3] / "contracts" / "events"
    schema = json.loads(
        (events / "anomaly.incident.v1.json").read_text(encoding="utf-8")
    )
    shrinkage = [e for e in schema["examples"] if e["payload"]["type"] == "shrinkage"]

    assert len(shrinkage) == 1

    for example in [
        *schema["examples"],
        json.loads(
            (events / "examples" / "anomaly.incident.v1.json").read_text(
                encoding="utf-8"
            )
        ),
    ]:
        assert list(validator.iter_errors(example)) == []


def test_the_new_fields_are_optional_and_checked(validator):  # noqa: F811
    from src.sales_incident_events import build_incident_event

    base = {
        "incident_id": "INC-6e03a95b7d18",
        "sku_id": SKU,
        "warehouse_id": WH,
        "type": "shrinkage",
        "state": "open",
        "severity": "low",
        "first_seen": "2026-03-05",
        "last_seen": "2026-03-05",
        "anomaly_count": 1,
    }

    def event(**extra):
        return build_incident_event(
            {**base, **extra}, event_id="0e6b1c4d-7a52-4f38-9d1b-2c8f5a3e6b90"
        )

    assert list(validator.iter_errors(event())) == []
    assert (
        list(
            validator.iter_errors(
                event(gap=10, gap_pct=0.06, expected_on_hand=160, actual_on_hand=150)
            )
        )
        == []
    )
    assert list(validator.iter_errors(event(gap=-1)))
    assert list(validator.iter_errors(event(gap_pct=1.2)))
    assert list(validator.iter_errors(event(gap="ten")))
    # A shrinkage incident still needs its SKU and warehouse.
    broken = event()
    del broken["payload"]["sku_id"]
    assert list(validator.iter_errors(broken))


@pytest.mark.parametrize(
    "change",
    [
        {"gap": None},
        {"gap": -1},
        {"gap": True},
        {"gap_pct": 2},
        {"gap_pct": "x"},
        {"expected_on_hand": 1.5},
        {"actual_on_hand": None},
        {"incident_type": "drop"},
    ],
)
def test_the_payload_builder_rejects_bad_shrinkage_numbers(change):
    values = {
        "incident_id": "INC-6e03a95b7d18",
        "sku_id": SKU,
        "warehouse_id": WH,
        "incident_type": "shrinkage",
        "state": "open",
        "severity": "low",
        "first_seen": "2026-03-05",
        "last_seen": "2026-03-05",
        "anomaly_count": 1,
        "gap": 10,
        "gap_pct": 0.06,
        "expected_on_hand": 160,
        "actual_on_hand": 150,
    }
    values.update(change)

    with pytest.raises(ValueError):
        incident_payload(**values)


def test_a_sales_payload_is_exactly_as_before():
    payload = incident_payload(
        incident_id="INC-3fa91c07d2b4",
        sku_id=SKU,
        warehouse_id=WH,
        incident_type="drop",
        state="open",
        severity="low",
        first_seen="2026-03-05",
        last_seen="2026-03-05",
        anomaly_count=1,
    )

    assert set(payload) == {
        "incident_id",
        "sku_id",
        "warehouse_id",
        "type",
        "state",
        "severity",
        "first_seen",
        "last_seen",
        "anomaly_count",
    }


# ---------------------------------------------------------------------
# the query API
# ---------------------------------------------------------------------


@pytest.fixture
def client(engine):
    app.dependency_overrides[query_routes.read_engine] = lambda: engine
    app.dependency_overrides[query_routes.write_engine] = lambda: engine
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "authenticated": True,
        "service": "gateway-bff",
        "auth_type": "api_key",
    }

    yield TestClient(app)

    app.dependency_overrides.clear()


@pytest.fixture
def filled(engine):
    """One shrinkage incident (3 days, resolved) and one sales incident."""

    inventory, sales, orders = stock(16, THREE_DAYS)

    for today in range(3, 16):
        run_day(engine, inventory, sales, orders, today)

    inc.track(
        engine,
        pd.DataFrame(
            [
                {
                    "product": OTHER,
                    "warehouse": WH,
                    "direction": "spike",
                    "date": pd.Timestamp(iso(10)),
                    "severity": "high",
                }
            ]
        ),
        pd.Timestamp(iso(10)),
        settings=SETTINGS,
        now=NOW,
    )


def test_the_incident_filter_by_type_returns_the_shrinkage_incident(client, filled):
    body = client.get("/api/v1/incidents", params={"type": "shrinkage"}).json()

    assert body["total"] == 1
    (item,) = body["items"]

    assert item["type"] == "shrinkage" and item["state"] == "resolved"
    assert (item["sku_id"], item["warehouse_id"], item["scope"]) == (SKU, WH, None)
    assert (item["gap"], item["expected_on_hand"], item["actual_on_hand"]) == (
        60,
        128,
        68,
    )
    assert item["gap_pct"] == pytest.approx(0.4688, abs=1e-4)
    assert item["anomaly_count"] == 3

    everything = client.get("/api/v1/incidents").json()
    assert everything["total"] == 2
    sales_item = next(i for i in everything["items"] if i["type"] == "spike")
    assert sales_item["gap"] is None and sales_item["actual_on_hand"] is None


def test_the_anomalies_list_returns_the_shrinkage_days_with_their_numbers(
    client, filled
):
    body = client.get("/api/v1/anomalies", params={"type": "shrinkage"}).json()

    assert body["total"] == 3
    assert [i["day"] for i in body["items"]] == [iso(6), iso(5), iso(4)]
    assert [i["gap"] for i in body["items"]] == [60, 30, 30]
    assert [i["severity"] for i in body["items"]] == ["high", "medium", "medium"]
    assert all(i["type"] == "shrinkage" and i["sku_id"] == SKU for i in body["items"])

    assert client.get("/api/v1/anomalies").json()["total"] == 4
    assert (
        client.get(
            "/api/v1/anomalies", params={"type": "shrinkage", "sku_id": OTHER}
        ).json()["total"]
        == 0
    )


def test_one_incident_comes_with_its_days_and_numbers(client, filled):
    (item,) = client.get("/api/v1/incidents", params={"type": "shrinkage"}).json()[
        "items"
    ]
    detail = client.get(f"/api/v1/incidents/{item['incident_id']}").json()

    assert [d["gap"] for d in detail["anomalies"]] == [60, 30, 30]
    assert detail["anomalies"][0]["expected_on_hand"] == 128


def test_an_unknown_type_is_still_a_422(client, filled):
    assert client.get("/api/v1/incidents", params={"type": "theft"}).status_code == 422


def test_a_planner_can_label_a_shrinkage_anomaly(client, filled):
    (first, *_) = client.get("/api/v1/anomalies", params={"type": "shrinkage"}).json()[
        "items"
    ]
    done = client.post(
        f"/api/v1/anomalies/{first['anomaly_id']}/feedback",
        json={"label": "true_issue", "labelled_by": "planner-1"},
    )

    assert done.status_code in (200, 201), done.text

    summary = client.get("/api/v1/anomalies/feedback/summary").json()
    detectors = {row["detector"] for row in summary["items"]}

    assert "shrinkage" in detectors
    assert "shrinkage" in feedback_store.DETECTORS
    assert (
        client.get(
            "/api/v1/anomalies/feedback/summary", params={"detector": "shrinkage"}
        ).status_code
        == 200
    )


def test_the_read_module_lists_shrinkage_as_a_type():
    assert "shrinkage" in incident_queries.TYPES


# ---------------------------------------------------------------------
# the command line
# ---------------------------------------------------------------------


def write_files(tmp_path, days=10, losses=None):
    inventory, sales, orders = stock(days, THREE_DAYS if losses is None else losses)
    sales = sales.rename(columns={})
    orders = pd.DataFrame(
        [
            {
                "product_code": SKU,
                "warehouse_code": WH,
                "received_date": iso(0),
                "quantity_ordered": "0",
                "po_status": "open",
            }
        ]
    )
    paths = []

    for name, frame in (
        ("inventory.csv", inventory),
        ("sales.csv", sales),
        ("orders.csv", orders),
    ):
        frame.to_csv(tmp_path / name, index=False)
        paths.append(str(tmp_path / name))

    return paths


def cli(tmp_path, engine, monkeypatch, *extra):
    inventory, sales, orders = write_files(tmp_path)
    monkeypatch.setattr(store, "make_engine", lambda url=None: engine)

    return shrink.main(
        [
            "--inventory",
            inventory,
            "--sales",
            sales,
            "--purchase-orders",
            orders,
            "--out",
            str(tmp_path / "flags.csv"),
            *extra,
        ]
    )


def lines(path):
    return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]


def test_the_cli_without_incidents_is_as_before(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    inventory, sales, orders = write_files(tmp_path)

    assert (
        shrink.main(
            [
                "--inventory",
                inventory,
                "--sales",
                sales,
                "--purchase-orders",
                orders,
                "--out",
                str(tmp_path / "flags.csv"),
            ]
        )
        == 0
    )
    assert "incidents:" not in capsys.readouterr().out
    assert pd.read_csv(tmp_path / "flags.csv").empty


def test_the_cli_writes_incident_events_and_a_second_run_sends_nothing(
    tmp_path, engine, monkeypatch, capsys
):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    log = tmp_path / "events.jsonl"
    args = (
        "--incidents",
        "--windows",
        "9",
        "--no-kafka",
        "--incident-events-log",
        str(log),
        "--last-days",
        "30",
    )

    assert cli(tmp_path, engine, monkeypatch, *args) == 0
    first = lines(log)
    out = capsys.readouterr().out

    assert [e["payload"]["state"] for e in first] == [
        "open"
    ]  # backfill: one net event, three days
    assert first[0]["payload"]["type"] == "shrinkage"
    assert "incidents: 1 opened" in out

    assert cli(tmp_path, engine, monkeypatch, *args) == 0
    assert lines(log) == first
    assert "0 opened, 0 updated" in capsys.readouterr().out


def test_the_cli_needs_a_window_or_publish_all_on_the_first_incident_run(
    tmp_path, engine, monkeypatch, capsys
):
    with pytest.raises(SystemExit):
        cli(
            tmp_path,
            engine,
            monkeypatch,
            "--incidents",
            "--no-kafka",
            "--incident-events-log",
            str(tmp_path / "e.jsonl"),
        )

    assert "--last-days" in capsys.readouterr().err


@pytest.mark.parametrize(
    "extra",
    [
        ("--last-days", "5"),
        ("--publish-all",),
        ("--incidents", "--last-days", "0"),
        ("--incidents", "--last-days", "5", "--publish-all"),
        ("--windows", "0"),
        ("--windows", "2", "--start", "2026-03-01", "--end", "2026-03-02"),
        ("--incidents", "--no-kafka"),
    ],
)
def test_the_cli_refuses_wrong_flag_combinations(tmp_path, engine, monkeypatch, extra):
    with pytest.raises(SystemExit):
        cli(tmp_path, engine, monkeypatch, *extra)


def test_the_cli_dry_run_changes_nothing(tmp_path, engine, monkeypatch, capsys):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)

    assert (
        cli(tmp_path, engine, monkeypatch, "--incidents", "--dry-run", "--windows", "9")
        == 0
    )
    assert incidents_in(engine) == []
    assert "would send" in capsys.readouterr().out


def test_a_failed_incident_run_gives_exit_code_1_and_keeps_the_flags_file(
    tmp_path, engine, monkeypatch, capsys
):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)

    def broken(*args, **kwargs):
        raise sa.exc.OperationalError("x", {}, Exception("down"))

    monkeypatch.setattr(shrink, "track_incidents", broken)
    code = cli(
        tmp_path,
        engine,
        monkeypatch,
        "--incidents",
        "--windows",
        "9",
        "--no-kafka",
        "--incident-events-log",
        str(tmp_path / "e.jsonl"),
        "--last-days",
        "30",
    )

    assert code == 1
    assert "incidents: FAILED (OperationalError)" in capsys.readouterr().out
    assert (tmp_path / "flags.csv").exists()


def test_mlflow_gets_the_incident_counts(monkeypatch):
    logged = {}
    monkeypatch.setattr(shrink, "safe_log_run", lambda name, **kw: logged.update(kw))
    inventory, sales, orders = stock(10, THREE_DAYS)
    result = shrink.check_windows(inventory, sales, orders, 9)
    tracking = {
        "opened": 1,
        "updated": 2,
        "resolved": 0,
        "suppressed_by_cooldown": 0,
        "skipped_ids": 0,
        "events_sent": 3,
    }
    shrink.log_to_mlflow(result, {"inventory": "i.csv"}, tracking)

    assert (
        logged["metrics"]["incidents_opened"] == 1
        and logged["metrics"]["incident_events_sent"] == 3
    )
    shrink.log_to_mlflow(result, {"inventory": "i.csv"})
    assert "incidents_opened" not in logged["metrics"]
