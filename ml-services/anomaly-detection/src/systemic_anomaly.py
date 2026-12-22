"""
Systemic vs local anomalies (R16-K6): the second pass after the SKU-level
detection.

When many SKUs of one warehouse, or of one category, move the same way on the
same day, the cause is usually one thing: an outage, a holiday nobody
configured, or a missing or broken data feed. This pass looks at every
warehouse and every category, day by day, and raises ONE systemic anomaly for
the group instead of one alert per SKU. It also says whether it looks like a
business event or a data problem.

Rule 1: when is a group systemic? (a group, a day and a direction: spike or drop)

    eligible = SKUs scored that day (for a drop: also expected >= DROP_MIN_EXPECTED,
               the SKUs that could be flagged as a drop at all)
    flagged  = eligible SKUs flagged in that direction by the SKU-level detector
    systemic when eligible >= SYSTEMIC_MIN_SKUS, flagged >= SYSTEMIC_MIN_FLAGGED
    and flagged / eligible >= SYSTEMIC_SHARE_THRESHOLD

Rule 2: data_issue or business_event? The input's row count of the day for the
group is measured from the loaded file (not from the flags) and compared with
its same-weekday median of the previous LOOKBACK_WEEKS weeks (at least
MIN_WEEKS of them, past days only).

    data_issue      no rows at all, or every quantity is 0, or at most
                    SYSTEMIC_ROWS_DROP_RATIO of the expected rows (the group
                    normally has SYSTEMIC_ROWS_MIN_EXPECTED rows a day or more)
    business_event  otherwise: sales are present and moved together

Rule 3: a feed problem raises a systemic anomaly of its own (direction drop,
data_issue) even when too few SKUs are flagged: a warehouse or category whose
rows are far below normal, or whose quantities are all 0. A day with no rows
at all counts only when the group sends rows on a LATER day (a gap inside the
feed); a feed that is simply behind at the end of the data is not a gap.

Severity from how much of the group moved: the larger of the flagged share and
the share of rows missing; high from SYSTEMIC_SEVERITY_HIGH, medium from
SYSTEMIC_SEVERITY_MEDIUM, else low.

Rule 4: only the cause is raised. A warehouse outage also moves a share of
every category, and a category event a share of every warehouse. A systemic
anomaly is dropped when at least SYSTEMIC_EXPLAINED_SHARE of its flagged SKUs
are also flagged SKUs of a systemic anomaly of the other scope (same day, same
direction) with the larger impact (a tie goes to the warehouse).

A SKU anomaly day is covered by a systemic anomaly of the same warehouse (or of
the same category), the same day and the same direction. When both a warehouse
and a category cover it, the one with the larger impact wins (a tie goes to the
warehouse).

Only the input of the day and earlier days is used: a day's result never
depends on that day's future. Thresholds live in src/config.py.
"""

import logging
import math

import numpy as np
import pandas as pd

from . import config
from . import explanation as explain_shape
from .sales_anomaly import COLUMN_ALIASES, _score_series, normalize_columns
from .sales_incident_events import CATEGORY_MAX_LENGTH

log = logging.getLogger("systemic_anomaly")

COLUMNS = [
    "scope",
    "warehouse",
    "category",
    "direction",
    "date",
    "severity",
    "classification",
    "member_count",
    "group_size",
    "share",
    "impact",
    "rows_today",
    "rows_expected",
    "reason",
    "explanation",
]

CATEGORY_ALIASES = ("category", "product_category")

SCOPE_COLUMN = {"warehouse": "warehouse", "category": "category"}


