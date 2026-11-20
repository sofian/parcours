"""Columns for `parco list`'s table and the `edit`/`delete` pickers (see
SPECS.md, "CLI" -> "list"). Resolves which fields to show — a schema's
`list_fields`, overridden by `--fields`, plus extras like the
`--order-by` field — and each row's cell values in a given language.
Core layer: no printing, no prompting; fitting the table to a terminal
is the CLI's job."""

from .schema import CategorySchema
from .templating import resolve_field

ALL_FIELDS = "all"


class UnknownListField(ValueError):
    """`list_fields`/`--fields` named something that is neither a schema
    field, a bilingual base name (`title` for `title_en`/`title_fr`), nor a
    handler-derived field."""

    def __init__(self, names: list[str]):
        self.names = names
        super().__init__(f"Unknown field(s): {', '.join(names)}")


def known_list_names(schema: CategorySchema, derived: list[str]) -> set[str]:
    return set(schema.field_names()) | schema.bilingual_bases() | set(derived)


def _fallback_fields(schema: CategorySchema) -> list[str]:
    """Today's summary set, for schemas with no `list_fields`: required
    fields, then `require_one_of` fields."""
    names = [f.name for f in schema.fields if f.required]
    for group in schema.require_one_of:
        names.extend(group)
    return names


def list_columns(
    schema: CategorySchema,
    requested: list[str] | None = None,
    extra: list[str] | None = None,
    derived: list[str] | None = None,
) -> list[str]:
    """Ordered column names, always starting with `id`, without duplicates.
    `requested` (from `--fields`) replaces `list_fields`; `["all"]` means
    every schema field. `extra` names are appended when not already shown."""
    known = known_list_names(schema, derived or [])
    if requested is None and not schema.list_fields:
        # The fallback isn't something the user chose to list, so a typo in
        # `require_one_of` (lint's business) just drops that column.
        base = [name for name in _fallback_fields(schema) if name in known]
    elif requested is None:
        base = schema.list_fields
    elif requested == [ALL_FIELDS]:
        base = schema.field_names()
    else:
        base = requested

    unknown = [name for name in base if name != "id" and name not in known]
    if unknown:
        raise UnknownListField(unknown)

    columns = ["id"]
    for name in [*base, *(extra or [])]:
        if name not in columns:
            columns.append(name)
    return columns


def list_cells(row: dict, columns: list[str], language: str) -> dict[str, str]:
    """One table row: each column's value, bilingual names resolved by
    `language` (falling back to the other language), blanks as ""."""
    cells = {}
    for name in columns:
        value = resolve_field(row, name, language)
        cells[name] = "" if value is None else str(value)
    return cells
