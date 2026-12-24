"""Tests for sales anomaly incidents: grouping, cooldown and lifecycle (R16-K3)."""

import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy as sa
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from src import sales_anomaly_batch as batch
from src import sales_incident_store as store
from src import sales_incidents as inc
from src.sales_anomaly_batch import PublishedLedger, run
from src.sales_incident_events import (
    INCIDENT_ID_PATTERN,
    build_incident_event,
    incident_payload,
    make_incident_id,
)
from src.sales_incidents import IncidentSettings, track

SKU = "SKU-000001"
WH = "WH-BLR-01"
START = date(2026, 3, 1)

# Small, explicit numbers so every test reads on its own.
SETTINGS = IncidentSettings(max_gap_days=2, resolve_after_days=5, cooldown_days=5)


def day(n):
    """The n-th day after START (day(0) is START)."""

    return START + timedelta(days=n)


def anomalies(*items, sku=SKU, wh=WH, kind="drop"):
    """items: a day number, or (day number, severity), or a dict of overrides."""

    rows = []

    for item in items:
        if isinstance(item, int):
            item = (item, "medium")

        number, severity = item[0], item[1]
        rows.append(
            {
                "product": sku,
                "warehouse": wh,
                "direction": kind,
                "date": pd.Timestamp(day(number)),
                "severity": severity,
            }
        )

    return pd.DataFrame(
        rows, columns=["product", "warehouse", "direction", "date", "severity"]
    )


NOTHING = anomalies()


class Collect:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


class Broken:
    def publish(self, event):
        raise RuntimeError("broker down")


def sqlite_engine(folder):
    """
    The incident tables on SQLite files in folder: the `anomaly` schema is an
    attached database, so the same table definitions work as on Postgres.
    """

    eng = sa.create_engine(f"sqlite:///{folder / 'main.db'}")
    schema_file = folder / "anomaly.db"

    @sa.event.listens_for(eng, "connect")
    def attach(dbapi_connection, record):
        dbapi_connection.execute(f"ATTACH DATABASE '{schema_file}' AS anomaly")

    store.metadata.create_all(eng)

    return eng


@pytest.fixture
def engine(tmp_path):

    eng = sqlite_engine(tmp_path)

    yield eng

    eng.dispose()


def go(engine, items, as_of_day, publisher=None, **kwargs):
    """One run over the given anomaly days with data up to as_of_day."""

    publisher = publisher if publisher is not None else Collect()
    kwargs.setdefault("settings", SETTINGS)
    summary = track(
        engine,
        items,
        pd.Timestamp(day(as_of_day)),
        publisher=publisher,
        now=datetime(2026, 4, 1, 3, 0, tzinfo=UTC),
        **kwargs,
    )

    return summary, publisher


def incidents_in(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(store.incidents).order_by(store.incidents.c.first_seen)
        ).mappings()

        return [dict(row) for row in rows]


def days_in(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(store.incident_days).order_by(store.incident_days.c.day)
        ).mappings()

        return [(row["incident_id"], row["day"]) for row in rows]


def states(publisher):
    return [e["payload"]["state"] for e in publisher.events]


# ---------------------------------------------------------------------
# grouping
# ---------------------------------------------------------------------


def test_five_consecutive_days_are_one_incident(engine):

    summary, out = go(engine, anomalies(10, 11, 12, 13, 14), 14)

    (incident,) = incidents_in(engine)

    assert incident["first_seen"] == day(10)
    assert incident["last_seen"] == day(14)
    assert incident["anomaly_count"] == 5
    assert incident["state"] == "updated"
    assert summary["opened"] == 1
    assert len(days_in(engine)) == 5
    # One alert for the whole problem, not five.
    assert len(out.events) == 1


def test_a_gap_longer_than_the_limit_starts_a_second_incident(engine):

    # N = 2: day 11 and day 14 are three days apart, so they are two incidents.
    # The first is quiet but not resolved yet (M = 5), so no cooldown applies.
    summary, _ = go(engine, anomalies(10, 11, 14), 14)

    first, second = incidents_in(engine)

    assert (first["first_seen"], first["last_seen"]) == (day(10), day(11))
    assert (second["first_seen"], second["last_seen"]) == (day(14), day(14))
    assert first["incident_id"] != second["incident_id"]
    assert summary["opened"] == 2
    assert summary["suppressed_by_cooldown"] == 0