class SystemicSettings:
    """The systemic numbers (default: src/config.py)."""

    def __init__(
        self,
        share_threshold=None,
        min_skus=None,
        min_flagged=None,
        rows_drop_ratio=None,
        rows_min_expected=None,
        severity_medium=None,
        severity_high=None,
        explained_share=None,
    ):
        def pick(value, default):
            return default if value is None else value

        self.share_threshold = pick(share_threshold, config.SYSTEMIC_SHARE_THRESHOLD)
        self.min_skus = pick(min_skus, config.SYSTEMIC_MIN_SKUS)
        self.min_flagged = pick(min_flagged, config.SYSTEMIC_MIN_FLAGGED)
        self.rows_drop_ratio = pick(rows_drop_ratio, config.SYSTEMIC_ROWS_DROP_RATIO)
        self.rows_min_expected = pick(
            rows_min_expected, config.SYSTEMIC_ROWS_MIN_EXPECTED
        )
        self.severity_medium = pick(severity_medium, config.SYSTEMIC_SEVERITY_MEDIUM)
        self.severity_high = pick(severity_high, config.SYSTEMIC_SEVERITY_HIGH)
        self.explained_share = pick(explained_share, config.SYSTEMIC_EXPLAINED_SHARE)

        if not 0 < self.share_threshold <= 1:
            raise ValueError("SYSTEMIC_SHARE_THRESHOLD must be above 0 and at most 1.")

        if self.min_flagged < 1:
            raise ValueError("SYSTEMIC_MIN_FLAGGED must be at least 1.")

        if self.min_skus < self.min_flagged:
            raise ValueError("SYSTEMIC_MIN_SKUS must be at least SYSTEMIC_MIN_FLAGGED.")

        if not 0 < self.rows_drop_ratio < 1:
            raise ValueError("SYSTEMIC_ROWS_DROP_RATIO must be between 0 and 1.")

        if self.rows_min_expected < 1:
            raise ValueError("SYSTEMIC_ROWS_MIN_EXPECTED must be at least 1.")

        if not 0 < self.explained_share <= 1:
            raise ValueError("SYSTEMIC_EXPLAINED_SHARE must be above 0 and at most 1.")

        if not 0 < self.severity_medium < self.severity_high <= 1:
            raise ValueError(
                "SYSTEMIC_SEVERITY_MEDIUM must be above 0 and below "
                "SYSTEMIC_SEVERITY_HIGH, which is at most 1."
            )


def load_categories(frame):
    """
    The category of every product, from a product file (text columns): a product
    column (sku_id, product_code or sku, the same one the sales file uses) and a
    category column. Returns (mapping product -> category, skipped), skipped
    being the number of rows without a usable category (empty, or longer than
    64 characters) or product, or repeating a product with another category
    (the first one is kept).
    """

    product_column = next(
        (c for c in COLUMN_ALIASES["product"] if c in frame.columns), None
    )
    category_column = next((c for c in CATEGORY_ALIASES if c in frame.columns), None)

    if product_column is None or category_column is None:
        raise ValueError(
            f"The product file needs a product column {COLUMN_ALIASES['product']} "
            f"and a category column {CATEGORY_ALIASES}; got {list(frame.columns)}."
        )

    mapping, skipped = {}, 0

    for product, category in zip(
        frame[product_column], frame[category_column], strict=True
    ):
        product = None if pd.isna(product) else str(product).strip()
        category = None if pd.isna(category) else str(category).strip()

        if not product or not category or len(category) > CATEGORY_MAX_LENGTH:
            skipped += 1
            continue

        if product in mapping:
            if mapping[product] != category:
                skipped += 1

            continue

        mapping[product] = category

    if skipped:
        log.warning("Product file: %d rows without a usable category.", skipped)

    return mapping, skipped


def _flag_table(scored, group):
    """Per group, day and direction: SKUs that could be flagged, and flagged."""

    frames = []

    for direction in ("spike", "drop"):
        eligible = (
            scored
            if direction == "spike"
            else scored[scored["expected"] >= config.DROP_MIN_EXPECTED]
        )
        flagged = eligible[eligible["direction"] == direction]
        table = pd.concat(
            [
                eligible.groupby([group, "date"]).size().rename("eligible"),
                flagged.groupby([group, "date"]).size().rename("flagged"),
            ],
            axis=1,
        )
        table = table.fillna(0).astype(int).reset_index()
        table["direction"] = direction
        frames.append(table)

    table = pd.concat(frames, ignore_index=True)
    table["share"] = np.where(
        table["eligible"] > 0, table["flagged"] / table["eligible"].clip(lower=1), 0.0
    )

    return table


