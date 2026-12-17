"""Client-scale runs (R16-K8): incremental, parallel, resumable. Synthetic data only."""

import itertools
import json

import numpy as np
import pandas as pd
import pytest

from src import scale_generator, scale_runner, scale_scoring, scale_state
from src.sales_anomaly import detect as detect_v1
from src.sales_anomaly_batch import PublishedLedger
from src.sales_anomaly_batch import run as batch_run
from src.sales_anomaly_v2 import detect as detect_v2

COLUMNS = [
    "product",
    "warehouse",
    "date",
    "quantity",
    "expected",
    "score",
    "severity",
    "direction",
]


class Sink:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)

    def close(self):
        pass


class FailingSink(Sink):
    """Fails on the n-th event before it is sent."""

    def __init__(self, fail_at):
        super().__init__()
        self.fail_at = fail_at

    def publish(self, event):
        if len(self.events) == self.fail_at:
            raise ConnectionError("broker down")

        super().publish(event)


@pytest.fixture(scope="module")
def sales(tmp_path_factory):
    """12 SKUs x 3 warehouses x 160 days with injected anomalies and feed gaps."""

    path = tmp_path_factory.mktemp("gen") / "sales.csv"
    scale_generator.generate(
        path, skus=12, warehouses=3, days=160, seed=7, anomaly_rate=0.2
    )
    frame = pd.read_csv(path, dtype=str)

    # A SKU that starts late: it becomes long enough to score mid-way.
    late = frame[(frame["sku_id"] == "SKU-000001") & (frame["date"] >= "2024-03-01")]
    frame = pd.concat([frame[frame["sku_id"] != "SKU-000001"], late], ignore_index=True)

    return frame.sort_values(["date", "sku_id", "warehouse_id"], ignore_index=True)


def split(frame, tmp_path, cuts):
    """Write the frame as consecutive files cut at the given dates."""

    files = []
    edges = ["0000", *cuts, "9999"]

    for i, (a, b) in enumerate(itertools.pairwise(edges)):
        part = frame[(frame["date"] >= a) & (frame["date"] < b)]
        path = tmp_path / f"part{i}.csv"
        part.to_csv(path, index=False)
        files.append(path)

    return files


def expected(frame, detect=detect_v1):
    scores, _ = detect(frame)
    out = scores[scores["is_anomaly"]].sort_values(["product", "warehouse", "date"])

    return out[COLUMNS].reset_index(drop=True)


def load(files, state, tmp_path, **options):
    """Run the files one after the other; returns (all result rows, sink, summaries)."""

    sink = Sink()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summaries = []
    rows = []

    try:
        for path in files:
            summary = scale_runner.run_scale(
                path,
                state,
                sink,
                ledger,
                workers=options.get("workers", 1),
                shards=options.get("shards", 4),
                full=options.get("full", False),
                version=options.get("version"),
            )
            summaries.append(summary)
            rows.append(summary["results"])
    finally:
        ledger.close()

    got = pd.concat(rows, ignore_index=True)

    return normalise(got), sink, summaries


def normalise(frame):
    out = frame.sort_values(["product", "warehouse", "date"])[COLUMNS].reset_index(
        drop=True
    )
    out["date"] = out["date"].astype("datetime64[us]")

    return out


def same(a, b):
    pd.testing.assert_frame_equal(
        a, b.assign(date=b["date"].astype("datetime64[us]")), check_dtype=False
    )


def test_one_full_load_equals_the_detector(sales, tmp_path):
    files = split(sales, tmp_path, [])
    got, _, _ = load(files, tmp_path / "state", tmp_path)

    assert len(got) > 5
    same(got, expected(sales))


def test_incremental_loads_equal_the_full_run(sales, tmp_path):
    # Cuts in odd places: inside the first 8 weeks, a week, a few days.
    files = split(
        sales, tmp_path, ["2024-02-10", "2024-03-20", "2024-03-27", "2024-04-30"]
    )
    got, _, summaries = load(files, tmp_path / "state", tmp_path)

    same(got, expected(sales))
    # Early loads score less: series are not long enough yet.
    days = [s["scale"]["days_scored"] for s in summaries]
    assert days[0] == 0 and days[-1] > 0


