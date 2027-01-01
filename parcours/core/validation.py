"""Required/vocab/require_one_of/date-precision checks that apply to
*every* category regardless of handler — "A handler owns: extra field
validation beyond required/vocab checks" (SPECS.md, "Category handlers")."""

from dataclasses import dataclass

from .dates import InvalidDateError, date_format_hint, ends_before_start, meets_precision_floor
from .names import InvalidPersonListError, parse_person_list
from .schema import CategorySchema
from .vocab import is_valid_value


@dataclass
class LintIssue:
    category: str
    row_id: str | None
    field: str | None
    message: str
    severity: str = "error"
    # Or "missing": blank where a value is needed; or "untranslated": a
    # word with no translation, which isn't wrong in itself; or "spelling":
    # a name written in another way elsewhere, to settle for every entry.
    kind: str = "invalid"


def _is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def validate_common(schema: CategorySchema, entry: dict, vocab: dict) -> list[LintIssue]:
    issues: list[LintIssue] = []
    row_id = entry.get("id")

    for f in schema.fields:
        if f.generated:
            continue
        value = entry.get(f.name)
        blank = _is_blank(value)

        if f.is_skipped(entry):
            if not blank:
                issues.append(LintIssue(
                    schema.name, row_id, f.name,
                    f"'{f.name}' does not apply here (skip_when {f.skip_when}) but holds '{value}'",
                ))
            continue

        if blank and f.is_required(entry):
            issues.append(LintIssue(
                schema.name, row_id, f.name, f"'{f.name}' is required but blank", kind="missing",
            ))
            continue

        if blank:
            continue

        if f.vocab and not is_valid_value(vocab, f.vocab, value):
            issues.append(LintIssue(
                schema.name, row_id, f.name,
                f"'{value}' is not a valid value for vocab '{f.vocab}'",
            ))

        if f.type == "date" and f.precision:
            try:
                if not meets_precision_floor(value, f.precision):
                    issues.append(LintIssue(
                        schema.name, row_id, f.name,
                        f"'{f.name}' must have at least {f.precision} precision, got '{value}' "
                        f"(use {date_format_hint(f.precision)})",
                    ))
            except InvalidDateError:
                issues.append(LintIssue(
                    schema.name, row_id, f.name,
                    f"'{f.name}' is not a valid date: '{value}' (use {date_format_hint(f.precision)})",
                ))

        if f.type == "person_list":
            try:
                parse_person_list(value)
            except InvalidPersonListError as exc:
                issues.append(LintIssue(
                    schema.name, row_id, f.name, f"'{f.name}' is not a valid person list: {exc}",
                ))

    for start_name, end_name in schema.date_ranges():
        start, end = entry.get(start_name), entry.get(end_name)
        if _is_blank(start) or _is_blank(end):
            continue
        try:
            if ends_before_start(start, end):
                issues.append(LintIssue(
                    schema.name, row_id, end_name,
                    f"'{end_name}' ({end}) is before '{start_name}' ({start}) "
                    f"(a partial date counts as its first day)",
                ))
        except InvalidDateError:
            pass  # already flagged above as not a valid date

    for group in schema.require_one_of:
        if not any(not _is_blank(entry.get(name)) for name in group):
            issues.append(LintIssue(
                schema.name, row_id, None, f"At least one of {group} must be filled", kind="missing",
            ))

    return issues