def _daily_rows(data, group, last_day, settings):
    """
    Per group and calendar day from the group's first day to the last day of the
    data: rows (0 for a missing day), quantity, the expected rows (same weekday
    median of earlier weeks, NaN while there is too little history) and whether
    the row count can be judged and is a feed problem.
    """

    frames = []

    for name, part in data.groupby(group):
        per_day = part.groupby("date").agg(
            rows=("quantity", "size"), quantity=("quantity", "sum")
        )
        calendar = pd.date_range(per_day.index.min(), last_day, freq="D")
        per_day = per_day.reindex(calendar)
        reported = per_day["rows"].notna()
        per_day = per_day.fillna(0.0)
        expected, _, _, weeks = _score_series(per_day["rows"].to_numpy())
        expected = np.where(weeks >= config.MIN_WEEKS, expected, np.nan)
        last_reported = per_day.index[reported.to_numpy()].max()

        frame = pd.DataFrame(
            {
                group: name,
                "date": per_day.index,
                "rows": per_day["rows"].to_numpy().astype(int),
                "quantity": per_day["quantity"].to_numpy(),
                "rows_expected": expected,
            }
        )
        judged = frame["rows_expected"] >= settings.rows_min_expected
        low = judged & (
            frame["rows"] <= settings.rows_drop_ratio * frame["rows_expected"]
        )
        # A day with no rows is a gap only when rows come on a later day.
        gap = (frame["rows"] > 0) | (frame["date"] < last_reported)
        no_sales = judged & (frame["rows"] > 0) & (frame["quantity"] <= 0)
        frame["judged"] = judged
        frame["feed_problem"] = (low & gap) | no_sales
        frames.append(frame)

    if not frames:
        return pd.DataFrame(
            columns=[
                group,
                "date",
                "rows",
                "quantity",
                "rows_expected",
                "judged",
                "feed_problem",
            ]
        )

    return pd.concat(frames, ignore_index=True)


def _silent_skus(data, group, name, day):
    """SKUs of the group that reported on its previous reporting day but not on day."""

    part = data[data[group] == name]
    earlier = part.loc[part["date"] < day, "date"]

    if earlier.empty:
        return 0

    before = set(part.loc[part["date"] == earlier.max(), "product"])
    today = set(part.loc[part["date"] == day, "product"])

    return len(before - today)


def _describe(scope, name, direction, day, record):
    """The reason, in words."""

    where = name if scope == "warehouse" else f"category {name}"
    moved = "dropped" if direction == "drop" else "spiked"
    parts = []

    if record["eligible"] > 0 and record["flagged"] > 0:
        parts.append(
            f"{record['flagged']} of {record['eligible']} SKUs "
            f"({100 * record['share']:.0f}%) {moved}"
        )

    expected = record["rows_expected"]
    rows = record["rows"]

    if rows == 0:
        parts.append(
            "no rows in the input"
            + ("" if math.isnan(expected) else f" (normally about {expected:.0f})")
        )
    elif record["quantity"] <= 0 and record["judged"]:
        parts.append(f"{rows} rows but every quantity is 0")
    elif record["judged"]:
        parts.append(f"{rows} rows vs about {expected:.0f} expected")

    if record["classification"] == "data_issue":
        verdict = "looks like a data problem"
    else:
        verdict = "sales are present and moved together: a business event"

    return f"{where}, {day:%Y-%m-%d}: {'; '.join(parts)}; {verdict}."


def _severity(impact, settings):
    if impact >= settings.severity_high:
        return "high"

    if impact >= settings.severity_medium:
        return "medium"

    return "low"