def test_a_gap_longer_than_the_limit_and_the_cooldown_is_two_incidents(engine):

    # Resolved on day 16 (last day 11 + M 5); the cooldown (K = 5) is over on 21.
    go(engine, anomalies(10, 11, 22), 22)

    first, second = incidents_in(engine)

    assert first["state"] == "resolved"
    assert second["first_seen"] == day(22)


def test_a_gap_of_exactly_the_limit_still_joins(engine):

    go(engine, anomalies(10, 12), 12)

    (incident,) = incidents_in(engine)

    assert incident["anomaly_count"] == 2


def test_spike_and_drop_of_the_same_product_are_separate_incidents(engine):

    both = pd.concat(
        [anomalies(10, 11, kind="drop"), anomalies(10, 11, kind="spike")],
        ignore_index=True,
    )

    go(engine, both, 11)

    assert {i["type"] for i in incidents_in(engine)} == {"drop", "spike"}


def test_other_products_and_warehouses_are_separate_incidents(engine):

    both = pd.concat(
        [
            anomalies(10, 11),
            anomalies(10, 11, sku="SKU-000002"),
            anomalies(10, 11, wh="WH-BOM-01"),
        ],
        ignore_index=True,
    )

    go(engine, both, 11)

    assert len(incidents_in(engine)) == 3


def test_the_severity_is_the_highest_of_the_days_and_never_goes_down(engine):

    go(engine, anomalies((10, "low"), (11, "high"), (12, "medium")), 12)

    (incident,) = incidents_in(engine)

    assert incident["severity"] == "high"


# ---------------------------------------------------------------------
# lifecycle
# ---------------------------------------------------------------------


def test_the_lifecycle_day_by_day_is_open_updated_updated_resolved(engine):

    out = Collect()
    items = anomalies(10, 11, 12)

    for today in range(10, 18):
        known = items[items["date"] <= pd.Timestamp(day(today))]
        go(engine, known, today, publisher=out)

    assert states(out) == ["open", "updated", "updated", "resolved"]
    assert [e["payload"]["anomaly_count"] for e in out.events] == [1, 2, 3, 3]
    # The last day of a resolved incident is the last anomaly day.
    assert out.events[-1]["payload"]["last_seen"] == day(12).isoformat()


def test_a_rise_in_severity_is_an_update(engine):

    out = Collect()
    go(engine, anomalies((10, "low")), 10, publisher=out)
    go(engine, anomalies((10, "low"), (11, "high")), 11, publisher=out)

    assert states(out) == ["open", "updated"]
    assert out.events[-1]["payload"]["severity"] == "high"


def test_an_incident_resolves_after_m_quiet_days(engine):

    # M = 5: the last anomaly day is 12.
    go(engine, anomalies(10, 11, 12), 16)
    assert incidents_in(engine)[0]["state"] != "resolved"

    summary, out = go(engine, anomalies(10, 11, 12), 17)

    (incident,) = incidents_in(engine)

    assert incident["state"] == "resolved"
    assert incident["resolved_on"] == day(17)
    assert summary["resolved"] == 1
    assert states(out) == ["resolved"]


def test_an_incident_with_no_anomaly_in_the_run_still_resolves(engine):

    go(engine, anomalies(10, 11), 11)
    summary, out = go(engine, NOTHING, 20)

    assert incidents_in(engine)[0]["state"] == "resolved"
    assert summary["resolved"] == 1
    assert states(out) == ["resolved"]


def test_a_day_inside_the_gap_extends_the_incident_and_postpones_resolving(engine):

    go(engine, anomalies(10, 12), 14)

    (incident,) = incidents_in(engine)

    assert incident["state"] == "updated"
    assert incident["last_seen"] == day(12)


# ---------------------------------------------------------------------
# cooldown
# ---------------------------------------------------------------------


