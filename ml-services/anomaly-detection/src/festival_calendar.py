"""
Festival calendar for the festival-aware sales anomaly detector (R16-K1).

The calendar is a YAML file (see config/festival_calendar.yaml): one entry per
festival and year with the festival date and how many days its window runs
before and after it. Regional festivals are added in the same file or in extra
files (SALES_ANOMALY_EXTRA_CALENDARS).

    cal = load_calendar()
    occurrence, offset = cal.annotate(dates)

annotate() gives, for every date, the index of the festival occurrence whose
window contains it (-1 outside every window) and the offset in days from the
festival date (negative before it). Where two windows overlap, the festival
whose date is nearest wins (the earlier one on a tie).
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd
import yaml  # type: ignore[import-untyped]  # stubs are not installed in CI

from . import config

log = logging.getLogger("festival_calendar")


@dataclass(frozen=True)
class Occurrence:
    name: str
    region: str
    day: pd.Timestamp
    before: int
    after: int

    @property
    def start(self):
        return self.day - timedelta(days=self.before)

    @property
    def end(self):
        return self.day + timedelta(days=self.after)


class FestivalCalendar:
    def __init__(self, occurrences):

        # Same festival, same day, listed twice (national and regional file):
        # keep the wider window.
        merged = {}

        for item in occurrences:
            key = (item.name, item.day)
            old = merged.get(key)

            if old is None or (item.before + item.after) > (old.before + old.after):
                merged[key] = item

        self.occurrences = sorted(merged.values(), key=lambda o: (o.day, o.name))

    def __len__(self):
        return len(self.occurrences)

    @property
    def years(self):
        return sorted({o.day.year for o in self.occurrences})

    def annotate(self, dates):
        """Return (occurrence index, offset in days) arrays; -1 and 0 outside windows."""

        days = pd.DatetimeIndex(dates).normalize()
        index = np.full(len(days), -1, dtype=int)
        offset = np.zeros(len(days), dtype=int)
        distance = np.full(len(days), np.iinfo(int).max, dtype=int)

        for i, item in enumerate(self.occurrences):
            inside = (days >= item.start) & (days <= item.end)
            gap = np.abs((days - item.day).days.to_numpy())
            better = inside & (gap < distance)
            index[better] = i
            offset[better] = (days - item.day).days.to_numpy()[better]
            distance[better] = gap[better]

        return index, offset

    def fingerprint(self):
        """Short text for MLflow: how many windows and which years."""

        years = self.years

        return f"{len(self)} windows, {years[0]}-{years[-1]}" if years else "empty"


def _as_day(value, where):

    if isinstance(value, date):
        return pd.Timestamp(value)

    try:
        return pd.Timestamp(str(value))
    except ValueError as error:
        raise ValueError(
            f"{where}: '{value}' is not a date (use YYYY-MM-DD)."
        ) from error


def _read_file(path):

    with open(path, encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)

    if not isinstance(raw, dict) or not isinstance(raw.get("festivals"), list):
        raise ValueError(  # noqa: TRY004 - a bad file is a value error
            f"{path}: expected a top-level 'festivals:' list."
        )

    found = []

    for position, entry in enumerate(raw["festivals"], start=1):
        where = f"{path} entry {position}"

        if not isinstance(entry, dict):
            raise ValueError(  # noqa: TRY004 - a bad file is a value error
                f"{where}: expected name, date, before, after."
            )

        missing = [k for k in ("name", "date", "before", "after") if k not in entry]

        if missing:
            raise ValueError(f"{where}: missing {', '.join(missing)}.")

        before, after = entry["before"], entry["after"]

        if not all(isinstance(n, int) and n >= 0 for n in (before, after)):
            raise ValueError(
                f"{where}: before and after must be whole days, 0 or more."
            )

        found.append(
            Occurrence(
                name=str(entry["name"]),
                region=str(entry.get("region", "national")),
                day=_as_day(entry["date"], where),
                before=before,
                after=after,
            )
        )

    return found


def load_calendar(path=None, extra=None):
    """
    Load the calendar from the YAML file in src/config.py plus any extra
    (regional) files. A missing or malformed file raises ValueError or
    FileNotFoundError, so a wrong calendar is never silently ignored.
    """

    main = config.FESTIVAL_CALENDAR_PATH if path is None else path
    more = config.FESTIVAL_EXTRA_CALENDARS if extra is None else extra

    occurrences = []

    for file in (main, *more):
        occurrences.extend(_read_file(file))

    return FestivalCalendar(occurrences)