def _scope_records(data, scored, group, scope, settings):
    """The systemic anomalies of one scope (warehouse or category)."""

    last_day = data["date"].max()
    flags = _flag_table(scored, group)
    daily = _daily_rows(data, group, last_day, settings)

    flag_hits = flags[
        (flags["eligible"] >= settings.min_skus)
        & (flags["flagged"] >= settings.min_flagged)
        & (flags["share"] >= settings.share_threshold)
    ]
    feed_hits = daily[daily["feed_problem"]][[group, "date"]].assign(direction="drop")

    keys = pd.concat(
        [flag_hits[[group, "date", "direction"]], feed_hits], ignore_index=True
    ).drop_duplicates()

    if keys.empty:
        return []

    merged = keys.merge(flags, on=[group, "date", "direction"], how="left").merge(
        daily, on=[group, "date"], how="left"
    )
    merged[["eligible", "flagged"]] = merged[["eligible", "flagged"]].fillna(0)
    merged["share"] = merged["share"].fillna(0.0)
    merged["rows"] = merged["rows"].fillna(0).astype(int)
    merged["quantity"] = merged["quantity"].fillna(0.0)
    merged["judged"] = merged["judged"].fillna(False).astype(bool)
    merged["feed_problem"] = merged["feed_problem"].fillna(False).astype(bool)
    merged["rows_expected"] = merged["rows_expected"].astype(float)

    records = []

    for record in merged.sort_values(["date", group, "direction"]).to_dict("records"):
        name, day, direction = record[group], record["date"], record["direction"]
        record["flagged"] = int(record["flagged"])
        record["eligible"] = int(record["eligible"])

        data_issue = bool(record["feed_problem"]) or record["rows"] == 0
        record["classification"] = "data_issue" if data_issue else "business_event"

        missing = 0.0

        if record["judged"] and direction == "drop":
            missing = max(0.0, 1.0 - record["rows"] / record["rows_expected"])

        if record["judged"] and record["rows"] > 0 and record["quantity"] <= 0:
            missing = 1.0

        # Share of the group that moved: the flagged SKUs, or the rows lost.
        impact = max(record["share"], missing) if data_issue else record["share"]
        members = record["flagged"] or _silent_skus(data, group, name, day)
        severity = _severity(impact, settings)
        rows_expected = (
            None
            if math.isnan(record["rows_expected"])
            else float(record["rows_expected"])
        )

        records.append(
            {
                "scope": scope,
                "warehouse": name if scope == "warehouse" else None,
                "category": name if scope == "category" else None,
                "direction": direction,
                "date": day,
                "severity": severity,
                "classification": record["classification"],
                "member_count": int(members),
                "group_size": record["eligible"],
                "share": record["share"] if record["eligible"] else None,
                "impact": float(impact),
                "rows_today": record["rows"],
                "rows_expected": rows_expected,
                "reason": _describe(scope, name, direction, day, record),
                # Why it fired (R16-K10), from the numbers above.
                "explanation": explain_shape.dumps(
                    explain_shape.systemic_day(
                        scope=scope,
                        warehouse=name if scope == "warehouse" else None,
                        direction=direction,
                        classification=record["classification"],
                        severity=severity,
                        flagged=record["flagged"],
                        eligible=record["eligible"],
                        share=record["share"],
                        impact=impact,
                        rows=record["rows"],
                        rows_expected=rows_expected,
                        judged=record["judged"],
                        settings=settings,
                        missing=missing,
                    )
                ),
            }
        )

    return records


def _flagged_series(scored, group):
    """{(group, day, direction): set of (product, warehouse)} of the flagged SKUs."""

    flagged = scored[scored["direction"].isin(["spike", "drop"])]
    members = {}

    for (name, day, direction), part in flagged.groupby([group, "date", "direction"]):
        members[(name, day, direction)] = set(
            zip(part["product"], part["warehouse"], strict=True)
        )

    return members


