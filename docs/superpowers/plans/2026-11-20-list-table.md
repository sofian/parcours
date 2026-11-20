# `parco list` Table Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `parco list`'s `key=value` summary lines with a real column-aligned table whose default columns come from a per-category `list_fields`, overridable with `--fields`, and reuse the same columns in the `edit`/`delete` pickers.

**Architecture:** Column resolution (schema `list_fields` + `--fields` + extras → ordered column names, and row → cell values by language) is pure core code in a new `parcours/core/listing.py`. Fitting a table to the terminal width and printing it is CLI code in a new `parcours/cli/table.py`, which pre-truncates cells and then calls the existing `core/data.py:format_table`. `row_summary` in `cli/wizard.py` is removed.

**Tech Stack:** Python ≥3.11, Typer, PyYAML (`safe_load`), pytest + Typer `CliRunner`.

**Spec:** `docs/superpowers/specs/2026-11-18-list-table-design.md`

## Global Constraints

- Core never prints, prompts or exits; it returns values or raises typed exceptions (CLAUDE.md "core + thin interfaces").
- Nothing person-specific hardcoded: columns come from schema `list_fields`, the default format from `parco.yaml`.
- Bilingual resolution reuses `core/templating.py:resolve_field` (preferred language, else the other one, else plain field) — don't reimplement it.
- `id` is always the first column and is never listed in `list_fields`.
- A schema without `list_fields` falls back to required + `require_one_of` fields (today's set).
- Truncation (`…`) only when stdout is a terminal; piped output is never truncated.
- YAML loaded with `yaml.safe_load`.
- Commit messages: short, past tense, capitalized (`Added list_fields to schemas`), no `Co-Authored-By` line.
- Tests use temp fixture repos, never real data.

## Review Focus

- A cell containing a newline (a `text` field such as `note_en` via `--fields`) must not break the table's row alignment: newlines render as spaces. → Task 3 test `test_fit_rows_flattens_newlines`.
- `--fields title` on a category whose title is a bilingual pair must resolve like `list_fields` does, not be rejected as unknown. → Task 2 test `test_requested_bilingual_base_is_accepted`.
- A terminal so narrow the columns can't fit even at minimum width must still print every row (each column floored at 3 chars, overflow allowed) instead of crashing or dropping columns. → Task 3 test `test_fit_rows_never_shrinks_below_floor`.
- Duplicate names in `--fields` (`--fields title,title`) or `--fields id` show each column once, `id` first. → Task 2 test `test_duplicates_and_id_are_collapsed`.
- `--format table` piped into another command (CliRunner is not a TTY) keeps full cell text. → Task 4 test `test_list_piped_output_is_not_truncated`.

---

### Task 1: Schema `list_fields` and bilingual collision check

**Files:**
- Modify: `parcours/core/schema.py` (`CategorySchema`, `load_category_schema`)
- Modify: `parcours/core/lint.py:126` (catch `SchemaError` alongside `VocabError` → `ConfigError`)
- Test: `tests/unit/test_schema.py`

**Interfaces:**
- Produces:
  - `CategorySchema.list_fields: list[str]` (default `[]`)
  - `CategorySchema.bilingual_bases() -> set[str]`: base names `x` for which a field `x_en` or `x_fr` exists.
  - `class SchemaError(ValueError)` in `core/schema.py`.
  - `load_category_schema` reads `list_fields` and raises `SchemaError` when a plain field `x` coexists with `x_en` or `x_fr`; message names the schema and field, e.g. `"widgets: field 'title' collides with bilingual pair title_en/title_fr"`.

- [ ] **Step 1: Write failing tests**

```python
def test_loads_list_fields(tmp_path):
    # schema yaml with `list_fields: [title, status]`
    assert load_category_schema(path).list_fields == ["title", "status"]

def test_list_fields_defaults_to_empty(tmp_path):
    assert load_category_schema(path_without_key).list_fields == []

def test_bilingual_bases(tmp_path):
    # fields: id, title_en, title_fr, note_en, status
    assert schema.bilingual_bases() == {"title", "note"}

def test_plain_field_colliding_with_bilingual_pair_is_rejected(tmp_path):
    # fields: id, title, title_en, title_fr
    with pytest.raises(SchemaError, match="title"):
        load_category_schema(path)
```

- [ ] **Step 2: Run** `pytest tests/unit/test_schema.py -v` — Expected: the four new tests FAIL.
- [ ] **Step 3: Implement** the field, `bilingual_bases()`, `SchemaError`, and the check in `load_category_schema`; add `SchemaError` to the `except` tuple in `run_lint`.
- [ ] **Step 4: Run** `pytest tests/unit/test_schema.py tests/unit/test_lint.py -v` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Added list_fields and bilingual collision check to schemas"`

---

### Task 2: Core column resolution and lint check

**Files:**
- Create: `parcours/core/listing.py`
- Modify: `parcours/core/lint.py` (`run_lint`: per-schema `list_fields` check, once per schema, not per row)
- Test: `tests/unit/test_listing.py`, `tests/unit/test_lint.py`

**Interfaces:**
- Consumes: `CategorySchema.list_fields`, `bilingual_bases()` (Task 1); `templating.resolve_field(row, name, language)`.
- Produces:
  - `class UnknownListField(ValueError)` with attribute `names: list[str]`.
  - `known_list_names(schema, derived: list[str]) -> set[str]`: schema field names ∪ bilingual bases ∪ `derived`.
  - `list_columns(schema, requested: list[str] | None = None, extra: list[str] | None = None, derived: list[str] | None = None) -> list[str]`:
    - `requested` (from `--fields`) replaces `list_fields`; `["all"]` means every schema field name in schema order; `None` → `list_fields`, else fallback to required + `require_one_of` names.
    - `extra` (order-by / derived-filter fields) appended when absent.
    - Result starts with `"id"`; duplicates removed keeping first; raises `UnknownListField` listing every name not in `known_list_names` (`id` and `all` always accepted).
  - `list_cells(row: dict, columns: list[str], language: str) -> dict[str, str]`: `resolve_field` per column, `None` → `""`, values `str()`.

- [ ] **Step 1: Write failing tests** in `tests/unit/test_listing.py` (build schemas with `CategorySchema(name=..., fields=[FieldSpec(...)], list_fields=[...])`):

```python
def test_default_columns_come_from_list_fields():
    assert list_columns(schema) == ["id", "title", "start_date", "end_date"]

def test_falls_back_to_required_and_require_one_of():
    # no list_fields; required: funder, role; require_one_of [[title_en, title_fr]]
    assert list_columns(schema) == ["id", "funder", "role", "title_en", "title_fr"]

def test_requested_replaces_list_fields():
    assert list_columns(schema, requested=["end_date"]) == ["id", "end_date"]

def test_requested_all_is_every_schema_field():
    assert list_columns(schema, requested=["all"]) == schema.field_names()  # id first in schema

def test_extra_is_appended_once():
    assert list_columns(schema, extra=["weight", "title"]) == ["id", "title", "start_date", "end_date", "weight"]

def test_requested_bilingual_base_is_accepted():
    assert list_columns(schema, requested=["title"]) == ["id", "title"]

def test_duplicates_and_id_are_collapsed():
    assert list_columns(schema, requested=["title", "id", "title"]) == ["id", "title"]

def test_unknown_names_raise_with_all_of_them():
    with pytest.raises(UnknownListField) as exc:
        list_columns(schema, requested=["nope", "title", "zip"])
    assert exc.value.names == ["nope", "zip"]

def test_derived_field_is_accepted():
    assert list_columns(schema, requested=["amount_cad"], derived=["amount_cad"]) == ["id", "amount_cad"]

def test_cells_resolve_bilingual_with_fallback():
    row = {"id": "a1", "title_en": "", "title_fr": "Titre", "start_date": "2022-06"}
    assert list_cells(row, ["id", "title", "start_date"], "en") == {"id": "a1", "title": "Titre", "start_date": "2022-06"}
```

  In `tests/unit/test_lint.py`: `test_lint_flags_unknown_list_fields` — fixture schema with `list_fields: [title, bogus]` gives exactly one `LintIssue` whose category is the schema name, field `list_fields`, message containing `bogus`.

- [ ] **Step 2: Run** `pytest tests/unit/test_listing.py tests/unit/test_lint.py -v` — Expected: new tests FAIL (import error / missing issue).
- [ ] **Step 3: Implement** `core/listing.py`; in `run_lint`, after loading the handler for a schema, call `list_columns(schema, derived=handler.derived_fields())` and turn `UnknownListField` into one `LintIssue(name, None, "list_fields", f"list_fields names unknown field(s): {', '.join(exc.names)}")`.
- [ ] **Step 4: Run** the same command — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Added list column resolution and list_fields lint check"`

---

### Task 3: Terminal-fitting table renderer

**Files:**
- Create: `parcours/cli/table.py`
- Test: `tests/unit/test_cli_table.py`

**Interfaces:**
- Consumes: `core/data.py:format_table(columns, rows) -> str`.
- Produces:
  - `fit_rows(columns: list[str], rows: list[dict[str, str]], max_width: int | None) -> list[dict[str, str]]`: newlines → spaces always; when `max_width` is set and the natural table width (sum of column widths + `3 * (len(columns) - 1)` for `" | "`) exceeds it, repeatedly shrink the currently widest column by one (floor `max(3, len(header))`) until it fits or every column is at its floor; cells longer than their column's width are cut to `width - 1` chars + `…`.
  - `render_table(columns, rows, max_width) -> str` = `format_table(columns, fit_rows(...))`.
  - `terminal_width() -> int | None`: `shutil.get_terminal_size().columns` if `sys.stdout.isatty()`, else `None`.

- [ ] **Step 1: Write failing tests**

```python
def test_fit_rows_untouched_without_max_width():
    rows = [{"id": "a1", "title": "x" * 200}]
    assert fit_rows(["id", "title"], rows, None) == rows

def test_fit_rows_flattens_newlines():
    assert fit_rows(["note"], [{"note": "a\nb"}], None) == [{"note": "a b"}]

def test_fit_rows_shrinks_widest_column_with_ellipsis():
    rows = [{"id": "c9df82", "title": "Reshaping Real-time Digital Art Practices"}]
    fitted = fit_rows(["id", "title"], rows, 30)
    assert fitted[0]["id"] == "c9df82"
    assert fitted[0]["title"].endswith("…")
    assert len(render_table(["id", "title"], rows, 30).splitlines()[2]) <= 30

def test_fit_rows_never_shrinks_below_floor():
    rows = [{"id": "c9df82", "title": "long title here", "funder": "long funder"}]
    fitted = fit_rows(["id", "title", "funder"], rows, 5)
    assert len(fitted) == 1
    assert all(len(v) >= 3 for v in fitted[0].values())
```

- [ ] **Step 2: Run** `pytest tests/unit/test_cli_table.py -v` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `cli/table.py` as specified.
- [ ] **Step 4: Run** the same command — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "Added terminal-fitting table renderer"`

---

### Task 4: `parco list` table output, `--fields`, `--lang`, default format

**Files:**
- Modify: `parcours/cli/main.py` (`list_entries` command, ~lines 760–880)
- Test: `tests/integration/test_cli_list.py`, `tests/integration/test_cli_list_derived.py`

**Interfaces:**
- Consumes: `list_columns`, `list_cells`, `UnknownListField` (Task 2); `render_table`, `terminal_width` (Task 3); `load_repo_config`.
- Produces: CLI behavior only.
  - New option `--fields <str>`: comma-separated names or `all`; split on `,`, strip blanks.
  - `--format` default becomes `None`; effective format = flag, else `parco.yaml` `list: {format: ...}`, else `"table"`. Validation of the value unchanged (an invalid `parco.yaml` value reports the same "Unknown format" error).
  - `--lang` allowed with `table` (still rejected with `citation`); `--view` still needs text/markdown. `--fields` is rejected with a non-table format: `"--fields needs --format table"`, exit 2.
  - Language: `--lang`, else `parco.yaml` `language`, else `en`.
  - Derived fields named in `--fields`/`list_fields` go through the existing `_derived_handler` + `_add_derived_values` path (include those names in the list passed to `_derived_handler`, and derive values when any column is derived).
  - `UnknownListField` → reuse `_exit_unknown_field`'s message style for each name, exit 2.
  - Output: `typer.echo(render_table(columns, [list_cells(r, columns, lang) for r in rows], terminal_width()))`.

- [ ] **Step 1: Update existing assertions.** Tests matching `"id=xx"` (`test_cli_list.py` lines ~142–170, 347–389, 459, 515; `test_cli_list_derived.py` 51–83) switch to a helper in each file:

```python
def _ids(stdout):
    """First-column values of a parco list table (skips header + rule)."""
    return [line.split("|")[0].strip() for line in stdout.splitlines()[2:] if "|" in line]
```

  e.g. `assert _ids(result.stdout) == ["b2", "a1", "c3", "d4"]`; line 459's `"id=" not in` becomes a check that no table header is printed.

- [ ] **Step 2: Write new failing tests** in `test_cli_list.py` (extend `_setup_data_repo` with optional `list_fields` and an `end_date` field where needed):

```python
def test_list_prints_a_table_with_list_fields_columns(...):
    # list_fields: [title, status]
    lines = result.stdout.splitlines()
    assert [c.strip() for c in lines[0].split("|")] == ["id", "title", "status"]
    assert "First Widget" in result.stdout

def test_list_fields_flag_overrides_columns(...):
    result = runner.invoke(app, ["list", "widgets", "--fields", "status"])
    assert [c.strip() for c in result.stdout.splitlines()[0].split("|")] == ["id", "status"]

def test_list_fields_all_shows_every_field(...)
def test_list_unknown_field_in_fields_exits_2(...)
def test_list_fields_rejected_with_text_format(...)        # exit 2, "--fields needs --format table"
def test_list_lang_picks_french_title(...)                  # title_en/title_fr pair, --lang fr shows the FR value
def test_list_default_format_from_parco_yaml(...)           # parco.yaml `list: {format: text}` → view lines, no "|" header
def test_list_piped_output_is_not_truncated(...)            # 300-char title appears whole
def test_list_order_by_field_is_added_as_column(...)        # --order-by weight adds a "weight" column
```

- [ ] **Step 3: Run** `pytest tests/integration/test_cli_list.py tests/integration/test_cli_list_derived.py -v` — Expected: new and updated tests FAIL.
- [ ] **Step 4: Implement** the command changes as specified in Interfaces.
- [ ] **Step 5: Run** the same command — Expected: PASS.
- [ ] **Step 6: Commit** `git commit -m "Changed parco list to print a table with list_fields columns"`

---

### Task 5: Pickers and lint `--fix` heading use the list columns; remove `row_summary`

**Files:**
- Modify: `parcours/cli/wizard.py` (`pick_row`, delete `row_summary` and `_display_fields`)
- Modify: `parcours/cli/main.py:232` (lint fix heading), `:1154`, `:1196` (pass language to `pick_row`), imports at `:93-94`
- Test: `tests/unit/test_wizard.py`, `tests/integration/test_cli_edit.py`

**Interfaces:**
- Consumes: Tasks 2–3.
- Produces:
  - `pick_row(schema: CategorySchema, matches: list[dict], language: str = "en") -> dict | None`: prints `render_table(["#", *columns], rows_with_number, terminal_width())` where `columns = list_columns(schema)` and each row gets `"#": str(i)`; prompt and return logic unchanged.
  - Lint `--fix` heading: `f"\n{category}[{row_id}]: " + " · ".join(v for v in list_cells(row, list_columns(schema), lang).values() if v and v != row_id)`.
  - Callers pass `load_repo_config(data_dir).get("language", "en")`.

- [ ] **Step 1: Write failing test** in `test_wizard.py`:

```python
def test_pick_row_prints_numbered_table_with_list_fields(monkeypatch):
    out = []
    monkeypatch.setattr(wizard.typer, "echo", lambda s="", **k: out.append(s))
    monkeypatch.setattr(wizard.typer, "prompt", lambda *a, **k: "")
    schema = _schema()  # with list_fields=["title"]
    wizard.pick_row(schema, [{"id": "abc123", "title_en": "A"}, {"id": "def456", "title_en": "B"}])
    lines = "\n".join(out).splitlines()
    assert [c.strip() for c in lines[0].split("|")] == ["#", "id", "title"]
    assert lines[3].split("|")[0].strip() == "2"
```

- [ ] **Step 2: Run** `pytest tests/unit/test_wizard.py -v` — Expected: new test FAILS.
- [ ] **Step 3: Implement** as specified; remove `row_summary`/`_display_fields` and their imports.
- [ ] **Step 4: Run** `pytest tests/ -v` — Expected: full suite PASS (fix any edit/delete/lint integration test that matched the old `key=value` text).
- [ ] **Step 5: Commit** `git commit -m "Changed edit and delete pickers to numbered tables"`

---

### Task 6: Starter schemas, SPECS.md

**Files:**
- Modify: `parcours/starter_config/categories/*.yaml` (all 20)
- Modify: `SPECS.md` (`list` command section ~line 2687–2700; schema-level keys near `require_one_of`; open-questions list)
- Test: `tests/unit/test_starter_categories.py`

**Interfaces:**
- Consumes: Tasks 1–2.

- [ ] **Step 1: Write failing test** in `test_starter_categories.py`:

```python
def test_every_starter_category_declares_valid_list_fields():
    for path in sorted(_CATEGORIES_DIR.glob("*.yaml")):
        schema = load_category_schema(path)
        assert schema.list_fields, f"{schema.name} has no list_fields"
        list_columns(schema)  # raises UnknownListField on a bad name
```

  (Derived-only names like `type` are not allowed in starter `list_fields`, so no handler is needed here.)

- [ ] **Step 2: Run** `pytest tests/unit/test_starter_categories.py -v` — Expected: FAIL.
- [ ] **Step 3: Add `list_fields`** to each starter schema, placed after `fields:` block before `require_one_of`/`dedup`. Rule: recognizable name first (bilingual base like `title`, or `citekey` for publications/review/catalog/press, `name` for skills), then the date field(s), then one or two distinguishing fields. Grants: `[title, funder, role, start_date, end_date, amount, currency]`.
- [ ] **Step 4: Update SPECS.md:** replace the summary-line description of `list` with the table, `list_fields` (default columns + order, fallback, bilingual base names, derived fields allowed), `--fields`/`--fields all`, `--lang` with table, `parco.yaml` `list.format`, terminal truncation; document `list_fields` and the bilingual collision rule beside `require_one_of`; add the open question on declared translatable fields with languages from `parco.yaml` (en/fr currently hardcoded, detected by naming convention).
- [ ] **Step 5: Run** `pytest tests/ -v` and `parco lint` from a scratch repo made by `parco init` — Expected: PASS, no `list_fields` issues.
- [ ] **Step 6: Commit** `git commit -m "Added list_fields to starter schemas and documented list table"`