def test_an_incident_that_spans_two_loads_starts_once(sales, tmp_path):
    full = detect_v1(sales)[0]
    flagged = full[full["is_anomaly"]]

    # Cut on a day inside an incident (a flagged day that is not a run start).
    inside = flagged[~flagged["run_start"]]
    assert len(inside), "the fixture has no multi-day incident"
    cut = inside.iloc[0]["date"].strftime("%Y-%m-%d")

    files = split(sales, tmp_path, [cut])
    summary_rows = load(files, tmp_path / "state", tmp_path)[2]
    starts = sum(int(s["results"]["incident_start"].sum()) for s in summary_rows)

    assert starts == int(flagged["run_start"].sum())


def test_the_state_per_series_stays_small_for_v1(sales, tmp_path):
    state = tmp_path / "state"
    load(split(sales, tmp_path, ["2024-03-01"]), state, tmp_path)
    manifest = scale_state.read_manifest(state)

    for shard in range(manifest["shards"]):
        data = scale_state.load_shard(
            scale_state.shard_file(state, manifest["seq"], shard)
        )
        lengths = np.diff(data["offsets"])

        assert (lengths <= scale_runner.config.SCALE_CONTEXT_DAYS).all()


def test_loading_the_same_file_again_changes_nothing(sales, tmp_path):
    files = split(sales, tmp_path, [])
    state = tmp_path / "state"
    _, sink, _ = load(files, state, tmp_path)
    first = len(sink.events)
    again, sink2, summaries = load(files, state, tmp_path)

    assert summaries[0]["scale"]["late_rows"] == len(sales)
    assert summaries[0]["scale"]["days_scored"] == 0
    assert len(again) == 0 and len(sink2.events) == 0 and first > 0


def test_full_flag_rescores_everything_with_the_same_result(sales, tmp_path):
    files = split(sales, tmp_path, ["2024-03-15"])
    state = tmp_path / "state"
    load(files, state, tmp_path)

    # A full re-run over all the data in one file.
    whole = tmp_path / "whole.csv"
    sales.to_csv(whole, index=False)
    got, _, summaries = load([whole], state, tmp_path, full=True)

    assert summaries[0]["scale"]["full"] is True
    assert summaries[0]["scale"]["late_rows"] == 0
    same(got, expected(sales))


def test_parallel_and_single_worker_results_match(sales, tmp_path):
    files = split(sales, tmp_path, ["2024-03-15"])
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    one, sink1, _ = load(files, tmp_path / "s1", tmp_path / "a", workers=1)
    two, sink2, _ = load(files, tmp_path / "s2", tmp_path / "b", workers=2)

    pd.testing.assert_frame_equal(one, two)
    assert len(sink1.events) == len(sink2.events) > 0

    # The saved state is the same too.
    for shard in range(4):
        a = scale_state.load_shard(scale_state.shard_file(tmp_path / "s1", 2, shard))
        b = scale_state.load_shard(scale_state.shard_file(tmp_path / "s2", 2, shard))

        for name in a:
            np.testing.assert_array_equal(a[name], b[name])


def test_v2_incremental_equals_the_full_v2_run(tmp_path):
    path = tmp_path / "long.csv"
    scale_generator.generate(
        path, skus=4, warehouses=2, days=480, seed=3, anomaly_rate=0.3
    )
    frame = pd.read_csv(path, dtype=str)
    files = split(frame, tmp_path, ["2024-09-01", "2025-01-15"])
    got, _, _ = load(files, tmp_path / "state", tmp_path, version="v2")

    same(got, expected(frame, detect_v2))


