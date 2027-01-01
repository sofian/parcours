"""Loads a category's `categories/<name>.yaml` schema file (see SPECS.md,
"Category schemas (drafts)")."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def _conditions_hold(conditions: dict[str, str], entry: dict) -> bool:
    return all(
        (entry.get(name) or "").strip().lower() == str(value).strip().lower()
        for name, value in conditions.items()
    )


@dataclass
class FieldSpec:
    name: str
    type: str = "string"
    required: bool = False
    vocab: str | None = None
    default: Any = None
    generated: bool = False
    precision: str | None = None
    glossary: str | None = None
    # `required_unless: {status: in-progress}` — `required` is waived when
    # every listed field holds the listed value (e.g. an artwork still in
    # progress has no production year yet).
    required_unless: dict[str, str] | None = None
    # `skip_when: {type: affiliation}` — the field doesn't apply when every
    # listed field holds the listed value (e.g. an affiliation has no
    # full-time/part-time status), so it stays blank.
    skip_when: dict[str, str] | None = None
    # `sentence: true` — shown with closing punctuation on a CV, whatever
    # the CSV holds.
    sentence: bool = False
    # `titles_in: artworks` — a `;`-separated list of titles from another
    # category. A soft link: lint warns on a title it can't find there.
    titles_in: str | None = None
    # `language_of: title` — holds the language `title` was first written
    # in, when the row has it in both (see SPECS.md, "Keys").
    language_of: str | None = None
    # What the field is for, in a sentence or two: shown by the form's
    # `F2` and by `parco schema`.
    help: str | None = None
    # `collapsed: true` — under "More fields" in the form.
    collapsed: bool = False
    # `suggest: true` — the form suggests the values this field already has.
    suggest: bool = False
    # `fill_from: city` — when blank, filled from the past entries with the
    # same `city` (a bare base name stands for a bilingual pair).
    fill_from: str | None = None

    def is_required(self, entry: dict) -> bool:
        if not self.required:
            return False
        if self.required_unless and _conditions_hold(self.required_unless, entry):
            return False
        return True

    def is_skipped(self, entry: dict) -> bool:
        return bool(self.skip_when) and _conditions_hold(self.skip_when, entry)


@dataclass
class DedupRule:
    conditions: list[dict]
    outcome: str


@dataclass
class Lookup:
    """`lookups: [{name: funder_type, table: organizations, match: funder,
    field: type}]` — a read-only column taken from the `table` row whose
    `id` equals this row's `match` value (see SPECS.md, "Lookups")."""
    name: str
    table: str
    match: str
    field: str


@dataclass
class Provides:
    """`provides: {glossary: organization, name: name}` — this category's
    rows are the values of a glossary: each `id`, and its names in
    `name_en` / `name_fr` (see SPECS.md, "Names and words")."""
    glossary: str
    name: str


class SchemaError(ValueError):
    """A category schema that can't be used as written (e.g. a plain field
    colliding with a bilingual pair of the same base name)."""


@dataclass
class CategorySchema:
    name: str
    handler: str = "generic"
    fields: list[FieldSpec] = field(default_factory=list)
    options: dict = field(default_factory=dict)
    dedup: list[DedupRule] = field(default_factory=list)
    require_one_of: list[list[str]] = field(default_factory=list)
    list_fields: list[str] = field(default_factory=list)   # default `parco list` columns, in order (id is implicit)
    lookups: list[Lookup] = field(default_factory=list)
    key: str | list[str] | None = None   # template(s) for `id`, or "given"; None = random ids (see core/keys.py)
    key_rename: str | None = None        # auto / manual, overriding parco.yaml's `keys.rename`
    provides: Provides | None = None

    def field_names(self) -> list[str]:
        return [f.name for f in self.fields]

    def bilingual_bases(self) -> set[str]:
        """Base names `x` with an `x_en` or `x_fr` field — the names a bare
        `{x}` resolves bilingually (see `templating.resolve_field`)."""
        return {
            f.name[:-3] for f in self.fields
            if f.name.endswith(("_en", "_fr")) and len(f.name) > 3
        }

    def get_field(self, name: str) -> FieldSpec | None:
        for f in self.fields:
            if f.name == name:
                return f
        return None

    def source_fields(self, name: str) -> list[str]:
        """The fields a bare name stands for: itself, or its bilingual pair."""
        return [n for n in (name, f"{name}_en", f"{name}_fr") if self.get_field(n) is not None]

    def title_fields(self) -> list[str]:
        """The fields holding a name an entry goes by: its title, short
        title and series, in any language."""
        return [
            name for name in self.field_names()
            if any(name == base or name.startswith(f"{base}_") for base in ("title", "short_title", "series"))
        ]

    def label(self, name: str) -> str:
        """A field's name as shown to people: "Title (en)" for `title_en`."""
        if name == "id":
            return "Key"
        base, language = (name[:-3], f" ({name[-2:]})") if name.endswith(("_en", "_fr")) else (name, "")
        if base == "url":
            return "URL"
        if base.startswith("co_"):
            base = "co-" + base[3:]
        return base.replace("_", " ").capitalize() + language

    def language_field(self) -> FieldSpec | None:
        """The field saying which language the entry's title was first
        written in, if the category has one."""
        return next((f for f in self.fields if f.language_of), None)

    def date_ranges(self) -> list[tuple[str, str]]:
        """(start, end) field name pairs: each `*end_date` date field with
        its matching `*start_date`, or `*date` where a range's beginning is
        a plain date (`recognitions`)."""
        date_fields = {f.name for f in self.fields if f.type == "date"}
        ranges = []
        for name in date_fields:
            if not name.endswith("end_date"):
                continue
            prefix = name.removesuffix("end_date")
            for start in (f"{prefix}start_date", f"{prefix}date"):
                if start in date_fields:
                    ranges.append((start, name))
                    break
        return sorted(ranges)

    def default_date_field(self) -> str | None:
        """The field `--by year`/`--after`/`--before` treat as this
        category's one designated date — `start_date` if present (a
        range's beginning), else plain `date` (a single point in time),
        else None. The same convention `core/init.py`'s generated
        `order_by` already uses."""
        field_names = self.field_names()
        if "start_date" in field_names:
            return "start_date"
        if "date" in field_names:
            return "date"
        return None

    def end_date_field(self) -> str | None:
        """`end_date` when the category's date is a `start_date` range,
        the end `stats --spread` spreads an amount up to; else None."""
        if self.default_date_field() == "start_date" and "end_date" in self.field_names():
            return "end_date"
        return None


