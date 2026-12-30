"""Readable keys: builds an entry's `id` from its category's templates
(see SPECS.md, "Keys"). Pure functions over plain dicts and a schema: no
file I/O, no prompting."""

import itertools
import re
import string
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from .schema import CategorySchema
from .templating import resolve_field

GIVEN = "given"  # `key: given` — typed by hand, never generated
LANGUAGES = ("en", "fr")
RENAME_MODES = ("auto", "manual")

_DEFAULT_TEMPLATES = {
    "titled": [
        "{title|event|venue:2}-{start_date:year}",
        "{title|event|venue:2}-{event|venue:2}-{start_date:year}",
    ],
}

_PLACEHOLDER = re.compile(r"\{(\w+(?:\|\w+)*)(?::(\w+))?\}")
_WORD_COUNT = re.compile(r"[1-9]\d*")
_SUBTITLE = re.compile(r"\s*:\s|\s[–—-]\s")
_ELISION = re.compile(r"\b(?:[cdjlmnst]|qu|jusqu|lorsqu|puisqu)'(?=\w)|'s\b")
_DATE_FILTERS = {"year": re.compile(r"\d{4}"), "month": re.compile(r"\d{4}(?:-\d{2})?")}
_LETTER_SUFFIX = re.compile(r"-[a-z]{1,2}")
_LETTERS = str.maketrans({"œ": "oe", "æ": "ae", "ø": "o", "ł": "l", "ß": "ss", "đ": "d", "ð": "d", "þ": "th", "ı": "i", "’": "'"})
# "dela" is what is left of "au-delà" once "au" is gone.
_SMALL_WORDS = frozenset(
    "a an and are as at by for from in into is its of on or than that the these this those to via with "
    "au aux avec ce ces chez dans de dela des du en est et la le les leur leurs ou par pour que qui sa ses son sont "
    "sous sur un une"
    .split()
)


class KeyConfigError(ValueError):
    """A `keys:` section or a category's `key:` that can't be used as written."""


@dataclass
class KeySettings:
    """`parco.yaml`'s `keys:` section."""
    language: str = "en"
    rename: str = "auto"
    templates: dict[str, list[str]] = field(
        default_factory=lambda: {name: list(items) for name, items in _DEFAULT_TEMPLATES.items()}
    )


def _is_template_list(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, str) for item in value)


def load_key_settings(repo_config: dict) -> KeySettings:
    raw = repo_config.get("keys")
    settings = KeySettings()
    if raw is None:
        return settings
    if not isinstance(raw, dict):
        raise KeyConfigError("parco.yaml: 'keys' must hold language, rename and templates")
    unknown = [str(name) for name in raw if name not in ("language", "rename", "templates")]
    if unknown:
        raise KeyConfigError(f"parco.yaml: unknown setting under 'keys': {', '.join(unknown)}")

    for name, allowed in (("language", LANGUAGES), ("rename", RENAME_MODES)):
        value = raw.get(name)
        if value is None:
            continue
        if value not in allowed:
            raise KeyConfigError(f"parco.yaml: keys.{name} must be {' or '.join(allowed)}, got '{value}'")
        setattr(settings, name, value)

    templates = raw.get("templates")
    if templates is None:
        return settings
    if not isinstance(templates, dict):
        raise KeyConfigError("parco.yaml: keys.templates must give each template a name")
    for name, value in templates.items():
        items = [value] if isinstance(value, str) else value
        if not _is_template_list(items):
            raise KeyConfigError(f"parco.yaml: keys.templates.{name} must be a template or a list of templates")
        settings.templates[name] = items
    return settings


def _expand(schema: CategorySchema, settings: KeySettings) -> tuple[list[str], list[str]]:
    """A category's own templates with shared names replaced by theirs, and
    the errors met on the way."""
    if schema.key is None or schema.key == GIVEN:
        return [], []
    items = [schema.key] if isinstance(schema.key, str) else schema.key
    if not _is_template_list(items):
        return [], [f"{schema.name}: 'key' must be a template or a list of templates, got {schema.key!r}"]
    templates, errors = [], []
    for item in items:
        if "{" in item:
            templates.append(item)
        elif item in settings.templates:
            templates.extend(settings.templates[item])
        else:
            errors.append(f"{schema.name}: no key template named '{item}' in parco.yaml")
    return templates, errors


def _template_errors(schema: CategorySchema, template: str) -> list[str]:
    known = {*schema.field_names(), *schema.bilingual_bases()} - {"id"}
    errors = []
    for fields, key_filter in _PLACEHOLDER.findall(template):
        errors.extend(
            f"{schema.name}: unknown field '{name}' in key template '{template}'"
            for name in fields.split("|") if name not in known
        )
        if key_filter and key_filter not in (*_DATE_FILTERS, "last") and not _WORD_COUNT.fullmatch(key_filter):
            errors.append(f"{schema.name}: unknown filter ':{key_filter}' in key template '{template}'")
    if re.search(r"[{}]", _PLACEHOLDER.sub("", template)):
        errors.append(f"{schema.name}: can't read key template '{template}'")
    return errors


def key_config_errors(schema: CategorySchema, settings: KeySettings) -> list[str]:
    """One message per part of `key:`/`key_rename:` that can't work."""
    templates, errors = _expand(schema, settings)
    for template in templates:
        errors.extend(_template_errors(schema, template))
    if schema.key_rename not in (None, *RENAME_MODES):
        errors.append(f"{schema.name}: key_rename must be {' or '.join(RENAME_MODES)}, got '{schema.key_rename}'")
    return errors