def test_resume_after_a_crash_does_not_score_a_shard_twice(
    sales, tmp_path, monkeypatch
):
    state = tmp_path / "state"
    clean, clean_sink, _ = load(
        split(sales, tmp_path, []), tmp_path / "clean", tmp_path
    )
    (tmp_path / "r").mkdir()
    files = split(sales, tmp_path / "r", [])

    real = scale_scoring.score_shard
    calls = []

    def flaky(task):
        if len(calls) == 2 and not getattr(flaky, "done", False):
            flaky.done = True
            raise MemoryError("worker died")

        calls.append(task["shard"])

        return real(task)

    monkeypatch.setattr(scale_scoring, "score_shard", flaky)
    sink = Sink()
    ledger = PublishedLedger(tmp_path / "r" / "ledger.jsonl")

    with pytest.raises(MemoryError):
        scale_runner.run_scale(files[0], state, sink, ledger, workers=1, shards=4)

    assert (state / "run" / "run.json").exists()
    assert scale_state.read_manifest(state) is None and len(calls) == 2
    assert not sink.events

    summary = scale_runner.run_scale(files[0], state, sink, ledger, workers=1, shards=4)
    ledger.close()

    assert summary["scale"]["resumed"] is True
    assert summary["scale"]["shards_scored_now"] == 2
    assert sorted(calls) == [0, 1, 2, 3]  # every shard exactly once
    same(normalise(summary["results"]), clean)
    ids = [e["event_id"] for e in sink.events]
    assert len(ids) == len(set(ids)) == len(clean_sink.events)
    assert not (state / "run").exists()


def test_a_broker_failure_then_a_resume_sends_each_event_once(sales, tmp_path):
    state = tmp_path / "state"
    files = split(sales, tmp_path, [])
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    sink = FailingSink(fail_at=3)

    with pytest.raises(ConnectionError):
        scale_runner.run_scale(files[0], state, sink, ledger, workers=1, shards=4)

    sent = len(sink.events)
    assert sent == 3
    # Nothing was committed, so the days are still to be scored.
    assert scale_state.read_manifest(state) is None

    sink.fail_at = None
    summary = scale_runner.run_scale(files[0], state, sink, ledger, workers=1, shards=4)
    ledger.close()

    ids = [e["event_id"] for e in sink.events]
    assert len(ids) == len(set(ids))
    assert summary["already_published"] == sent
    assert scale_state.read_manifest(state)["seq"] == 1

    # And the next load of the same file sends nothing more.
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    scale_runner.run_scale(files[0], state, sink, ledger, workers=1, shards=4)
    ledger.close()
    assert len(sink.events) == len(ids)


def test_a_crash_after_the_commit_only_needs_the_cleanup(sales, tmp_path):
    state = tmp_path / "state"
    files = split(sales, tmp_path, [])
    sink = Sink()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    scale_runner.run_scale(files[0], state, sink, ledger, workers=1, shards=4)
    manifest = scale_state.read_manifest(state)

    # Put the run record back, as if the clean-up had not happened.
    (state / "run").mkdir()
    scale_state.write_json_atomic(
        state / "run" / "run.json",
        {
            "run_id": manifest["last_run_id"],
            "fingerprint": scale_runner.fingerprint(files),
            "full": False,
            "version": "v1",
            "seq": manifest["seq"],
        },
    )
    again = scale_runner.run_scale(files[0], state, sink, ledger, workers=1, shards=4)
    ledger.close()

    assert again["scale"]["resumed"] is False
    assert again["scale"]["days_scored"] == 0
    assert scale_state.read_manifest(state)["seq"] == manifest["seq"] + 1


def test_a_dry_run_changes_nothing(sales, tmp_path):
    state = tmp_path / "state"
    sink = Sink()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summary = scale_runner.run_scale(
        split(sales, tmp_path, [])[0],
        state,
        sink,
        ledger,
        dry_run=True,
        workers=1,
        shards=4,
    )
    ledger.close()

    assert summary["new"] > 0 and not sink.events
    assert scale_state.read_manifest(state) is None
    assert not (state / "run").exists()
    assert not list(state.glob("v*"))
    assert (tmp_path / "ledger.jsonl").read_text() == ""


