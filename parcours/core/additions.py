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
from .schema import CategorySchema, load_category_schema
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


def used_additions(schema: CategorySchema, values: dict, additions: Iterable[Addition]) -> list[Addition]:
    """Those an entry with these `values` still needs."""
    used = {
        (spec.glossary.casefold(), (values.get(spec.name) or "").strip().casefold())
        for spec in schema.fields if spec.glossary
    }
    return [a for a in additions if (a.name.glossary.casefold(), a.name.value.casefold()) in used]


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
        problem = key_problem(name.value, [r["id"] for r in same])
        if problem:
            raise NameTaken(f"{path.name}: {problem}")
        target.rows.append(row)
    return list(files.values())