def test_cooldown_blocks_a_low_severity_reopen(engine):

    # Resolved on day 17 (last day 12 + M 5); the cooldown (K = 5) runs to day 21.
    summary, _ = go(engine, anomalies(10, 11, 12, (18, "medium")), 18)

    (incident,) = incidents_in(engine)

    assert incident["last_seen"] == day(12)
    assert incident["state"] == "resolved"
    assert summary["suppressed_by_cooldown"] == 1


def test_cooldown_does_not_block_a_high_severity_anomaly(engine):

    go(engine, anomalies(10, 11, 12, (18, "high")), 18)

    first, second = incidents_in(engine)

    assert first["state"] == "resolved"
    assert second["first_seen"] == day(18)
    assert second["severity"] == "high"


def test_a_new_incident_opens_once_the_cooldown_is_over(engine):

    summary, _ = go(engine, anomalies(10, 11, 12, (22, "low")), 22)

    _first, second = incidents_in(engine)

    assert second["first_seen"] == day(22)
    assert summary["suppressed_by_cooldown"] == 0


def test_cooldown_only_applies_to_the_same_key(engine):

    other = anomalies((18, "low"), sku="SKU-000002")

    go(engine, pd.concat([anomalies(10, 11, 12), other], ignore_index=True), 18)

    assert len(incidents_in(engine)) == 2


def test_a_suppressed_day_is_suppressed_again_on_a_rerun(engine):

    items = anomalies(10, 11, 12, (18, "medium"))

    go(engine, items, 18)
    go(engine, items, 18)

    assert len(incidents_in(engine)) == 1


# ---------------------------------------------------------------------
# events and idempotency
# ---------------------------------------------------------------------


def test_a_rerun_publishes_nothing_new_and_changes_nothing(engine):

    items = anomalies(10, 11, 12, 13)
    _, first = go(engine, items, 13)
    before = (incidents_in(engine), days_in(engine))

    summary, second = go(engine, items, 13)

    assert len(first.events) == 1
    assert second.events == []
    assert (incidents_in(engine), days_in(engine)) == before
    assert summary["opened"] == 0
    assert summary["updated"] == 0
    assert summary["events_created"] == 0


def test_a_rerun_after_resolving_publishes_nothing_new(engine):

    items = anomalies(10, 11, 12)
    go(engine, items, 20)
    summary, again = go(engine, items, 20)

    assert again.events == []
    assert summary["resolved"] == 0


def test_a_longer_file_with_the_old_days_publishes_nothing_for_them(engine):

    out = Collect()
    go(engine, anomalies(10, 11, 12), 12, publisher=out)
    sent = len(out.events)

    # Next day's file still holds the old anomaly days.
    summary, _ = go(engine, anomalies(10, 11, 12), 13, publisher=out)

    assert len(out.events) == sent
    assert summary["ignored_days"] == 3


def test_an_old_day_that_was_not_an_anomaly_before_is_not_added(engine):

    go(engine, anomalies(10, 12), 12)
    summary, out = go(engine, anomalies(10, 11, 12), 12)

    (incident,) = incidents_in(engine)

    assert incident["anomaly_count"] == 2
    assert out.events == []
    assert summary["ignored_days"] >= 1


def test_the_first_event_of_a_backfilled_incident_says_open(engine):

    _, out = go(engine, anomalies(10, 11, 12), 12)

    assert states(out) == ["open"]
    assert out.events[0]["payload"]["anomaly_count"] == 3


def test_an_incident_that_is_already_over_is_announced_as_resolved(engine):

    _, out = go(engine, anomalies(10, 11), 30)

    assert states(out) == ["resolved"]


def test_a_failed_delivery_is_sent_again_with_the_same_event_id(engine):

    items = anomalies(10, 11)

    with pytest.raises(RuntimeError, match="broker down"):
        go(engine, items, 11, publisher=Broken())

    with engine.connect() as conn:
        (pending,) = store.pending_events(conn)

    summary, out = go(engine, items, 11)

    assert [e["event_id"] for e in out.events] == [pending["event_id"]]
    assert summary["events_carried_over"] == 1
    assert summary["events_created"] == 0

    # And only once.
    _, third = go(engine, items, 11)
    assert third.events == []