def test_the_memory_limit_stops_the_run_and_it_can_be_resumed(
    sales, tmp_path, monkeypatch
):
    state = tmp_path / "state"
    files = split(sales, tmp_path, [])
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    sink = Sink()
    monkeypatch.setattr(scale_state, "peak_rss_mb", lambda: 5000.0)

    with pytest.raises(scale_runner.MemoryLimitExceeded, match="memory-limit"):
        scale_runner.run_scale(
            files[0], state, sink, ledger, workers=1, shards=4, memory_limit_mb=1000
        )

    monkeypatch.undo()
    summary = scale_runner.run_scale(
        files[0], state, sink, ledger, workers=1, shards=4, memory_limit_mb=1000
    )
    ledger.close()

    assert summary["scale"]["resumed"] is True
    assert summary["scale"]["shards_scored_now"] < 4  # the finished shard was kept


def test_workers_are_lowered_to_fit_the_memory_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(scale_state, "rss_mb", lambda: 200.0)

    assert scale_runner.plan_workers(8, 600, [], tmp_path) == 2
    assert scale_runner.plan_workers(8, 100, [], tmp_path) == 1
    assert scale_runner.plan_workers(2, 8000, [], tmp_path) == 2
    assert scale_runner.chunk_rows_for(1) == scale_runner.config.SCALE_CHUNK_ROWS_MIN
    assert (
        scale_runner.chunk_rows_for(10**6) == scale_runner.config.SCALE_CHUNK_ROWS_MAX
    )


def test_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("ANOMALY_SCALE_WORKERS", "3")
    monkeypatch.setenv("ANOMALY_SCALE_MEMORY_LIMIT_MB", "512")

    assert scale_runner.configured_workers() == 3
    assert scale_runner.configured_memory_limit_mb() == 512.0
    assert scale_runner.configured_workers(0) >= 1

    with pytest.raises(ValueError):
        scale_runner.configured_workers(-1)

    with pytest.raises(ValueError):
        scale_runner.configured_memory_limit_mb(0)


def test_bad_rows_and_column_aliases_are_handled_like_the_detector(tmp_path):
    rows = ["sale_date,sku,warehouse_code,quantity"]

    for day in pd.date_range("2024-01-01", periods=70):
        rows.append(f"{day:%Y-%m-%d},SKU-000001,WH-BLR-01,{10 + day.weekday()}")

    rows += [
        "not-a-date,SKU-000001,WH-BLR-01,5",
        "2024-01-05,SKU-000001,WH-BLR-01,abc",
        "2024-01-05, ,WH-BLR-01,3",
        "2024-01-05,SKU-000001,WH-BLR-01,-4",
    ]
    rows.append("2024-03-05,SKU-000001,WH-BLR-01,400")  # a spike on a new day
    path = tmp_path / "odd.csv"
    path.write_text("\n".join(rows) + "\n")

    sink = Sink()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    summary = scale_runner.run_scale(
        path, tmp_path / "state", sink, ledger, workers=1, shards=2
    )
    ledger.close()
    reference, _ = detect_v1(pd.read_csv(path, dtype=str))

    assert summary["scale"]["bad_rows"] == 4
    assert len(summary["results"]) == int(reference["is_anomaly"].sum())


def test_batch_run_with_scores_needs_the_matching_options(tmp_path):
    ledger = PublishedLedger(tmp_path / "l.jsonl")
    scores = scale_runner._empty_scores()

    with pytest.raises(ValueError, match="as_of"):
        batch_run(None, Sink(), ledger, scores=scores, systemic=False)

    with pytest.raises(ValueError, match="systemic=False"):
        batch_run(None, Sink(), ledger, scores=scores, as_of="2024-01-01")

    ledger.close()


def test_ledger_skip_many_is_one_write_and_counts_as_seen(tmp_path):
    ledger = PublishedLedger(tmp_path / "l.jsonl")
    ledger.skip_many(["a|b|2024-01-01", "c|d|2024-01-02"])
    ledger.skip_many([])
    ledger.close()

    again = PublishedLedger(tmp_path / "l.jsonl")

    assert "a|b|2024-01-01" in again and again.was_skipped("c|d|2024-01-02")
    again.close()


