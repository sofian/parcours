"""Assembles a RenderCV YAML input from a profile + views.yaml + category
data (see SPECS.md, "Build / query" and "views.yaml (draft)"). Core
layer: no prompting, no interactive I/O — the one sanctioned exception
is `run_build`'s subprocess call out to the external `rendercv` CLI,
treated like Pandoc elsewhere in this codebase."""

import datetime
import os
import shutil
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path

import yaml

from .citations import render_citations, resolve_style
from .data import query_category_rows
from .dates import InvalidDateError, parse_partial_date
from .handlers import load_handler
from .handlers.base import HandlerContext
from .handlers.publications import PublicationsHandler
from .identity import load_identity, resolve_identity, resolve_identity_extra
from .lint import run_lint
from .names import parse_person_list
from .profiles import Profile
from .schema import SchemaError, load_all_schemas
from .templating import resolve_template
from .translations import load_translations, translations_csv_path
from .views import ViewSpec, load_views

_DATE_KEYS = ("date", "start_date", "end_date")
_SENTENCE_ENDINGS = (".", "!", "?", "…")


def _csl_date_to_iso(record: dict) -> str | None:
    """Real Better BibTeX CSL-JSON exports mix int and numeric-string
    date-parts within one file (see `handlers/publications.py::_csl_year`),
    so each part is normalized to int; a non-numeric part means no date
    rather than a crash."""
    try:
        parts = [int(part) for part in record["issued"]["date-parts"][0]]
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    if not parts:
        return None
    year = parts[0]
    if len(parts) >= 3:
        return f"{year:04d}-{parts[1]:02d}-{parts[2]:02d}"
    if len(parts) == 2:
        return f"{year:04d}-{parts[1]:02d}"
    return f"{year:04d}"


def _csl_authors_to_list(record: dict) -> list[str]:
    """Authors as display names — an institutional author is a single
    `literal` name in CSL-JSON. An edited volume or exhibition catalog
    often has only `editor`s, and a broadcast only a `director` or `host`,
    which are used instead of leaving the entry author-less (RenderCV
    rejects a PublicationEntry without authors)."""
    def _names(people: list[dict]) -> list[str]:
        names = []
        for person in people:
            full_name = person.get("literal") or " ".join(
                part for part in [person.get("given", ""), person.get("family", "")] if part
            )
            if full_name:
                names.append(full_name)
        return names

    for role in ("author", "editor", "director", "host"):
        names = _names(record.get(role, []))
        if names:
            return names
    return []


def _merge_zotero_fields(handler: PublicationsHandler, row: dict) -> dict:
    citekey = row.get("citekey") or ""
    record = handler.resolve(citekey) if citekey else None
    if record is None:
        return row

    merged = dict(row)
    merged["zotero_title"] = record.get("title", "")
    merged["zotero_authors"] = _csl_authors_to_list(record)
    merged["zotero_author_text"] = ", ".join(merged["zotero_authors"])
    merged["zotero_journal"] = record.get("container-title", "")
    merged["zotero_outlet"] = (
        record.get("container-title") or record.get("collection-title") or record.get("publisher") or ""
    )
    merged["zotero_doi"] = record.get("DOI", "")
    merged["zotero_url"] = record.get("URL", "")
    merged["zotero_date"] = _csl_date_to_iso(record) or ""
    merged["zotero_type"] = record.get("type", "")
    return merged


def _order_value(field_name: str, value: str):
    # Mirrors `query_category_rows`' numeric-then-text ordering, except
    # that `zotero_*` values always sort as text: a year-only export date
    # ("2015") has to stay in line with its fuller neighbours ("2015-06").
    if not field_name.startswith("zotero_"):
        try:
            return (0, float(value), "")
        except ValueError:
            pass
    return (1, 0.0, str(value))


def _order_merged_rows(rows: list[dict], order_by: str) -> list[dict]:
    """`order_by` for a section sorting on a `zotero_*` field, which only
    exists once rows are merged with the citation export, so DuckDB can't
    sort on it. Applied last key first, relying on sort stability; blank
    values go last in either direction."""
    for key in reversed(order_by.split(",")):
        parts = key.split()
        if not parts:
            continue
        field_name = parts[0]
        direction = parts[1].lower() if len(parts) > 1 else "asc"
        if direction not in ("asc", "desc"):
            raise ValueError(f"Invalid order_by direction '{parts[1]}' (expected 'asc' or 'desc')")
        filled = [row for row in rows if row.get(field_name)]
        blank = [row for row in rows if not row.get(field_name)]
        filled.sort(key=lambda row: _order_value(field_name, row[field_name]), reverse=direction == "desc")
        rows = filled + blank
    return rows