def test_events_wait_when_there_is_no_publisher_and_go_out_later(engine):

    summary = track(
        engine,
        anomalies(10, 11),
        pd.Timestamp(day(11)),
        publisher=None,
        settings=SETTINGS,
    )

    assert summary["events_created"] == 1
    assert summary["events_sent"] == 0

    _, out = go(engine, NOTHING, 11)

    assert len(out.events) == 1


def test_last_days_records_old_incidents_as_skipped_and_never_sends_them(engine):

    items = anomalies(2, 3, 4)
    summary, out = go(engine, items, 30, last_days=7)

    assert out.events == []
    assert summary["events_skipped_old"] == 1

    with engine.connect() as conn:
        rows = conn.execute(sa.select(store.incident_events.c.status)).scalars().all()

    assert rows == ["skipped"]

    # A later run does not send it either.
    _, later = go(engine, items, 31, last_days=7)
    assert later.events == []


def test_an_announced_incident_still_gets_its_resolved_event_with_last_days(engine):

    out = Collect()
    items = anomalies(10, 11, 12)

    # A daily run with --last-days 3: the incident resolves on day 17, when its
    # last day (12) is already older than the window. It was announced, so the
    # resolve must still go out.
    for today in range(10, 18):
        known = items[items["date"] <= pd.Timestamp(day(today))]
        go(engine, known, today, publisher=out, last_days=3)

    assert states(out) == ["open", "updated", "updated", "resolved"]


def test_last_days_still_sends_the_incidents_inside_the_window(engine):

    old, new = anomalies(2, 3), anomalies(28, 29)
    _, out = go(engine, pd.concat([old, new], ignore_index=True), 29, last_days=7)

    assert [e["payload"]["first_seen"] for e in out.events] == [day(28).isoformat()]


def test_a_dry_run_changes_nothing_and_sends_nothing(engine):

    summary, out = go(engine, anomalies(10, 11), 11, dry_run=True)

    assert incidents_in(engine) == []
    assert out.events == []
    assert summary["opened"] == 1
    assert summary["events_created"] == 1


def test_an_error_rolls_back_the_whole_run(engine, monkeypatch):

    def boom(*args, **kwargs):
        raise RuntimeError("database error")

    monkeypatch.setattr(inc, "make_events", boom)

    with pytest.raises(RuntimeError, match="database error"):
        go(engine, anomalies(10, 11), 11)

    assert incidents_in(engine) == []


# ---------------------------------------------------------------------
# settings and ids
# ---------------------------------------------------------------------


def test_settings_default_to_the_config_values():

    from src import config

    s = IncidentSettings()

    assert s.max_gap_days == config.INCIDENT_MAX_GAP_DAYS
    assert s.resolve_after_days == config.INCIDENT_RESOLVE_AFTER_DAYS
    assert s.cooldown_days == config.INCIDENT_COOLDOWN_DAYS


@pytest.mark.parametrize(
    "kwargs",
    [
        {"max_gap_days": 0},
        {"resolve_after_days": 0},
        {"max_gap_days": 4, "resolve_after_days": 4},
        {"cooldown_days": -1},
    ],
)
def test_settings_reject_impossible_numbers(kwargs):

    with pytest.raises(ValueError, match="must be at least|must be larger|cannot be"):
        IncidentSettings(**kwargs)


def test_the_incident_id_is_stable_and_has_the_contract_pattern():

    a = make_incident_id(SKU, WH, "drop", "2026-03-10")

    assert a == make_incident_id(SKU, WH, "drop", date(2026, 3, 10))
    assert a != make_incident_id(SKU, WH, "spike", "2026-03-10")
    assert a != make_incident_id(SKU, WH, "drop", "2026-03-11")
    assert INCIDENT_ID_PATTERN.fullmatch(a)
    assert re.fullmatch(r"INC-[0-9a-f]{12}", a)