def test_the_generator_is_deterministic_and_in_the_client_format(tmp_path):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    info = scale_generator.generate(a, skus=5, warehouses=3, days=100, seed=1)
    scale_generator.generate(b, skus=5, warehouses=3, days=100, seed=1)
    frame = pd.read_csv(a, dtype=str)

    assert a.read_bytes() == b.read_bytes()
    assert list(frame.columns) == [
        "date",
        "sku_id",
        "warehouse_id",
        "quantity_sold",
        "unit_price",
    ]
    assert frame["sku_id"].str.fullmatch(r"SKU-[0-9]{6}").all()
    assert frame["warehouse_id"].str.fullmatch(r"WH-[A-Z]{3}-[0-9]{2}").all()
    assert frame["sku_id"].nunique() * frame["warehouse_id"].nunique() == 15
    assert frame["date"].nunique() == 100
    assert (frame["quantity_sold"].astype(int) >= 0).all()
    # Feed-gap days: a warehouse sends nothing, so rows are fewer than the full grid.
    assert info["rows"] == len(frame) < 5 * 3 * 100
    assert (tmp_path / "a.csv.truth.csv").exists()


def test_the_cli_runs_a_load_and_prints_a_summary(sales, tmp_path, capsys):
    path = split(sales, tmp_path, [])[0]

    scale_runner.main(
        [
            "--input",
            str(path),
            "--state-dir",
            str(tmp_path / "state"),
            "--ledger",
            str(tmp_path / "ledger.jsonl"),
            "--last-days",
            "7",
            "--no-kafka",
            "--events-log",
            str(tmp_path / "events.jsonl"),
            "--workers",
            "1",
            "--shards",
            "4",
            "--results-out",
            str(tmp_path / "results.csv"),
        ]
    )
    out = capsys.readouterr().out

    assert "rows read: " in out and "series: " in out
    assert (tmp_path / "results.csv").exists()
    events = [
        json.loads(line)
        for line in (tmp_path / "events.jsonl").read_text().splitlines()
    ]
    assert (
        all(e["event_type"] == "anomaly.sales.detected" for e in events) or events == []
    )

    with pytest.raises(SystemExit):
        scale_runner.main(
            [
                "--input",
                str(path),
                "--state-dir",
                str(tmp_path / "s2"),
                "--ledger",
                str(tmp_path / "new.jsonl"),
                "--no-kafka",
                "--events-log",
                str(tmp_path / "e.jsonl"),
            ]
        )  # empty ledger, no window


def test_state_of_another_detector_version_is_refused(sales, tmp_path):
    state = tmp_path / "state"
    files = split(sales, tmp_path, [])
    load(files, state, tmp_path, workers=1)

    with pytest.raises(scale_state.StateError, match="--full"):
        scale_runner.run_scale(
            files[0],
            state,
            Sink(),
            PublishedLedger(tmp_path / "x.jsonl"),
            version="v2",
            workers=1,
        )


def test_incident_tracking_works_with_the_scale_path_and_a_resume(sales, tmp_path):
    from tests.test_sales_incidents import sqlite_engine

    engine = sqlite_engine(tmp_path)
    state = tmp_path / "state"
    files = split(sales, tmp_path, ["2024-03-20"])
    incident_sink = Sink()
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    results = []

    for path in files:
        summary = scale_runner.run_scale(
            path,
            state,
            Sink(),
            ledger,
            workers=1,
            shards=4,
            incident_engine=engine,
            incident_publisher=incident_sink,
        )
        results.append(summary)

    ledger.close()

    tracking = results[-1]["incident_tracking"]
    assert tracking is not None and "incident_error" not in results[-1]
    ids = [e["event_id"] for e in incident_sink.events]
    assert ids and len(ids) == len(set(ids))


