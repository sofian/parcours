"""Exchange rates for converting amounts into the report currency (see
SPECS.md, "Currency conversion").

Rates come from the ECB's historical euro reference-rate file, averaged
per month and kept in the data repo's tracked `reference/rates.csv`
(`month, from, to, rate`, always from EUR). Only complete months are
written, and existing rows are never rewritten, so a number computed
once cannot change later. Core layer: no printing, no prompting —
fetching returns a `RefreshResult`, the CLI reports it."""

import csv
import io
import subprocess
import urllib.request
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .entries import git_commit, is_file_dirty
from .repo import load_repo_config

RATES_PATH = "reference/rates.csv"
ECB_HISTORY_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
_BASE = "EUR"
_HEADER = ["month", "from", "to", "rate"]


@dataclass
class RefreshResult:
    added: int = 0
    months: list[str] = field(default_factory=list)
    error: str | None = None
    committed: bool = False
    # The rates file already had uncommitted changes, so the new rows were
    # written but not committed (they'd be folded into someone else's edit).
    left_uncommitted: bool = False


def fetch_ecb_history(timeout: float = 30) -> str:
    """The ECB's full daily history (one zipped CSV, since 1999) as text."""
    with urllib.request.urlopen(ECB_HISTORY_URL, timeout=timeout) as response:
        payload = response.read()
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        return archive.read(archive.namelist()[0]).decode("utf-8")


def monthly_averages(ecb_csv: str) -> dict[tuple[str, str], float]:
    """{(month, currency): average EUR→currency rate} for every complete
    month: those before the latest month in the file, which may still be
    running. `N/A` cells (currencies not quoted that day, or retired) and
    the file's trailing empty column are skipped."""
    sums: dict[tuple[str, str], float] = defaultdict(float)
    counts: dict[tuple[str, str], int] = defaultdict(int)
    latest = ""
    for row in csv.DictReader(io.StringIO(ecb_csv)):
        month = (row.get("Date") or "")[:7]
        if len(month) != 7:
            continue
        latest = max(latest, month)
        for currency, value in row.items():
            if not currency or currency == "Date" or not value or value == "N/A":
                continue
            try:
                rate = float(value)
            except ValueError:
                continue
            sums[(month, currency.strip())] += rate
            counts[(month, currency.strip())] += 1
    return {key: sums[key] / counts[key] for key in sums if key[0] < latest}


class RatesTable:
    """EUR→currency monthly rates, as `{(month, currency): rate}`."""

    def __init__(self, rates: dict[tuple[str, str], float]):
        self._rates = rates

    def rate(self, currency: str, month: str) -> float | None:
        if currency == _BASE:
            return 1.0
        return self._rates.get((month, currency))

    def has(self, currency: str, month: str) -> bool:
        return self.rate(currency, month) is not None

    def convert(self, amount: float, from_currency: str, to_currency: str, month: str) -> float | None:
        """`amount` in `to_currency` at `month`'s rate, crossing through
        the euro (`amount / rate_from × rate_to`); None when a needed rate
        is missing. Within one currency no rate is needed at all."""
        if from_currency == to_currency:
            return amount
        rate_from, rate_to = self.rate(from_currency, month), self.rate(to_currency, month)
        if rate_from is None or rate_to is None:
            return None
        return amount / rate_from * rate_to


def rates_csv_path(data_dir: Path) -> Path:
    return data_dir / RATES_PATH


def load_rates(data_dir: Path) -> RatesTable:
    path = rates_csv_path(data_dir)
    if not path.is_file():
        return RatesTable({})
    rates = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("from") == _BASE:
                rates[(row["month"], row["to"])] = float(row["rate"])
    return RatesTable(rates)