def test_the_same_data_in_a_new_database_gives_the_same_ids(engine, tmp_path):

    go(engine, anomalies(10, 11), 11)
    ids = [i["incident_id"] for i in incidents_in(engine)]

    folder = tmp_path / "other"
    folder.mkdir()
    other = sqlite_engine(folder)
    go(other, anomalies(10, 11), 11)

    assert [i["incident_id"] for i in incidents_in(other)] == ids


# ---------------------------------------------------------------------
# the event and the contract
# ---------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[3]
EVENTS = REPO / "contracts" / "events"


@pytest.fixture(scope="module")
def validator():
    registry = Registry()

    for file in EVENTS.glob("*.json"):
        contents = json.loads(file.read_text(encoding="utf-8"))
        registry = registry.with_resource(file.name, Resource.from_contents(contents))

    schema = json.loads(
        (EVENTS / "anomaly.incident.v1.json").read_text(encoding="utf-8")
    )

    return Draft202012Validator(
        schema, registry=registry, format_checker=FormatChecker()
    )


def test_every_event_of_a_lifecycle_is_valid_against_the_contract(engine, validator):

    out = Collect()
    items = anomalies((10, "low"), (11, "high"), 12)

    for today in range(10, 19):
        go(
            engine,
            items[items["date"] <= pd.Timestamp(day(today))],
            today,
            publisher=out,
        )

    assert states(out) == ["open", "updated", "updated", "resolved"]

    for event in out.events:
        assert list(validator.iter_errors(event)) == []
        assert event["event_type"] == "anomaly.incident"
        assert event["producer"] == "anomaly-detection-service"


def test_the_contract_example_is_valid(validator):

    example = json.loads(
        (EVENTS / "examples" / "anomaly.incident.v1.json").read_text(encoding="utf-8")
    )

    assert list(validator.iter_errors(example)) == []


def test_the_contract_rejects_a_bad_state_or_an_extra_field(validator):

    good = build_incident_event(
        incident_payload(
            incident_id="INC-0123456789ab",
            sku_id=SKU,
            warehouse_id=WH,
            incident_type="drop",
            state="open",
            severity="low",
            first_seen="2026-03-10",
            last_seen="2026-03-10",
            anomaly_count=1,
        )
    )

    assert list(validator.iter_errors(good)) == []

    bad_state = json.loads(json.dumps(good))
    bad_state["payload"]["state"] = "closed"
    extra = json.loads(json.dumps(good))
    extra["payload"]["note"] = "x"

    assert list(validator.iter_errors(bad_state)) != []
    assert list(validator.iter_errors(extra)) != []


@pytest.mark.parametrize(
    "change",
    [
        {"incident_id": "INC-xyz"},
        {"sku_id": "SKU-1"},
        {"warehouse_id": "BLR-01"},
        {"incident_type": "dip"},
        {"state": "closed"},
        {"severity": "urgent"},
        {"last_seen": "2026-03-09"},
        {"anomaly_count": 0},
        {"anomaly_count": 1.5},
        {"anomaly_count": True},
    ],
)
def test_the_event_builder_rejects_bad_values(change):

    values = {
        "incident_id": "INC-0123456789ab",
        "sku_id": SKU,
        "warehouse_id": WH,
        "incident_type": "drop",
        "state": "open",
        "severity": "low",
        "first_seen": "2026-03-10",
        "last_seen": "2026-03-10",
        "anomaly_count": 1,
    }
    values.update(change)

    with pytest.raises(ValueError):
        incident_payload(**values)


def test_the_database_url_comes_from_the_environment():

    assert store.database_url({"ANOMALY_DATABASE_URL": "postgresql://u:p@h/d"}) == (
        "postgresql://u:p@h/d"
    )

    with pytest.raises(
        store.IncidentDatabaseNotConfigured, match="ANOMALY_DATABASE_URL"
    ):
        store.database_url({})


def test_the_env_example_has_a_fake_url_and_no_real_secret():

    text = (Path(__file__).resolve().parents[1] / ".env.example").read_text(
        encoding="utf-8"
    )
    line = next(
        row for row in text.splitlines() if row.startswith("ANOMALY_DATABASE_URL=")
    )

    assert "change-me" in line


# ---------------------------------------------------------------------
# the batch job
# ---------------------------------------------------------------------


