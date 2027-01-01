"""What past entries can offer to one being written: known values, the
ones a typed text matches or resembles, and a field filled from another.
Core layer: plain functions over rows and schemas, no interface."""

import difflib
import re
import unicodedata
from collections import Counter
from pathlib import Path

from .data import load_category_rows
from .glossaries import load_glossaries
from .schema import CategorySchema

_SIMILAR = 0.85   # enough to ask about while typing
_ALIKE = 0.9      # enough to report in entries already written


def split_values(value: str | None) -> list[str]:
    """The items of a `;`-separated cell."""
    return [item.strip() for item in (value or "").split(";") if item.strip()]


def _fold(text: str) -> list[str]:
    """The words of a text without case or accents."""
    text = unicodedata.normalize("NFKD", text).casefold()
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", text)


def _without_digits(text: str) -> str:
    return " ".join(re.sub(r"\d+", " ", " ".join(_fold(text))).split())


class KnownValues:
    """The values already in the data repo, read once."""

    def __init__(self, data_dir: Path, schemas: dict[str, CategorySchema]):
        self._data_dir = data_dir
        self._schemas = schemas
        self._rows: dict[str, list[dict]] = {}
        self._values: dict[tuple[str, str], list[str]] = {}
        self._glossaries = None

    def suggests(self, schema: CategorySchema, name: str) -> bool:
        spec = schema.get_field(name)
        if spec is None or spec.vocab:
            return False
        return bool(spec.type == "person_list" or spec.titles_in or spec.glossary or spec.suggest)

    def values(self, schema: CategorySchema, name: str) -> list[str]:
        """Most used first, then the known ones no entry uses yet."""
        if not self.suggests(schema, name):
            return []
        if (schema.name, name) not in self._values:
            self._values[schema.name, name] = self._collect(schema, schema.get_field(name))
        return self._values[schema.name, name]

    def _collect(self, schema: CategorySchema, spec) -> list[str]:
        if spec.type == "person_list":
            return self._used(lambda f: f.type == "person_list", split_values)
        if spec.titles_in:
            used = self._used(lambda f: f.titles_in == spec.titles_in, split_values)
            return list(dict.fromkeys(used + self._titles(spec.titles_in)))
        if spec.glossary:
            used = self._used(lambda f: f.glossary == spec.glossary)
            if self._glossaries is None:
                self._glossaries = load_glossaries(self._data_dir, self._schemas, required=False)
            return list(dict.fromkeys(used + self._glossaries.known_values(spec.glossary)))
        base = spec.name[:-3] if spec.name.endswith(("_en", "_fr")) else spec.name
        names = schema.source_fields(base)
        return self._used(lambda f: f.name in names, categories=[schema])

    def _category_rows(self, name: str) -> list[dict]:
        if name not in self._rows:
            self._rows[name] = load_category_rows(self._data_dir, name)
        return self._rows[name]

    def _used(self, wanted, split=lambda value: [(value or "").strip()], categories=None) -> list[str]:
        """Values of every field `wanted` accepts, the most used first."""
        count = Counter()
        for schema in categories or self._schemas.values():
            names = [f.name for f in schema.fields if wanted(f)]
            for row in self._category_rows(schema.name) if names else []:
                for name in names:
                    count.update(value for value in split(row.get(name)) if value)
        return [value for value, _ in count.most_common()]

    def _titles(self, category: str) -> list[str]:
        schema = self._schemas.get(category)
        if schema is None:
            return []
        titles = [(row.get(name) or "").strip() for row in self._category_rows(category) for name in schema.title_fields()]
        return [title for title in titles if title and ";" not in title]


def matching(text: str, values: list[str], limit: int = 8) -> list[str]:
    """The values in which each typed word starts a word, in any order."""
    typed = _fold(text)
    if not typed:
        return []
    found = []
    for value in values:
        words = _fold(value)
        if all(any(word.startswith(start) for word in words) for start in typed):
            found.append(value)
            if len(found) == limit:
                break
    return found


def similar(text: str, values: list[str]) -> list[str]:
    """Known values an unknown one may be a misspelling of, the closest
    first. Empty if it is known, or if only digits differ."""
    text = text.strip()
    if not text or any(value.casefold() == text.casefold() for value in values):
        return []
    typed, letters = " ".join(sorted(_fold(text))), _without_digits(text)
    scores = {}
    for value in values:
        other = " ".join(sorted(_fold(value)))
        if other != typed and _without_digits(value) == letters:
            continue
        matcher = difflib.SequenceMatcher(None, typed, other)
        if matcher.quick_ratio() >= _SIMILAR and matcher.ratio() >= _SIMILAR:
            scores[value] = matcher.ratio()
    return sorted(scores, key=scores.get, reverse=True)[:3]


def alike(values: list[str]) -> list[tuple[str, str]]:
    """Pairs of values that may be one thing written two ways: the same
    but for case, accents or punctuation, or nearly so. Values that differ
    only by digits are not."""
    texts = [(" ".join(sorted(_fold(value))), _without_digits(value)) for value in values]
    pairs = []
    for i, (text, letters) in enumerate(texts):
        matcher = difflib.SequenceMatcher(None, b=text)
        for j in range(i + 1, len(values)):
            other, other_letters = texts[j]
            if text != other:
                if letters == other_letters:
                    continue
                matcher.set_seq1(other)
                if min(matcher.real_quick_ratio(), matcher.quick_ratio()) < _ALIKE or matcher.ratio() < _ALIKE:
                    continue
            pairs.append((values[i], values[j]))
    return pairs


def filled_value(schema: CategorySchema, rows: list[dict], name: str, entry: dict) -> str | None:
    """What `fill_from` gives a field: the value of every past entry with
    the same source, digits aside, when they all agree."""
    spec = schema.get_field(name)
    if spec is None or not spec.fill_from:
        return None
    sources = schema.source_fields(spec.fill_from)

    def folded(row: dict) -> set[str]:
        return {_without_digits(row.get(source) or "") for source in sources} - {""}

    wanted = folded(entry)
    own_id = entry.get("id")
    found = {
        (row.get(name) or "").strip() for row in rows
        if not (own_id and row.get("id") == own_id) and folded(row) & wanted
    } - {""}
    return found.pop() if len(found) == 1 else None
