"""
The state of the client-scale runs (R16-K8): what each series keeps between
two loads, so a weekly load scores only its new days.

Layout of a state folder:

    manifest.json        the committed state: format, detector version, number
                         of shards, per-warehouse watermark (the last day
                         loaded), which version folder is current
    v000003/shard-0007.npz
                         the series of one shard (series are spread over the
                         shards by a hash of product and warehouse)
    run/                 an unfinished run (see src/scale_runner.py)

Per series a shard keeps the product and warehouse, the tail of the daily
quantities (v1: the last SCALE_CONTEXT_DAYS days; v2: the whole history, its
yearly factor and festival lifts need it), the day the tail starts, the
number of distinct days with data (the MIN_SERIES_DAYS rule) and whether the
series is long enough to be scored yet.

Everything is written to a new file and renamed into place, so a crash leaves
either the old state or the new one, never a mix: the new version folder is
only used once manifest.json points to it.
"""

import json
import os
import sys
import zlib
from pathlib import Path

import numpy as np

FORMAT = 1
MANIFEST = "manifest.json"


class StateError(RuntimeError):
    """The state folder cannot be used for this run."""


def shard_of(product, warehouse, shards):
    """The shard of a series. crc32 is stable across runs and machines."""

    return zlib.crc32(f"{product}|{warehouse}".encode()) % shards


def write_bytes_atomic(path, data):
    """Write a file so a reader sees all of it or none of it."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")

    with open(temp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(temp, path)


def write_json_atomic(path, value):
    write_bytes_atomic(path, json.dumps(value, sort_keys=True).encode("utf-8"))


def read_json(path):
    path = Path(path)

    if not path.exists():
        return None

    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def version_dir(root, version):
    return Path(root) / f"v{version:06d}"


def shard_file(root, version, shard):
    return version_dir(root, version) / f"shard-{shard:04d}.npz"


def read_manifest(root):
    """The committed manifest, or None for an empty state folder."""

    manifest = read_json(Path(root) / MANIFEST)

    if manifest is not None and manifest.get("format") != FORMAT:
        raise StateError(
            f"{root} has state format {manifest.get('format')}, this code "
            f"reads format {FORMAT}. Run once with --full to rebuild it."
        )

    return manifest


def write_manifest(root, manifest):
    write_json_atomic(Path(root) / MANIFEST, {**manifest, "format": FORMAT})


EMPTY_SHARD = {
    "sku": np.array([], dtype="U1"),
    "wh": np.array([], dtype="U1"),
    "tail_start": np.array([], dtype=np.int32),
    "n_days": np.array([], dtype=np.int32),
    "eligible": np.array([], dtype=bool),
    "offsets": np.zeros(1, dtype=np.int64),
    "values": np.array([], dtype=np.float64),
}


def load_shard(path):
    """The arrays of one shard file (an empty shard for None or no file)."""

    if path is None or not Path(path).exists():
        return dict(EMPTY_SHARD)

    with np.load(path, allow_pickle=False) as data:
        return {name: data[name] for name in data.files}


def save_arrays(path, arrays):
    """np.savez to a temporary name, then rename: the file is whole or absent."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")

    with open(temp, "wb") as handle:
        np.savez(handle, **arrays)
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(temp, path)


def rss_mb():
    """The memory this process uses now, in MB (None when it cannot be read)."""

    try:
        if sys.platform == "win32":
            return _windows_memory("WorkingSetSize")

        with open("/proc/self/statm", encoding="ascii") as handle:
            pages = int(handle.read().split()[1])

        return pages * os.sysconf("SC_PAGE_SIZE") / 1e6
    except (OSError, ValueError, AttributeError, IndexError):
        return None


def peak_rss_mb():
    """The most memory this process has used so far, in MB (None if unknown)."""

    try:
        if sys.platform == "win32":
            return _windows_memory("PeakWorkingSetSize")

        if sys.platform.startswith("linux"):
            # Not ru_maxrss: a spawned worker would inherit its parent's peak.
            with open("/proc/self/status", encoding="ascii") as handle:
                for line in handle:
                    if line.startswith("VmHWM:"):
                        return int(line.split()[1]) / 1e3

        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss

        # Linux reports KB, macOS bytes.
        return peak / 1e6 if sys.platform == "darwin" else peak / 1e3
    except (OSError, ValueError, ImportError, AttributeError):
        return None


def _windows_memory(field):
    """Working set of this process on Windows (ctypes, no extra package)."""

    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(Counters),
        wintypes.DWORD,
    ]

    if not psapi.GetProcessMemoryInfo(
        kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
    ):
        return None

    return getattr(counters, field) / 1e6
