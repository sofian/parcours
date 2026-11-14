"""Aggregation for `parco stats` (see SPECS.md, "CLI" ->
"Stats"). Takes rows already fetched and filtered (via
`query_category_rows` and, for free-text search, `cli/wizard.py`'s
`search_rows`) and aggregates them in Python — one consistent
fetch-then-filter-then-aggregate pipeline rather than mixing SQL-side
and Python-side stages, since `--search` is already Python-side.
Core layer: no printing, no prompting."""

import statistics
from collections import Counter
from dataclasses import dataclass
from datetime import date

from .dates import InvalidDateError, inferred_end, inferred_start, parse_partial_date
from .schema import CategorySchema


class UnknownStatsField(Exception):
    """Raised when `--by` names a field that isn't in the category's
    schema, or is the literal "year" for a category with no
    `default_date_field()`."""


def aggregate_counts(
    schema: CategorySchema, rows: list[dict], by: str, derived_fields: list[str] = (),
) -> list[tuple[str, int]]:
    """`derived_fields` names fields the caller has already merged into
    `rows` from the category's handler (e.g. a publication's `type` from
    the citation export) — accepted for `by` even though they aren't
    schema fields."""
    if by == "year":
        date_field = schema.default_date_field()
        if date_field is None:
            raise UnknownStatsField(f"'{schema.name}' has no date field to group by year")
        counter: Counter = Counter()
        for row in rows:
            value = row.get(date_field)
            if not value:
                continue
            try:
                counter[str(parse_partial_date(value).year)] += 1
            except InvalidDateError:
                continue
        return sorted(counter.items(), key=lambda pair: pair[0])

    if schema.get_field(by) is None and by not in derived_fields:
        raise UnknownStatsField(f"Unknown field '{by}' for category '{schema.name}'")

    counter = Counter(row.get(by) or "(blank)" for row in rows)
    return sorted(counter.items(), key=lambda pair: pair[0])


# --- Statistics on a number field ---------------------------------------

STATISTICS = ("sum", "mean", "median", "min", "max", "stddev")


class UnknownStatistic(Exception):
    """Raised for a `--stat` name outside `STATISTICS` (or `all`)."""


def resolve_statistics(names: list[str]) -> list[str]:
    """Validated statistic names in the order given, `all` expanded,
    duplicates dropped."""
    resolved: list[str] = []
    for name in names:
        expanded = STATISTICS if name == "all" else (name,)
        for stat in expanded:
            if stat not in STATISTICS:
                raise UnknownStatistic(stat)
            if stat not in resolved:
                resolved.append(stat)
    return resolved


def number(value) -> float | None:
    """A cell as a number; None when blank or not numeric (never 0)."""
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def summarize(values: list[float], stats: list[str]) -> dict[str, float | None]:
    """Each statistic over `values`. None when it's undefined: anything
    on no values, a standard deviation (sample, n-1) on fewer than two."""
    functions = {
        "sum": sum, "mean": statistics.fmean, "median": statistics.median,
        "min": min, "max": max, "stddev": statistics.stdev,
    }
    needed = {"stddev": 2}
    return {
        stat: functions[stat](values) if len(values) >= needed.get(stat, 1) else None
        for stat in stats
    }


def row_year(schema: CategorySchema, row: dict) -> int | None:
    date_field = schema.default_date_field()
    value = row.get(date_field) if date_field else None
    if not value:
        return None
    try:
        return parse_partial_date(value).year
    except InvalidDateError:
        return None


def group_key(schema: CategorySchema, row: dict, by: str) -> str | None:
    """The group a row counts under, as `aggregate_counts` decides it;
    None for a row `--by year` leaves out (no usable date)."""
    if by == "year":
        year = row_year(schema, row)
        return str(year) if year is not None else None
    return row.get(by) or "(blank)"


@dataclass
class Measure:
    """How rows feed the statistics: `field`'s value, counted in its start
    year, or with `spread` divided across the years its start/end dates
    cover, in proportion to the days in each (partial dates read as the
    widest span: `2020`–`2022` is three equal thirds). `window` (inclusive
    dates, from `--after`/`--before`) keeps only the share falling inside
    it when spreading. A row with no usable end date (blank, or before the
    start) keeps its whole value in its start year."""

    field: str
    spread: bool = False
    window: tuple[date | None, date | None] | None = None

    def contributions(self, schema: CategorySchema, row: dict) -> dict[int | None, float]:
        """{year: share of the row's value}; {} when it has no value (or,
        spreading, none inside the window). Without spreading the year is
        the start year, None for a row with no usable date."""
        value = number(row.get(self.field))
        if value is None:
            return {}
        if not self.spread:
            return {row_year(schema, row): value}
        interval = row_interval(schema, row)
        if interval is None:
            return {}
        start, end = interval
        low, high = self._clip(start, end)
        if low > high:
            return {}
        total_days = (end - start).days + 1
        shares: dict[int | None, float] = {}
        for year in range(low.year, high.year + 1):
            days = (min(high, date(year, 12, 31)) - max(low, date(year, 1, 1))).days + 1
            shares[year] = value * days / total_days
        return shares

    def value(self, schema: CategorySchema, row: dict) -> float | None:
        shares = self.contributions(schema, row)
        return sum(shares.values()) if shares else None

    def _clip(self, start: date, end: date) -> tuple[date, date]:
        after, before = self.window or (None, None)
        return max(start, after) if after else start, min(end, before) if before else end


