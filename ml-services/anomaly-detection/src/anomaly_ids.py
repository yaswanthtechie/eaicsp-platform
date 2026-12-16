"""
The id of one stored anomaly day (R16-K7): ANM-<12 hex of the incident>-<YYYYMMDD>.

It is made from the incident id (which is derived from what the incident is
about and its first day) and the day, so it needs no column of its own and
stays the same when a run is repeated.
"""

import re
from datetime import datetime

ANOMALY_ID_TEXT = r"^ANM-[0-9a-f]{12}-[0-9]{8}$"
_ANOMALY_ID = re.compile(r"ANM-([0-9a-f]{12})-([0-9]{8})")


def make_anomaly_id(incident_id, day):
    return f"ANM-{incident_id.removeprefix('INC-')}-{day:%Y%m%d}"


def parse_anomaly_id(anomaly_id):
    """(incident_id, day), or None for an id that cannot exist."""

    match = _ANOMALY_ID.fullmatch(anomaly_id)

    if match is None:
        return None

    try:
        day = datetime.strptime(match[2], "%Y%m%d").date()
    except ValueError:
        return None

    return f"INC-{match[1]}", day
