"""
Sales anomaly detection at client scale (R16-K8).

The same detectors as the batch job (src/sales_anomaly.py, v1; src/sales_anomaly_v2.py,
v2), run so that a client with 100,000 series and two years of history can
load a week at a time:

  incremental  each series keeps the state it needs (src/scale_state.py), so
               a load scores only the days after the last one. Rows of days
               already loaded are ignored (counted as late), so loading a file
               twice changes nothing. --full throws the state away and scores
               everything again; both give the same flags for the same days.
  parallel     the series are spread over shards; a process pool scores the
               shards (src/scale_scoring.py), worker count in config.
  bounded      the CSV is read in chunks sized from the memory limit, the
               worker count is lowered to fit it, and a run that still goes
               over stops (resumable) instead of taking the machine down.
  resumable    an unfinished run is kept in <state>/run. Running the same
               command again scores only the shards that did not finish. Events
               are sent through the ledger (pending/confirmed, same event_id on
               a replay) and the state is committed only after they were sent,
               so a crash never loses an alert and never sends one twice.

Not in this path (they need the whole sales frame): the systemic pass
(R16-K6), tuned thresholds (R16-K7), causes from inventory (R16-K2) and the
drift check. Use src/sales_anomaly_batch.py for those on smaller loads.

Run (from ml-services/anomaly-detection):
    python -m src.scale_runner --input sales.csv --state-dir output/scale_state \\
        --last-days 7 --events-log output/events.jsonl --no-kafka
"""

import argparse
import concurrent.futures
import logging
import multiprocessing
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, scale_scoring, scale_state
from .sales_anomaly import COLUMN_ALIASES
from .sales_anomaly_versions import detector_version

log = logging.getLogger(__name__)

RUN_DIR = "run"
EPOCH = pd.Timestamp("1970-01-01")


class MemoryLimitExceeded(RuntimeError):
    """The run used more memory than the limit; the finished shards are kept."""


# --- settings ---------------------------------------------------------------


def configured_workers(value=None):
    """Worker count: the argument, else the environment, else one per core."""

    if value is None:
        value = int(
            os.environ.get(config.SCALE_WORKERS_ENV, config.SCALE_WORKERS_DEFAULT)
        )

    if value < 0:
        raise ValueError("The worker count cannot be negative.")

    if value == 0:
        return max(1, min(os.cpu_count() or 1, config.SCALE_WORKERS_MAX_AUTO))

    # Windows cannot start more than 61 worker processes in a pool.
    return min(value, 61) if sys.platform == "win32" else value


def configured_memory_limit_mb(value=None):
    if value is None:
        value = float(
            os.environ.get(
                config.SCALE_MEMORY_LIMIT_ENV, config.SCALE_MEMORY_LIMIT_MB_DEFAULT
            )
        )

    if value <= 0:
        raise ValueError("The memory limit must be positive.")

    return float(value)


def chunk_rows_for(memory_limit_mb):
    """
    CSV rows read at once. A chunk of text needs roughly 500 bytes a row
    while it is converted; a quarter of the limit goes to it.
    """

    rows = int(memory_limit_mb * 1e6 * 0.25 / 500)

    return max(config.SCALE_CHUNK_ROWS_MIN, min(config.SCALE_CHUNK_ROWS_MAX, rows))


# --- input ------------------------------------------------------------------


def input_files(path):
    path = Path(path)

    if path.is_dir():
        files = sorted(path.glob("*.csv"))

        if not files:
            raise FileNotFoundError(f"No .csv files in {path}")

        return files

    if not path.exists():
        raise FileNotFoundError(f"{path} does not exist")

    return [path]


def fingerprint(files):
    """Names, sizes and times: the same input gives the same fingerprint."""

    return [[str(f.resolve()), f.stat().st_size, f.stat().st_mtime_ns] for f in files]


def _pick_columns(path):
    header = pd.read_csv(path, nrows=0, dtype=str).columns
    picked = {}

    for name, aliases in COLUMN_ALIASES.items():
        found = next((a for a in aliases if a in header), None)

        if found is None:
            raise ValueError(
                f"No {name} column in {path}. Expected one of {aliases}; got "
                f"{list(header)}."
            )

        picked[name] = found

    return picked


