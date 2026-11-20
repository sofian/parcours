"""Printing a table to the terminal: cells flattened to one line and, when
stdout is a terminal, cut with `…` so the table fits its width. Piped
output is never truncated."""

import shutil
import sys

from ..core.data import format_table

_SEPARATOR = " | "
_MIN_WIDTH = 3


def terminal_width() -> int | None:
    """The terminal's width, or None when stdout isn't a terminal."""
    if not sys.stdout.isatty():
        return None
    return shutil.get_terminal_size().columns


def _flatten(value) -> str:
    return " ".join(str(value).splitlines())


def fit_rows(columns: list[str], rows: list[dict], max_width: int | None) -> list[dict]:
    """Rows with newlines flattened and, if `max_width` is set, long cells
    cut so the table fits: the widest column shrinks first, one character
    at a time, never below `max(3, len(header))`."""
    flat = [{col: _flatten(row.get(col, "")) for col in columns} for row in rows]
    if max_width is None or not columns:
        return flat

    widths = {col: max([len(col), *(len(row[col]) for row in flat)]) for col in columns}
    floors = {col: max(_MIN_WIDTH, len(col)) for col in columns}
    budget = max_width - len(_SEPARATOR) * (len(columns) - 1)
    while sum(widths.values()) > budget:
        shrinkable = [col for col in columns if widths[col] > floors[col]]
        if not shrinkable:
            break
        widest = max(shrinkable, key=lambda col: widths[col])
        widths[widest] -= 1

    def _cut(value: str, width: int) -> str:
        return value if len(value) <= width else value[: width - 1] + "…"

    return [{col: _cut(row[col], widths[col]) for col in columns} for row in flat]


def render_table(columns: list[str], rows: list[dict], max_width: int | None) -> str:
    return format_table(columns, fit_rows(columns, rows, max_width))
