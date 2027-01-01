"""Lookups: a read-only column a category takes from another category's
row by key — e.g. `grants.funder_type` from the `organizations` row whose
`id` is the grant's `funder` (see SPECS.md, "Lookups"). Not a foreign
key: the link is the plain text value, and a value with no target row
simply has no lookup value (lint warns)."""

from pathlib import Path

from .data import load_category_rows
from .schema import CategorySchema, Lookup, load_category_schema

KEY_FIELD = "id"
# Derived names the CLI already gives a meaning to (`--by year`, `--fields year`).
RESERVED_NAMES = ("year",)


def _folded(value: str | None) -> str:
    """Keys match ignoring case, as glossary values do."""
    return (value or "").strip().casefold()


def lookup_index(data_dir: Path, lookup: Lookup) -> dict[str, str]:
    """`{key: target field value}` over the target category's rows. Keys
    are stripped and folded, blank keys skipped, and the first row wins on a
    duplicate key (the same rule as the SQL join in `data.py`)."""
    index: dict[str, str] = {}
    for row in load_category_rows(data_dir, lookup.table):
        key = _folded(row.get(KEY_FIELD))
        if key and key not in index:
            index[key] = row.get(lookup.field) or ""
    return index


def lookup_value(index: dict[str, str], row: dict, lookup: Lookup) -> str | None:
    """The looked-up value for `row`, or None when its `match` value is
    blank, has no target row, or the target value is blank."""
    key = _folded(row.get(lookup.match))
    return index.get(key) or None if key else None


def references(data_dir: Path, schemas: dict[str, CategorySchema], category: str, key: str) -> dict[str, int]:
    """How many entries of each category look up `category`'s `key` row,
    or show its name."""
    provides = schemas[category].provides if category in schemas else None
    counts = {}
    for name, schema in schemas.items():
        fields = {lookup.match for lookup in schema.lookups if lookup.table == category}
        if provides:
            fields |= {f.name for f in schema.fields if (f.glossary or "").casefold() == provides.glossary.casefold()}
        if not fields:
            continue
        count = sum(
            any(_folded(row.get(match)) == _folded(key) for match in fields) for row in load_category_rows(data_dir, name)
        )
        if count:
            counts[name] = count
    return counts


def lookup_target_values(data_dir: Path, lookup: Lookup) -> list[str]:
    """The values `lookup` can take: its target field's vocab, or [] when
    the field has none or the target can't be read."""
    from .vocab import load_vocab

    try:
        target = load_category_schema(data_dir / "categories" / f"{lookup.table}.yaml")
        spec = target.get_field(lookup.field)
        if spec is None or not spec.vocab:
            return []
        return list(load_vocab(data_dir / "vocab.yaml").get(spec.vocab, []))
    except (OSError, ValueError):
        return []


def lookup_config_errors(
    schemas: dict[str, CategorySchema], schema: CategorySchema, computed: list[str] = (),
) -> list[tuple[str, str]]:
    """`(lookup name, message)` for each of `schema`'s lookups that can't
    work: a name already used by another derived column (`computed`, the
    handler's own, or a reserved one), an unknown target table, a target
    with no `key` field, or a target field the target doesn't have."""
    errors = []
    for lookup in schema.lookups:
        target = schemas.get(lookup.table)
        if lookup.name in (*computed, *RESERVED_NAMES):
            errors.append((lookup.name, f"lookup name '{lookup.name}' is already a derived column"))
        elif target is None:
            errors.append((lookup.name, f"lookup table '{lookup.table}' is not a category"))
        elif target.get_field(KEY_FIELD) is None:
            errors.append((lookup.name, f"lookup table '{lookup.table}' has no '{KEY_FIELD}' field"))
        elif target.get_field(lookup.field) is None:
            errors.append((lookup.name, f"lookup table '{lookup.table}' has no field '{lookup.field}'"))
    return errors