def row_interval(schema: CategorySchema, row: dict) -> tuple[date, date] | None:
    """The full dates a row covers: its start date through its end date,
    or through its own start's widest span (`2020` → all of 2020) when
    the end is blank or before the start. None with no usable start."""
    start_value = row.get(schema.default_date_field() or "") or ""
    try:
        start = inferred_start(start_value)
    except InvalidDateError:
        return None
    end_field = schema.end_date_field()
    end_value = (row.get(end_field) or "") if end_field else ""
    try:
        end = inferred_end(end_value) if end_value else None
    except InvalidDateError:
        end = None
    if end is None or end < start:
        end = inferred_end(start_value)
    return start, end


def has_end_date(schema: CategorySchema, row: dict) -> bool:
    """Whether `--spread` can spread this row past its start (an end date
    that parses and isn't before the start)."""
    end_field = schema.end_date_field()
    value = (row.get(end_field) or "") if end_field else ""
    if not value:
        return False
    try:
        return inferred_end(value) >= inferred_start(row.get(schema.default_date_field()) or "")
    except InvalidDateError:
        return False


def overlaps_window(schema: CategorySchema, row: dict, window: tuple[date | None, date | None]) -> bool:
    """Whether a row's dates touch the window at all — `--spread`'s take
    on `--after`/`--before`, which otherwise compare the start date only."""
    interval = row_interval(schema, row)
    if interval is None:
        return False
    after, before = window
    start, end = interval
    return (after is None or end >= after) and (before is None or start <= before)


def active_year_counts(schema: CategorySchema, rows: list[dict],
                       window: tuple[date | None, date | None] | None = None) -> list[tuple[str, int]]:
    """`--by year` counts under `--spread`: each row counts in every year
    its dates cover (inside the window), so a year's count is the entries
    active that year."""
    counter: Counter = Counter()
    after, before = window or (None, None)
    for row in rows:
        interval = row_interval(schema, row)
        if interval is None:
            continue
        start, end = max(interval[0], after) if after else interval[0], min(interval[1], before) if before else interval[1]
        for year in range(start.year, end.year + 1):
            counter[str(year)] += 1
    return sorted(counter.items(), key=lambda pair: pair[0])


def values_by_group(schema: CategorySchema, rows: list[dict], by: str | None, measure: Measure) -> dict[str | None, list[float]]:
    """{group: the values in that group}, blanks left out; a single `None`
    group when there's no `by`. Under `--by year` a spread row adds its
    share to each year it covers."""
    groups: dict[str | None, list[float]] = {}
    for row in rows:
        if by == "year":
            for year, share in measure.contributions(schema, row).items():
                if year is not None:
                    groups.setdefault(str(year), []).append(share)
            continue
        key = group_key(schema, row, by) if by else None
        value = measure.value(schema, row)
        if value is not None:
            groups.setdefault(key, []).append(value)
    return groups


def year_span(schema: CategorySchema, rows: list[dict], measure: Measure,
              first: int | None = None, last: int | None = None) -> tuple[int, int] | None:
    """The years `--per year` averages over: `first`/`last` when given
    (from `--after`/`--before`), otherwise the first and last year with a
    value. None when there's nothing to span."""
    years = [year for row in rows for year in measure.contributions(schema, row) if year is not None]
    if first is None:
        first = min(years) if years else None
    if last is None:
        last = max(years) if years else None
    if first is None or last is None or first > last:
        return None
    return first, last


def yearly_totals(schema: CategorySchema, rows: list[dict], measure: Measure, span: tuple[int, int]) -> list[float]:
    """The total for each year of `span`, a year with no value counting
    as 0 — leaving empty years out would inflate any average."""
    first, last = span
    totals = {year: 0.0 for year in range(first, last + 1)}
    for row in rows:
        for year, share in measure.contributions(schema, row).items():
            if year in totals:
                totals[year] += share
    return [totals[year] for year in range(first, last + 1)]
