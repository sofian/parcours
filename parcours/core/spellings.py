"""Names and words written in several ways across the data repo: finding
them, choosing the right spelling, and using it everywhere (see SPECS.md,
"Names and words")."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .data import category_csv_path, load_category_rows
from .entries import FileOpenElsewhere, InvalidKey, git_commit, is_file_dirty, is_open_elsewhere, write_all_rows
from .glossaries import Glossaries, country_field
from .keys import key_problem
from .schema import CategorySchema, FieldSpec
from .suggest import alike
from .text import fold
from .translations import TRANSLATION_FIELDS, translations_csv_path


@dataclass
class Use:
    """Where a spelling is used: how many times, the first entry of each
    category that does, whether the name is known (in any spelling), and
    whether its own row is spelled this way."""
    count: int = 0
    first: dict[str, tuple[str | None, str]] = field(default_factory=dict)
    known: bool = True
    listed: bool = False


@dataclass
class Variants:
    """Spellings of one thing, the best first. Not `certain` when they are
    only much alike."""
    glossary: str
    spellings: list[str]
    certain: bool


def _fields(schema: CategorySchema, glossary: str | None = None) -> list[FieldSpec]:
    """Those with free text: a `vocab:` value is spelled as vocab.yaml says."""
    return [
        f for f in schema.fields
        if f.glossary and not f.vocab and (glossary is None or f.glossary.casefold() == glossary.casefold())
    ]


def spelling_uses(
    data_dir: Path, schemas: dict[str, CategorySchema], glossaries: Glossaries,
) -> dict[str, dict[str, Use]]:
    """`{glossary: {spelling: use}}`, rows nothing uses included."""
    uses: dict[str, dict[str, Use]] = {}
    for schema in schemas.values():
        fields = _fields(schema)
        of_country = country_field(schema)
        for row in load_category_rows(data_dir, schema.name) if fields else []:
            for spec in fields:
                name = (row.get(spec.name) or "").strip()
                if not name:
                    continue
                use = uses.setdefault(spec.glossary.casefold(), {}).setdefault(name, Use())
                use.count += 1
                use.first.setdefault(schema.name, (row.get("id"), spec.name))
                use.known &= glossaries.is_known(spec.glossary, name, (row.get(of_country) or "") if of_country else "")
    for glossary, names in uses.items():
        for listed in glossaries.own_values(glossary):
            names.setdefault(listed.strip(), Use()).listed = True
    return uses


def find_variants(uses: dict[str, dict[str, Use]], glossaries: Glossaries) -> list[Variants]:
    """The same names but for case and accents, then those much alike. Two
    names a list has are known to be distinct, unless they are the same."""
    found = []
    for glossary, names in uses.items():
        groups: dict[str, list[str]] = {}
        for name in names:
            groups.setdefault(fold(name), []).append(name)
        for group in groups.values():
            if len(group) > 1:
                best = sorted(group, key=lambda name: (names[name].listed, names[name].count), reverse=True)
                found.append(Variants(glossary, best, True))
        if not glossaries.holds_names(glossary) or glossaries.is_closed(glossary):
            continue
        for pair in alike([name for name in names if names[name].count]):
            if fold(pair[0]) == fold(pair[1]) or all(names[name].known for name in pair):
                continue
            best = sorted(pair, key=lambda name: (names[name].known, names[name].count), reverse=True)
            found.append(Variants(glossary, best, False))
    return found


def with_one_spelling(rows: list[dict], name: str, listed: list[str] = ()) -> list[dict]:
    """`rows` with a single spelling per value of a field, to group by it:
    the one of `listed`, else the most used."""
    counts = Counter(value for row in rows if (value := row.get(name)))
    chosen = {fold(value): value for value, _ in reversed(counts.most_common())}
    chosen.update({key: value for value in listed if (key := fold(value)) in chosen})
    return [{**row, name: chosen[fold(row[name])]} if row.get(name) else row for row in rows]


@dataclass
class Unified:
    entries: int              # how many were changed
    dirty: list[str]          # files with pending changes, so nothing was committed


def _merge_rows(rows: list[dict], old: set[str], new: str, same_kind) -> list[dict]:
    """The rows named in `old` become one, called `new`. What its own row
    says comes first."""
    def named_old(row):
        return same_kind(row) and (row.get("id") or "").strip() in old

    replaced = [row for row in rows if named_old(row)]
    if not replaced:
        return rows
    kept = next((
        row for row in rows
        if same_kind(row) and not named_old(row) and (row.get("id") or "").strip().casefold() == new.casefold()
    ), None) or replaced[0]
    merged = {**kept, "id": kept["id"] if kept not in replaced else new}
    for row in replaced:
        merged.update({name: value for name, value in row.items() if value and not merged.get(name)})
    return [merged if row is kept else row for row in rows if row is kept or not named_old(row)]


def unify(
    data_dir: Path, schemas: dict[str, CategorySchema], glossaries: Glossaries, glossary: str, old: list[str], new: str,
    message: str | None = None,
) -> Unified:
    """Writes `new` wherever a name of `old` is, and keeps one row for it,
    in one commit. Nothing is written when something is refused."""
    new, replaced = new.strip(), set(old) - {new.strip()}
    provider = glossaries.provider(glossary)
    problem = key_problem(new, []) if provider or not new else None
    if problem:
        raise InvalidKey(problem)

    files: dict[Path, tuple[list[str], list[dict]]] = {}
    entries = 0
    for schema in schemas.values():
        fields = [f.name for f in _fields(schema, glossary)]
        rows = before = load_category_rows(data_dir, schema.name) if fields or schema.name == provider else []
        rows = [
            {**row, **{name: new for name in fields if (row.get(name) or "").strip() in replaced}} for row in rows
        ]
        entries += sum(row != was for row, was in zip(rows, before))
        if schema.name == provider:
            rows = _merge_rows(rows, replaced, new, lambda row: True)
        if rows != before:
            files[category_csv_path(data_dir, schema.name)] = (schema.field_names(), rows)
    if provider is None:
        path = translations_csv_path(data_dir)
        before = load_category_rows(data_dir, path.stem)
        rows = _merge_rows(
            before, replaced, new, lambda row: (row.get("category") or "").casefold() == glossary.casefold())
        if rows != before:
            files[path] = (TRANSLATION_FIELDS, rows)

    names = [path.relative_to(data_dir).as_posix() for path in files]
    for path, name in zip(files, names):
        if is_open_elsewhere(path):
            raise FileOpenElsewhere(f"{name} is open in another program. Close it and run again.")
    dirty = [name for name in names if is_file_dirty(data_dir, name)]
    for path, (fieldnames, rows) in files.items():
        write_all_rows(path, fieldnames, rows)
    if names:
        git_commit(data_dir, names, message or f"Unified {glossary} names as {new}", bool(dirty))
    return Unified(entries, dirty)