def key_templates(schema: CategorySchema, settings: KeySettings) -> list[str]:
    """The templates to try, in order; empty for `given` or no `key:`."""
    errors = key_config_errors(schema, settings)
    if errors:
        raise KeyConfigError("; ".join(errors))
    return _expand(schema, settings)[0]


def row_language(schema: CategorySchema, settings: KeySettings, row: dict) -> str:
    """The language an entry's titles were first written in."""
    spec = schema.language_field()
    value = (row.get(spec.name) or "").strip() if spec else ""
    return value if value in LANGUAGES else settings.language


def _words(text: str) -> list[str]:
    """Lowercase ASCII words; a letter with no ASCII form is left out."""
    text = unicodedata.normalize("NFKD", text.lower().translate(_LETTERS))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.findall(r"[a-z0-9]+", text)


def _first_words(text: str, count: int) -> list[str]:
    """The first `count` significant words, before any subtitle."""
    for part in (_SUBTITLE.split(text.strip())[0], text):
        words = _words(_ELISION.sub(" ", part.lower().translate(_LETTERS)))
        significant = [word for word in words if word not in _SMALL_WORDS]
        if words:
            return (significant or words)[:count]
    return []


def _filtered(value: str, key_filter: str) -> list[str]:
    if key_filter in _DATE_FILTERS:
        match = _DATE_FILTERS[key_filter].match(value)
        return [match.group()] if match else []
    if key_filter == "last":
        family, comma, _ = value.partition(",")
        return _words(family if comma else value.split()[-1])
    if key_filter:
        return _first_words(value, int(key_filter))
    return _words(value)


def render_key(template: str, row: dict, schema: CategorySchema, language: str) -> str:
    """The key one template gives a row: its words, none repeated, joined
    by hyphens. Falls back to the category name when nothing is left."""
    row = {name: str(value).strip() for name, value in row.items() if value is not None}
    shown: set[str] = set()   # field values already used, as in views' templates
    words: dict[str, None] = {}

    position = 0
    for match in _PLACEHOLDER.finditer(template):
        words.update(dict.fromkeys(_words(template[position:match.start()])))
        position = match.end()
        for name in match.group(1).split("|"):
            value = resolve_field(row, name, language)
            if not value or value in shown:
                continue
            found = _filtered(value, match.group(2) or "")
            if found:
                shown.add(value)
                words.update(dict.fromkeys(found))
                break
    words.update(dict.fromkeys(_words(template[position:])))
    return "-".join(words) or schema.name


def _rendered(schema: CategorySchema, settings: KeySettings, row: dict) -> list[str]:
    language = row_language(schema, settings, row)
    return [render_key(template, row, schema, language) for template in key_templates(schema, settings)]


def _suffixes() -> Iterator[str]:
    """b, c, ... z, aa, ab, ..."""
    yield from string.ascii_lowercase[1:]
    for size in itertools.count(2):
        yield from map("".join, itertools.product(string.ascii_lowercase, repeat=size))


def _folded(taken: Iterable[str]) -> set[str]:
    return {key.casefold() for key in taken if key}


def propose_key(schema: CategorySchema, settings: KeySettings, row: dict, taken: Iterable[str]) -> str:
    """The first of the templates' keys that is free, else the last one
    with a letter. Only for a category that has templates."""
    used = _folded(taken)
    keys = _rendered(schema, settings, row)
    candidates = itertools.chain(keys, (f"{keys[-1]}-{suffix}" for suffix in _suffixes()))
    return next(key for key in candidates if key not in used)


def is_automatic(schema: CategorySchema, settings: KeySettings, row: dict, key: str) -> bool:
    """True if `key` is what the templates give `row`, letter suffix
    included. Any other key was chosen by someone."""
    keys = _rendered(schema, settings, row)
    if key in keys:
        return True
    return bool(keys) and key.startswith(keys[-1]) and bool(_LETTER_SUFFIX.fullmatch(key[len(keys[-1]):]))


def renames_automatically(schema: CategorySchema, settings: KeySettings) -> bool:
    """True if keys follow corrections in this category."""
    if schema.key is None or schema.key == GIVEN:
        return False
    return (schema.key_rename or settings.rename) == "auto"


def key_after_edit(
    schema: CategorySchema, settings: KeySettings, old_row: dict, new_row: dict, taken: Iterable[str]
) -> str:
    """The key to suggest once `old_row` has become `new_row`: a new one if
    the current key was automatic and no longer fits, else the current one.
    `taken` leaves out the entry's own key."""
    current = old_row.get("id") or ""
    if not renames_automatically(schema, settings) or not is_automatic(schema, settings, old_row, current):
        return current
    if is_automatic(schema, settings, new_row, current):
        return current
    return propose_key(schema, settings, new_row, taken)


def key_problem(key: str, taken: Iterable[str]) -> str | None:
    """Why `key` can't be used, as a sentence to show, or None."""
    if not key.strip():
        return "A key can't be blank."
    if key != key.strip():
        return f"'{key}' starts or ends with a space."
    if ";" in key or len(key.splitlines()) > 1:
        return f"{key!r} can't be a key: no ';' or line break allowed."
    same = next((other for other in taken if other and other.casefold() == key.casefold()), None)
    return f"'{same}' is already used in this category." if same else None


def unresolved_language(schema: CategorySchema, row: dict) -> bool:
    """True if the row has two different titles and doesn't say which one
    is the original."""
    spec = schema.language_field()
    if spec is None or (row.get(spec.name) or "").strip():
        return False
    titles = {(row.get(f"{spec.language_of}_{language}") or "").strip().casefold() for language in LANGUAGES}
    return len(titles - {""}) == 2