def missing_citation_note(citekey: str) -> str:
    """What stands in for a citation whose citekey the export lacks."""
    return f"[citekey '{citekey}' not found in citation export]"


def add_citations(data_dir: Path, handler: PublicationsHandler, rows: list[dict], style_name: str, language: str) -> list[dict]:
    """Adds `zotero_citation` to each resolvable row. One record at a time,
    so a repeated citekey or a style's own sort can't misalign the output,
    and no style-level year suffix ("2025a") appears across a section."""
    local_style = data_dir / style_name
    style_path = resolve_style(str(local_style) if local_style.is_file() else style_name)

    cited = []
    for row in rows:
        record = handler.resolve(row.get("citekey") or "")
        citation = render_citations([record], style_path, language)[0] if record else ""
        cited.append({**row, "zotero_citation": citation})
    return cited


def _map_row_to_entry(view: ViewSpec, row: dict, language: str) -> dict:
    entry = {}
    for field_name, template in view.fields.items():
        value = resolve_template(template, row, language)
        if value:
            entry[field_name] = value
    # A range that starts and ends on the same date is a point in time
    # (e.g. a one-day talk whose view falls back to the start for its end).
    if "start_date" in entry and entry["start_date"] == entry.get("end_date"):
        entry["date"] = entry.pop("start_date")
        del entry["end_date"]
    return entry


def _group_entries(view: ViewSpec, rows: list[dict], language: str) -> list[dict]:
    """A `group_by` view's one entry per group, in order of first
    appearance: each field's distinct values, comma-joined, so the group's
    label collapses to one value while a detail field lists every row."""
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row.get(view.group_by), []).append(_map_row_to_entry(view, row, language))

    entries = []
    for group_rows in groups.values():
        entry = {}
        for field_name in view.fields:
            values = [row[field_name] for row in group_rows if field_name in row]
            if values:
                entry[field_name] = ", ".join(dict.fromkeys(values))
        entries.append(entry)
    return entries


def _year_of(value: str) -> str:
    """A date's year; any other label (`in progress`) stays as it is."""
    try:
        return str(parse_partial_date(value).year)
    except InvalidDateError:
        return value


def _with_year_dates(entry: dict) -> dict:
    result = dict(entry)
    if "date" in result:
        result["date"] = _year_of(result["date"])
    if "start_date" in result:
        result["start_date"] = _year_of(result["start_date"])
    if "end_date" in result:
        result["end_date"] = _year_of(result["end_date"])
    if "start_date" in result and result["start_date"] == result.get("end_date"):
        result["date"] = result.pop("start_date")
        del result["end_date"]
    return result


def _apply_date_style(entries: list[dict], date_style: str | None, hide_repeated: bool) -> list[dict]:
    """`date_style: year` shows dates as years, a range within one year as
    that single year. `hide_repeated_dates` leaves the date column blank
    under an entry with the same dates, so years read as group headings."""
    if date_style == "year":
        entries = [_with_year_dates(entry) for entry in entries]
    if not hide_repeated:
        return entries

    result = []
    previous = None
    for entry in entries:
        dates = tuple(entry.get(key) for key in _DATE_KEYS)
        if dates == previous:
            entry = {key: value for key, value in entry.items() if key not in _DATE_KEYS}
        previous = dates
        result.append(entry)
    return result


def _resolve_glossary_fields(schema, row: dict, translations, language: str) -> dict:
    """Replaces every `glossary:`-marked field's raw value with its
    translated form (see SPECS.md: `build` is what actually *consumes*
    the glossary, not just `lint`). Unmatched values fall back to the
    literal, per `resolve_or_literal`."""
    glossary_fields = [f for f in schema.fields if f.glossary]
    if not glossary_fields:
        return row
    resolved = dict(row)
    for field_spec in glossary_fields:
        raw_value = row.get(field_spec.name)
        if raw_value:
            resolved[field_spec.name] = translations.resolve_or_literal(
                field_spec.glossary, raw_value, language
            )
    return resolved


def _format_number(value: str, language: str) -> str:
    try:
        grouped = f"{int(float(value)):,}"
    except ValueError:
        return value
    return grouped.replace(",", "\u00a0") if language == "fr" else grouped