def _factorize_text(series):
    """Codes (-1 for a blank or missing value) and the stripped unique values."""

    codes, uniques = pd.factorize(series)
    text = pd.Series(uniques, dtype="string").str.strip()
    usable = (text.notna() & text.ne("")).fillna(False).to_numpy(dtype=bool)
    # Names go into a tab-separated file; a name with a tab or a line break
    # cannot be kept, so its rows count as bad rows.
    usable &= ~text.fillna("").str.contains(r"[\t\r\n]", regex=True).to_numpy(
        dtype=bool
    )
    inner, names = pd.factorize(text.where(usable))
    inner = np.where(usable, inner, -1)
    out = np.where(codes >= 0, inner[np.maximum(codes, 0)], -1)

    return out, [str(n) for n in names]


def _days_of(series):
    """Day numbers (-1 for a bad date) of a text column, parsed once per distinct text."""

    codes, uniques = pd.factorize(series)
    parsed = pd.to_datetime(pd.Series(uniques), format="ISO8601", errors="coerce")
    good = parsed.notna().to_numpy()
    days = np.full(len(uniques), -1, dtype=np.int64)

    if good.any():
        days[good] = (parsed[good].dt.normalize() - EPOCH).dt.days.to_numpy()

    return np.where(codes >= 0, days[np.maximum(codes, 0)], -1)


# --- ingest -----------------------------------------------------------------


