"""Names an entry brings that the data repo doesn't know yet, and the rows
that will hold them: an organization in its category, a word in
`translations.csv`. They are written with the entry, never before it (see
`entries.add_entry`)."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .data import category_csv_path, load_category_rows
from .glossaries import Glossaries
from .keys import key_problem
from .schema import CategorySchema, FieldSpec, load_category_schema
from .translations import TRANSLATION_FIELDS, translations_csv_path


@dataclass(frozen=True)
class NewName:
    """`category` is where its row goes, None for `translations.csv`."""
    glossary: str
    value: str
    category: str | None


@dataclass
class Addition:
    """What to write about a new name: `{"en", "fr"}` for a word, the
    category's own fields for the others."""
    name: NewName
    values: dict[str, str]


class NameTaken(ValueError):
    """The row of an addition exists by now, or can't be written."""


def new_name(glossaries: Glossaries, schema: CategorySchema, field_name: str, value: str) -> NewName | None:
    """What could be said about the value of a field, or None: for a known
    one, or a place, whose names come with the tool."""
    spec = schema.get_field(field_name)
    value = (value or "").strip()
    if spec is None or not spec.glossary or not value or glossaries.is_known(spec.glossary, value):
        return None
    provider = glossaries.provider(spec.glossary)
    if provider is None and glossaries.holds_names(spec.glossary):
        return None
    if provider is not None and key_problem(value, []):
        return None
    return NewName(spec.glossary, value, provider)


def asked_fields(name: NewName, schemas: dict[str, CategorySchema]) -> list[tuple[str, FieldSpec]]:
    """What to ask about a new name, as (label, field): a word in each
    language, or the main fields of its category."""
    if name.category is None:
        return [("English", FieldSpec("en")), ("French", FieldSpec("fr"))]
    schema = schemas[name.category]
    return [(schema.label(spec.name), spec) for spec in schema.fields if not spec.generated and not spec.collapsed]


def first_values(name: NewName, schemas: dict[str, CategorySchema]) -> dict[str, str]:
    """The same fields, filled with the name as typed where it may be right:
    one in capitals is taken for an acronym, which isn't a full name."""
    fields = [spec.name for _, spec in asked_fields(name, schemas)]
    if name.category is None:
        filled = fields
    else:
        filled = [] if name.value.isupper() else schemas[name.category].source_fields(schemas[name.category].provides.name)
    return {field: name.value if field in filled else "" for field in fields}


def addition_problem(name: NewName, values: dict[str, str]) -> str | None:
    """Why these values can't be kept, or None. A word translated in one
    language only would be an error in `parco lint`."""
    if name.category is None and not all(values[language].strip() for language in ("en", "fr")):
        return "Fill in both languages"
    return None


def used_additions(schema: CategorySchema, values: dict, additions: Iterable[Addition]) -> list[Addition]:
    """Those an entry with these `values` still needs, one per name: the
    last, when the same one was given in several spellings."""
    used = {
        (spec.glossary.casefold(), (values.get(spec.name) or "").strip().casefold())
        for spec in schema.fields if spec.glossary
    }
    by_name = {(a.name.glossary.casefold(), a.name.value.casefold()): a for a in additions}
    return [addition for name, addition in by_name.items() if name in used]


def addition_path(data_dir: Path, addition: Addition) -> Path:
    category = addition.name.category
    return translations_csv_path(data_dir) if category is None else category_csv_path(data_dir, category)


@dataclass
class NewRows:
    """Rows to append to a CSV."""
    path: Path
    fieldnames: list[str]
    rows: list[dict]


def rows_to_add(data_dir: Path, additions: Iterable[Addition]) -> list[NewRows]:
    """One item per file. Raises NameTaken rather than repeat a row."""
    files: dict[Path, NewRows] = {}
    for addition in additions:
        name, path = addition.name, addition_path(data_dir, addition)
        if name.category is None:
            # Read as they are, whatever other columns the file has.
            existing = load_category_rows(data_dir, path.stem)
            target = files.setdefault(path, NewRows(path, TRANSLATION_FIELDS, []))
            same = [r for r in [*existing, *target.rows] if (r["category"] or "").casefold() == name.glossary.casefold()]
            row = {"id": name.value, "category": name.glossary, **addition.values}
        else:
            schema = load_category_schema(data_dir / "categories" / f"{name.category}.yaml")
            target = files.setdefault(path, NewRows(path, schema.field_names(), []))
            same = [*load_category_rows(data_dir, name.category), *target.rows]
            row = {"id": name.value, **addition.values}
        # Only a name is a key: a word may hold a ';'.
        taken = next((r["id"] for r in same if (r["id"] or "").casefold() == name.value.casefold()), None)
        problem = f"'{taken}' is already used." if taken else name.category and key_problem(name.value, [])
        if problem:
            raise NameTaken(f"{path.name}: {problem}")
        target.rows.append(row)
    return list(files.values())