def _add_display_fields(schema, row: dict, language: str) -> dict:
    """`<field>_display` for views: a `person_list` as "First Last, First
    Last", a `number` with thousands separators. The raw value stays, for
    ordering and for views that want it as stored. A `sentence` field gets
    its closing period in place."""
    displayed = dict(row)
    for field_spec in schema.fields:
        value = row.get(field_spec.name)
        if not value:
            continue
        if field_spec.sentence:
            text = value.rstrip()
            displayed[field_spec.name] = text if text.endswith(_SENTENCE_ENDINGS) else f"{text}."
        if field_spec.type == "person_list":
            people = parse_person_list(value)
            displayed[f"{field_spec.name}_display"] = ", ".join(p.display for p in people)
        elif field_spec.type == "number":
            displayed[f"{field_spec.name}_display"] = _format_number(value, language)
    return displayed


def close_open_range(schema, view: ViewSpec, entry: dict) -> dict:
    """RenderCV shows a start date with no end as "–present", which only
    holds where the schema lets an end date be blank. Elsewhere the blank
    is an error lint reports, so a forced build shows the start date alone."""
    end_field = schema.get_field(view.fields.get("end_date", ""))
    if not end_field or not end_field.required or "end_date" in entry or "start_date" not in entry:
        return entry
    closed = dict(entry)
    closed["date"] = closed.pop("start_date")
    return closed


def _entries_in_subsections(section: dict, view: ViewSpec, rows: list[dict], translations, language: str) -> list[dict]:
    """Rows under a heading entry per group, in the profile's listed order.
    Compares `_subsection_value`, the value as stored, since a glossary may
    already have translated the column."""
    spec = section["subsections"]
    known = {value for group in spec["groups"] for value in group["values"]}
    strays = sorted({str(row["_subsection_value"]) for row in rows} - {str(value) for value in known})
    if strays:
        raise BuildError(
            f"Section '{section['id']}' has rows with {spec['field']} {', '.join(strays)} "
            "in none of its subsections"
        )

    entries = []
    for group in spec["groups"]:
        members = [row for row in rows if row["_subsection_value"] in group["values"]]
        if members:
            title = translations.resolve_or_literal("subsection", group["id"], language)
            entries.append({"name": f"*{title}*", "subsection": "true"})
            entries.extend(_map_row_to_entry(view, row, language) for row in members)
    return entries


def prepare_view_rows(schema, handler, rows: list[dict], translations, language: str) -> list[dict]:
    """Category rows made ready for a view's templates: glossary values
    translated, `<field>_display` and `label_*` fields added, and (for a
    citekey-backed category) the matching `zotero_*` fields merged in."""
    rows = [_resolve_glossary_fields(schema, row, translations, language) for row in rows]
    rows = [_add_display_fields(schema, row, language) for row in rows]
    labels = {
        f"label_{entry.id}": translations.lookup("label", entry.id, language)
        for entry in translations.all() if entry.category == "label"
    }
    rows = [{**row, **labels} for row in rows]
    if isinstance(handler, PublicationsHandler):
        rows = [_merge_zotero_fields(handler, row) for row in rows]
    return rows


def view_entries(view: ViewSpec, rows: list[dict], language: str) -> list[dict]:
    """Prepared rows mapped through a view's fields (grouped for a
    `group_by` view), without any profile section's subsections."""
    if view.group_by:
        return _group_entries(view, rows, language)
    return [_map_row_to_entry(view, row, language) for row in rows]


