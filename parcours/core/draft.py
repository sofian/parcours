"""An entry being written: what stops it from being saved, what is still
missing and what looks doubtful. Core layer: no interface."""

import math
from dataclasses import dataclass, field

from .dates import InvalidDateError, date_input_problem
from .handlers.base import CategoryHandler, Match
from .schema import CategorySchema
from .validation import validate_common


@dataclass
class DraftCheck:
    invalid: dict[str, str] = field(default_factory=dict)   # field -> message; blocks saving
    missing: dict[str, str] = field(default_factory=dict)   # field (the first of a group) -> message; can be saved
    warnings: dict[str, str] = field(default_factory=dict)  # field ("" for the whole entry) -> message


def _is_number(value: str, whole: bool) -> bool:
    try:
        return math.isfinite(int(value) if whole else float(value))
    except ValueError:
        return False


def _invalid(schema: CategorySchema, vocab: dict, values: dict) -> dict[str, str]:
    """One message per field whose value can't be right. The message holds
    the values at fault, so an untouched problem keeps the same one."""
    problems = {}
    for issue in validate_common(schema, values, vocab):
        if issue.kind == "invalid" and issue.field:
            problems.setdefault(issue.field, issue.message)
    for spec in schema.fields:
        value = (values.get(spec.name) or "").strip()
        if not value or spec.is_skipped(values):
            continue
        if spec.type == "date" and (problem := date_input_problem(value, spec.precision)):
            problems[spec.name] = problem
        elif spec.type in ("int", "number") and not _is_number(value, whole=spec.type == "int"):
            problems[spec.name] = f"'{value}' is not a {'whole ' if spec.type == 'int' else ''}number."
    return problems


def check_draft(
    schema: CategorySchema, vocab: dict, handler: CategoryHandler, values: dict, original: dict | None = None
) -> DraftCheck:
    """`original` is the entry as it was before an edit: a problem it
    already had, untouched, only gives a warning."""
    check = DraftCheck()
    for issue in validate_common(schema, values, vocab):
        if issue.kind == "missing" and issue.field:
            check.missing[issue.field] = "Missing."
    for group in schema.require_one_of:
        if not any((values.get(name) or "").strip() for name in group):
            check.missing[group[0]] = f"Fill in at least one of: {', '.join(map(schema.label, group))}."

    for issue in handler.validate(values):
        check.warnings.setdefault(issue.field or "", issue.message)
    before = _invalid(schema, vocab, original) if original else {}
    for name, message in _invalid(schema, vocab, values).items():
        target = check.warnings if before.get(name) == message else check.invalid
        target[name] = message
    return check


def duplicates(handler: CategoryHandler, values: dict, rows: list[dict], own_id: str | None) -> list[Match]:
    """The entries `values` may repeat or relate to. `own_id` is the id of
    the entry being edited, None for a new one."""
    matches = []
    for row in rows:
        if own_id is not None and (row.get("id") or "") == own_id:
            continue
        try:
            matches.extend(handler.find_matches(values, [row]))
        except InvalidDateError:  # half typed here, or wrong in the CSV
            continue
    return matches
