"""Tests for shipment delay anomalies by carrier and lane (R16-K4)."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy as sa
from jsonschema import Draft7Validator, FormatChecker
from referencing import Registry, Resource

from src import sales_incident_store as store
from src import sales_incidents as inc
from src import shipment_delay as sd
from src import shipment_delay_batch as batch
from src import shipment_delay_eval as ev
from src.sales_anomaly_events import event_key
from src.sales_incident_events import (
    build_incident_event,
    incident_payload,
    make_incident_id,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = Path(__file__).parent / "fixtures" / "shipment_history.csv"
MONDAY = date(2026, 1, 5)

NOW = datetime(2026, 6, 1, 3, 0, tzinfo=UTC)


def week(n):
    """The Monday of the n-th week."""

    return MONDAY + timedelta(weeks=n)


def make_rows(
    weeks,
    per_week=8,
    delay=0,
    carrier="Express Logistics",
    origin="Hyderabad",
    code="MUM-01",
    warehouse="WH-BOM-01",
    prefix="A",
):
    """
    Client-format rows (text) for the given week numbers: per_week shipments a
    week, all delivered `delay` days late (delay is an int or a function of the
    week number and the shipment number, so tests can vary it).
    """

    rows = []

    for w in weeks:
        for i in range(per_week):
            late = delay(w, i) if callable(delay) else delay
            actual = week(w) + timedelta(days=i % 7)
            planned = actual - timedelta(days=late)
            rows.append(
                {
                    "shipment_id": f"SH-{prefix}{w:03d}{i:02d}",
                    "origin_city": origin,
                    "destination_warehouse_code": code,
                    "warehouse_id": warehouse,
                    "carrier_name": carrier,
                    "dispatch_date": (planned - timedelta(days=4)).isoformat(),
                    "planned_delivery_date": planned.isoformat(),
                    "actual_delivery_date": actual.isoformat(),
                }
            )

    return pd.DataFrame(rows, dtype=str)


def noisy(w, i):
    """A normal pattern: mostly on time, now and then one or two days late."""

    return [0, 0, 1, 0, 2, 0, 0, 1][i % 8]


def slow(start, length=1, extra=5):
    """Delay function: the normal pattern, plus extra days in the planted weeks."""

    return lambda w, i: noisy(w, i) + (extra if start <= w < start + length else 0)


def flags_of(rows, **settings):
    flags, summary = sd.analyse(
        rows, sd.ShipmentSettings(**settings) if settings else None
    )

    return flags, summary


# ---------------------------------------------------------------------
# detection
# ---------------------------------------------------------------------


def test_a_steady_lane_is_not_flagged():

    flags, summary = flags_of(make_rows(range(30), delay=noisy))

    assert len(flags) == 0
    assert summary["weeks_scored"] > 0


def test_a_perfectly_on_time_lane_is_not_flagged():

    flags, _ = flags_of(make_rows(range(30), delay=0))

    assert len(flags) == 0


def test_a_planted_slowdown_is_flagged_for_the_carrier_and_the_lane():

    flags, _ = flags_of(make_rows(range(30), delay=slow(20, length=2)))

    assert set(flags["scope"]) == {"carrier", "lane"}
    assert set(flags["week_start"]) == {pd.Timestamp(week(20)), pd.Timestamp(week(21))}

    carrier = flags[flags["scope"] == "carrier"].iloc[0]
    lane = flags[flags["scope"] == "lane"].iloc[0]

    assert carrier["carrier"] == "Express Logistics"
    assert pd.isna(carrier["origin_city"]) and pd.isna(carrier["warehouse"])
    assert lane["origin_city"] == "Hyderabad" and lane["warehouse"] == "WH-BOM-01"
    assert pd.isna(lane["carrier"])


def test_a_flag_carries_its_numbers():

    flags, _ = flags_of(make_rows(range(30), delay=slow(20)))
    row = flags[flags["scope"] == "carrier"].iloc[0]

    # Baseline: the 8 normal weeks before week 20. Mean of noisy = 0.5 days.
    assert row["baseline_delay_days"] == pytest.approx(0.5)
    assert row["baseline_weeks"] == 8
    assert row["baseline_shipments"] == 64
    assert row["shipments"] == 8
    assert row["week_delay_days"] == pytest.approx(5.5)
    assert row["excess_days"] == pytest.approx(5.0)
    assert row["score"] > 4


def test_a_low_volume_series_is_skipped_not_flagged():

    # 3 shipments a week is below the minimum of 5.
    flags, summary = flags_of(make_rows(range(30), per_week=3, delay=slow(20)))

    assert len(flags) == 0
    assert summary["skipped_low_volume"] > 0
    assert summary["weeks_scored"] == 0


def test_a_week_with_too_little_history_is_skipped():

    flags, summary = flags_of(make_rows(range(3), delay=slow(2)))

    assert len(flags) == 0
    assert summary["skipped_no_baseline"] > 0


def test_a_new_carrier_with_a_short_history_is_skipped_until_it_has_a_baseline():

    rows = pd.concat(
        [
            make_rows(range(30), delay=noisy),
            make_rows(
                range(24, 30),
                delay=slow(26, 2),
                carrier="Newcomer",
                code="DEL-01",
                warehouse="WH-DEL-01",
                prefix="N",
            ),
        ],
        ignore_index=True,
    )
    flags, summary = flags_of(rows)

    assert "Newcomer" not in set(flags["carrier"].dropna())
    assert summary["skipped_no_baseline"] > 0


def test_only_past_data_is_used_for_a_weeks_baseline():

    quiet = make_rows(range(30), delay=noisy)
    later_mess = make_rows(
        range(30), delay=lambda w, i: noisy(w, i) + (9 if w >= 25 else 0)
    )

    first, _ = flags_of(quiet)
    second, _ = flags_of(later_mess)

    # Weeks before 25 give the same answer whatever happens after them.
    early = second[second["week_start"] < pd.Timestamp(week(25))]

    assert len(first) == 0
    assert len(early) == 0


def test_a_flagged_week_does_not_become_the_baseline_of_the_next():

    # A slowdown for 5 weeks: without leaving flagged weeks out of the baseline
    # the later weeks would look normal.
    flags, _ = flags_of(make_rows(range(32), delay=slow(20, length=5)))
    weeks = sorted(set(flags[flags["scope"] == "carrier"]["week_start"]))

    assert weeks == [pd.Timestamp(week(n)) for n in range(20, 25)]


def test_a_permanent_shift_stops_being_flagged_once_it_is_the_normal_level():

    flags, _ = flags_of(make_rows(range(60), delay=slow(20, length=40)))
    weeks = sorted(set(flags[flags["scope"] == "carrier"]["week_start"]))

    assert weeks[0] == pd.Timestamp(week(20))
    assert weeks[-1] < pd.Timestamp(week(59))


def test_the_early_delivery_is_not_a_negative_delay():

    rows = make_rows(range(30), delay=lambda w, i: -3 if i % 2 else 0)
    shipments, _ = sd.prepare_shipments(rows)

    assert shipments["delay_days"].min() == 0


def test_severity_needs_the_score_and_the_extra_days():

    settings = sd.ShipmentSettings()

    assert sd.severity_for(12, 5, settings) == "high"
    assert sd.severity_for(12, 3, settings) == "medium"
    assert sd.severity_for(7, 3, settings) == "medium"
    assert sd.severity_for(7, 2, settings) == "low"
    assert sd.severity_for(4.5, 1.6, settings) == "low"
    assert sd.severity_for(50, 1.6, settings) == "low"


def test_a_small_slowdown_is_low_and_a_big_one_is_high():

    small, _ = flags_of(make_rows(range(30), delay=slow(20, extra=2)))
    big, _ = flags_of(make_rows(range(30), delay=slow(20, extra=8)))

    assert small[small["scope"] == "carrier"]["severity"].tolist() == ["low"]
    assert big[big["scope"] == "carrier"]["severity"].tolist() == ["high"]


def test_two_carriers_on_one_lane_each_get_their_own_baseline():

    rows = pd.concat(
        [
            make_rows(range(30), delay=noisy, carrier="Fast"),
            make_rows(
                range(30),
                delay=lambda w, i: 6 + noisy(w, i),
                carrier="Slow",
                prefix="S",
            ),
        ],
        ignore_index=True,
    )
    flags, _ = flags_of(rows)

    # Slow is always slow: that is its normal, not an anomaly.
    assert len(flags[flags["scope"] == "carrier"]) == 0


def test_settings_are_checked():

    with pytest.raises(ValueError, match="Z_LOW"):
        sd.ShipmentSettings(z_low=9)

    with pytest.raises(ValueError, match="MIN_BASELINE_WEEKS"):
        sd.ShipmentSettings(min_baseline_weeks=20)

    with pytest.raises(TypeError):
        sd.ShipmentSettings(nonsense=1)


# ---------------------------------------------------------------------
# reading and cleaning
# ---------------------------------------------------------------------


def test_rows_without_an_actual_delivery_date_are_excluded_and_counted():

    rows = make_rows(range(30), delay=noisy)
    rows.loc[[0, 1, 2], "actual_delivery_date"] = ""
    rows.loc[3, "actual_delivery_date"] = None

    shipments, excluded = sd.prepare_shipments(rows)

    assert excluded["missing_actual"] == 4
    assert excluded["rows_read"] == len(rows)
    assert excluded["rows_used"] == len(rows) - 4 == len(shipments)


def test_other_bad_rows_are_excluded_and_counted_once_each():

    rows = make_rows(range(10), delay=noisy)
    rows.loc[0, "planned_delivery_date"] = "not a date"
    rows.loc[1, "actual_delivery_date"] = "31/01/2026"
    rows.loc[2, "dispatch_date"] = "2030-01-01"  # dispatched after delivery
    rows.loc[3, "carrier_name"] = ""
    rows.loc[4, "origin_city"] = "  "
    rows.loc[5, "warehouse_id"] = ""
    rows.loc[5, "destination_warehouse_code"] = ""
    rows.loc[7, "shipment_id"] = rows.loc[6, "shipment_id"]

    _, excluded = sd.prepare_shipments(rows)

    assert excluded["bad_dates"] == 3
    assert excluded["missing_fields"] == 3
    assert excluded["duplicates"] == 1
    assert excluded["rows_used"] == len(rows) - 7


def test_the_canonical_warehouse_wins_over_the_client_code():

    rows = make_rows(range(2), delay=0)
    shipments, _ = sd.prepare_shipments(rows)

    assert set(shipments["warehouse"]) == {"WH-BOM-01"}

    only_code = rows.drop(columns=["warehouse_id"])
    shipments, _ = sd.prepare_shipments(only_code)

    assert set(shipments["warehouse"]) == {"MUM-01"}


def test_a_file_without_the_needed_columns_is_refused():

    with pytest.raises(ValueError, match="carrier_name"):
        sd.prepare_shipments(make_rows(range(2)).drop(columns=["carrier_name"]))

    with pytest.raises(ValueError, match="destination_warehouse_code"):
        sd.prepare_shipments(
            make_rows(range(2)).drop(
                columns=["warehouse_id", "destination_warehouse_code"]
            )
        )


def test_the_synthetic_client_sample_is_read_and_its_open_shipments_counted():

    raw = sd.read_shipments(FIXTURE)
    flags, summary = sd.analyse(raw)

    assert summary["rows_read"] == 353
    assert summary["missing_actual"] > 0
    assert summary["rows_used"] + sum(summary[k] for k in sd.EXCLUSIONS) == 353
    # 353 shipments over a few months is too thin to score: skipped, not flagged.
    assert len(flags) == 0


def test_a_folder_of_files_is_read_as_one(tmp_path):

    make_rows(range(2), prefix="A").to_csv(tmp_path / "a.csv", index=False)
    make_rows(range(2), prefix="B").to_csv(tmp_path / "b.csv", index=False)

    assert len(sd.read_shipments(tmp_path)) == 32

    with pytest.raises(FileNotFoundError):
        sd.read_shipments(tmp_path / "empty_folder_does_not_exist")


def staging_engine(tmp_path, rows):
    eng = sa.create_engine(f"sqlite:///{tmp_path / 'staging.db'}")

    with eng.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE client_ingest_staging (id INTEGER PRIMARY KEY, "
                "entity_type TEXT, record_key TEXT, canonical_record TEXT)"
            )
        )

        for number, (entity, record) in enumerate(rows):
            conn.execute(
                sa.text("INSERT INTO client_ingest_staging VALUES (:i, :e, :k, :r)"),
                {"i": number, "e": entity, "k": f"k{number}", "r": json.dumps(record)},
            )

    return eng


def test_the_staging_reader_takes_only_shipment_rows_and_only_reads(tmp_path):

    shipments = make_rows(range(2), per_week=2).to_dict("records")
    rows = [("shipment_history", r) for r in shipments]
    rows.append(("sales_history", {"sale_date": "2026-01-01"}))
    eng = staging_engine(tmp_path, rows)

    frame = sd.read_staging(eng)

    assert len(frame) == 4
    assert "carrier_name" in frame.columns

    with eng.connect() as conn:
        assert (
            conn.execute(sa.text("SELECT count(*) FROM client_ingest_staging")).scalar()
            == 5
        )

    source = (Path(sd.__file__)).read_text(encoding="utf-8").upper()

    assert "INSERT" not in source.replace("INSERT_", "")
    assert "UPDATE " not in source
    assert "DELETE " not in source


def test_the_staging_url_comes_from_the_environment(monkeypatch):

    monkeypatch.delenv("CLIENT_INGEST_DATABASE_URL", raising=False)

    with pytest.raises(RuntimeError, match="CLIENT_INGEST_DATABASE_URL"):
        sd.staging_url()

    assert (
        sd.staging_url({"CLIENT_INGEST_DATABASE_URL": "postgresql://x"})
        == "postgresql://x"
    )


# ---------------------------------------------------------------------
# incidents (type shipment_delay)
# ---------------------------------------------------------------------


def sqlite_engine(folder):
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


class Collect:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


def run_batch(engine, rows, publisher=None, **kwargs):
    publisher = publisher if publisher is not None else Collect()
    summary = batch.run(
        rows, incident_engine=engine, incident_publisher=publisher, **kwargs
    )

    return summary, publisher


def incidents_in(engine):
    with engine.connect() as conn:
        rows = conn.execute(
            sa.select(store.incidents).order_by(
                store.incidents.c.first_seen, store.incidents.c.incident_id
            )
        ).mappings()

        return [dict(row) for row in rows]


def test_a_slow_lane_for_five_weeks_is_one_incident_per_carrier_and_lane(engine):

    rows = make_rows(range(40), delay=slow(20, length=5))
    summary, publisher = run_batch(engine, rows)

    found = incidents_in(engine)
    by_scope = {("carrier" if i["carrier"] else "lane"): i for i in found}

    assert len(found) == 2
    assert {i["type"] for i in found} == {"shipment_delay"}
    assert by_scope["carrier"]["anomaly_count"] == 5
    assert by_scope["lane"]["anomaly_count"] == 5
    assert by_scope["lane"]["warehouse_id"] == "WH-BOM-01"
    assert by_scope["carrier"]["sku_id"] is None
    assert summary["incident_tracking"]["opened"] == 2
    # Five weeks long: one event per incident that is over (resolved), not five alerts.
    assert len(publisher.events) == 2


def test_the_lifecycle_is_open_updated_resolved(engine):

    publisher = Collect()
    rows = make_rows(range(40), delay=slow(20, length=3))

    run_batch(
        engine, rows[rows["actual_delivery_date"] < week(21).isoformat()], publisher
    )
    run_batch(
        engine, rows[rows["actual_delivery_date"] < week(23).isoformat()], publisher
    )
    run_batch(engine, rows, publisher)

    carrier = [
        e["payload"] for e in publisher.events if e["payload"]["scope"] == "carrier"
    ]

    assert [p["state"] for p in carrier] == ["open", "updated", "resolved"]
    assert [p["anomaly_count"] for p in carrier] == [1, 3, 3]
    assert {p["incident_id"] for p in carrier} == {carrier[0]["incident_id"]}


def test_a_gap_of_one_quiet_week_still_joins_and_longer_starts_a_new_incident(engine):

    def two_bursts(gap):
        return lambda w, i: noisy(w, i) + (5 if w in (20, 21 + gap) else 0)

    run_batch(engine, make_rows(range(45), delay=two_bursts(1)))
    joined = [i for i in incidents_in(engine) if i["carrier"]]

    assert len(joined) == 1 and joined[0]["anomaly_count"] == 2


def test_a_gap_of_three_weeks_is_two_incidents(tmp_path):

    eng = sqlite_engine(tmp_path)
    rows = make_rows(
        range(50), delay=lambda w, i: noisy(w, i) + (5 if w in (20, 24) else 0)
    )

    run_batch(eng, rows, settings=None)
    carrier = [i for i in incidents_in(eng) if i["carrier"]]

    assert len(carrier) == 2
    eng.dispose()


def test_a_rerun_changes_nothing_and_sends_nothing(engine):

    publisher = Collect()
    rows = make_rows(range(40), delay=slow(20, length=5))

    run_batch(engine, rows, publisher)
    before = incidents_in(engine)
    sent = len(publisher.events)
    summary, _ = run_batch(engine, rows, publisher)

    assert incidents_in(engine) == before
    assert len(publisher.events) == sent
    assert summary["incident_tracking"]["opened"] == 0
    assert summary["incident_tracking"]["events_sent"] == 0


@pytest.mark.parametrize(("second_burst", "reopened"), [(2, 1), (9, 2)])
def test_cooldown_holds_a_low_severity_reopen_but_not_a_high_one(
    tmp_path, second_burst, reopened
):

    # The first incident resolves three quiet weeks after week 20; a second
    # burst in week 24 is inside the 14 day cooldown: held when low, opened
    # when high.
    folder = tmp_path / str(second_burst)
    folder.mkdir()
    eng = sqlite_engine(folder)
    rows = make_rows(
        range(50),
        delay=lambda w, i: (
            noisy(w, i) + (5 if w == 20 else second_burst if w == 24 else 0)
        ),
    )

    summary, _ = run_batch(eng, rows)
    carrier = [i for i in incidents_in(eng) if i["carrier"]]

    assert len(carrier) == reopened
    assert summary["incident_tracking"]["suppressed_by_cooldown"] >= (2 - reopened)
    eng.dispose()


def test_a_carrier_slowdown_and_a_lane_slowdown_of_other_carriers_are_separate_incidents(
    engine,
):

    rows = pd.concat(
        [
            make_rows(
                range(40), delay=slow(20, length=3), carrier="Slow Co", prefix="S"
            ),
            make_rows(
                range(40),
                delay=noisy,
                carrier="Steady Co",
                prefix="T",
                origin="Pune",
                code="DEL-01",
                warehouse="WH-DEL-01",
            ),
        ],
        ignore_index=True,
    )
    run_batch(engine, rows)
    found = incidents_in(engine)

    assert {i["carrier"] for i in found if i["carrier"]} == {"Slow Co"}
    assert {i["origin_city"] for i in found if i["origin_city"]} == {"Hyderabad"}


def test_a_lane_without_a_canonical_warehouse_is_flagged_but_not_an_incident(engine):

    rows = make_rows(range(40), delay=slow(20, length=3)).drop(columns=["warehouse_id"])
    summary, publisher = run_batch(engine, rows)

    assert len(summary["flags"][summary["flags"]["scope"] == "lane"]) == 3
    assert summary["incident_tracking"]["skipped_ids"] == 3
    assert {i["carrier"] is not None for i in incidents_in(engine)} == {True}
    assert all(e["payload"]["scope"] == "carrier" for e in publisher.events)


def test_a_failure_in_the_incident_step_is_reported_not_raised(tmp_path):

    broken = sa.create_engine(f"sqlite:///{tmp_path / 'nothing.db'}")
    summary = batch.run(
        make_rows(range(40), delay=slow(20)),
        incident_engine=broken,
        incident_publisher=Collect(),
    )

    assert summary["incident_tracking"] is None
    assert summary["incident_error"]
    assert len(summary["flags"]) > 0
    broken.dispose()


def test_last_days_records_old_flags_as_skipped_and_never_sends_them(engine):

    publisher = Collect()
    summary, _ = run_batch(
        engine, make_rows(range(40), delay=slow(5, length=1)), publisher, last_days=14
    )

    assert summary["incident_tracking"]["events_skipped_old"] == 2
    assert publisher.events == []


def test_sales_and_shipment_runs_never_resolve_each_other(engine):

    run_batch(engine, make_rows(range(40), delay=slow(37, length=2)))
    sales = pd.DataFrame(
        {
            "product": ["SKU-000001"],
            "warehouse": ["WH-BLR-01"],
            "direction": ["drop"],
            "date": [pd.Timestamp("2026-03-01")],
            "severity": ["medium"],
        }
    )
    inc.track(engine, sales, pd.Timestamp("2026-12-31"), publisher=Collect(), now=NOW)

    states = {i["type"]: set() for i in incidents_in(engine)}

    for i in incidents_in(engine):
        states[i["type"]].add(i["state"])

    # The sales run, far in the future, resolved the sales incident only.
    assert states["drop"] == {"resolved"}
    assert states["shipment_delay"] == {"updated"}


def test_a_sales_incident_event_is_exactly_as_before(engine):

    sales = pd.DataFrame(
        {
            "product": ["SKU-000001"],
            "warehouse": ["WH-BLR-01"],
            "direction": ["drop"],
            "date": [pd.Timestamp("2026-03-01")],
            "severity": ["medium"],
        }
    )
    publisher = Collect()
    inc.track(engine, sales, pd.Timestamp("2026-03-01"), publisher=publisher, now=NOW)

    assert set(publisher.events[0]["payload"]) == {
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


def test_the_incident_id_is_stable_and_differs_by_carrier_and_lane():

    first = make_incident_id(
        None, None, "shipment_delay", date(2026, 1, 5), carrier="A"
    )

    assert first == make_incident_id(
        None, None, "shipment_delay", date(2026, 1, 5), carrier="A"
    )
    assert first != make_incident_id(
        None, None, "shipment_delay", date(2026, 1, 5), carrier="B"
    )
    assert first != make_incident_id(
        None, "WH-BOM-01", "shipment_delay", date(2026, 1, 5), origin_city="Pune"
    )
    # A sales id does not change.
    assert make_incident_id("SKU-000123", "WH-BLR-01", "drop", date(2026, 11, 14)) == (
        make_incident_id("SKU-000123", "WH-BLR-01", "drop", date(2026, 11, 14))
    )


def test_a_shipment_payload_is_checked():

    kwargs = {
        "incident_id": "INC-3fa91c07d2b4",
        "state": "open",
        "severity": "low",
        "first_seen": "2026-01-05",
        "last_seen": "2026-01-05",
        "anomaly_count": 1,
        "incident_type": "shipment_delay",
    }

    ok = incident_payload(sku_id=None, warehouse_id=None, carrier="Blue Line", **kwargs)
    assert ok["scope"] == "carrier" and "sku_id" not in ok and "warehouse_id" not in ok

    lane = incident_payload(
        sku_id=None, warehouse_id="WH-BOM-01", origin_city="Pune", **kwargs
    )
    assert lane["scope"] == "lane" and lane["warehouse_id"] == "WH-BOM-01"

    with pytest.raises(ValueError):
        incident_payload(sku_id="SKU-000001", warehouse_id=None, carrier="x", **kwargs)

    with pytest.raises(ValueError):
        incident_payload(
            sku_id=None, warehouse_id="MUM-01", origin_city="Pune", **kwargs
        )

    with pytest.raises(ValueError):
        incident_payload(sku_id=None, warehouse_id="WH-BOM-01", carrier="x", **kwargs)


def test_the_partition_key_of_a_shipment_incident():

    carrier = build_incident_event(
        incident_payload(
            incident_id="INC-3fa91c07d2b4",
            sku_id=None,
            warehouse_id=None,
            incident_type="shipment_delay",
            state="open",
            severity="low",
            first_seen="2026-01-05",
            last_seen="2026-01-05",
            anomaly_count=1,
            carrier="Blue Line",
        )
    )
    lane = build_incident_event(
        incident_payload(
            incident_id="INC-3fa91c07d2b4",
            sku_id=None,
            warehouse_id="WH-BOM-01",
            incident_type="shipment_delay",
            state="open",
            severity="low",
            first_seen="2026-01-05",
            last_seen="2026-01-05",
            anomaly_count=1,
            origin_city="Pune",
        )
    )

    assert event_key(carrier) == "carrier|Blue Line"
    assert event_key(lane) == "lane|Pune|WH-BOM-01"


# ---------------------------------------------------------------------
# contract
# ---------------------------------------------------------------------


@pytest.fixture(scope="module")
def validator():
    events = ROOT / "contracts" / "events"
    schema = json.loads(
        (events / "anomaly.incident.v1.json").read_text(encoding="utf-8")
    )
    envelope = json.loads((events / "envelope.v1.json").read_text(encoding="utf-8"))
    registry = Registry().with_resources(
        [(schema["$id"], Resource.from_contents(schema))]
        + [
            (name, Resource.from_contents(envelope))
            for name in ("envelope.v1.json", envelope.get("$id", "envelope.v1.json"))
        ]
    )

    return Draft7Validator(schema, registry=registry, format_checker=FormatChecker())


def test_real_shipment_incident_events_match_the_contract(engine, validator):

    publisher = Collect()
    run_batch(engine, make_rows(range(40), delay=slow(20, length=3)), publisher)

    assert publisher.events

    for event in publisher.events:
        assert list(validator.iter_errors(event)) == [], event


def test_the_contract_example_and_sales_events_still_match(validator):

    example = json.loads(
        (ROOT / "contracts/events/examples/anomaly.incident.v1.json").read_text(
            encoding="utf-8"
        )
    )

    assert list(validator.iter_errors(example)) == []


def test_the_contract_refuses_incomplete_incidents(validator):

    base = json.loads(
        (ROOT / "contracts/events/examples/anomaly.incident.v1.json").read_text(
            encoding="utf-8"
        )
    )

    no_sku = json.loads(json.dumps(base))
    del no_sku["payload"]["sku_id"]
    assert list(validator.iter_errors(no_sku))

    lane_without_origin = json.loads(json.dumps(base))
    lane_without_origin["payload"] = {
        k: v for k, v in base["payload"].items() if k != "sku_id"
    } | {"type": "shipment_delay", "scope": "lane"}
    assert list(validator.iter_errors(lane_without_origin))

    no_scope = json.loads(json.dumps(lane_without_origin))
    del no_scope["payload"]["scope"]
    assert list(validator.iter_errors(no_scope))


# ---------------------------------------------------------------------
# job and evaluation
# ---------------------------------------------------------------------


def test_the_job_prints_the_run_and_writes_the_flags(tmp_path, capsys):

    path = tmp_path / "shipments.csv"
    make_rows(range(40), delay=slow(20, length=2)).to_csv(path, index=False)
    out = tmp_path / "out" / "flags.csv"

    batch.main(["--input", str(path), "--results-out", str(out), "--dry-run"])

    line = capsys.readouterr().out
    flags = pd.read_csv(out)

    assert "shipments used: 320 of 320" in line
    assert "flagged: 4" in line
    assert len(flags) == 4
    assert {"baseline_delay_days", "week_delay_days", "shipments"} <= set(flags.columns)


def test_the_job_refuses_incident_options_without_incidents(tmp_path):

    path = tmp_path / "shipments.csv"
    make_rows(range(2)).to_csv(path, index=False)

    with pytest.raises(SystemExit):
        batch.main(["--input", str(path), "--last-days", "7"])

    with pytest.raises(SystemExit):
        batch.main(["--input", str(path / "missing.csv")])


def test_the_job_logs_to_mlflow_and_a_failing_mlflow_never_stops_it(
    tmp_path, monkeypatch, capsys
):

    logged = {}

    def fake(run_name, **kwargs):
        logged["name"] = run_name
        logged.update(kwargs)

    monkeypatch.setattr(batch, "safe_log_run", fake)
    path = tmp_path / "shipments.csv"
    make_rows(range(40), delay=slow(20)).to_csv(path, index=False)

    batch.main(["--input", str(path)])
    capsys.readouterr()

    assert logged["name"] == "shipment-delay-batch"
    assert logged["metrics"]["flagged_carrier_weeks"] == 1
    assert (
        logged["severities"]["high"]
        + logged["severities"]["medium"]
        + logged["severities"]["low"]
        == 2
    )
    assert logged["params"]["z_low"] == sd.ShipmentSettings().z_low
    assert "shipment_delay_flags.csv" in logged["texts"]
    assert logged["sales_params"] is False

    # Real safe_log_run with MLflow broken: only a warning.
    monkeypatch.undo()
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:9")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "1")

    batch.main(["--input", str(path)])

    assert "flagged:" in capsys.readouterr().out


def test_the_evaluation_plants_slowdowns_and_catches_most_of_them():

    result = ev.evaluate(ev.EVAL_SEEDS[0])

    assert result["planted"] == 6
    assert result["caught"] >= 5
    assert result["false_alarms_per_1000"] < 5


def test_the_generator_is_deterministic_and_clean_data_has_no_planted_rows():

    first, planted = ev.make_shipments(7, weeks=20, plants=2)
    second, _ = ev.make_shipments(7, weeks=20, plants=2)
    clean, none = ev.make_shipments(7, weeks=20, plants=0)

    assert first.equals(second)
    assert len(planted) == 2 and none == []
    assert set(clean["slowed"]) == {"0"}
    assert "1" in set(first["slowed"])