def _build_section_entries(
    data_dir: Path, schema, view: ViewSpec, section: dict, language: str, translations,
    citation_entries: bool = False,
) -> list[dict]:
    handler = load_handler(schema, HandlerContext(data_dir=data_dir))
    order_by = section.get("order_by")
    limit = section.get("limit")
    orders_after_merge = isinstance(handler, PublicationsHandler) and "zotero_" in (order_by or "")

    defaults = {
        f.name: f.default for f in schema.fields
        if isinstance(f.default, str) and not f.default.startswith("$")
    }
    rows = query_category_rows(
        data_dir,
        view.source,
        filters={**view.filter, **section.get("filter", {})} or None,
        defaults=defaults,
        order_by=None if orders_after_merge else order_by,
        limit=None if orders_after_merge else limit,
    )
    subsection_field = section.get("subsections", {}).get("field")
    if subsection_field:
        # A blank cell belongs with its field's default (`format` blank → exhibition).
        rows = [
            {**row, "_subsection_value": row.get(subsection_field) or defaults.get(subsection_field)}
            for row in rows
        ]
    rows = prepare_view_rows(schema, handler, rows, translations, language)
    if isinstance(handler, PublicationsHandler):
        if subsection_field:
            rows = [{**row, "_subsection_value": row.get(subsection_field)} for row in rows]

    if orders_after_merge:
        rows = _order_merged_rows(rows, order_by)
        if limit is not None:
            rows = rows[:limit]

    if section.get("citation_style") and isinstance(handler, PublicationsHandler):
        rows = add_citations(data_dir, handler, rows, section["citation_style"], language)
        if citation_entries:
            rows = [
                {**row, "zotero_citation": row["zotero_citation"] or missing_citation_note(row.get("citekey") or "")}
                for row in rows
            ]
            view = replace(view, fields={"citation": "{zotero_citation}"}, group_by=None)

    if view.group_by:
        return _group_entries(view, rows, language)

    if subsection_field:
        entries = _entries_in_subsections(section, view, rows, translations, language)
    else:
        entries = [_map_row_to_entry(view, row, language) for row in rows]
    return [close_open_range(schema, view, entry) for entry in entries]


# RenderCV's `locale` block is a discriminated union keyed on a spelled-out
# language *name* ("english", "french", ... — see `available_locales` in
# rendercv.schema.models.locale), not an ISO code, and it's what localizes
# month names on rendered dates.
_RENDERCV_LOCALES = {"en": "english", "fr": "french"}


def _rendercv_locale(language: str) -> str:
    return _RENDERCV_LOCALES.get(language, "english")


def resolve_sections(data_dir: Path, profile: Profile, citation_entries: bool = False) -> list[tuple[str, list[dict]]]:
    """A profile's non-empty sections as `(title, entries)`, in its order:
    what every output format shows. `citation_entries` turns each row of a
    section with a `citation_style` into `{"citation": <text>}` alone,
    whatever its view maps, for a format that prints citations as they are."""
    try:
        schemas = load_all_schemas(data_dir / "categories")
    except SchemaError as exc:
        raise BuildError(f"Config error: {exc}") from exc
    views = load_views(data_dir / "views.yaml")
    translations = load_translations(translations_csv_path(data_dir))

    language = profile.meta["language"]
    sections = {}
    nested = []
    for section in profile.sections:
        # A section's `source` names a *view*; the view's own `source`
        # names the underlying category — the two are only incidentally
        # equal (e.g. a `grants-recent` view still reads `grants`).
        view = views[section["source"]]
        schema = schemas[view.source]
        entries = _build_section_entries(
            data_dir, schema, view, section, language, translations, citation_entries
        )
        if not entries:
            # A category with no rows yet gets no section at all, not an
            # empty heading — the common case for a freshly-scaffolded
            # repo (see SPECS.md, "Init"), and no CV format wants a
            # visible section with nothing under it.
            continue
        entries = _apply_date_style(
            entries,
            section.get("date_style", profile.meta.get("date_style")),
            section.get("hide_repeated_dates", profile.meta.get("hide_repeated_dates", False)),
        )
        title = translations.resolve_or_literal("section", section["id"], language)
        if section.get("subsection_of"):
            nested.append((section, title, entries))
        else:
            sections[section["id"]] = (title, entries)

    # `subsection_of: <section id>` puts a section at the end of another,
    # under its own title as a subsection heading — the way to group
    # sections that read from different categories.
    for section, title, entries in nested:
        parent_id = section["subsection_of"]
        parent = next((s for s in profile.sections if s["id"] == parent_id), None)
        if parent is None:
            raise BuildError(f"Section '{section['id']}' is a subsection_of '{parent_id}', which isn't in the profile")
        parent_title, parent_entries = sections.get(
            parent_id, (translations.resolve_or_literal("section", parent_id, language), [])
        )
        sections[parent_id] = (parent_title, [*parent_entries, {"name": f"*{title}*", "subsection": "true"}, *entries])

    return [sections[s["id"]] for s in profile.sections if s["id"] in sections]


