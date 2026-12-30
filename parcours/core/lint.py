"""Ties schema + vocab + translations + handlers + data together into
`parco lint` (see SPECS.md, "CLI" → "Validation"). Returns structured
`LintIssue`s — no printing here, per the core/interface split."""

from pathlib import Path

from .lookups import lookup_config_errors, lookup_index
from .data import load_category_rows
from .entries import key_settings
from .handlers import load_handler
from .handlers.base import HandlerContext
from .keys import GIVEN, KeyConfigError, key_config_errors, key_problem, unresolved_language
from .rates import RatesTable, convert_row, has_amount, load_rates, report_currency, row_conversion
from .listing import UnknownListField, list_columns
from .schema import CategorySchema, SchemaError, load_all_schemas
from .translations import TranslationsTable, load_translations, translations_csv_path
from .validation import LintIssue, validate_common
from .vocab import VocabError, load_vocab


class ConfigError(Exception):
    """Raised when `parco lint` can't run because of a data-repo
    misconfiguration (bad schema, missing vocab/translations file, unknown
    handler, etc.) rather than a real lint issue with the data itself."""


def _check_glossary_fields(
    schema: CategorySchema, row: dict, translations: TranslationsTable
) -> list[LintIssue]:
    """A `glossary: <category>` field (e.g. `city`) is a soft,
    non-blocking check: SPECS.md is explicit that an unmatched value
    never blocks entry — the glossary is an enhancement, not a
    requirement — so this always reports at "warning" severity, which
    never affects `parco lint`'s exit code."""
    issues = []
    for field in schema.fields:
        if not field.glossary:
            continue
        value = row.get(field.name)
        if value and not translations.exists(field.glossary, value):
            issues.append(LintIssue(
                schema.name, row.get("id"), field.name,
                f"'{value}' has no '{field.glossary}' glossary entry in translations.csv",
                severity="warning",
            ))
    return issues


def _split_titles(value: str) -> list[str]:
    return [title.strip() for title in value.split(";") if title.strip()]


_TITLE_FIELDS = ("title", "short_title", "series")


def _known_titles(data_dir: Path, schema: CategorySchema) -> set[str]:
    """Every name a row of a category goes by: its title, short title and
    series, in any language, case-folded."""
    title_fields = [
        name for name in schema.field_names()
        if any(name == base or name.startswith(f"{base}_") for base in _TITLE_FIELDS)
    ]
    return {
        str(row[name]).strip().casefold()
        for row in load_category_rows(data_dir, schema.name)
        for name in title_fields if row.get(name)
    }


def _check_title_links(
    schema: CategorySchema, row: dict, titles: dict[str, set[str]]
) -> list[LintIssue]:
    """A `titles_in:` field is a soft link, like a glossary: a title with no
    match is a warning, never an error."""
    issues = []
    for field in schema.fields:
        if not field.titles_in or not row.get(field.name):
            continue
        missing = [t for t in _split_titles(row[field.name]) if t.casefold() not in titles[field.titles_in]]
        if missing:
            issues.append(LintIssue(
                schema.name, row.get("id"), field.name,
                f"no '{field.titles_in}' entry titled {', '.join(repr(t) for t in missing)}",
                severity="warning",
            ))
    return issues


def _check_lookups(schema: CategorySchema, row: dict, indexes: dict[str, dict[str, str]]) -> list[LintIssue]:
    """A lookup is a soft link, like a glossary: a `match` value with no
    target row is a warning, never an error."""
    issues = []
    for lookup in schema.lookups:
        key = (row.get(lookup.match) or "").strip()
        if lookup.name in indexes and key and key not in indexes[lookup.name]:
            issues.append(LintIssue(
                schema.name, row.get("id"), lookup.match,
                f"no {lookup.table} row with key '{key}' (for {lookup.name})",
                severity="warning",
            ))
    return issues


