"""What a `glossary:` value means: how it reads in a language, whether it
is known, what can be suggested (see SPECS.md, "Names and words").

Three sources: the category that `provides:` the glossary, the data
repo's `translations.csv`, and the tables shipped with the tool."""

import csv
from functools import cache
from importlib.resources import files
from pathlib import Path

from .data import load_category_rows
from .schema import CategorySchema
from .translations import TranslationsTable, load_translations, translations_csv_path

COUNTRY, CITY = "country", "city"


def _fold(text: str | None) -> str:
    return (text or "").strip().casefold()


def _read_table(name: str) -> list[dict]:
    with files("parcours").joinpath("data", name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


@cache
def _countries() -> dict[str, dict]:
    """The shipped countries by any spelling, folded: English, French, and
    the other ones in `also` ("USA")."""
    table = {}
    for row in _read_table("countries.csv"):
        for name in (row["en"], row["fr"], *row["also"].split(";")):
            if name:
                table[_fold(name)] = row
    return table


@cache
def _cities() -> dict[tuple[str, str], dict]:
    """The shipped cities by (either name, English name of the country)."""
    table = {}
    for row in _read_table("cities.csv"):
        names = {"en": row["city_en"], "fr": row["city_fr"]}
        for name in names.values():
            table.setdefault((_fold(name), _fold(row["country"])), names)
    return table


def country_field(schema: CategorySchema) -> str | None:
    """The field holding the country of an entry's city."""
    return next((f.name for f in schema.fields if f.glossary and _fold(f.glossary) == COUNTRY), None)


class Glossaries:
    """Values match ignoring case, as people don't expect capitals alone to
    make two different things."""

    def __init__(self, translations: TranslationsTable, provided: dict[str, tuple[CategorySchema, list[dict]]]):
        self.translations = translations
        self._provided = {_fold(glossary): source for glossary, source in provided.items()}
        self._rows = {
            glossary: {_fold(row["id"]): row for row in reversed(rows) if _fold(row.get("id"))}
            for glossary, (_, rows) in self._provided.items()
        }

    def provider(self, glossary: str) -> str | None:
        """The category whose rows are this glossary's values."""
        source = self._provided.get(_fold(glossary))
        return source[0].name if source else None

    def holds_names(self, glossary: str) -> bool:
        """Whether its values are names, the same in every language unless
        said otherwise, rather than words to translate."""
        return _fold(glossary) in (COUNTRY, CITY) or self.provider(glossary) is not None

    def is_closed(self, glossary: str) -> bool:
        """Whether its values all come from a list, so that any other is
        likely a mistake."""
        return _fold(glossary) == COUNTRY

    def _found(self, glossary: str, value: str, country: str) -> dict | None:
        """`{"en", "fr"}` for a known value, either side possibly blank."""
        glossary, typed, value = _fold(glossary), value.strip(), _fold(value)
        if glossary in self._rows:
            row = self._rows[glossary].get(value)
            if row is None:
                return None
            name = self._provided[glossary][0].provides.name
            names = {language: (row.get(f"{name}_{language}") or "").strip() for language in ("en", "fr")}
            own = names["en"] or names["fr"] or row["id"].strip()
            return {language: text or own for language, text in names.items()}
        entry = self.translations.get(glossary, typed)
        if entry is not None:
            return {"en": entry.en, "fr": entry.fr}
        if glossary == COUNTRY:
            return _countries().get(value)
        if glossary == CITY:
            named = _countries().get(_fold(country))
            return _cities().get((value, _fold(named["en"]))) if named else None
        return None

    def is_known(self, glossary: str, value: str, country: str = "") -> bool:
        return self._found(glossary, value, country) is not None

    def text(self, glossary: str, value: str, language: str, country: str = "") -> str:
        """`value` in `language`, or as typed when nothing says otherwise.
        `country` tells namesake cities apart."""
        return (self._found(glossary, value, country) or {}).get(language) or value

    def own_values(self, glossary: str) -> list[str]:
        """Those with a row in the data repo."""
        folded = _fold(glossary)
        if folded in self._rows:
            return [row["id"] for row in self._rows[folded].values()][::-1]
        return [entry.id for entry in self.translations.all() if _fold(entry.category) == folded and entry.id]

    def known_values(self, glossary: str) -> list[str]:
        """The values an entry can use, as they are best typed."""
        values = self.own_values(glossary)
        if self.is_closed(glossary):
            values += dict.fromkeys(row["en"] for row in _countries().values())
        return values

    def resolve_row(self, schema: CategorySchema, row: dict, language: str) -> dict:
        """`row` with every glossary field reading in `language`."""
        of_country = country_field(schema)
        country = (row.get(of_country) or "") if of_country else ""
        resolved = dict(row)
        for field in schema.fields:
            if field.glossary and row.get(field.name):
                resolved[field.name] = self.text(field.glossary, row[field.name], language, country)
        return resolved


def load_glossaries(data_dir: Path, schemas: dict[str, CategorySchema], required: bool = True) -> Glossaries:
    """A missing `translations.csv` raises FileNotFoundError, or counts as
    empty when it isn't `required`."""
    provided = {
        schema.provides.glossary: (schema, load_category_rows(data_dir, schema.name))
        for schema in schemas.values() if schema.provides
    }
    path = translations_csv_path(data_dir)
    translations = load_translations(path) if required or path.is_file() else TranslationsTable([])
    return Glossaries(translations, provided)