def build_rendercv_data(data_dir: Path, profile: Profile) -> dict:
    """Assembles the full RenderCV-YAML-ready dict for one profile. Pure
    (no subprocess, no writing) — the caller writes it to a file and
    invokes `rendercv render` separately."""
    identity = load_identity(data_dir / "identity.yaml")
    language = profile.meta["language"]
    cv = resolve_identity(identity, profile.meta["identity_variant"], language)
    cv["sections"] = dict(resolve_sections(data_dir, profile))

    design = {**profile.meta.get("design", {}), "theme": profile.meta["theme"]}
    extra = resolve_identity_extra(identity, profile.meta["identity_variant"], language)
    if extra:
        design["extra"] = extra

    return {
        "cv": cv,
        "design": design,
        "locale": {"language": _rendercv_locale(language)},
    }


class BuildError(Exception):
    """Raised when `parco build` can't run — a lint error on a
    referenced category (unless `force`), or a failed `rendercv render`
    invocation."""


_FORMAT_EXTENSIONS = {"pdf": "pdf", "typst": "typ", "html": "html"}
# RenderCV's own formats, plus the one composed here.
SUPPORTED_FORMATS = (*_FORMAT_EXTENSIONS, "markdown")
_FORMAT_PATH_FLAGS = {"pdf": "--pdf-path", "typst": "--typst-path", "html": "--html-path"}


def run_build(
    data_dir: Path,
    profile: Profile,
    fmt: str,
    output_dir: Path,
    force: bool = False,
) -> Path:
    if fmt == "docx":
        raise BuildError("Format 'docx' is not yet supported (docx needs the Pandoc integration)")
    if fmt not in SUPPORTED_FORMATS:
        raise BuildError(f"Unknown format '{fmt}' (choose from {', '.join(SUPPORTED_FORMATS)})")

    if not force:
        views = load_views(data_dir / "views.yaml")
        category_names = {views[section["source"]].source for section in profile.sections}
        for category_name in category_names:
            issues = run_lint(data_dir, category_filter=category_name)
            error_issues = [issue for issue in issues if issue.severity == "error"]
            if error_issues:
                raise BuildError(
                    f"'{category_name}' has {len(error_issues)} lint error(s) — "
                    "fix them or pass --force to build anyway"
                )

    if fmt == "markdown":
        # Imported here: markdown.py and text_format.py import from this module.
        from .markdown import build_markdown

        text = build_markdown(data_dir, profile, datetime.date.today())
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = (output_dir / f"{profile.output}.md").resolve()
        with open(output_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        return output_path

    if not profile.meta.get("theme"):
        raise BuildError(f"The profile has no meta.theme, which --format {fmt} needs")

    rendercv_data = build_rendercv_data(data_dir, profile)

    output_dir.mkdir(parents=True, exist_ok=True)
    extension = _FORMAT_EXTENSIONS[fmt]
    # An absolute path, since RenderCV's --*-path flags resolve relative
    # to the *input* YAML file (a scratch tempfile, below) otherwise.
    output_path = (output_dir / f"{profile.output}.{extension}").resolve()

    # Every format RenderCV doesn't explicitly disable still gets
    # generated into a default `rendercv_output/` folder relative to
    # cwd unless redirected — `--output-folder` catches all of those
    # byproducts in a scratch dir instead of guessing which
    # `--dont-generate-*` flags are safe (PDF likely renders *through*
    # Typst internally, so blindly disabling Typst risks breaking PDF).
    with tempfile.TemporaryDirectory() as scratch_dir_name:
        scratch_dir = Path(scratch_dir_name)
        input_path = scratch_dir / "input.yaml"
        with open(input_path, "w", encoding="utf-8") as fh:
            yaml.safe_dump(rendercv_data, fh, allow_unicode=True, sort_keys=False)

        # RenderCV looks for a custom theme's folder next to its input file.
        theme_dir = data_dir / "themes" / profile.meta["theme"]
        if theme_dir.is_dir():
            shutil.copytree(theme_dir, scratch_dir / theme_dir.name)

        try:
            subprocess.run(
                [
                    "rendercv", "render", str(input_path),
                    _FORMAT_PATH_FLAGS[fmt], str(output_path),
                    "--output-folder", str(scratch_dir / "rendercv_output"),
                ],
                check=True, capture_output=True, encoding="utf-8", errors="replace",
                # RenderCV prints a check mark, which crashes it when its
                # captured output is in Windows' own encoding.
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
            )
        except subprocess.CalledProcessError as exc:
            # RenderCV prints its validation-error table to stdout, not
            # stderr — dropping stdout throws away the actual diagnosis.
            detail = "\n".join(part for part in [exc.stdout, exc.stderr] if part)
            raise BuildError(f"rendercv render failed: {detail}") from exc

    return output_path