def load_category_schema(path: Path) -> CategorySchema:
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)

    fields = [FieldSpec(**f) for f in raw.get("fields", [])]
    dedup = [
        DedupRule(conditions=rule["when"], outcome=rule["as"])
        for rule in raw.get("dedup", [])
    ]
    names = {f.name for f in fields}
    for name in sorted(names):
        if f"{name}_en" in names or f"{name}_fr" in names:
            # A bare `{name}` would always resolve to the pair, never this field.
            raise SchemaError(
                f"{raw['name']}: field '{name}' collides with bilingual pair {name}_en/{name}_fr"
            )
    for f in fields:
        if f.language_of and not {f"{f.language_of}_en", f"{f.language_of}_fr"} <= names:
            raise SchemaError(f"{raw['name']}: field '{f.name}' is the language of unknown bilingual field '{f.language_of}'")
        if f.fill_from and not names & {f.fill_from, f"{f.fill_from}_en", f"{f.fill_from}_fr"}:
            raise SchemaError(f"{raw['name']}: field '{f.name}' is filled from unknown field '{f.fill_from}'")
    lookups = [_load_lookup(raw["name"], entry, names) for entry in raw.get("lookups", [])]
    lookup_names = [lookup.name for lookup in lookups]
    for name in sorted({n for n in lookup_names if lookup_names.count(n) > 1}):
        raise SchemaError(f"{raw['name']}: two lookups are named '{name}'")
    return CategorySchema(
        name=raw["name"],
        handler=raw.get("handler", "generic"),
        fields=fields,
        options=raw.get("options", {}),
        dedup=dedup,
        require_one_of=raw.get("require_one_of", []),
        list_fields=raw.get("list_fields", []),
        lookups=lookups,
        key=raw.get("key"),
        key_rename=raw.get("key_rename"),
        provides=_load_provides(raw["name"], raw["provides"], names) if raw.get("provides") else None,
    )


def _load_provides(schema_name: str, entry: dict, field_names: set[str]) -> Provides:
    entry = entry if isinstance(entry, dict) else {}
    missing = [k for k in ("glossary", "name") if not entry.get(k)]
    if missing:
        raise SchemaError(f"{schema_name}: provides needs {', '.join(missing)}")
    provides = Provides(entry["glossary"], entry["name"])
    unknown = [n for n in (f"{provides.name}_en", f"{provides.name}_fr") if n not in field_names]
    if unknown:
        raise SchemaError(f"{schema_name}: provides names unknown field(s) {', '.join(unknown)}")
    return provides


def _load_lookup(schema_name: str, entry: dict, field_names: set[str]) -> Lookup:
    label = entry.get("name", "?")
    missing = [k for k in ("name", "table", "match", "field") if not entry.get(k)]
    if missing:
        raise SchemaError(f"{schema_name}: lookup '{label}' needs {', '.join(missing)}")
    lookup = Lookup(entry["name"], entry["table"], entry["match"], entry["field"])
    if lookup.name in field_names:
        raise SchemaError(f"{schema_name}: lookup '{lookup.name}' has the same name as a field")
    if lookup.match not in field_names:
        raise SchemaError(f"{schema_name}: lookup '{lookup.name}' matches unknown field '{lookup.match}'")
    return lookup


def load_all_schemas(categories_dir: Path) -> dict[str, CategorySchema]:
    schemas = {}
    for path in sorted(categories_dir.glob("*.yaml")):
        schema = load_category_schema(path)
        schemas[schema.name] = schema
    providers: dict[str, str] = {}
    for schema in schemas.values():
        if schema.provides:
            other = providers.setdefault(schema.provides.glossary.casefold(), schema.name)
            if other != schema.name:
                raise SchemaError(f"{other} and {schema.name} both provide the '{schema.provides.glossary}' glossary")
    return schemas
