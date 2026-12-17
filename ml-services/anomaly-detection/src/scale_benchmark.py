"""
Benchmark of the client-scale run (R16-K8). Synthetic data only.

Steps (each timed, with the memory the run used):
  1. generate  5,000 SKUs x 20 warehouses x 730 days + one more week, written
               as two files (src/scale_generator.py); skipped when they exist
  2. full      --full run over the 730 days
  3. week      incremental run over the new week
  4. again     the same week loaded a second time (must score nothing)
  5. verify    optional: score a sample of SKUs with the plain detector over
               the whole history and compare with the runs above (exact)

Run (from ml-services/anomaly-detection):
    python -m src.scale_benchmark --workdir output/scale_benchmark
    python -m src.scale_benchmark --workdir output/scale_benchmark --skus 500 --days 200   # quick check

The result is printed and written to <workdir>/benchmark.json. Memory is the
sum over this process and its workers, sampled every half second (needs the
psutil package; without it the peaks the runs report themselves are shown).
"""

import argparse
import json
import os
import platform
import threading
import time
from pathlib import Path

import pandas as pd

from . import config, scale_generator, scale_runner
from .sales_anomaly import detect
from .sales_anomaly_batch import JsonlEventLog, PublishedLedger


class TreeMemory:
    """Peak memory of this process and its children, sampled in a thread."""

    def __init__(self):
        self.peak_mb = None
        self._stop = threading.Event()
        self._thread = None

        try:
            import psutil

            self._psutil = psutil
        except ImportError:
            self._psutil = None

    def _sample(self):
        me = self._psutil.Process()

        while not self._stop.is_set():
            try:
                total = me.memory_info().rss + sum(
                    child.memory_info().rss for child in me.children(recursive=True)
                )
                self.peak_mb = max(self.peak_mb or 0, total / 1e6)
            except self._psutil.Error:
                pass

            self._stop.wait(0.5)

    def __enter__(self):
        if self._psutil is not None:
            self._thread = threading.Thread(target=self._sample, daemon=True)
            self._thread.start()

        return self

    def __exit__(self, *exc):
        self._stop.set()

        if self._thread is not None:
            self._thread.join()


def timed_run(label, files, state, work, args, full):
    ledger = PublishedLedger(work / f"ledger_{label}.jsonl")
    events = JsonlEventLog(work / f"events_{label}.jsonl")
    started = time.perf_counter()

    with TreeMemory() as memory:
        try:
            summary = scale_runner.run_scale(
                files,
                state,
                events,
                ledger,
                last_days=7,
                full=full,
                workers=args.workers,
                memory_limit_mb=args.memory_limit_mb,
            )
        finally:
            ledger.close()
            events.close()

    seconds = time.perf_counter() - started
    scale = summary["scale"]

    return summary, {
        "seconds": round(seconds, 1),
        "step_seconds": scale["seconds"],
        "rows_read": scale["rows_read"],
        "rows_ignored_as_loaded": scale["late_rows"],
        "series_in_state": scale["series"],
        "days_scored": scale["days_scored"],
        "anomaly_days": scale["anomalies"],
        "events_published": summary["new"],
        "workers": scale["workers"],
        "memory_limit_mb": scale["memory_limit_mb"],
        "peak_memory_mb_all_processes": None
        if memory.peak_mb is None
        else round(memory.peak_mb),
        "peak_memory_mb_largest_worker": round(scale["worker_peak_mb"]),
    }


def compare_with_detector(sales, results):
    """The plain detector over the whole history of the sample == the scale rows."""

    scores, _ = detect(sales)
    columns = [
        "product",
        "warehouse",
        "date",
        "quantity",
        "expected",
        "score",
        "severity",
        "direction",
    ]
    plain = scores[scores["is_anomaly"]].sort_values(["product", "warehouse", "date"])[
        columns
    ]
    plain = plain.reset_index(drop=True)
    plain["date"] = plain["date"].astype("datetime64[us]")

    mine = results.sort_values(["product", "warehouse", "date"])[columns].reset_index(
        drop=True
    )
    mine["date"] = mine["date"].astype("datetime64[us]")

    pd.testing.assert_frame_equal(plain, mine, check_dtype=False)

    return {
        "series": int(sales.groupby(["sku_id", "warehouse_id"]).ngroups),
        "anomaly_days_compared": len(plain),
        "identical": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--skus", type=int, default=5000)
    parser.add_argument("--warehouses", type=int, default=20)
    parser.add_argument("--days", type=int, default=730, help="Days of the full run.")
    parser.add_argument("--week-days", type=int, default=7)
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--memory-limit-mb", type=float, default=None)
    parser.add_argument(
        "--verify-skus",
        type=int,
        default=0,
        help="Compare this many SKUs with the plain detector.",
    )
    args = parser.parse_args(argv)

    work = Path(args.workdir)
    work.mkdir(parents=True, exist_ok=True)
    main_file = work / "sales_daily.csv"
    week_file = work / "sales_daily_tail.csv"
    report = {
        "machine": {
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "system": platform.platform(),
        },
        "detector": config.DETECTOR_VERSION,
    }

    if not (main_file.exists() and week_file.exists()):
        report["generate"] = scale_generator.generate(
            main_file,
            args.skus,
            args.warehouses,
            args.days + args.week_days,
            tail_days=args.week_days,
        )
        print("generate:", report["generate"])

    state = work / "state"
    _, report["full_run"] = timed_run("full", main_file, state, work, args, full=True)
    print("full run:", report["full_run"])

    _, report["incremental_week"] = timed_run(
        "week", week_file, state, work, args, full=False
    )
    print("incremental week:", report["incremental_week"])

    _, report["same_week_again"] = timed_run(
        "again", week_file, state, work, args, full=False
    )
    print("same week again:", report["same_week_again"])

    if args.verify_skus:
        report["verify"] = verify_incremental(args, work, main_file, week_file)
        print("verify:", report["verify"])

    (work / "benchmark.json").write_text(json.dumps(report, indent=2, default=str))
    print(f"written: {work / 'benchmark.json'}")


def verify_incremental(args, work, main_file, week_file):
    """
    Incremental == plain detector on a sample of SKUs: the sample is loaded
    as two files (the history, then the week) into a second state, and the
    flags of both loads are compared with detect() over the whole history.
    """

    import shutil

    state = work / "state_verify"
    shutil.rmtree(state, ignore_errors=True)
    wanted = {f"SKU-{i + 1:06d}" for i in range(args.verify_skus)}
    sample = work / "sample"
    sample.mkdir(exist_ok=True)
    frames, files = [], []

    for name, path in (("a", main_file), ("b", week_file)):
        parts = [
            chunk[chunk["sku_id"].isin(wanted)]
            for chunk in pd.read_csv(path, dtype=str, chunksize=2_000_000)
        ]
        frame = pd.concat(parts, ignore_index=True)
        target = sample / f"{name}.csv"
        frame.to_csv(target, index=False)
        frames.append(frame)
        files.append(target)

    rows = []
    ledger = PublishedLedger(work / "ledger_verify.jsonl")
    events = JsonlEventLog(work / "events_verify.jsonl")

    for target in files:
        summary = scale_runner.run_scale(
            target,
            state,
            events,
            ledger,
            last_days=7,
            workers=1,
            memory_limit_mb=args.memory_limit_mb,
        )
        rows.append(summary["results"])

    ledger.close()
    events.close()

    return compare_with_detector(
        pd.concat(frames, ignore_index=True), pd.concat(rows, ignore_index=True)
    )


if __name__ == "__main__":
    main()