def drop_sales(days=90, drop_days=(60, 61, 62, 63, 64)):
    """Steady sales of 100 a day, then a five-day drop to 0."""

    dates = pd.date_range("2026-01-01", periods=days, freq="D")
    qty = [100.0] * days

    for d in drop_days:
        qty[d] = 0.0

    return pd.DataFrame(
        {
            "sale_date": dates.strftime("%Y-%m-%d"),
            "sku_id": SKU,
            "warehouse": WH,
            "quantity_sold": [str(q) for q in qty],
        }
    )


def batch_run(tmp_path, engine, sales, name="ledger.jsonl", **kwargs):
    sales_out, incident_out = Collect(), Collect()
    ledger = PublishedLedger(tmp_path / name)
    summary = run(
        sales,
        sales_out,
        ledger,
        incident_engine=engine,
        incident_publisher=incident_out,
        **kwargs,
    )
    ledger.close()

    return summary, sales_out, incident_out


def test_the_batch_groups_a_five_day_problem_into_one_incident_event(tmp_path, engine):

    summary, _sales_out, incident_out = batch_run(tmp_path, engine, drop_sales())

    (incident,) = incidents_in(engine)

    assert incident["anomaly_count"] == 5
    assert len(incident_out.events) == 1
    assert incident_out.events[0]["event_type"] == "anomaly.incident"
    assert summary["incident_tracking"]["opened"] == 1


def test_the_sales_events_are_the_same_with_and_without_incidents(tmp_path, engine):

    sales = drop_sales()

    plain, with_incidents = Collect(), Collect()
    ledger = PublishedLedger(tmp_path / "a.jsonl")
    run(sales, plain, ledger)
    ledger.close()

    ledger = PublishedLedger(tmp_path / "b.jsonl")
    run(
        sales,
        with_incidents,
        ledger,
        incident_engine=engine,
        incident_publisher=Collect(),
    )
    ledger.close()

    def shape(events):
        return [(e["event_type"], e["event_version"], e["payload"]) for e in events]

    assert len(plain.events) == 1
    assert shape(plain.events) == shape(with_incidents.events)


def test_a_batch_rerun_publishes_no_new_incident_event(tmp_path, engine):

    sales = drop_sales()
    batch_run(tmp_path, engine, sales)

    summary, sales_out, incident_out = batch_run(tmp_path, engine, sales)

    assert incident_out.events == []
    assert sales_out.events == []
    assert summary["incident_tracking"]["events_sent"] == 0


def test_the_batch_without_incidents_has_no_incident_summary(tmp_path):

    ledger = PublishedLedger(tmp_path / "l.jsonl")
    summary = run(drop_sales(), Collect(), ledger)
    ledger.close()

    assert "incident_tracking" not in summary


def test_the_batch_resolves_incidents_on_a_day_with_no_anomaly(tmp_path, engine):

    # Day 65 is the last day of the first file: the incident is still going.
    _, _, first = batch_run(tmp_path, engine, drop_sales(days=66))

    assert states(first) == ["open"]

    # The next file is the same history, 24 quiet days longer.
    summary, _, second = batch_run(tmp_path, engine, drop_sales(days=90))

    assert incidents_in(engine)[0]["state"] == "resolved"
    assert states(second) == ["resolved"]
    assert summary["incident_tracking"]["resolved"] == 1


# ---------------------------------------------------------------------
# the command line
# ---------------------------------------------------------------------


def write_sales(path):
    drop_sales().to_csv(path, index=False)

    return path


def cli(tmp_path, engine, *extra, monkeypatch):
    monkeypatch.setattr(store, "make_engine", lambda url=None: engine)

    return batch.main(
        [
            "--input",
            str(write_sales(tmp_path / "sales.csv")),
            "--ledger",
            str(tmp_path / "ledger.jsonl"),
            "--no-kafka",
            "--events-log",
            str(tmp_path / "sales_events.jsonl"),
            *extra,
        ]
    )


def lines(path):
    return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]