class _Ingest:
    """Reads the CSV in chunks and stages the rows per shard."""

    def __init__(self, stage_dir, shards, watermarks):
        self.stage_dir = Path(stage_dir)
        self.shards = shards
        self.watermarks = dict(watermarks)
        self.key_id = {}
        self.key_names = []
        self.key_shard = []
        self.wh_index = {}
        self.wh_names = []
        self.wh_days = {}
        self.stats = {"rows_read": 0, "rows_staged": 0, "bad_rows": 0, "late_rows": 0}

    def _warehouse(self, name):
        if name not in self.wh_index:
            self.wh_index[name] = len(self.wh_names)
            self.wh_names.append(name)
            self.wh_days[name] = set()

        return self.wh_index[name]

    def add(self, chunk, columns):
        self.stats["rows_read"] += len(chunk)

        day = _days_of(chunk[columns["date"]])
        sku, skus = _factorize_text(chunk[columns["product"]])
        wh, whs = _factorize_text(chunk[columns["warehouse"]])
        qty = pd.to_numeric(chunk[columns["quantity"]], errors="coerce").to_numpy(
            dtype=float
        )

        good = (day >= 0) & (sku >= 0) & (wh >= 0) & np.isfinite(qty) & (qty >= 0)
        self.stats["bad_rows"] += int((~good).sum())

        if not good.any():
            return

        # A day the warehouse already delivered is not loaded again.
        wm = np.array(
            [self.watermarks.get(name, -(10**9)) for name in whs], dtype=np.int64
        )
        late = good & (day <= wm[np.maximum(wh, 0)])
        self.stats["late_rows"] += int(late.sum())
        keep = good & ~late

        if not keep.any():
            return

        sku, wh, day, qty = sku[keep], wh[keep], day[keep], qty[keep]

        combined = sku.astype(np.int64) * len(whs) + wh
        unique, inverse = np.unique(combined, return_inverse=True)
        ids = np.empty(len(unique), dtype=np.int64)

        for i, code in enumerate(unique):
            key = (skus[int(code) // len(whs)], whs[int(code) % len(whs)])

            if key not in self.key_id:
                self.key_id[key] = len(self.key_names)
                self.key_names.append(key)
                self.key_shard.append(scale_state.shard_of(*key, self.shards))

            ids[i] = self.key_id[key]

        sid = ids[inverse]
        shard = np.asarray(self.key_shard, dtype=np.int64)[sid]

        # Which days each warehouse delivered (zero-fill needs them).
        wh_global = np.array([self._warehouse(name) for name in whs], dtype=np.int64)[
            wh
        ]
        pairs = np.unique(wh_global * (1 << 20) + day)

        for pair in pairs:
            self.wh_days[self.wh_names[int(pair) >> 20]].add(
                int(pair) & ((1 << 20) - 1)
            )

        rows = np.empty(len(sid), dtype=scale_scoring.ROW_DTYPE)
        rows["sid"], rows["day"], rows["qty"] = sid, day, qty
        order = np.argsort(shard, kind="stable")
        rows, shard = rows[order], shard[order]
        bounds = np.searchsorted(shard, np.arange(self.shards + 1))

        for s in range(self.shards):
            part = rows[bounds[s] : bounds[s + 1]]

            if len(part):
                with open(self.stage_dir / f"rows-{s:04d}.bin", "ab") as handle:
                    part.tofile(handle)

        self.stats["rows_staged"] += len(sid)

    def finish(self):
        """Write the key lists; return the per-warehouse description of the load."""

        lists = [[] for _ in range(self.shards)]

        for sid, (sku, wh) in enumerate(self.key_names):
            lists[self.key_shard[sid]].append(f"{sid}\t{sku}\t{wh}\n")

        for s, lines in enumerate(lists):
            if lines:
                (self.stage_dir / f"keys-{s:04d}.tsv").write_text(
                    "".join(lines), encoding="utf-8"
                )

        warehouses = {}

        for name, days in self.wh_days.items():
            if not days:
                continue

            end = max(days)
            old = self.watermarks.get(name)
            base = old + 1 if old is not None else min(days)
            warehouses[name] = {"base": base, "end": end, "reported": sorted(days)}

        self.stats["series"] = len(self.key_names)

        return warehouses


def ingest(files, stage_dir, shards, watermarks, memory_limit_mb):
    """Stage the new rows of the input files. Returns (warehouses, stats)."""

    stage_dir = Path(stage_dir)

    if stage_dir.exists():
        shutil.rmtree(stage_dir)

    stage_dir.mkdir(parents=True)
    work = _Ingest(stage_dir, shards, watermarks)
    rows = chunk_rows_for(memory_limit_mb)

    for path in files:
        columns = _pick_columns(path)
        reader = pd.read_csv(
            path,
            usecols=list(columns.values()),
            dtype=str,
            chunksize=rows,
        )

        for chunk in reader:
            work.add(chunk, columns)

    warehouses = work.finish()

    if work.stats["bad_rows"]:
        log.warning(
            "Dropped %d rows with an invalid date, quantity, product or warehouse.",
            work.stats["bad_rows"],
        )

    if work.stats["late_rows"]:
        log.warning(
            "Ignored %d rows of days that were already loaded (use --full to "
            "score everything again).",
            work.stats["late_rows"],
        )

    return warehouses, work.stats


# --- the run ----------------------------------------------------------------


def _shard_tasks(root, run, shards, version):
    run_dir = Path(root) / RUN_DIR
    stage = run_dir / "stage"
    out = run_dir / "out"
    prev_seq = run["prev_seq"]
    tasks = []

    for s in range(shards):
        prev = scale_state.shard_file(root, prev_seq, s) if prev_seq else None
        rows = stage / f"rows-{s:04d}.bin"

        if not rows.exists() and (prev is None or not prev.exists()):
            continue

        tasks.append(
            {
                "shard": s,
                "version": version,
                "prev_state": str(prev) if prev is not None else None,
                "stage_rows": str(rows),
                "stage_keys": str(stage / f"keys-{s:04d}.tsv"),
                "out_state": str(scale_state.shard_file(root, run["seq"], s)),
                "out_anomalies": str(out / f"anomalies-{s:04d}.npz"),
                "out_stats": str(out / f"stats-{s:04d}.json"),
                "warehouses": run["warehouses"],
            }
        )

    return tasks


def _staged_bytes(root, task):
    path = Path(task["stage_rows"])
    size = path.stat().st_size if path.exists() else 0

    if task["prev_state"] and Path(task["prev_state"]).exists():
        size += Path(task["prev_state"]).stat().st_size

    return size


def plan_workers(workers, memory_limit_mb, tasks, root):
    """
    Lower the worker count until the pool should fit the memory limit. A
    worker needs its interpreter and libraries (about 150 MB) plus about 4
    times the bytes of the largest shard it scores (measured on the benchmark).
    """

    parent = scale_state.rss_mb() or 300.0
    biggest = max((_staged_bytes(root, t) for t in tasks), default=0)
    per_worker = 150.0 + 4.0 * biggest / 1e6
    fit = int((memory_limit_mb - parent) // per_worker)

    if fit < workers:
        log.warning(
            "Memory limit %.0f MB: using %d worker(s) instead of %d (a worker "
            "needs about %.0f MB).",
            memory_limit_mb,
            max(fit, 1),
            workers,
            per_worker,
        )

    return max(1, min(workers, fit))


def _check_memory(limit, workers, peaks):
    """
    Raise when this process plus the workers went over the limit. workers is 0
    when the shards ran in this process (its own peak is then the whole run).
    While the pool runs, this process holds only the results, so its memory
    now is used, not its peak (which is the chunk reading before).
    """

    parent = scale_state.peak_rss_mb() if workers == 0 else scale_state.rss_mb()

    if parent is None or not peaks:
        return

    total = parent + workers * max(peaks)

    if total > limit:
        raise MemoryLimitExceeded(
            f"The run used about {total:.0f} MB (this process {parent:.0f} MB "
            f"plus {workers} worker(s) of up to {max(peaks):.0f} MB), over the "
            f"limit of {limit:.0f} MB. The shards done so far are kept: raise "
            "--memory-limit-mb or lower --workers and run the same command again."
        )


def score_shards(root, run, tasks, workers, memory_limit_mb):
    """Score the shards that have no stats file yet. Returns the number scored."""

    todo = [t for t in tasks if not Path(t["out_stats"]).exists()]

    if not todo:
        return 0

    peaks = []

    if workers <= 1 or len(todo) == 1:
        for task in todo:
            stats = scale_scoring.score_shard(task)
            peaks.append(stats["peak_rss_mb"] or 0)
            _check_memory(memory_limit_mb, 0, peaks)

        return len(todo)

    with concurrent.futures.ProcessPoolExecutor(
        max_workers=workers, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        futures = [pool.submit(scale_scoring.score_shard, task) for task in todo]

        try:
            for future in concurrent.futures.as_completed(futures):
                stats = future.result()
                peaks.append(stats["peak_rss_mb"] or 0)
                _check_memory(memory_limit_mb, workers, peaks)
        except BaseException:
            # Finished shards stay finished; the rest runs again on a resume.
            for future in futures:
                future.cancel()
            raise

    return len(todo)


def collect(root, tasks):
    """The flagged days of all shards as a scores frame, and the summed stats."""

    out = Path(root) / RUN_DIR / "out"
    frames = []
    total = {
        "series": 0,
        "not_long_enough": 0,
        "days_scored": 0,
        "anomalies": 0,
        "rows": 0,
    }
    seconds = []
    peaks = []

    for task in tasks:
        stats = scale_state.read_json(task["out_stats"])

        for name in total:
            total[name] += stats[name]

        seconds.append(stats["seconds"])
        peaks.append(stats["peak_rss_mb"] or 0)

        with np.load(
            out / f"anomalies-{task['shard']:04d}.npz", allow_pickle=False
        ) as data:
            if len(data["day"]):
                frames.append(
                    pd.DataFrame(
                        {
                            "product": data["product"],
                            "warehouse": data["warehouse"],
                            "date": scale_scoring.day_dates(data["day"]),
                            "quantity": data["quantity"],
                            "expected": data["expected"],
                            "scale": data["scale"],
                            "score": data["score"],
                            "is_anomaly": True,
                            "severity": data["severity"],
                            "direction": data["direction"],
                            "run_start": data["run_start"],
                            "reason": data["reason"].astype(object),
                            "explanation": data["explanation"].astype(object),
                        }
                    )
                )

    if frames:
        scores = pd.concat(frames, ignore_index=True)
        scores = scores.sort_values(["product", "warehouse", "date"], ignore_index=True)
    else:
        scores = _empty_scores()

    total["shard_seconds"] = round(sum(seconds), 2)
    total["worker_peak_mb"] = round(max(peaks, default=0), 1)

    return scores, total


def open_run(root, files, full, version, shards, memory_limit_mb):
    """
    Start a run, or pick up the unfinished one.

    Returns (run, resumed). The run record is written once the new rows are
    staged; until then a crash only means staging again.
    """

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    manifest = scale_state.read_manifest(root)
    run_path = root / RUN_DIR / "run.json"
    run = scale_state.read_json(run_path)

    if manifest is not None and manifest["version"] != version and not full:
        raise scale_state.StateError(
            f"The state in {root} was built with detector {manifest['version']}, "
            f"this run uses {version}. Run with --full to rebuild it."
        )

    if run is not None:
        committed = (
            manifest is not None and manifest.get("last_run_id") == run["run_id"]
        )
        same = (
            run["fingerprint"] == fingerprint(files)
            and run["full"] == bool(full)
            and run["version"] == version
        )

        if committed:
            # The crash came after the commit: only the clean-up is left.
            shutil.rmtree(root / RUN_DIR, ignore_errors=True)
            run = None
        elif same:
            log.info("Resuming the unfinished run %s.", run["run_id"])

            return run, True
        else:
            log.warning(
                "An unfinished run for other input or settings is in %s; it is "
                "dropped (nothing of it was committed).",
                root,
            )
            discard(root, run)
            run = None

    use_prev = manifest is not None and not full
    watermarks = dict(manifest["watermarks"]) if use_prev else {}
    shards = manifest["shards"] if use_prev else shards
    prev_seq = manifest["seq"] if use_prev else 0
    top = manifest["seq"] if manifest is not None else 0
    run_id = f"{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}"

    # Files of a run that was dropped half way must not become state.
    shutil.rmtree(scale_state.version_dir(root, top + 1), ignore_errors=True)

    started = time.perf_counter()
    warehouses, stats = ingest(
        files, root / RUN_DIR / "stage", shards, watermarks, memory_limit_mb
    )
    stats["ingest_seconds"] = round(time.perf_counter() - started, 2)

    run = {
        "run_id": run_id,
        "full": bool(full),
        "version": version,
        "fingerprint": fingerprint(files),
        "shards": shards,
        "seq": top + 1,
        "prev_seq": prev_seq,
        "warehouses": warehouses,
        "watermarks": {
            **watermarks,
            **{name: info["end"] for name, info in warehouses.items()},
        },
        "ingest": stats,
    }
    scale_state.write_json_atomic(run_path, run)

    return run, False


def discard(root, run=None):
    """Drop an unfinished run: its stage, its outputs and its state version."""

    root = Path(root)
    run = run or scale_state.read_json(root / RUN_DIR / "run.json")

    # The version folder first: if this stops half way, the run record is
    # still there and the next run clears the rest.
    if run is not None:
        shutil.rmtree(scale_state.version_dir(root, run["seq"]), ignore_errors=True)

    shutil.rmtree(root / RUN_DIR, ignore_errors=True)


def commit(root, run):
    """Make the run the state: manifest first, then the clean-up."""

    root = Path(root)
    old = scale_state.read_manifest(root)
    scale_state.write_manifest(
        root,
        {
            "version": run["version"],
            "shards": run["shards"],
            "seq": run["seq"],
            "watermarks": run["watermarks"],
            "last_run_id": run["run_id"],
        },
    )

    if old is not None and old["seq"] != run["seq"]:
        shutil.rmtree(scale_state.version_dir(root, old["seq"]), ignore_errors=True)

    shutil.rmtree(root / RUN_DIR, ignore_errors=True)


def run_scale(
    input_path,
    state_dir,
    publisher,
    ledger,
    last_days=None,
    dry_run=False,
    full=False,
    workers=None,
    memory_limit_mb=None,
    shards=None,
    version=None,
    incident_engine=None,
    incident_publisher=None,
):
    """
    Load the new days of input_path, score them, publish the new incidents.

    Returns the summary of sales_anomaly_batch.run plus summary["scale"]
    (rows, series, days scored, seconds per step, peak memory, whether the run
    was resumed). A dry run changes neither the state nor the ledger.
    """

    from .sales_anomaly_batch import run as batch_run

    version = detector_version(version)
    workers = configured_workers(workers)
    memory_limit_mb = configured_memory_limit_mb(memory_limit_mb)
    shards = shards or config.SCALE_SHARDS
    root = Path(state_dir)
    files = input_files(input_path)
    timings = {}
    started = time.perf_counter()

    if dry_run and (root / RUN_DIR / "run.json").exists():
        raise scale_state.StateError(
            f"There is an unfinished run in {root}. Run the same command without "
            "--dry-run to resume it (a dry run would throw its work away)."
        )

    run, resumed = open_run(root, files, full, version, shards, memory_limit_mb)
    timings["load"] = round(time.perf_counter() - started, 2)

    try:
        stamp = time.perf_counter()
        tasks = _shard_tasks(root, run, run["shards"], version)
        used = plan_workers(workers, memory_limit_mb, tasks, root)
        scale_state.version_dir(root, run["seq"]).mkdir(parents=True, exist_ok=True)
        (root / RUN_DIR / "out").mkdir(parents=True, exist_ok=True)
        scored = score_shards(root, run, tasks, used, memory_limit_mb)
        timings["score"] = round(time.perf_counter() - stamp, 2)

        scores, totals = collect(root, tasks)
        ends = [w["end"] for w in run["warehouses"].values()]
        starts = [w["base"] for w in run["warehouses"].values()]
        last = max(ends) if ends else max(run["watermarks"].values(), default=0)
        data_end = _iso(last)
        data_range = (_iso(min(starts)), data_end) if ends else (None, None)

        stamp = time.perf_counter()
        summary = batch_run(
            None,
            publisher,
            ledger,
            last_days=last_days,
            dry_run=dry_run,
            incident_engine=incident_engine,
            incident_publisher=incident_publisher,
            systemic=False,
            scores=scores,
            as_of=data_end,
            data_range=data_range,
        )
        timings["publish"] = round(time.perf_counter() - stamp, 2)
    except BaseException:
        # The run stays as it is: the same command resumes it.
        log.warning("The run stopped; run the same command again to resume it.")
        raise

    if dry_run:
        discard(root, run)
    else:
        stamp = time.perf_counter()
        commit(root, run)
        timings["commit"] = round(time.perf_counter() - stamp, 2)

    timings["total"] = round(time.perf_counter() - started, 2)
    summary["scale"] = {
        "resumed": resumed,
        "full": bool(full),
        "version": version,
        "workers": used,
        "memory_limit_mb": memory_limit_mb,
        "shards": run["shards"],
        "shards_scored_now": scored,
        "parent_peak_mb": scale_state.peak_rss_mb(),
        "seconds": timings,
        **run["ingest"],
        **totals,
    }

    return summary


def _iso(day):
    return (EPOCH + pd.Timedelta(days=int(day))).date().isoformat()


def _empty_scores():
    frame = pd.DataFrame(
        {
            "product": pd.Series(dtype=object),
            "warehouse": pd.Series(dtype=object),
            "date": pd.Series(dtype="datetime64[ns]"),
            "quantity": pd.Series(dtype=float),
            "expected": pd.Series(dtype=float),
            "scale": pd.Series(dtype=float),
            "score": pd.Series(dtype=float),
            "is_anomaly": pd.Series(dtype=bool),
            "severity": pd.Series(dtype=object),
            "direction": pd.Series(dtype=object),
            "run_start": pd.Series(dtype=bool),
            "reason": pd.Series(dtype=object),
            "explanation": pd.Series(dtype=object),
        }
    )

    return frame


def main(argv=None):
    from .sales_anomaly_batch import (
        EVENT_TYPE,
        INCIDENT_EVENT_TYPE,
        FanOutPublisher,
        JsonlEventLog,
        KafkaSalesEventPublisher,
        PublishedLedger,
        sales_incident_store,
    )

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Sales CSV or a folder of CSVs.")
    parser.add_argument(
        "--state-dir",
        default=os.environ.get(
            config.SCALE_STATE_DIR_ENV, config.SCALE_STATE_DIR_DEFAULT
        ),
    )
    parser.add_argument("--ledger", default="output/published_sales_anomalies.jsonl")
    parser.add_argument("--last-days", type=int, default=None)
    parser.add_argument("--publish-all", action="store_true")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Throw the saved state away and score every day again.",
    )
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--memory-limit-mb", type=float, default=None)
    parser.add_argument("--shards", type=int, default=None)
    parser.add_argument("--results-out", default=None)
    parser.add_argument("--incidents", action="store_true")
    parser.add_argument("--incident-events-log", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-kafka", action="store_true")
    parser.add_argument("--events-log", default=None)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO)

    if args.last_days is not None and args.last_days < 1:
        parser.error("--last-days must be at least 1")

    if args.last_days is not None and args.publish_all:
        parser.error("Use either --last-days or --publish-all, not both.")

    publishers = []

    if not args.dry_run:
        if not args.no_kafka:
            publishers.append(
                KafkaSalesEventPublisher(
                    os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                    EVENT_TYPE,
                )
            )

        if args.events_log:
            publishers.append(JsonlEventLog(args.events_log))

        if not publishers:
            parser.error("Nothing to publish to: drop --no-kafka or set --events-log.")

    incident_engine = None
    incident_publishers = []

    if args.incidents:
        try:
            incident_engine = sales_incident_store.make_engine()
        except sales_incident_store.IncidentDatabaseNotConfigured as error:
            parser.error(str(error))

        if not args.dry_run:
            if not args.no_kafka:
                incident_publishers.append(
                    KafkaSalesEventPublisher(
                        os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
                        INCIDENT_EVENT_TYPE,
                    )
                )

            if args.incident_events_log:
                incident_publishers.append(JsonlEventLog(args.incident_events_log))

            if not incident_publishers:
                parser.error(
                    "Nothing to publish incident events to: drop --no-kafka or "
                    "set --incident-events-log."
                )

    ledger = PublishedLedger(args.ledger)

    if (
        ledger.is_empty()
        and args.last_days is None
        and not args.publish_all
        and not args.dry_run
    ):
        ledger.close()
        parser.error(
            "The ledger is empty, so this would publish the whole history as "
            "live alerts. Pass --last-days N (recommended) or --publish-all."
        )

    try:
        summary = run_scale(
            args.input,
            args.state_dir,
            FanOutPublisher(publishers),
            ledger,
            last_days=args.last_days,
            dry_run=args.dry_run,
            full=args.full,
            workers=args.workers,
            memory_limit_mb=args.memory_limit_mb,
            shards=args.shards,
            incident_engine=incident_engine,
            incident_publisher=FanOutPublisher(incident_publishers),
        )
    finally:
        ledger.close()

        for publisher in [*publishers, *incident_publishers]:
            publisher.close()

        if incident_engine is not None:
            incident_engine.dispose()

    if args.results_out:
        Path(args.results_out).parent.mkdir(parents=True, exist_ok=True)
        summary["results"].to_csv(args.results_out, index=False)

    scale = summary["scale"]
    label = "would publish" if args.dry_run else "published"
    print(
        f"rows read: {scale['rows_read']}  staged: {scale['rows_staged']}  "
        f"already loaded (ignored): {scale['late_rows']}  "
        f"series: {scale['series']}  days scored: {scale['days_scored']}  "
        f"incidents found: {summary['incidents']}  {label}: {summary['new']}  "
        f"already published: {summary['already_published']}  "
        f"older than --last-days: {summary['outside_window']}  "
        f"workers: {scale['workers']}  "
        f"seconds: {scale['seconds']}  "
        f"{'resumed' if scale['resumed'] else ''}"
    )


if __name__ == "__main__":
    main()
