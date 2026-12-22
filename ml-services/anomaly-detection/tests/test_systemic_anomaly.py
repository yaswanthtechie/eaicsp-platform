"""Tests for systemic vs local anomalies (R16-K6)."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from jsonschema import Draft7Validator, FormatChecker
from referencing import Registry, Resource

from app import app
from src import config, incident_queries, query_auth, query_routes
from src import sales_anomaly_batch as batch
from src import sales_incident_store as store
from src import sales_incidents as inc
from src import systemic_anomaly as sysa
from src import systemic_anomaly_eval as ev
from src.sales_anomaly import detect
from src.sales_anomaly_events import event_key
from src.sales_incident_events import (
    build_incident_event,
    incident_payload,
    make_incident_id,
)

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 4, 1, 3, 0, tzinfo=UTC)

SMALL = {
    "n_skus": 30,
    "n_days": 150,
    "warehouses": ["WH-BLR-01", "WH-BOM-01", "WH-DEL-01"],
}


def plant(name, scope, group, direction, day, days, classification):
    return {
        "name": name,
        "scope": scope,
        "group": group,
        "direction": direction,
        "day": day,
        "days": days,
        "classification": classification,
    }


PLANTS = [
    plant(
        "warehouse-wide drop",
        "warehouse",
        "WH-BOM-01",
        "drop",
        110,
        2,
        "business_event",
    ),
    plant(
        "category-wide spike",
        "category",
        "Electronics",
        "spike",
        125,
        2,
        "business_event",
    ),
    plant(
        "missing day of data", "warehouse", "WH-DEL-01", "drop", 135, 1, "data_issue"
    ),
    plant("partial feed", "warehouse", "WH-BLR-01", "drop", 140, 1, "data_issue"),
    plant("day of zeros", "warehouse", "WH-BOM-01", "drop", 145, 1, "data_issue"),
]

CATEGORIES = ev.categories_map(SMALL["n_skus"])


def day_of(number):
    return pd.Timestamp(ev.START) + pd.Timedelta(days=number)


def build(plants, seed=7):
    sales, _, _ = ev.make_data(seed, plants, **SMALL)
    scores, _ = detect(sales)

    return sales, scores


@pytest.fixture(scope="module")
def planted():
    sales, scores = build(PLANTS)
    systemic = sysa.detect_systemic(sales, scores, CATEGORIES)

    return sales, scores, systemic


@pytest.fixture(scope="module")
def clean():
    sales, scores = build([])

    return sales, scores, sysa.detect_systemic(sales, scores, CATEGORIES)


def found(systemic, scope, group, first, days):
    column = "warehouse" if scope == "warehouse" else "category"
    wanted = {day_of(first + k) for k in range(days)}

    return systemic[
        (systemic["scope"] == scope)
        & (systemic[column] == group)
        & (systemic["date"].isin(wanted))
    ]


# ---------------------------------------------------------------------
# the five cases of the issue
# ---------------------------------------------------------------------


def test_a_warehouse_wide_drop_gives_one_systemic_anomaly_per_day(planted):

    _, _, systemic = planted
    rows = found(systemic, "warehouse", "WH-BOM-01", 110, 2)

    assert list(rows["date"]) == [day_of(110), day_of(111)]
    assert set(rows["direction"]) == {"drop"}
    assert set(rows["classification"]) == {"business_event"}
    assert (rows["member_count"] >= 20).all()
    # Only the cause: no category anomaly for the same days.
    same_days = systemic[systemic["date"].isin([day_of(110), day_of(111)])]
    assert set(same_days["scope"]) == {"warehouse"}


def test_a_single_sku_drop_stays_local(clean):

    _sales, scores, systemic = clean
    anomalies = scores[scores["is_anomaly"].astype(bool)].reset_index(drop=True)

    assert len(anomalies) > 0  # local anomalies are flagged by the SKU detector
    assert systemic.empty
    assert set(sysa.cover(anomalies, systemic, CATEGORIES)) == {None}


def test_a_missing_day_is_a_data_issue(planted):

    _, _scores, systemic = planted
    rows = found(systemic, "warehouse", "WH-DEL-01", 135, 1)

    assert len(rows) == 1
    row = rows.iloc[0]
    assert row["classification"] == "data_issue"
    assert row["rows_today"] == 0
    assert row["rows_expected"] == 30
    assert row["severity"] == "high"
    # No SKU is flagged on a day with no rows: the members are the SKUs that
    # reported the day before and not on this one.
    assert row["member_count"] == 30
    assert "no rows in the input" in row["reason"]


def test_a_partial_feed_and_a_day_of_zeros_are_data_issues(planted):

    _, _, systemic = planted
    partial = found(systemic, "warehouse", "WH-BLR-01", 140, 1).iloc[0]
    zeros = found(systemic, "warehouse", "WH-BOM-01", 145, 1).iloc[0]

    assert partial["classification"] == "data_issue"
    assert partial["rows_today"] <= 0.5 * partial["rows_expected"]
    assert zeros["classification"] == "data_issue"
    assert zeros["rows_today"] == 30
    assert "every quantity is 0" in zeros["reason"]


def test_a_category_wide_spike_is_a_business_event_of_the_category(planted):

    _, _, systemic = planted
    rows = found(systemic, "category", "Electronics", 125, 2)

    assert len(rows) == 2
    assert set(rows["classification"]) == {"business_event"}
    assert set(rows["direction"]) == {"spike"}
    # The spike is in every warehouse, so no warehouse is blamed for it.
    on_days = systemic[systemic["date"].isin([day_of(125), day_of(126)])]
    assert set(on_days["scope"]) == {"category"}


def test_the_threshold_comes_from_the_config(planted, monkeypatch):

    sales, scores, _ = planted

    assert (
        len(
            found(
                sysa.detect_systemic(sales, scores, CATEGORIES),
                "warehouse",
                "WH-BOM-01",
                110,
                2,
            )
        )
        == 2
    )

    monkeypatch.setattr(config, "SYSTEMIC_SHARE_THRESHOLD", 0.99)
    strict = sysa.detect_systemic(sales, scores, CATEGORIES)

    # Under 99% of the SKUs of the warehouse were flagged: not systemic. The
    # data issues do not depend on the share.
    assert found(strict, "warehouse", "WH-BOM-01", 110, 2).empty
    assert len(found(strict, "warehouse", "WH-DEL-01", 135, 1)) == 1

    monkeypatch.setattr(config, "SYSTEMIC_SHARE_THRESHOLD", 0.3)
    monkeypatch.setattr(config, "SYSTEMIC_MIN_SKUS", 500)
    big = sysa.detect_systemic(sales, scores, CATEGORIES)

    assert found(big, "warehouse", "WH-BOM-01", 110, 2).empty


def test_settings_are_checked():

    for bad in (
        {"share_threshold": 0},
        {"share_threshold": 1.5},
        {"min_flagged": 0},
        {"min_skus": 3, "min_flagged": 5},
        {"rows_drop_ratio": 1},
        {"rows_min_expected": 0},
        {"severity_medium": 0.9, "severity_high": 0.8},
        {"explained_share": 0},
    ):
        with pytest.raises(ValueError):
            sysa.SystemicSettings(**bad)


# ---------------------------------------------------------------------
# rules in detail
# ---------------------------------------------------------------------


def test_the_planted_file_has_exactly_the_planted_systemic_anomalies(planted):

    _, _, systemic = planted

    assert len(systemic) == 7
    assert set(systemic["classification"]) == {"business_event", "data_issue"}


def test_the_clean_file_has_no_systemic_anomaly(clean):

    assert clean[2].empty


def test_covered_sku_days_are_exactly_the_flagged_ones_of_the_group(planted):

    _, scores, systemic = planted
    anomalies = scores[scores["is_anomaly"].astype(bool)].reset_index(drop=True)
    covered = pd.Series(sysa.cover(anomalies, systemic, CATEGORIES), dtype=object)
    hit = anomalies[covered.notna().to_numpy()]

    assert len(hit) > 100
    # Every covered day is a day of a systemic anomaly, in its group and direction.
    for row in hit.itertuples():
        keys = systemic[
            (systemic["date"] == row.date) & (systemic["direction"] == row.direction)
        ]
        assert (keys["warehouse"] == row.warehouse).any() or (
            keys["category"] == CATEGORIES[row.product]
        ).any()


def test_a_sku_flagged_in_the_other_direction_is_not_covered(planted):

    _, _, systemic = planted
    anomalies = pd.DataFrame(
        [
            {
                "product": "SKU-000001",
                "warehouse": "WH-BOM-01",
                "date": day_of(110),
                "direction": "spike",
            },
            {
                "product": "SKU-000001",
                "warehouse": "WH-BOM-01",
                "date": day_of(110),
                "direction": "drop",
            },
        ]
    )

    assert sysa.cover(anomalies, systemic, CATEGORIES) == [
        None,
        "warehouse|WH-BOM-01|drop|2026-11-14".replace(
            "2026-11-14", str(day_of(110).date())
        ),
    ]


def test_the_larger_impact_wins_and_a_tie_goes_to_the_warehouse():

    base = {"severity": "high", "classification": "business_event"}
    systemic = pd.DataFrame(
        [
            {
                **base,
                "scope": "warehouse",
                "warehouse": "WH-BLR-01",
                "category": None,
                "direction": "drop",
                "date": day_of(1),
                "impact": 0.4,
            },
            {
                **base,
                "scope": "category",
                "warehouse": None,
                "category": "Grocery",
                "direction": "drop",
                "date": day_of(1),
                "impact": 0.9,
            },
        ]
    )
    anomalies = pd.DataFrame(
        [
            {
                "product": "SKU-000001",
                "warehouse": "WH-BLR-01",
                "date": day_of(1),
                "direction": "drop",
            }
        ]
    )
    categories = {"SKU-000001": "Grocery"}

    assert sysa.cover(anomalies, systemic, categories) == [
        "category|Grocery|drop|" + str(day_of(1).date())
    ]

    systemic.loc[1, "impact"] = 0.4

    assert sysa.cover(anomalies, systemic, categories) == [
        "warehouse|WH-BLR-01|drop|" + str(day_of(1).date())
    ]


def test_a_group_with_too_few_skus_is_never_systemic():

    sales, scores = build(
        [
            plant(
                "warehouse-wide drop",
                "warehouse",
                "WH-BOM-01",
                "drop",
                110,
                1,
                "business_event",
            )
        ]
    )
    few = sysa.detect_systemic(
        sales, scores, None, sysa.SystemicSettings(min_skus=200, min_flagged=5)
    )

    assert found(few, "warehouse", "WH-BOM-01", 110, 1).empty


def test_without_categories_only_warehouses_are_looked_at(planted):

    sales, scores, _ = planted
    only = sysa.detect_systemic(sales, scores, None)

    assert set(only["scope"]) == {"warehouse"}
    assert found(only, "warehouse", "WH-BOM-01", 110, 2).shape[0] == 2


def test_a_feed_that_is_simply_behind_at_the_end_is_not_a_gap():

    sales, _ = build([])
    last = sales["sale_date"].max()
    behind = sales[
        ~((sales["warehouse"] == "WH-DEL-01") & (sales["sale_date"] == last))
    ]
    scores, _ = detect(behind)
    systemic = sysa.detect_systemic(behind, scores, None)

    assert systemic[systemic["date"] == last].empty


def test_a_day_is_judged_without_its_future(planted):

    sales, _scores, full = planted
    cutoff = day_of(138)
    part = sales[pd.to_datetime(sales["sale_date"]) <= cutoff]
    part_scores, _ = detect(part)
    cut = sysa.detect_systemic(part, part_scores, CATEGORIES)

    columns = [
        "scope",
        "warehouse",
        "category",
        "direction",
        "date",
        "classification",
        "member_count",
        "severity",
    ]
    # The last day of the cut file is left out: a missing last day is not judged.
    left = full[full["date"] < cutoff][columns].reset_index(drop=True)
    right = cut[cut["date"] < cutoff][columns].reset_index(drop=True)

    assert len(left) > 0
    pd.testing.assert_frame_equal(left, right)


def test_load_categories_reads_text_files_and_counts_what_it_skips():

    frame = pd.DataFrame(
        {
            "sku_id": [
                "SKU-000001",
                "SKU-000002",
                " SKU-000003 ",
                "SKU-000004",
                "SKU-000001",
                None,
                "SKU-000006",
            ],
            "category": [
                "Grocery",
                "",
                "Apparel ",
                "x" * 65,
                "Other",
                "Grocery",
                "Grocery",
            ],
        }
    )
    mapping, skipped = sysa.load_categories(frame)

    assert mapping == {
        "SKU-000001": "Grocery",
        "SKU-000003": "Apparel",
        "SKU-000006": "Grocery",
    }
    assert skipped == 4

    master = pd.DataFrame({"product_code": ["PRD-10482"], "category": ["Electronics"]})

    assert sysa.load_categories(master)[0] == {"PRD-10482": "Electronics"}

    with pytest.raises(ValueError, match="category column"):
        sysa.load_categories(pd.DataFrame({"sku_id": ["SKU-000001"]}))


# ---------------------------------------------------------------------
# systemic incidents: events, ids, contract
# ---------------------------------------------------------------------


def systemic_payload(**changes):
    values = {
        "incident_id": "INC-b41e7f03a9d6",
        "sku_id": None,
        "warehouse_id": "WH-BOM-01",
        "incident_type": "systemic",
        "state": "open",
        "severity": "high",
        "first_seen": date(2026, 11, 16),
        "last_seen": date(2026, 11, 16),
        "anomaly_count": 1,
        "scope": "warehouse",
        "direction": "drop",
        "classification": "business_event",
        "member_count": 44,
    }
    values.update(changes)

    return incident_payload(**values)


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


def test_the_payloads_match_the_contract_and_its_examples(validator):

    warehouse = build_incident_event(systemic_payload(), occurred_at=NOW)
    category = build_incident_event(
        systemic_payload(
            scope="category",
            category="Electronics",
            warehouse_id=None,
            direction="spike",
            classification="data_issue",
            member_count=0,
        ),
        occurred_at=NOW,
    )

    for event in (warehouse, category):
        assert list(validator.iter_errors(event)) == []

    schema = json.loads(
        (ROOT / "contracts/events/anomaly.incident.v1.json").read_text(encoding="utf-8")
    )

    # The systemic examples, the shrinkage one added in #501 and the one with
    # an explanation added in R16-K10.
    assert len(schema["examples"]) == 4

    for example in schema["examples"]:
        assert list(validator.iter_errors(example)) == []

    # The old example (a SKU drop) is still valid: the contract only grew.
    old = json.loads(
        (ROOT / "contracts/events/examples/anomaly.incident.v1.json").read_text(
            encoding="utf-8"
        )
    )

    assert list(validator.iter_errors(old)) == []


def test_the_contract_refuses_an_incomplete_systemic_incident(validator):

    good = build_incident_event(systemic_payload(), occurred_at=NOW)

    for field in (
        "scope",
        "direction",
        "classification",
        "member_count",
        "warehouse_id",
    ):
        broken = json.loads(json.dumps(good))
        del broken["payload"][field]
        assert list(validator.iter_errors(broken)), field

    no_category = json.loads(json.dumps(good))
    no_category["payload"].update({"scope": "category"})
    del no_category["payload"]["warehouse_id"]
    assert list(validator.iter_errors(no_category))

    bad_class = json.loads(json.dumps(good))
    bad_class["payload"]["classification"] = "outage"
    assert list(validator.iter_errors(bad_class))


def test_the_payload_builder_refuses_what_the_contract_refuses():

    for changes in (
        {"scope": "lane"},
        {"scope": "category"},  # no category
        {"warehouse_id": "BLR1"},
        {"direction": "flat"},
        {"classification": "outage"},
        {"member_count": -1},
        {"member_count": True},
        {"sku_id": "SKU-000001"},
        {"scope": "category", "category": "x" * 65, "warehouse_id": None},
        {"scope": "category", "category": "Grocery"},  # warehouse_id too
    ):
        with pytest.raises(ValueError):
            systemic_payload(**changes)

    with pytest.raises(ValueError):
        incident_payload(
            incident_id="INC-0123456789ab",
            sku_id="SKU-000001",
            warehouse_id="WH-BLR-01",
            incident_type="drop",
            state="open",
            severity="low",
            first_seen=date(2026, 3, 1),
            last_seen=date(2026, 3, 1),
            anomaly_count=1,
            category="Grocery",
        )


def test_the_incident_id_is_stable_and_depends_on_the_key():

    first = date(2026, 11, 16)
    base = {"scope": "warehouse", "direction": "drop"}
    one = make_incident_id(None, "WH-BOM-01", "systemic", first, **base)

    assert one == make_incident_id(None, "WH-BOM-01", "systemic", first, **base)
    assert one != make_incident_id(
        None, "WH-BOM-01", "systemic", first, scope="warehouse", direction="spike"
    )
    assert one != make_incident_id(
        None, "WH-BOM-01", "systemic", first + timedelta(days=1), **base
    )
    assert one != make_incident_id(
        None,
        None,
        "systemic",
        first,
        scope="category",
        category="Grocery",
        direction="drop",
    )


def test_the_kafka_key_is_the_warehouse_or_the_category():

    warehouse = build_incident_event(systemic_payload(), occurred_at=NOW)
    category = build_incident_event(
        systemic_payload(scope="category", category="Grocery", warehouse_id=None),
        occurred_at=NOW,
    )

    assert event_key(warehouse) == "warehouse|WH-BOM-01"
    assert event_key(category) == "category|Grocery"


# ---------------------------------------------------------------------
# incident grouping (sqlite, like the other incident tests)
# ---------------------------------------------------------------------


class Collect:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


def make_engine(folder):
    eng = sa.create_engine(f"sqlite:///{folder / 'main.db'}")

    @sa.event.listens_for(eng, "connect")
    def attach(dbapi_connection, record):
        dbapi_connection.execute(
            f"ATTACH DATABASE '{folder / 'anomaly.db'}' AS anomaly"
        )

    store.metadata.create_all(eng)

    return eng


@pytest.fixture
def engine(tmp_path):
    eng = make_engine(tmp_path)

    yield eng

    eng.dispose()


START = date(2026, 3, 1)


def d(n):
    return START + timedelta(days=n)


def systemic_frame(
    days,
    warehouse="WH-BOM-01",
    direction="drop",
    classification="business_event",
    count=40,
    severity="high",
):
    rows = [
        {
            "scope": "warehouse",
            "warehouse": warehouse,
            "category": None,
            "direction": direction,
            "date": pd.Timestamp(d(n)),
            "severity": severity,
            "classification": classification,
            "member_count": count,
            "reason": f"day {n}",
        }
        for n in days
    ]

    return pd.DataFrame(
        rows, columns=sysa.COLUMNS[:6] + ["classification", "member_count", "reason"]
    )


def sku_frame(days, link=None, sku="SKU-000001", warehouse="WH-BOM-01"):
    rows = [
        {
            "product": sku,
            "warehouse": warehouse,
            "direction": "drop",
            "date": pd.Timestamp(d(n)),
            "severity": "medium",
            "systemic_incident_id": link,
        }
        for n in days
    ]

    return pd.DataFrame(
        rows,
        columns=[
            "product",
            "warehouse",
            "direction",
            "date",
            "severity",
            "systemic_incident_id",
        ],
    )


def run_systemic(engine, frame, as_of, publisher=None, **kwargs):
    return inc.track(
        engine,
        frame,
        pd.Timestamp(d(as_of)),
        publisher=publisher or Collect(),
        now=NOW,
        family=inc.SYSTEMIC,
        **kwargs,
    )


def run_sku(engine, frame, as_of, publisher=None):
    return inc.track(
        engine, frame, pd.Timestamp(d(as_of)), publisher=publisher or Collect(), now=NOW
    )


def test_systemic_days_make_one_incident_with_the_latest_classification(engine):

    publisher = Collect()
    first = run_systemic(engine, systemic_frame([1, 2], count=40), 2, publisher)

    assert (first["opened"], first["events_sent"]) == (1, 1)

    later = systemic_frame([3], classification="data_issue", count=12)
    second = run_systemic(
        engine, pd.concat([systemic_frame([1, 2], count=40), later]), 3, publisher
    )

    assert (second["opened"], second["updated"]) == (0, 1)

    with engine.connect() as conn:
        rows = store.unresolved_incidents(conn, ("systemic",))
        days = (
            conn.execute(
                sa.select(store.incident_days).order_by(store.incident_days.c.day)
            )
            .mappings()
            .all()
        )

    assert len(rows) == 1
    incident = rows[0]
    assert (incident["type"], incident["scope"], incident["direction"]) == (
        "systemic",
        "warehouse",
        "drop",
    )
    assert (
        incident["classification"],
        incident["member_count"],
        incident["anomaly_count"],
    ) == ("data_issue", 12, 3)
    assert [(x["classification"], x["member_count"]) for x in days] == [
        ("business_event", 40),
        ("business_event", 40),
        ("data_issue", 12),
    ]
    assert days[0]["reason"] == "day 1"

    last = publisher.events[-1]["payload"]
    assert last["type"] == "systemic" and last["state"] == "updated"
    assert (last["classification"], last["member_count"], last["warehouse_id"]) == (
        "data_issue",
        12,
        "WH-BOM-01",
    )
    assert "sku_id" not in last


def test_systemic_incidents_resolve_and_may_reopen_at_once(engine):

    run_systemic(engine, systemic_frame([1]), 1)
    resolved = run_systemic(engine, systemic_frame([1]), 9)

    assert resolved["resolved"] == 1

    # No cooldown: a systemic day is never left without an incident.
    again = run_systemic(
        engine,
        pd.concat([systemic_frame([1]), systemic_frame([10], severity="low")]),
        10,
    )

    assert again["opened"] == 1
    assert again["suppressed_by_cooldown"] == 0


def test_the_directions_are_separate_incidents_and_runs_do_not_resolve_each_other(
    engine,
):

    run_systemic(
        engine,
        pd.concat([systemic_frame([1]), systemic_frame([1], direction="spike")]),
        1,
    )
    run_sku(engine, sku_frame([1]), 1)

    # A sales run far later resolves its own family only.
    summary = run_sku(engine, sku_frame([1]), 30)

    assert summary["resolved"] == 1

    with engine.connect() as conn:
        states = {
            r["type"]: r["state"]
            for r in conn.execute(sa.select(store.incidents)).mappings()
        }
        systemic = [
            r["direction"]
            for r in conn.execute(
                sa.select(store.incidents).where(store.incidents.c.type == "systemic")
            ).mappings()
        ]

    assert sorted(systemic) == ["drop", "spike"]
    assert states["systemic"] == "open"


def test_an_invalid_systemic_row_is_skipped_and_counted(engine):

    frame = systemic_frame([1])
    broken = frame.assign(warehouse="BLR")
    summary = run_systemic(engine, pd.concat([frame, broken]), 1)

    assert (summary["opened"], summary["skipped_ids"]) == (1, 1)


def test_the_links_of_a_dry_run_are_known_but_nothing_is_stored(engine):

    summary = run_systemic(engine, systemic_frame([1]), 1, dry_run=True)

    assert len(summary["links"]) == 1
    assert summary["events_sent"] == 0

    with engine.connect() as conn:
        assert store.is_empty(conn)


def test_covered_sku_days_are_stored_with_their_link_but_send_no_event(engine):

    publisher = Collect()
    summary = run_systemic(engine, systemic_frame([1, 2]), 2, publisher)
    link = summary["links"][("warehouse", "WH-BOM-01", "drop", d(1))]
    sku_events = Collect()
    sku = run_sku(engine, sku_frame([1, 2], link=link), 2, sku_events)

    assert sku["opened"] == 1
    assert sku["events_created"] == 0
    assert sku["events_withheld_covered"] == 1
    assert sku_events.events == []

    with engine.connect() as conn:
        days = (
            conn.execute(
                sa.select(store.incident_days.c.systemic_incident_id).where(
                    store.incident_days.c.incident_id != link
                )
            )
            .scalars()
            .all()
        )

    assert days == [link, link]


def test_a_sku_incident_is_announced_when_a_day_is_not_covered_and_told_when_it_resolves(
    engine,
):

    publisher = Collect()
    link = run_systemic(engine, systemic_frame([1, 2, 3]), 3)["links"][
        ("warehouse", "WH-BOM-01", "drop", d(1))
    ]

    # Covered at first: nothing is sent. Then an uncovered day: it is announced.
    run_sku(engine, sku_frame([1, 2], link=link), 2, publisher)
    assert publisher.events == []

    both = pd.concat([sku_frame([1, 2], link=link), sku_frame([3], link=None)])
    run_sku(engine, both, 3, publisher)

    assert [e["payload"]["state"] for e in publisher.events] == ["open"]
    assert publisher.events[0]["payload"]["anomaly_count"] == 3

    # A later covered day does not send an update ...
    more = pd.concat([both, sku_frame([4], link=link)])
    systemic = run_systemic(engine, systemic_frame([1, 2, 3, 4]), 4)
    run_sku(engine, more, 4, publisher)
    assert len(publisher.events) == 1
    assert systemic["links"]

    # ... but an announced incident is told when it resolves.
    run_sku(engine, more, 20, publisher)

    assert [e["payload"]["state"] for e in publisher.events] == ["open", "resolved"]


def test_a_covered_incident_that_was_never_announced_stays_silent_when_it_resolves(
    engine,
):

    publisher = Collect()
    link = run_systemic(engine, systemic_frame([1]), 1)["links"][
        ("warehouse", "WH-BOM-01", "drop", d(1))
    ]
    run_sku(engine, sku_frame([1], link=link), 1, publisher)
    run_sku(engine, sku_frame([1], link=link), 20, publisher)

    assert publisher.events == []

    with engine.connect() as conn:
        state = conn.execute(
            sa.select(store.incidents.c.state).where(store.incidents.c.type == "drop")
        ).scalar()

    assert state == "resolved"


# ---------------------------------------------------------------------
# the batch job end to end
# ---------------------------------------------------------------------


def job(engine, tmp_path, sales, categories=CATEGORIES, **kwargs):
    sales_publisher, incident_publisher = Collect(), Collect()
    ledger = batch.PublishedLedger(tmp_path / "ledger.jsonl")

    try:
        summary = batch.run(
            sales,
            sales_publisher,
            ledger,
            incident_engine=engine,
            incident_publisher=incident_publisher,
            categories=categories,
            **kwargs,
        )
    finally:
        ledger.close()

    return summary, sales_publisher.events, incident_publisher.events


@pytest.fixture(scope="module")
def small_sales():
    sales, _ = build(PLANTS)

    return sales


def test_covered_sku_alerts_are_suppressed_linked_and_still_queryable(
    engine, tmp_path, small_sales
):

    summary, sales_events, incident_events = job(engine, tmp_path, small_sales)
    results = summary["results"]
    starts = results[results["incident_start"]]
    covered = starts[starts["systemic_incident_id"].notna()]

    assert summary["systemic"]["found"] == 7
    assert summary["suppressed"] == len(covered) > 40

    # The suppressed alerts were not published, the others were.
    sent = {
        (e["payload"]["sku_id"], e["payload"]["warehouse_id"], e["payload"]["date"])
        for e in sales_events
    }
    covered_keys = {
        (r.product, r.warehouse, str(r.date.date())) for r in covered.itertuples()
    }
    local_keys = {
        (r.product, r.warehouse, str(r.date.date()))
        for r in starts[starts["systemic_incident_id"].isna()].itertuples()
    }

    assert sent.isdisjoint(covered_keys)
    assert sent == local_keys

    # The ledger remembers them as suppressed, so a re-run sends nothing new.
    lines = [
        json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()
    ]
    assert sum(1 for x in lines if x.get("status") == "suppressed") == len(covered)

    # One systemic event per systemic incident, none per covered SKU day.
    systemic_events = [e for e in incident_events if e["payload"]["type"] == "systemic"]
    assert {e["payload"]["classification"] for e in systemic_events} == {
        "business_event",
        "data_issue",
    }
    assert len(systemic_events) == 5

    # Still queryable: the SKU anomaly days carry the link ...
    link = covered.iloc[0]["systemic_incident_id"]
    page = incident_queries.list_anomalies(engine, systemic_incident_id=link, limit=500)

    assert page["total"] > 0
    assert {item["systemic_incident_id"] for item in page["items"]} == {link}
    assert {item["type"] for item in page["items"]} <= {"drop", "spike"}

    # ... and the systemic incident has its own days with the reason.
    detail = incident_queries.get_incident(engine, link)

    assert detail["type"] == "systemic"
    assert detail["classification"] in ("business_event", "data_issue")
    assert detail["anomalies"][0]["reason"]
    assert detail["anomalies"][0]["member_count"] > 0

    # All covered SKU days (not only the alert starts) are stored.
    all_covered = int(results["systemic_incident_id"].notna().sum())
    stored = (
        engine.connect()
        .execute(
            sa.select(sa.func.count())
            .select_from(store.incident_days)
            .where(store.incident_days.c.systemic_incident_id.isnot(None))
        )
        .scalar()
    )

    assert stored == all_covered


def test_a_rerun_sends_and_stores_nothing_new(engine, tmp_path, small_sales):

    job(engine, tmp_path, small_sales)

    with engine.connect() as conn:
        before = conn.execute(
            sa.select(sa.func.count()).select_from(store.incident_days)
        ).scalar()

    summary, sales_events, incident_events = job(engine, tmp_path, small_sales)

    with engine.connect() as conn:
        after = conn.execute(
            sa.select(sa.func.count()).select_from(store.incident_days)
        ).scalar()

    assert sales_events == [] and incident_events == []
    assert before == after
    assert summary["suppressed"] == 0
    assert summary["already_suppressed"] > 40


def test_a_dry_run_reports_the_same_suppression_and_changes_nothing(
    engine, tmp_path, small_sales
):

    summary, _, _ = job(engine, tmp_path, small_sales, dry_run=True)

    assert summary["suppressed"] > 40
    assert not (tmp_path / "ledger.jsonl").read_text()

    with engine.connect() as conn:
        assert store.is_empty(conn)


def test_without_incident_tracking_nothing_is_suppressed(tmp_path, small_sales):

    publisher = Collect()
    ledger = batch.PublishedLedger(tmp_path / "ledger.jsonl")
    summary = batch.run(small_sales, publisher, ledger, categories=CATEGORIES)
    ledger.close()

    assert summary["systemic"]["found"] == 7
    assert summary["systemic"]["covered"] > 100
    assert summary["suppressed"] == 0
    assert len(publisher.events) == summary["new"] == summary["incidents"]


def test_the_systemic_pass_can_be_turned_off(engine, tmp_path, small_sales):

    summary, _, incident_events = job(engine, tmp_path, small_sales, systemic=False)

    assert summary["systemic"]["enabled"] is False
    assert summary["suppressed"] == 0
    assert all(e["payload"]["type"] != "systemic" for e in incident_events)


def test_if_the_systemic_pass_fails_every_sku_alert_goes_out(
    engine, tmp_path, small_sales, monkeypatch
):

    def boom(*args, **kwargs):
        raise RuntimeError("bad data")

    monkeypatch.setattr(sysa, "detect_systemic", boom)
    summary, sales_events, _ = job(engine, tmp_path, small_sales)

    assert summary["systemic"]["error"] == "RuntimeError"
    assert summary["suppressed"] == 0
    assert len(sales_events) == summary["incidents"]


def test_if_systemic_tracking_fails_no_alert_is_suppressed(
    engine, tmp_path, small_sales, monkeypatch
):

    real = inc.track

    def track(*args, **kwargs):
        if kwargs.get("family") == inc.SYSTEMIC:
            raise RuntimeError("database down")

        return real(*args, **kwargs)

    monkeypatch.setattr(inc, "track", track)
    summary, sales_events, _ = job(engine, tmp_path, small_sales)

    assert summary["systemic"]["error"] == "RuntimeError"
    assert summary["suppressed"] == 0
    assert len(sales_events) == summary["incidents"]


def test_the_ledger_keeps_the_three_kinds_apart(tmp_path):

    ledger = batch.PublishedLedger(tmp_path / "l.jsonl")
    ledger.suppress("a")
    ledger.skip("b")
    ledger.add("c", "id")
    ledger.close()

    again = batch.PublishedLedger(tmp_path / "l.jsonl")

    assert "a" in again and again.was_suppressed("a") and not again.was_skipped("a")
    assert again.was_skipped("b") and not again.was_suppressed("b")
    assert not again.was_suppressed("c") and not again.was_skipped("c")
    assert len(again) == 1  # only the published one
    assert not again.is_empty()
    again.close()


def test_the_command_line_reads_categories_and_writes_the_systemic_anomalies(
    tmp_path, small_sales, capsys
):

    sales_file = tmp_path / "sales.csv"
    small_sales.to_csv(sales_file, index=False)
    products = tmp_path / "products.csv"
    pd.DataFrame(
        {"sku_id": list(CATEGORIES), "category": list(CATEGORIES.values())}
    ).to_csv(products, index=False)
    out = tmp_path / "systemic.csv"

    batch.main(
        [
            "--input",
            str(sales_file),
            "--ledger",
            str(tmp_path / "ledger.jsonl"),
            "--publish-all",
            "--no-kafka",
            "--events-log",
            str(tmp_path / "events.jsonl"),
            "--categories",
            str(products),
            "--systemic-out",
            str(out),
        ]
    )

    written = pd.read_csv(out)
    line = capsys.readouterr().out

    assert len(written) == 7
    assert set(written["scope"]) == {"warehouse", "category"}
    assert "systemic: 7 found" in line


def test_the_command_line_refuses_categories_without_the_systemic_pass(tmp_path):

    products = tmp_path / "products.csv"
    pd.DataFrame({"sku_id": ["SKU-000001"], "category": ["Grocery"]}).to_csv(
        products, index=False
    )

    with pytest.raises(SystemExit):
        batch.main(
            [
                "--input",
                str(products),
                "--categories",
                str(products),
                "--no-systemic",
                "--dry-run",
            ]
        )

    with pytest.raises(SystemExit):
        batch.main(
            [
                "--input",
                str(products),
                "--categories",
                str(tmp_path / "missing.csv"),
                "--dry-run",
            ]
        )


# ---------------------------------------------------------------------
# the query API for systemic incidents
# ---------------------------------------------------------------------


@pytest.fixture
def client(engine):
    app.dependency_overrides[query_routes.read_engine] = lambda: engine
    app.dependency_overrides[query_auth.verify_service_caller] = lambda: {
        "authenticated": True,
        "service": "gateway-bff",
        "auth_type": "api_key",
    }

    yield TestClient(app)

    app.dependency_overrides.clear()


def test_the_api_lists_systemic_incidents_and_the_anomalies_they_cover(
    engine, tmp_path, small_sales, client
):

    job(engine, tmp_path, small_sales)

    incidents = client.get("/api/v1/incidents", params={"type": "systemic"}).json()
    by_scope = {i["scope"] for i in incidents["items"]}

    assert incidents["total"] == 5
    assert by_scope == {"warehouse", "category"}

    warehouse = next(
        i
        for i in incidents["items"]
        if i["scope"] == "warehouse" and i["classification"] == "business_event"
    )

    assert warehouse["sku_id"] is None and warehouse["direction"] == "drop"
    assert warehouse["warehouse_id"] == "WH-BOM-01"
    assert (
        client.get("/api/v1/incidents", params={"category": "Electronics"}).json()[
            "total"
        ]
        == 1
    )
    assert (
        client.get(
            "/api/v1/incidents",
            params={"warehouse_id": "WH-BOM-01", "type": "systemic"},
        ).json()["total"]
        >= 1
    )

    detail = client.get(f"/api/v1/incidents/{warehouse['incident_id']}").json()

    assert detail["anomalies"][0]["classification"] == "business_event"

    covered = client.get(
        "/api/v1/anomalies",
        params={"systemic_incident_id": warehouse["incident_id"], "limit": 500},
    ).json()

    assert covered["total"] > 20
    assert all(
        item["sku_id"] and item["systemic_incident_id"] == warehouse["incident_id"]
        for item in covered["items"]
    )
    assert (
        client.get(
            "/api/v1/anomalies", params={"systemic_incident_id": "nope"}
        ).status_code
        == 422
    )
    assert client.get("/api/v1/anomalies", params={"category": ""}).status_code == 422


def test_the_systemic_example_in_the_openapi_contract_names_real_fields(
    client, engine, tmp_path, small_sales
):

    job(engine, tmp_path, small_sales)
    real = client.get("/api/v1/incidents", params={"type": "systemic"}).json()["items"][
        0
    ]

    for field in (
        "incident_id",
        "type",
        "scope",
        "warehouse_id",
        "category",
        "direction",
        "classification",
        "member_count",
    ):
        assert field in real


@pytest.mark.parametrize("missing", [None, float("nan"), pd.NA])
def test_a_missing_link_is_never_read_as_a_link(missing):
    assert inc._clean(missing) is None
    assert inc._clean("INC-0123456789ab") == "INC-0123456789ab"