def test_cli_writes_incident_events_to_the_log(tmp_path, engine, monkeypatch, capsys):

    log = tmp_path / "incident_events.jsonl"

    cli(
        tmp_path,
        engine,
        "--last-days",
        "60",
        "--incidents",
        "--incident-events-log",
        str(log),
        monkeypatch=monkeypatch,
    )

    out = capsys.readouterr().out

    assert [e["payload"]["anomaly_count"] for e in lines(log)] == [5]
    assert len(lines(tmp_path / "sales_events.jsonl")) == 1
    assert "incidents: 1 opened" in out


def test_cli_second_run_sends_nothing(tmp_path, engine, monkeypatch):

    log = tmp_path / "incident_events.jsonl"
    args = ("--last-days", "60", "--incidents", "--incident-events-log", str(log))

    cli(tmp_path, engine, *args, monkeypatch=monkeypatch)
    cli(tmp_path, engine, *args, monkeypatch=monkeypatch)

    assert len(lines(log)) == 1
    assert len(lines(tmp_path / "sales_events.jsonl")) == 1


def test_cli_needs_the_database_url(tmp_path, monkeypatch, capsys):

    monkeypatch.delenv("ANOMALY_DATABASE_URL", raising=False)

    with pytest.raises(SystemExit) as stop:
        batch.main(
            [
                "--input",
                str(write_sales(tmp_path / "sales.csv")),
                "--ledger",
                str(tmp_path / "ledger.jsonl"),
                "--no-kafka",
                "--events-log",
                str(tmp_path / "e.jsonl"),
                "--last-days",
                "30",
                "--incidents",
            ]
        )

    assert stop.value.code == 2
    assert "ANOMALY_DATABASE_URL" in capsys.readouterr().err


def test_cli_refuses_an_empty_incident_table_without_last_days(
    tmp_path, engine, monkeypatch, capsys
):

    with pytest.raises(SystemExit) as stop:
        cli(
            tmp_path,
            engine,
            "--incidents",
            "--incident-events-log",
            str(tmp_path / "i.jsonl"),
            monkeypatch=monkeypatch,
        )

    assert stop.value.code == 2
    assert "incident table is empty" in capsys.readouterr().err
    assert incidents_in(engine) == []


def test_cli_needs_somewhere_to_send_incident_events(
    tmp_path, engine, monkeypatch, capsys
):

    with pytest.raises(SystemExit) as stop:
        cli(
            tmp_path,
            engine,
            "--last-days",
            "60",
            "--incidents",
            monkeypatch=monkeypatch,
        )

    assert stop.value.code == 2
    assert "Nothing to publish incident events to" in capsys.readouterr().err


def test_cli_dry_run_changes_nothing(tmp_path, engine, monkeypatch, capsys):

    cli(tmp_path, engine, "--incidents", "--dry-run", monkeypatch=monkeypatch)

    assert incidents_in(engine) == []
    assert "would send 1 events" in capsys.readouterr().out


# ---------------------------------------------------------------------
# the migration (no database needed: Alembic writes the SQL)
# ---------------------------------------------------------------------


def test_the_migration_sql_creates_the_anomaly_schema_and_its_tables(
    monkeypatch, capsys
):
    from alembic.config import Config

    from alembic import command

    service_root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("ANOMALY_DATABASE_URL", "postgresql+psycopg2://u:p@localhost/db")
    monkeypatch.chdir(service_root)

    command.upgrade(Config(str(service_root / "alembic.ini")), "head", sql=True)

    sql = capsys.readouterr().out

    assert 'CREATE SCHEMA IF NOT EXISTS "anomaly"' in sql
    assert "CREATE TABLE anomaly.alembic_version" in sql
    for table in ("incidents", "incident_days", "incident_events"):
        assert f"CREATE TABLE anomaly.{table}" in sql