def _check_exchange_rate(data_dir: Path, schema: CategorySchema, row: dict, rates: RatesTable) -> list[LintIssue]:
    """Warns about an amount that can't be converted to the report currency
    for lack of a rate. Never fetches: lint stays network-free (see SPECS.md,
    "Currency conversion")."""
    conversion = row_conversion(data_dir, schema, row)
    if conversion is None or convert_row(data_dir, schema, row, rates) is not None:
        return []
    _, currency, month = conversion
    return [LintIssue(
        schema.name, row.get("id"), "amount",
        f"no exchange rate yet for {currency} → {report_currency(data_dir)} in {month} "
        "(`parco refresh rates` fetches new months; a month still running has none)",
        severity="warning",
    )]


def _check_list_fields(schema: CategorySchema, derived: list[str]) -> list[LintIssue]:
    """One issue per schema whose `list_fields` names unknown fields."""
    if not schema.list_fields:
        return []
    try:
        list_columns(schema, derived=derived)
    except UnknownListField as exc:
        return [LintIssue(
            schema.name, None, "list_fields",
            f"list_fields names unknown field(s): {', '.join(exc.names)}",
        )]
    return []


def _check_keys(schema: CategorySchema, rows: list[dict]) -> list[LintIssue]:
    """Every row needs a well-formed id of its own, ignoring case."""
    issues = []
    seen: list[str] = []
    for row in rows:
        row_id = row.get("id") or ""
        if not row_id.strip():
            message = (
                f"row has no id: type its key in entries/{schema.name}.csv" if schema.key == GIVEN
                else "row has no id (`parco lint --fix` generates one)"
            )
            issues.append(LintIssue(schema.name, None, "id", message))
            continue
        problem = key_problem(row_id, seen)
        if problem:
            issues.append(LintIssue(schema.name, row_id, "id", problem))
        seen.append(row_id)
    return issues


def _check_language(schema: CategorySchema, row: dict) -> list[LintIssue]:
    if not unresolved_language(schema, row):
        return []
    spec = schema.language_field()
    return [LintIssue(
        schema.name, row.get("id"), spec.name,
        f"two different titles: say which language the original '{spec.language_of}' is in", severity="warning",
    )]


def run_lint(data_dir: Path, category_filter: str | None = None) -> list[LintIssue]:
    issues: list[LintIssue] = []

    try:
        schemas = load_all_schemas(data_dir / "categories")
        vocab = load_vocab(data_dir / "vocab.yaml")
        translations = load_translations(translations_csv_path(data_dir))

        for entry in translations.missing_translations():
            issues.append(LintIssue(
                "translations", entry.id, entry.category,
                f"translations.csv id '{entry.id}' (category '{entry.category}') is missing a translation",
            ))

        keys = key_settings(data_dir)
        rates = load_rates(data_dir)
        linked = {f.titles_in for schema in schemas.values() for f in schema.fields if f.titles_in}
        titles = {name: _known_titles(data_dir, schemas[name]) for name in linked}

        for name, schema in schemas.items():
            if category_filter and name != category_filter:
                continue
            rows = load_category_rows(data_dir, name)
            handler = load_handler(schema, HandlerContext(data_dir=data_dir))
            issues.extend(_check_list_fields(schema, handler.derived_fields()))
            lookup_errors = lookup_config_errors(schemas, schema, handler.computed_fields())
            issues.extend(LintIssue(name, None, lookup_name, message) for lookup_name, message in lookup_errors)
            indexes = {} if lookup_errors else {l.name: lookup_index(data_dir, l) for l in schema.lookups}
            issues.extend(LintIssue(name, None, "key", message) for message in key_config_errors(schema, keys))
            issues.extend(_check_keys(schema, rows))
            for row in rows:
                issues.extend(validate_common(schema, row, vocab))
                issues.extend(handler.validate(row))
                issues.extend(_check_glossary_fields(schema, row, translations))
                issues.extend(_check_title_links(schema, row, titles))
                issues.extend(_check_lookups(schema, row, indexes))
                issues.extend(_check_language(schema, row))
                if has_amount(schema):
                    issues.extend(_check_exchange_rate(data_dir, schema, row, rates))
    except (VocabError, SchemaError, KeyConfigError, FileNotFoundError, KeyError) as exc:
        raise ConfigError(f"Config error: {exc}") from exc

    return issues