def _only_causes(records, warehouse_members, category_members, settings):
    """Drop the records whose flagged SKUs another scope's larger record explains."""

    ordered = sorted(
        range(len(records)),
        key=lambda i: (-records[i]["impact"], records[i]["scope"] != "warehouse"),
    )
    kept = []

    for i in ordered:
        record = records[i]
        group = record["warehouse"] or record["category"]
        mine = (
            warehouse_members if record["scope"] == "warehouse" else category_members
        ).get((group, record["date"], record["direction"]), set())
        explained = False

        if mine:
            for j in kept:
                other = records[j]

                if (
                    other["scope"] == record["scope"]
                    or other["date"] != record["date"]
                    or other["direction"] != record["direction"]
                ):
                    continue

                other_group = other["warehouse"] or other["category"]
                theirs = (
                    warehouse_members
                    if other["scope"] == "warehouse"
                    else category_members
                ).get((other_group, other["date"], other["direction"]), set())

                if len(mine & theirs) >= settings.explained_share * len(mine):
                    explained = True
                    break

        if not explained:
            kept.append(i)

    return [records[i] for i in sorted(kept)]


def detect_systemic(sales, scores, categories=None, settings=None):
    """
    The systemic anomalies of a sales input, one row per scope, group, day and
    direction (columns COLUMNS).

    sales: the sales frame the SKU-level detector was given (the row counts are
    measured from it); scores: its result (src.sales_anomaly.detect); categories:
    {product: category} from load_categories, or None (then only warehouses are
    looked at). The warehouse pass needs nothing else.
    """

    settings = settings or SystemicSettings()
    data = normalize_columns(sales)
    empty = pd.DataFrame(columns=COLUMNS)

    if data.empty:
        return empty

    scored = scores[scores["score"].notna()].copy() if len(scores) else scores.copy()

    if scored.empty:
        scored = pd.DataFrame(
            {
                "product": pd.Series(dtype=str),
                "warehouse": pd.Series(dtype=str),
                "date": pd.Series(dtype="datetime64[ns]"),
                "expected": pd.Series(dtype=float),
                "direction": pd.Series(dtype=str),
            }
        )

    records = _scope_records(data, scored, "warehouse", "warehouse", settings)
    warehouse_members = _flagged_series(scored, "warehouse")
    category_members = {}

    if categories:
        category_of = pd.Series(categories, dtype="string")
        data = data.assign(category=data["product"].map(category_of))
        scored = scored.assign(category=scored["product"].map(category_of))
        categorized = data.dropna(subset=["category"])

        if categorized.empty:
            log.warning("No product of the sales input has a category.")
        else:
            scored = scored.dropna(subset=["category"])
            records += _scope_records(
                categorized, scored, "category", "category", settings
            )
            category_members = _flagged_series(scored, "category")

    records = _only_causes(records, warehouse_members, category_members, settings)

    if not records:
        return empty

    return (
        pd.DataFrame(records, columns=COLUMNS)
        .sort_values(["date", "scope", "warehouse", "category", "direction"])
        .reset_index(drop=True)
    )


def cover(anomalies, systemic, categories=None, links=None):
    """
    The systemic incident that covers each SKU anomaly day, as a list of ids
    (None where a day is local) in the order of anomalies.

    anomalies: flagged SKU days (product, warehouse, date, direction);
    systemic: the frame from detect_systemic; links: {(scope, group,
    direction, day): incident_id} from src.sales_incidents.systemic_links.
    Without links a day is "covered" by a placeholder id equal to the
    systemic key (used to count what would be covered).
    """

    if systemic.empty or anomalies.empty:
        return [None] * len(anomalies)

    impact = {}

    for row in systemic.itertuples():
        group = row.warehouse if row.scope == "warehouse" else row.category
        impact[(row.scope, group, row.direction, row.date.date())] = row.impact

    result = []

    for row in anomalies.itertuples():
        day = row.date.date()
        candidates = []

        for scope, group in (
            ("warehouse", row.warehouse),
            ("category", (categories or {}).get(row.product)),
        ):
            key = (scope, group, row.direction, day)

            if group is not None and key in impact and (links is None or key in links):
                candidates.append((-impact[key], scope != "warehouse", key))

        if not candidates:
            result.append(None)
            continue

        key = min(candidates)[2]
        result.append(links[key] if links is not None else "|".join(map(str, key)))

    return result