def test_the_migrations_are_one_chain_and_each_has_a_downgrade():

    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    files = sorted(f for f in versions.glob("*.py") if f.name != "__init__.py")

    # One linear chain (001, then 002 for the shipment delay incidents of
    # R16-K4, 003 for the systemic incidents of R16-K6, then 004 for the
    # feedback labels of R16-K7, then 005 for the shrinkage incidents of R16-K9);
    # a second file with the same parent would be two heads.
    assert [f.name for f in files] == [
        "001_anomaly_incident_tables.py",
        "002_shipment_delay_incidents.py",
        "003_systemic_incidents.py",
        "004_anomaly_feedback.py",
        "005_shrinkage_incidents.py",
        "006_anomaly_explanations.py",
    ]

    for f in files:
        assert "def downgrade" in f.read_text(encoding="utf-8")

    assert 'down_revision: str | None = "001_anomaly_incident_tables"' in (
        files[1].read_text(encoding="utf-8")
    )
    assert 'down_revision: str | None = "002_shipment_delay_incidents"' in (
        files[2].read_text(encoding="utf-8")
    )
    assert 'down_revision: str | None = "003_systemic_incidents"' in (
        files[3].read_text(encoding="utf-8")
    )
    assert 'down_revision: str | None = "004_anomaly_feedback"' in (
        files[4].read_text(encoding="utf-8")
    )
    assert 'down_revision: str | None = "005_shrinkage_incidents"' in (
        files[5].read_text(encoding="utf-8")
    )


# ---------------------------------------------------------------------
# review round 1: incidents never stop anomaly.sales.detected
# ---------------------------------------------------------------------


def test_a_non_canonical_id_is_skipped_and_the_good_one_becomes_an_incident(engine):

    mixed = pd.concat(
        [anomalies(1, 2), anomalies(1, 2, sku="WIDGET-7")], ignore_index=True
    )

    summary, _ = go(engine, mixed, 2)

    assert summary["opened"] == 1
    assert summary["skipped_ids"] == 2
    assert [i["sku_id"] for i in incidents_in(engine)] == [SKU]


def test_a_non_canonical_warehouse_is_skipped_too(engine):

    summary, _ = go(engine, anomalies(1, wh="BLR-01"), 1)

    assert summary["opened"] == 0
    assert summary["skipped_ids"] == 1
    assert incidents_in(engine) == []


def test_the_batch_with_a_bad_sku_next_to_a_good_one_still_publishes(tmp_path, engine):

    good = drop_sales()
    bad = drop_sales().assign(sku_id="WIDGET-7")
    sales = pd.concat([good, bad], ignore_index=True)

    summary, sales_out, incident_out = batch_run(tmp_path, engine, sales)

    assert len(sales_out.events) == 1
    assert sales_out.events[0]["payload"]["sku_id"] == SKU
    assert len(incident_out.events) == 1
    assert summary["incident_tracking"]["skipped_ids"] >= 1
    assert summary["skipped_ids"] == 1


def test_a_broken_incident_publisher_does_not_stop_the_sales_events(tmp_path, engine):

    sales_out = Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summary = run(
        drop_sales(),
        sales_out,
        ledger,
        incident_engine=engine,
        incident_publisher=Broken(),
    )
    ledger.close()

    assert len(sales_out.events) == 1
    assert summary["incident_tracking"] is None
    assert summary["incident_error"] == "RuntimeError"
    # The incident was stored; its event waits and goes out with the same id.
    (incident,) = incidents_in(engine)
    assert incident["anomaly_count"] == 5

    again = Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    run(
        drop_sales(),
        Collect(),
        ledger,
        incident_engine=engine,
        incident_publisher=again,
    )
    ledger.close()

    assert len(again.events) == 1


def test_a_database_error_does_not_stop_the_sales_events(tmp_path, monkeypatch, engine):

    def broken_track(*args, **kwargs):
        raise sa.exc.OperationalError("select", {}, Exception("db down"))

    monkeypatch.setattr(batch.sales_incidents, "track", broken_track)

    sales_out = Collect()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summary = run(
        drop_sales(),
        sales_out,
        ledger,
        incident_engine=engine,
        incident_publisher=Collect(),
    )
    ledger.close()

    assert len(sales_out.events) == 1
    assert summary["incident_error"] == "OperationalError"


def test_the_run_line_says_when_incident_tracking_failed():

    line = batch._incident_line(None, False, "RuntimeError")

    assert "FAILED (RuntimeError)" in line
    assert "sales events not affected" in line
