"""Plain-text rendering of view entries, for `parco list --format text`:
one readable line per entry, to paste into an email or a form. Reuses
`views.yaml`'s field mappings (see SPECS.md, "views.yaml (draft)"), so a
category reads the same way it does on the CV. Core layer: reads the data
repo's translations and citation export, never prompts or prints."""

import re
from pathlib import Path

from .build import add_citations, close_open_range, missing_citation_note, prepare_view_rows, view_entries
from .dates import InvalidDateError, PartialDate, parse_partial_date
from .glossaries import load_glossaries
from .handlers import load_handler
from .handlers.base import HandlerContext
from .handlers.publications import PublicationsHandler
from .punctuation import collapse_doubled_periods
from .schema import load_all_schemas
from .views import ViewSpec

_DATE_KEYS = ("date", "start_date", "end_date")
_TRAILING_KEYS = ("location", "summary", "highlights")
_SENTENCE_ENDINGS = (".", "!", "?", "…")
# Markup or closing quotes that may follow a part's own end mark: "*Title.*".
_CLOSERS = "*_”’» \u00a0"

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])")

# Month names are a date-formatting convention (like RenderCV's own
# locale), not user-facing strings to translate. Any other language
# keeps ISO dates.
_MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "fr": ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."],
}


def default_view_for(views: dict[str, ViewSpec], category: str) -> ViewSpec | None:
    """The view named after the category, else the first view reading it."""
    view = views.get(category)
    if view is not None and view.source == category:
        return view
    return next((v for v in views.values() if v.source == category), None)


def _parse(value):
    try:
        return parse_partial_date(str(value))
    except InvalidDateError:
        return None


def _day(day: int, language: str) -> str:
    return "1er" if language == "fr" and day == 1 else str(day)


def _month_day(pd: PartialDate, language: str) -> str:
    """The date without its year: "Nov 20" / "20 nov."."""
    month = _MONTHS[language][pd.month - 1]
    if pd.day is None:
        return month
    return f"{_day(pd.day, language)} {month}" if language == "fr" else f"{month} {pd.day}"


def _format_date(pd: PartialDate, language: str) -> str:
    if pd.precision == "year":
        return str(pd.year)
    if pd.precision == "day" and language == "en":
        return f"{_month_day(pd, language)}, {pd.year}"
    return f"{_month_day(pd, language)} {pd.year}"


def _format_same_year(start: PartialDate, end: PartialDate, language: str) -> str:
    """A range of two equally precise dates in one year, the year shown once."""
    year = start.year
    if start.precision == "month":
        return f"{_MONTHS[language][start.month - 1]}–{_MONTHS[language][end.month - 1]} {year}"
    if start.month == end.month:
        month = _MONTHS[language][start.month - 1]
        if language == "fr":
            return f"{_day(start.day, language)}–{end.day} {month} {year}"
        return f"{month} {start.day}–{end.day}, {year}"
    if language == "fr":
        return f"{_month_day(start, language)} – {_month_day(end, language)} {year}"
    return f"{_month_day(start, language)} – {_month_day(end, language)}, {year}"


def format_date_range(start, end, language: str, date=None) -> str:
    """A view entry's dates as readable text: `date` alone, or a
    `start`–`end` range sharing what both ends have in common
    ("Nov 20–22, 2024"). An open range ends with a dash ("Sep 2020–").
    A value that isn't a date (`in progress`) passes through as is."""
    if not start and not end:
        if not date:
            return ""
        parsed = _parse(date)
        if parsed is None or language not in _MONTHS:
            return str(date)
        return _format_date(parsed, language)

    if start and end and str(start) == str(end):
        return format_date_range(None, None, language, date=start)
    if not end:
        return f"{format_date_range(None, None, language, date=start)}–"
    if not start:
        return format_date_range(None, None, language, date=end)

    start_date, end_date = _parse(start), _parse(end)
    if start_date is None or end_date is None or language not in _MONTHS:
        return f"{start} – {end}"
    if (
        start_date.precision == end_date.precision != "year"
        and start_date.year == end_date.year
    ):
        return _format_same_year(start_date, end_date, language)
    if start_date.precision == end_date.precision == "year":
        return f"{start_date.year}–{end_date.year}"
    return f"{_format_date(start_date, language)} – {_format_date(end_date, language)}"


def _as_text(value) -> str:
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value if v)
    return str(value).strip() if value is not None else ""


def _ends_sentence(text: str) -> bool:
    return text.rstrip(_CLOSERS).endswith(_SENTENCE_ENDINGS)


def _sentence(text: str) -> str:
    return text if _ends_sentence(text) else f"{text}."


def _join(parts: list[str], separator: str) -> str:
    """Joins with `separator`, or just a space after a part that already
    ends a sentence (a template's own "{city}, {country}.")."""
    text = parts[0]
    for part in parts[1:]:
        text += f" {part}" if _ends_sentence(text) else f"{separator}{part}"
    return text


def strip_markup(text: str) -> str:
    """Drops the `**bold**`/`*italic*` Markdown that view templates and
    rendered citations carry, for plain-text output."""
    return _ITALIC.sub(r"\1", _BOLD.sub(r"\1", text))


def format_entry_line(entry: dict, language: str) -> str:
    """One view entry (as `_map_row_to_entry` builds it) as one line: its
    naming fields in view order, then location and dates, as a sentence;
    then the summary; then the highlights, `;`-separated. A value already
    shown earlier on the line is skipped."""
    shown: set[str] = set()

    def fresh(values) -> list[str]:
        result = []
        for value in values:
            text = _as_text(value)
            if text and text not in shown:
                shown.add(text)
                result.append(text)
        return result

    head = fresh(
        value for key, value in entry.items()
        if key not in _DATE_KEYS and key not in _TRAILING_KEYS
    )
    head += fresh([entry.get("location")])
    dates = format_date_range(entry.get("start_date"), entry.get("end_date"), language, date=entry.get("date"))
    head += fresh([dates])

    sentences = []
    if head:
        sentences.append(_sentence(_join(head, ", ")))
    sentences += [_sentence(text) for text in fresh([entry.get("summary")])]
    highlights = entry.get("highlights") or []
    if isinstance(highlights, str):
        highlights = [highlights]
    highlights = fresh(highlights)
    if highlights:
        sentences.append(_sentence(_join(highlights, "; ")))
    return collapse_doubled_periods(" ".join(sentences))


def entry_lines(
    data_dir: Path,
    schema,
    view: ViewSpec,
    rows: list[dict],
    language: str,
    citation_style: str = "apa",
    markup: bool = False,
) -> list[str]:
    """Already-selected category rows as one readable line each, in
    `language`: through `view`'s field mapping, or, for a citation-capable
    category, as its formatted citation in `citation_style`. `markup`
    keeps the templates' Markdown emphasis; otherwise it's stripped."""
    handler = load_handler(schema, HandlerContext(data_dir=data_dir))
    glossaries = load_glossaries(data_dir, load_all_schemas(data_dir / "categories"))
    prepared = prepare_view_rows(schema, handler, rows, glossaries, language)

    if isinstance(handler, PublicationsHandler):
        cited = add_citations(data_dir, handler, prepared, citation_style, language)
        lines = [
            row["zotero_citation"] or missing_citation_note(row.get("id") or "")
            for row in cited
        ]
    else:
        entries = [close_open_range(schema, view, entry) for entry in view_entries(view, prepared, language)]
        lines = [format_entry_line(entry, language) for entry in entries]
    return lines if markup else [strip_markup(line) for line in lines]