def test_a_run_in_the_main_process_counts_its_memory_once(monkeypatch):
    monkeypatch.setattr(scale_state, "peak_rss_mb", lambda: 300.0)
    monkeypatch.setattr(scale_state, "rss_mb", lambda: 100.0)

    scale_runner._check_memory(400, 0, [300.0])  # the same process, once

    with pytest.raises(scale_runner.MemoryLimitExceeded):
        scale_runner._check_memory(400, 2, [200.0])  # 100 now + 2 x 200

    scale_runner._check_memory(600, 2, [200.0])


def test_two_rows_of_one_day_are_summed_like_the_detector(tmp_path):
    rows = ["date,sku_id,warehouse_id,quantity_sold"]

    for day in pd.date_range("2024-01-01", periods=80):
        rows.append(f"{day:%Y-%m-%d},SKU-000001,WH-BLR-01,10.1")
        rows.append(f"{day:%Y-%m-%d},SKU-000001,WH-BLR-01,0.7")

    rows.append("2024-03-21,SKU-000001,WH-BLR-01,300.3")
    rows.append("2024-03-21,SKU-000001,WH-BLR-01,0.2")
    path = tmp_path / "dups.csv"
    path.write_text("\n".join(rows) + "\n")
    got, _, _ = load([path], tmp_path / "state", tmp_path)

    same(got, expected(pd.read_csv(path, dtype=str)))
    assert len(got) >= 1


def test_a_name_with_a_tab_is_a_bad_row_not_a_crash(tmp_path):
    rows = ["date,sku_id,warehouse_id,quantity_sold"]
    rows += [
        f"{d:%Y-%m-%d},SKU-000001,WH-BLR-01,5"
        for d in pd.date_range("2024-01-01", periods=70)
    ]
    rows.append('2024-03-11,"SKU\t9",WH-BLR-01,5')
    path = tmp_path / "tab.csv"
    path.write_text("\n".join(rows) + "\n")
    ledger = PublishedLedger(tmp_path / "l.jsonl")
    summary = scale_runner.run_scale(
        path, tmp_path / "state", Sink(), ledger, workers=1, shards=2
    )
    ledger.close()

    assert summary["scale"]["bad_rows"] == 1


def test_a_dry_run_does_not_throw_away_an_unfinished_run(sales, tmp_path, monkeypatch):
    state = tmp_path / "state"
    files = split(sales, tmp_path, [])
    real = scale_scoring.score_shard
    calls = []

    def flaky(task):
        calls.append(1)

        if len(calls) == 3:
            raise MemoryError("died")

        return real(task)

    monkeypatch.setattr(scale_scoring, "score_shard", flaky)
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")

    with pytest.raises(MemoryError):
        scale_runner.run_scale(files[0], state, Sink(), ledger, workers=1, shards=4)

    with pytest.raises(scale_state.StateError, match="unfinished"):
        scale_runner.run_scale(
            files[0], state, Sink(), ledger, workers=1, shards=4, dry_run=True
        )

    assert (state / "run" / "run.json").exists()
    ledger.close()


def test_stale_shard_files_of_a_dropped_run_do_not_become_state(sales, tmp_path):
    state = tmp_path / "state"
    files = split(sales, tmp_path, [])
    stale = scale_state.version_dir(state, 1)
    stale.mkdir(parents=True)
    scale_state.save_arrays(
        stale / "shard-0003.npz",
        scale_state.EMPTY_SHARD
        | {
            "sku": np.array(["SKU-999999"]),
            "wh": np.array(["WH-XXX-01"]),
            "tail_start": np.array([0], dtype=np.int32),
            "n_days": np.array([1], dtype=np.int32),
            "eligible": np.array([False]),
            "offsets": np.array([0, 1]),
            "values": np.array([1.0]),
        },
    )
    ledger = PublishedLedger(tmp_path / "ledger.jsonl")
    scale_runner.run_scale(files[0], state, Sink(), ledger, workers=1, shards=1)
    ledger.close()
    manifest = scale_state.read_manifest(state)
    names = set()

    for shard in range(manifest["shards"]):
        names |= set(
            scale_state.load_shard(
                scale_state.shard_file(state, manifest["seq"], shard)
            )["sku"]
        )

    assert "SKU-999999" not in names