def refresh_rates(data_dir: Path, fetch=None) -> RefreshResult:
    """Downloads the ECB history and appends every complete month not yet
    in `reference/rates.csv`. Existing rows are never rewritten. A failed
    download is returned as `error`, never raised. `fetch` is resolved at
    call time so tests can patch `fetch_ecb_history`."""
    try:
        ecb_csv = (fetch or fetch_ecb_history)()
    except Exception as exc:  # network, HTTP, bad zip: all reported the same way
        return RefreshResult(error=f"could not download ECB exchange rates: {exc}")

    path = rates_csv_path(data_dir)
    existing: set[tuple[str, str]] = set()
    if path.is_file():
        with open(path, encoding="utf-8", newline="") as fh:
            existing = {(row["month"], row["to"]) for row in csv.DictReader(fh) if row.get("from") == _BASE}

    new = sorted((key, rate) for key, rate in monthly_averages(ecb_csv).items() if key not in existing)
    if not new:
        return RefreshResult()

    path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not path.is_file()
    with open(path, "a", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        if write_header:
            writer.writerow(_HEADER)
        for (month, currency), rate in new:
            writer.writerow([month, _BASE, currency, f"{rate:.6g}"])
    return RefreshResult(added=len(new), months=sorted({month for (month, _), _ in new}))


def _in_git_repo(data_dir: Path) -> bool:
    result = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=data_dir, capture_output=True, text=True,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


def refresh_and_commit(data_dir: Path, fetch=None) -> RefreshResult:
    """`refresh_rates`, then commits the rates file as "Updated exchange
    rates" — unless it already had uncommitted changes before the refresh
    (then the rows are written but left for the user to commit), or the
    data dir isn't a git repo."""
    git = _in_git_repo(data_dir)
    was_dirty = git and rates_csv_path(data_dir).is_file() and is_file_dirty(data_dir, RATES_PATH)
    result = refresh_rates(data_dir, fetch=fetch)
    if git and result.added:
        result.committed = git_commit(data_dir, RATES_PATH, "Updated exchange rates", was_dirty)
        result.left_uncommitted = was_dirty
    return result


# --- Which amounts need converting -------------------------------------

def has_amount(schema) -> bool:
    """A category takes part in conversion when its schema has an `amount`
    and a `currency` field (grants, recognitions) — decided by the schema,
    never by category name."""
    return schema.get_field("amount") is not None and schema.get_field("currency") is not None


def report_currency(data_dir: Path) -> str | None:
    currency = (load_repo_config(data_dir).get("currency") or {}).get("report")
    return str(currency).upper() if currency else None


def default_currency(data_dir: Path) -> str | None:
    """What a blank `currency` cell stands for (the field's
    `$currency.default`)."""
    currency = (load_repo_config(data_dir).get("currency") or {}).get("default")
    return str(currency).upper() if currency else None


def converted_field(data_dir: Path) -> str | None:
    """The derived column holding amounts in the report currency, e.g.
    `amount_cad`; None when `parco.yaml` sets no report currency."""
    report = report_currency(data_dir)
    return f"amount_{report.lower()}" if report else None


def conversion_month(value: str | None) -> str | None:
    """The month an amount converts at: its date's month, January for a
    year-only date (the partial-date rule for a start date)."""
    value = (value or "").strip()
    if len(value) >= 7:
        return value[:7]
    if len(value) == 4 and value.isdigit():
        return f"{value}-01"
    return None


def _amount(row: dict) -> float | None:
    try:
        return float((row.get("amount") or "").strip())
    except ValueError:
        return None


def row_conversion(data_dir: Path, schema, row: dict) -> tuple[float, str, str] | None:
    """(amount, currency, month) for a row that has an amount to convert."""
    amount = _amount(row)
    date_field = schema.default_date_field()
    month = conversion_month(row.get(date_field)) if date_field else None
    currency = (row.get("currency") or "").strip().upper() or default_currency(data_dir)
    if amount is None or month is None or not currency:
        return None
    return amount, currency, month


def convert_row(data_dir: Path, schema, row: dict, rates: RatesTable) -> float | None:
    report = report_currency(data_dir)
    conversion = row_conversion(data_dir, schema, row)
    if report is None or conversion is None:
        return None
    amount, currency, month = conversion
    return rates.convert(amount, currency, report, month)


def _needed(data_dir: Path, schema, rows: list[dict], rates: RatesTable) -> set[tuple[str, str]]:
    report = report_currency(data_dir)
    needed = set()
    for row in rows:
        conversion = row_conversion(data_dir, schema, row)
        if report is None or conversion is None or conversion[1] == report:
            continue
        _, currency, month = conversion
        needed |= {(c, month) for c in (currency, report) if not rates.has(c, month)}
    return needed


def missing_rates(data_dir: Path, schema, rows: list[dict], rates: RatesTable, today: date | None = None) -> set[tuple[str, str]]:
    """(currency, month) rates the rows need that aren't in `rates` yet
    but could be fetched: only complete months, since the ECB can't have
    a monthly average for one still running."""
    current = (today or date.today()).strftime("%Y-%m")
    return {(c, m) for c, m in _needed(data_dir, schema, rows, rates) if m < current}


def unconverted_rows(data_dir: Path, schema, rows: list[dict], rates: RatesTable) -> list[dict]:
    """Rows with an amount that still can't be converted (month not over,
    currency the ECB doesn't quote, …) — never guessed, reported."""
    report = report_currency(data_dir)
    return [
        row for row in rows
        if report and row_conversion(data_dir, schema, row) is not None
        and convert_row(data_dir, schema, row, rates) is None
    ]
