# Entries Folder Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move every per-category CSV plus `translations.csv` from the data repo's root into a new `entries/` subfolder, leaving `parco.yaml`/`vocab.yaml`/`views.yaml`/`identity.yaml`/`categories/`/`reference/` at the root, unchanged.

**Architecture:** Introduce exactly two canonical path helpers — `core/data.py::category_csv_path()` and `core/translations.py::translations_csv_path()` — as the single source of truth for "where does this file live." Every one of the ~9 call sites across `core/` and `cli/` that currently rebuilds `f"{category}.csv"` or hardcodes `"translations.csv"` is repointed at one of these two helpers instead of duplicating the string locally. `write_all_rows` (shared by entries/translations/import writers) gets a defensive `mkdir(parents=True, exist_ok=True)` so `entries/` is created on first write rather than needing every caller (including every test fixture) to remember to create it.

**Tech Stack:** Python ≥3.11, pytest, Typer, DuckDB. Repo's dev environment is `venv/` at the repo root (`./venv/bin/python`) — a bare `pytest` or `.venv/bin/python` resolves to a different, incomplete environment missing `citeproc`.

**Spec:** `SPECS.md`, "Data layer" section (the `**Location:**` bullet) and "CLI" → "Init" → "What gets written". Also `CLAUDE.md`'s first Data model decisions bullet. Both already updated and approved by the user as of this plan.

## Global Constraints

- New layout: `entries/<category>.csv` for all 19 categories, plus `entries/translations.csv`. Nothing else moves: `parco.yaml`, `vocab.yaml`, `views.yaml`, `identity.yaml`, `categories/*.yaml`, `reference/` (citation export, future `rates.csv`) all stay exactly where they are today.
- `starter_config/translations.csv` (the bundled SOURCE file inside the `parcours` Python package) does **not** move — only its destination when `scaffold_repo` copies it into a new data repo changes.
- Every git pathspec string built from a `Path` via one of the two new helpers must use `.relative_to(data_dir).as_posix()`, never bare `str(path)` — CI runs ubuntu/macos/windows and git pathspecs need forward slashes on all three.
- No migration tooling. This is pre-1.0 with no real user data repo yet.
- Full baseline: `./venv/bin/python -m pytest tests/ -q` → `414 passed` before this plan starts. Every task ends green on at least the files it touches; the final task re-runs the whole suite.
- Every existing auto-commit message, CLI success message, and lint issue format string is unchanged by this plan — only the *path* referenced changes, never the wording.

---

### Task 1: `core/data.py` — add `category_csv_path()`, migrate its own 3 call sites

**Files:**
- Modify: `parcours/core/data.py:1-24` (imports + `load_category_rows`), `:27-40` (`query_category_rows`'s csv_path line), `:141` (`run_select_query`'s glob)
- Test: `tests/unit/test_data.py` (covered in Task 8, not this task — this task only needs the 3 core functions passing manually via Task 8's later run; do not edit test files in this task)

**Interfaces:**
- Produces: `CATEGORY_ENTRIES_DIR: str = "entries"` (module-level constant) and `category_csv_path(data_dir: Path, category_name: str) -> Path` returning `data_dir / CATEGORY_ENTRIES_DIR / f"{category_name}.csv"`. Every later task that needs a category CSV's path imports this function from `parcours.core.data`.

- [ ] **Step 1: Add the constant and helper function, and use it in `load_category_rows`**

In `parcours/core/data.py`, replace:

```python
def load_category_rows(data_dir: Path, category_name: str) -> list[dict]:
    csv_path = data_dir / f"{category_name}.csv"
    if not csv_path.is_file():
        return []
```

with:

```python
CATEGORY_ENTRIES_DIR = "entries"


def category_csv_path(data_dir: Path, category_name: str) -> Path:
    """The single source of truth for where a category's CSV lives (see
    SPECS.md, "Data layer" — every category CSV plus translations.csv
    lives under `entries/`, grouped apart from repo-root config and the
    `categories/` schema definitions)."""
    return data_dir / CATEGORY_ENTRIES_DIR / f"{category_name}.csv"


def load_category_rows(data_dir: Path, category_name: str) -> list[dict]:
    csv_path = category_csv_path(data_dir, category_name)
    if not csv_path.is_file():
        return []
```

- [ ] **Step 2: Use the helper in `query_category_rows`**

Replace:

```python
    csv_path = data_dir / f"{category_name}.csv"
    if not csv_path.is_file():
        return []

    query = "SELECT * FROM read_csv_auto(?, ALL_VARCHAR=TRUE)"
```

with:

```python
    csv_path = category_csv_path(data_dir, category_name)
    if not csv_path.is_file():
        return []

    query = "SELECT * FROM read_csv_auto(?, ALL_VARCHAR=TRUE)"
```

- [ ] **Step 3: Point `run_select_query`'s glob at `entries/`**

Replace:

```python
        for csv_path in sorted(data_dir.glob("*.csv")):
```

with:

```python
        for csv_path in sorted((data_dir / CATEGORY_ENTRIES_DIR).glob("*.csv")):
```

This also means `translations.csv` (once it lives at `entries/translations.csv`, per Task 3) remains queryable as a `translations` view via `parco query` — it already sits in the glob's scanned directory today (the repo root), so this preserves existing behavior rather than changing it.

- [ ] **Step 4: Verify nothing else in this file references a bare `f"{category}.csv"` or `data_dir.glob`**

Run: `grep -n '\.csv' parcours/core/data.py`
Expected: only the two lines inside `category_csv_path` and the `Path.glob("*.csv")` line just changed in Step 3 — no other bare CSV path construction remains.

- [ ] **Step 5: Commit**

```bash
git add parcours/core/data.py
git commit -m "Added category_csv_path helper, pointed data.py at entries/"
```

---

### Task 2: `core/entries.py` — reuse the helper, consolidate duplication, defensive mkdir, entries/-prefixed git filenames

**Files:**
- Modify: `parcours/core/entries.py` (imports; `_csv_path` at line 37-38; `write_all_rows` at line 41-46; `add_entry`/`edit_entry`/`delete_entry` at lines 94-131)
- Test: covered in Task 9

**Interfaces:**
- Consumes: `category_csv_path(data_dir, category_name)` from `parcours.core.data` (Task 1).
- Produces: `write_all_rows(csv_path, fieldnames, rows)` now creates `csv_path.parent` if missing — every later writer (Tasks 3, 5, and every test) can rely on this instead of pre-creating `entries/` itself.

- [ ] **Step 1: Import the new helper and delete the local duplicate**

In `parcours/core/entries.py`, change the import block:

```python
from .data import load_category_rows
from .schema import CategorySchema
```

to:

```python
from .data import category_csv_path, load_category_rows
from .schema import CategorySchema
```

Then delete the now-redundant local helper:

```python
def _csv_path(data_dir: Path, category_name: str) -> Path:
    return data_dir / f"{category_name}.csv"
```

(Remove this whole function — every caller below switches to `category_csv_path` directly.)

- [ ] **Step 2: Make `write_all_rows` create its parent directory**

Replace:

```python
def write_all_rows(csv_path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
```

with:

```python
def write_all_rows(csv_path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
```

- [ ] **Step 3: Derive the git-relative filename from the helper in `add_entry`/`edit_entry`/`delete_entry`**

Replace each of these three identical lines (once in each function):

```python
    filename = f"{schema.name}.csv"
```

with:

```python
    filename = category_csv_path(data_dir, schema.name).relative_to(data_dir).as_posix()
```

And replace every `_csv_path(data_dir, schema.name)` call (one each in `add_entry`, `edit_entry`, `delete_entry`, at the `write_all_rows(...)` call sites) with `category_csv_path(data_dir, schema.name)`.

The three functions should now read (shown for `add_entry`; apply the identical two substitutions to `edit_entry` and `delete_entry`):

```python
def add_entry(data_dir: Path, schema: CategorySchema, values: dict) -> dict:
    row_id = generate_id(data_dir, schema.name)
    row = {"id": row_id, **values}
    filename = category_csv_path(data_dir, schema.name).relative_to(data_dir).as_posix()

    rows = load_category_rows(data_dir, schema.name)
    rows.append(row)
    was_already_dirty = is_file_dirty(data_dir, filename)
    write_all_rows(category_csv_path(data_dir, schema.name), schema.field_names(), rows)
    git_commit(data_dir, filename, f"Added {schema.name} entry {row_id}", was_already_dirty)
    return row
```

- [ ] **Step 4: Run the not-yet-updated test file to confirm the expected failures (proves the change took effect)**

Run: `./venv/bin/python -m pytest tests/unit/test_entries.py -q`
Expected: FAIL — several tests currently write/read `tmp_path / "widgets.csv"` directly and will no longer find the CSV at that path, or will see a mismatched `filename` in their `calls` assertion (e.g. `"widgets.csv"` vs. the new `"entries/widgets.csv"`). This is expected here; Task 9 fixes these tests. Do not fix them in this task.

- [ ] **Step 5: Commit**

```bash
git add parcours/core/entries.py
git commit -m "Pointed entries.py's add/edit/delete at entries/, added defensive mkdir to write_all_rows"
```

---

### Task 3: `core/translations.py` — public `translations_csv_path()`, entries/-prefixed git filenames

**Files:**
- Modify: `parcours/core/translations.py:94` (`_translations_path`), `:118-120`, `:137-139`, `:149-151` (the three write functions' `is_file_dirty`/`git_commit` calls)
- Test: covered in Task 10

**Interfaces:**
- Consumes: nothing new (already imports `write_all_rows`/`git_commit`/`is_file_dirty` from `.entries`, per Task 2).
- Produces: `translations_csv_path(data_dir: Path) -> Path` — public (no leading underscore), returning `data_dir / "entries" / "translations.csv"`. Tasks 6 and 7 import this.

- [ ] **Step 1: Rename `_translations_path` to a public `translations_csv_path` and point it at `entries/`**

Replace:

```python
    return data_dir / "translations.csv"
```

(the body of `_translations_path`, at line 94) — first rename the function itself. Find:

```python
def _translations_path(data_dir: Path) -> Path:
```

and every other line in the file referencing `_translations_path(` (three call sites, one each inside `add_translation`, `edit_translation`, `delete_translation`). Replace the definition with:

```python
def translations_csv_path(data_dir: Path) -> Path:
    return data_dir / "entries" / "translations.csv"
```

and replace all three call sites' `_translations_path(data_dir)` with `translations_csv_path(data_dir)`.

- [ ] **Step 2: Update the three write functions' git-relative filename strings**

In each of `add_translation`, `edit_translation`, `delete_translation`, replace the literal string `"translations.csv"` (appearing twice per function — once in the `is_file_dirty` call, once in the `git_commit` call) with `"entries/translations.csv"`. For example, in `add_translation`:

```python
    was_already_dirty = is_file_dirty(data_dir, "translations.csv")
    write_all_rows(translations_csv_path(data_dir), _FIELDNAMES, rows)
    git_commit(data_dir, "translations.csv", f"Added translation {category}:{id_}", was_already_dirty)
```

becomes:

```python
    was_already_dirty = is_file_dirty(data_dir, "entries/translations.csv")
    write_all_rows(translations_csv_path(data_dir), _FIELDNAMES, rows)
    git_commit(data_dir, "entries/translations.csv", f"Added translation {category}:{id_}", was_already_dirty)
```

Apply the same two-line substitution inside `edit_translation` and `delete_translation`.

- [ ] **Step 3: Confirm no other reference to the old private name remains**

Run: `grep -n "_translations_path" parcours/core/translations.py`
Expected: no matches (every reference renamed in Step 1).

- [ ] **Step 4: Commit**

```bash
git add parcours/core/translations.py
git commit -m "Made translations_csv_path public, pointed it and its git filenames at entries/"
```

---

### Task 4: `core/init.py` — scaffold into `entries/`

**Files:**
- Modify: `parcours/core/init.py:1-17` (imports), `:86-95` (`_copy_categories_and_csvs`), `:224` (translations.csv destination)
- Test: covered in Task 11

**Interfaces:**
- Consumes: `category_csv_path(data_dir, category_name)` from `parcours.core.data` (Task 1).

- [ ] **Step 1: Import the helper**

Add to `parcours/core/init.py`'s imports:

```python
from .data import category_csv_path
```

- [ ] **Step 2: Point `_copy_categories_and_csvs` at `entries/`**

Replace:

```python
def _copy_categories_and_csvs(path: Path, starter_dir: Path) -> None:
    categories_dir = path / "categories"
    categories_dir.mkdir(parents=True, exist_ok=True)
    for schema_path in sorted((starter_dir / "categories").glob("*.yaml")):
        dest = categories_dir / schema_path.name
        shutil.copy2(schema_path, dest)
        schema = load_category_schema(dest)
        csv_path = path / f"{schema.name}.csv"
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(",".join(schema.field_names()) + "\n")
```

with:

```python
def _copy_categories_and_csvs(path: Path, starter_dir: Path) -> None:
    categories_dir = path / "categories"
    categories_dir.mkdir(parents=True, exist_ok=True)
    (path / "entries").mkdir(parents=True, exist_ok=True)
    for schema_path in sorted((starter_dir / "categories").glob("*.yaml")):
        dest = categories_dir / schema_path.name
        shutil.copy2(schema_path, dest)
        schema = load_category_schema(dest)
        csv_path = category_csv_path(path, schema.name)
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(",".join(schema.field_names()) + "\n")
```

- [ ] **Step 3: Point the `translations.csv` destination at `entries/`**

In `scaffold_repo`, replace:

```python
    shutil.copy2(starter_dir / "translations.csv", path / "translations.csv")
```

with:

```python
    shutil.copy2(starter_dir / "translations.csv", path / "entries" / "translations.csv")
```

Note: `starter_dir / "translations.csv"` (the SOURCE, inside the `parcours` package's `starter_config/`) is unchanged — only the destination changes. Since Step 2 already creates `path / "entries"` before this line runs (via `_copy_categories_and_csvs`, called earlier in `scaffold_repo`), no additional `mkdir` is needed here.

- [ ] **Step 4: Commit**

```bash
git add parcours/core/init.py
git commit -m "Scaffolded new data repos with entries/ instead of the repo root"
```

---

### Task 5: `core/import_ccv.py` — write imported rows into `entries/`

**Files:**
- Modify: `parcours/core/import_ccv.py:1-18` (imports), `:737-748` (`write_import`)
- Test: covered in Task 12

**Interfaces:**
- Consumes: `category_csv_path(data_dir, category_name)` from `parcours.core.data` (Task 1).

- [ ] **Step 1: Import the helper**

Add to `parcours/core/import_ccv.py`'s imports:

```python
from .data import category_csv_path, load_category_rows
```

(This assumes `load_category_rows` is already imported from `.data` — check the existing import line for `.data` and add `category_csv_path` alongside it rather than creating a duplicate import line.)

- [ ] **Step 2: Point `write_import` at `entries/`**

Replace:

```python
def write_import(data_dir: Path, report: ImportReport) -> list[str]:
    schemas = load_all_schemas(data_dir / "categories")
    touched: set[str] = set()

    for mapped in report.to_write:
        schema = schemas[mapped.category]
        rows = load_category_rows(data_dir, mapped.category)
        row_id = generate_id(data_dir, mapped.category)
        rows.append({"id": row_id, **mapped.fields})
        write_all_rows(data_dir / f"{mapped.category}.csv", schema.field_names(), rows)
        touched.add(f"{mapped.category}.csv")

    return sorted(touched)
```

with:

```python
def write_import(data_dir: Path, report: ImportReport) -> list[str]:
    schemas = load_all_schemas(data_dir / "categories")
    touched: set[str] = set()

    for mapped in report.to_write:
        schema = schemas[mapped.category]
        rows = load_category_rows(data_dir, mapped.category)
        row_id = generate_id(data_dir, mapped.category)
        rows.append({"id": row_id, **mapped.fields})
        csv_path = category_csv_path(data_dir, mapped.category)
        write_all_rows(csv_path, schema.field_names(), rows)
        touched.add(csv_path.relative_to(data_dir).as_posix())

    return sorted(touched)
```

- [ ] **Step 3: Commit**

```bash
git add parcours/core/import_ccv.py
git commit -m "Pointed write_import at entries/"
```

---

### Task 6: `core/lint.py` and `core/build.py` — load translations from `entries/`

**Files:**
- Modify: `parcours/core/lint.py:1-13` (imports), `:50` (`load_translations` call)
- Modify: `parcours/core/build.py` (imports), `:131` (`load_translations` call)
- Test: `tests/unit/test_lint.py` needs no changes (its fixtures are synthetic `widgets`-schema repos, already confirmed self-contained). `tests/unit/test_build.py` **does** need changes — it calls `build_rendercv_data`, which reads real category CSVs via `query_category_rows` (Task 1) and `translations.csv` via `translations_csv_path` (this task) — covered separately in Task 18, not here, since it needs its own dedicated pass.

**Interfaces:**
- Consumes: `translations_csv_path(data_dir)` from `parcours.core.translations` (Task 3).

- [ ] **Step 1: Update `core/lint.py`**

Add `translations_csv_path` to the existing `from .translations import ...` line:

```python
from .translations import TranslationsTable, load_translations, translations_csv_path
```

Replace:

```python
        translations = load_translations(data_dir / "translations.csv")
```

with:

```python
        translations = load_translations(translations_csv_path(data_dir))
```

- [ ] **Step 2: Update `core/build.py`**

Check the existing import of `load_translations` in `core/build.py` (near the top of the file) and add `translations_csv_path` alongside it, e.g.:

```python
from .translations import load_translations, translations_csv_path
```

Replace:

```python
    translations = load_translations(data_dir / "translations.csv")
```

with:

```python
    translations = load_translations(translations_csv_path(data_dir))
```

- [ ] **Step 3: Run both files' existing unit test suites**

Run: `./venv/bin/python -m pytest tests/unit/test_lint.py -q`
Expected: PASS — `test_lint.py`'s synthetic `widgets`-schema fixtures write their own `translations.csv` directly at the path they then assert against, so as long as `load_translations`'s own signature is untouched (it is — only its *callers* in lint.py/build.py changed which path they pass it), it's already green with zero test-file edits.

Do **not** run `test_build.py` yet — it will fail until Task 18 updates its fixtures, since `build_rendercv_data` now reads real category CSVs from `entries/` via `query_category_rows` (Task 1).

- [ ] **Step 4: Commit**

```bash
git add parcours/core/lint.py parcours/core/build.py
git commit -m "Pointed lint.py and build.py's translations loading at entries/"
```

---

### Task 7: `cli/main.py` — every add/edit/delete/translation/lint-interactive-fix call site

**Files:**
- Modify: `parcours/cli/main.py` (imports), lines 183, 574, 620, 660, 781-783, 810-811, 821, 848, 861, 888 (see steps below for exact current/new text — line numbers are current as of this plan's writing and may drift slightly after Tasks 1-6's edits to other files, but this file is untouched by those tasks so its own line numbers are stable)

**Interfaces:**
- Consumes: `category_csv_path(data_dir, category_name)` from `parcours.core.data`, `translations_csv_path(data_dir)` from `parcours.core.translations` (Tasks 1 and 3).

- [ ] **Step 1: Import both helpers**

Find the existing `from ..core.data import (...)` block near the top of `parcours/cli/main.py` and add `category_csv_path` to it. Find the existing `from ..core.translations import (...)` block and add `translations_csv_path` to it. For example:

```python
from ..core.data import (
    NotASelectQuery,
    category_csv_path,
    format_table,
    load_category_rows,
    query_category_rows,
    run_select_query,
)
```

and:

```python
from ..core.translations import (
    TranslationExists,
    TranslationNotFound,
    add_translation,
    delete_translation,
    edit_translation,
    load_translations,
    translations_csv_path,
)
```

- [ ] **Step 2: Update the `_run_lint_fix_interactive` glossary-warning branch**

Replace (inside `_run_lint_fix_interactive`, the `if issue.severity == "warning" and ...` branch):

```python
                    translations_path = data_dir / "translations.csv"
```

with:

```python
                    translations_path = translations_csv_path(data_dir)
```

- [ ] **Step 3: Update the `add` command**

Replace:

```python
    filename = f"{category}.csv"
    was_dirty_before = is_file_dirty(data_dir, filename)
    try:
        row = add_entry(data_dir, schema, values)
```

with:

```python
    filename = category_csv_path(data_dir, category).relative_to(data_dir).as_posix()
    was_dirty_before = is_file_dirty(data_dir, filename)
    try:
        row = add_entry(data_dir, schema, values)
```

- [ ] **Step 4: Update the `edit` command**

Apply the identical substitution as Step 3 (same two lines, same replacement) at the `edit` command's `filename = f"{category}.csv"` line.

- [ ] **Step 5: Update the `delete` command**

Apply the identical substitution as Step 3 at the `delete` command's `filename = f"{category}.csv"` line.

- [ ] **Step 6: Update the `translation add` command**

Replace:

```python
    filename = "translations.csv"
```

with:

```python
    filename = "entries/translations.csv"
```

(This exact one-line substitution appears three times in the file — once each in `translation_add`, `translation_edit`, `translation_delete`. Apply it to all three.)

- [ ] **Step 7: Update the `translation edit` command's read**

Replace:

```python
    translations_path = data_dir / "translations.csv"
    current = load_translations(translations_path).get(category, entry_id) if translations_path.is_file() else None
```

with:

```python
    translations_path = translations_csv_path(data_dir)
    current = load_translations(translations_path).get(category, entry_id) if translations_path.is_file() else None
```

- [ ] **Step 8: Update the `translation delete` command's read**

Replace:

```python
    translations_path = data_dir / "translations.csv"
    exists = translations_path.is_file() and load_translations(translations_path).exists(category, entry_id)
```

with:

```python
    translations_path = translations_csv_path(data_dir)
    exists = translations_path.is_file() and load_translations(translations_path).exists(category, entry_id)
```

- [ ] **Step 9: Update the `translation list` command's read**

Replace:

```python
    translations_path = data_dir / "translations.csv"
    entries = load_translations(translations_path).all() if translations_path.is_file() else []
```

with:

```python
    translations_path = translations_csv_path(data_dir)
    entries = load_translations(translations_path).all() if translations_path.is_file() else []
```

- [ ] **Step 10: Verify no bare CSV path construction remains in this file**

Run: `grep -n '\.csv"' parcours/cli/main.py`
Expected: zero matches — every occurrence from this task's start (add/edit/delete `filename`, three `translation_*` `filename`/`translations_path` pairs, the fix-interactive `translations_path`) has been replaced with a helper call or the `"entries/translations.csv"` literal.

- [ ] **Step 11: Commit**

```bash
git add parcours/cli/main.py
git commit -m "Pointed every CLI command's csv/translations path at entries/"
```

---

### Task 8: Update `tests/unit/test_data.py`

**Files:**
- Modify: `tests/unit/test_data.py` (every test function — see pattern below)

**Interfaces:**
- Consumes: `category_csv_path`/`load_category_rows`/`query_category_rows`/`run_select_query` behavior from Task 1 (now reading from `entries/`).

This file has no shared fixture helper — every test function writes its CSV directly via `tmp_path / "<name>.csv"` (bare or assigned to a local `csv_path` variable) immediately before calling one of the functions under test. Every one of these needs two changes: (1) create `tmp_path / "entries"` before the write (`Path.write_text`/`write_bytes` do not create parent directories), (2) change the path itself to include `entries/`.

- [ ] **Step 1: Worked example — `test_loads_rows_as_dicts_with_string_values` (lines 7-13)**

Replace:

```python
def test_loads_rows_as_dicts_with_string_values(tmp_path):
    csv_path = tmp_path / "widgets.csv"
    csv_path.write_text("id,title_en,start_date\nwidget-1,A Widget,2024-09\n", encoding="utf-8")
```

with:

```python
def test_loads_rows_as_dicts_with_string_values(tmp_path):
    (tmp_path / "entries").mkdir()
    csv_path = tmp_path / "entries" / "widgets.csv"
    csv_path.write_text("id,title_en,start_date\nwidget-1,A Widget,2024-09\n", encoding="utf-8")
```

- [ ] **Step 2: Worked example — `test_values_stay_as_strings_even_when_numeric` (lines 20-22)**

Replace:

```python
def test_values_stay_as_strings_even_when_numeric(tmp_path):
    csv_path = tmp_path / "grants.csv"
    csv_path.write_text("id,amount\ngrant-1,50000\n", encoding="utf-8")
```

with:

```python
def test_values_stay_as_strings_even_when_numeric(tmp_path):
    (tmp_path / "entries").mkdir()
    csv_path = tmp_path / "entries" / "grants.csv"
    csv_path.write_text("id,amount\ngrant-1,50000\n", encoding="utf-8")
```

- [ ] **Step 3: Worked example — an inline (non-assigned) write, `test_query_with_no_filters_returns_every_row` (lines 30-33)**

Replace:

```python
def test_query_with_no_filters_returns_every_row(tmp_path):
    (tmp_path / "widgets.csv").write_text(
        "id,title_en,status\nw1,First,draft\nw2,Second,published\n", encoding="utf-8"
    )
```

with:

```python
def test_query_with_no_filters_returns_every_row(tmp_path):
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nw1,First,draft\nw2,Second,published\n", encoding="utf-8"
    )
```

- [ ] **Step 4: Apply the identical transformation to every remaining test function in the file**

Every remaining test in this file follows exactly one of the three shapes shown in Steps 1-3: add `(tmp_path / "entries").mkdir()` as the function's first line, then insert `"entries" / ` between `tmp_path /` and the `"<name>.csv"` literal on every subsequent line in that function that references a CSV path (both the write and any later read, e.g. `csv_path.read_bytes()` reuses the already-updated `csv_path` variable and needs no separate edit). Two tests write **two** CSVs each (`test_run_select_query_joins_across_two_categories` at lines 195-197, writing both `widgets.csv` and `gadgets.csv`) — both lines move, sharing the one `mkdir()` call.

Apply this to every test function at (current line numbers): 16 (no CSV — `test_missing_csv_returns_empty_list` needs no change, it never writes a file), 40-48, 51-59, 62-72, 75-82, 85-92, 95-99, 102-109, 112-113 (no change — same as line 16), 116-120, 123-130, 133-140, 143-150, 153-166, 172-180, 183-192, 195-205, 208-212, 215-219, 222-230, 233-237, 240-256, 259-264, 267-285, 288-295. (Lines 298-309, `test_format_table_*`, take no `tmp_path` fixture at all and need no change.)

- [ ] **Step 5: Run the test file**

Run: `./venv/bin/python -m pytest tests/unit/test_data.py -q`
Expected: PASS (all tests)

- [ ] **Step 6: Commit**

```bash
git add tests/unit/test_data.py
git commit -m "Updated test_data.py fixtures for the entries/ layout"
```

---

### Task 9: Update `tests/unit/test_entries.py` and `tests/integration/test_entries_git.py`

**Files:**
- Modify: `tests/unit/test_entries.py:39-134` (the `add_entry`/`edit_entry`/`delete_entry`/`generate_id` tests — NOT lines 136-229, see Step 3)
- Modify: `tests/integration/test_entries_git.py:39-63` (`test_add_entry_commits_when_csv_was_already_tracked_and_clean`)

**Interfaces:**
- Consumes: Task 2's `entries.py` changes (functions now read/write `entries/<name>.csv` and pass `"entries/<name>.csv"` to `git_commit`/`is_file_dirty`).

- [ ] **Step 1: Update every CSV path in `test_entries.py` lines 33-134**

Apply the mkdir-then-relocate pattern from Task 8 to every `tmp_path / "widgets.csv"` reference in this range. Worked example for `test_add_entry_creates_csv_with_header_and_generated_id` (lines 49-60):

Replace:

```python
def test_add_entry_creates_csv_with_header_and_generated_id(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    schema = _schema()

    row = add_entry(tmp_path, schema, {"title_en": "A Widget", "status": "draft"})

    assert row["title_en"] == "A Widget"
    assert len(row["id"]) == 6
    content = (tmp_path / "widgets.csv").read_text(encoding="utf-8")
    assert content.splitlines()[0] == "id,title_en,status"
    assert row["id"] in content
    assert calls == [(tmp_path, "widgets.csv", f"Added widgets entry {row['id']}", False)]
```

with:

```python
def test_add_entry_creates_csv_with_header_and_generated_id(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    schema = _schema()

    row = add_entry(tmp_path, schema, {"title_en": "A Widget", "status": "draft"})

    assert row["title_en"] == "A Widget"
    assert len(row["id"]) == 6
    content = (tmp_path / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert content.splitlines()[0] == "id,title_en,status"
    assert row["id"] in content
    assert calls == [(tmp_path, "entries/widgets.csv", f"Added widgets entry {row['id']}", False)]
```

Note this test writes no CSV itself — `add_entry` creates it via Task 2's defensive `mkdir`, so no explicit `(tmp_path / "entries").mkdir()` is needed here. Tests that DO pre-write a CSV before calling add/edit/delete (e.g. `test_add_entry_appends_to_existing_csv` at line 66, `test_edit_entry_updates_matching_row_and_keeps_others` at lines 79-81) need the explicit `(tmp_path / "entries").mkdir()` added, since their own `.write_text()` call happens before any code under test has a chance to create the directory.

Apply the same two kinds of changes (path relocation everywhere; `calls` tuples' `"widgets.csv"` → `"entries/widgets.csv"`; explicit `mkdir()` added only where the test's own fixture writes the CSV first) to every test in lines 33-134: `test_generate_id_avoids_collision_with_existing_ids` (40), `test_add_entry_appends_to_existing_csv` (63-73), `test_edit_entry_updates_matching_row_and_keeps_others` (76-89), `test_edit_entry_raises_for_unknown_id` (92-98), `test_delete_entry_removes_matching_row` (101-113), `test_delete_entry_raises_for_unknown_id` (116-122), `test_write_preserves_lf_line_endings` (125-133).

- [ ] **Step 2: Leave lines 136-229 completely unchanged**

`_init_git_repo`, and every test from `test_git_commit_commits_when_not_already_dirty` through `test_is_file_dirty_true_on_untracked_file` (lines 140-229), call `git_commit`/`is_file_dirty` **directly** with their own self-contained `"widgets.csv"` example at the repo root — they test the generic git mechanics of those two functions, not `entries.py`'s add/edit/delete wiring, and `is_file_dirty`/`git_commit`'s own signatures are completely untouched by this migration (only what *callers elsewhere* pass them changed). Do not edit anything below line 134.

- [ ] **Step 3: Update `test_entries_git.py`'s pre-tracked-file scenario**

Replace:

```python
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "widgets.csv"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Add widgets.csv"], cwd=tmp_path, check=True, capture_output=True)
```

with:

```python
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "entries/widgets.csv"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Add entries/widgets.csv"], cwd=tmp_path, check=True, capture_output=True)
```

The other two tests in this file (`test_add_entry_creates_a_real_git_commit`, `test_edit_entry_with_no_changes_does_not_raise_or_create_a_spurious_commit`) call `add_entry`/`edit_entry` without pre-writing any CSV themselves and only assert on the git log message text (unchanged by this migration) — leave them as-is.

- [ ] **Step 4: Run both files**

Run: `./venv/bin/python -m pytest tests/unit/test_entries.py tests/integration/test_entries_git.py -q`
Expected: PASS (all tests)

- [ ] **Step 5: Commit**

```bash
git add tests/unit/test_entries.py tests/integration/test_entries_git.py
git commit -m "Updated test_entries.py and test_entries_git.py for the entries/ layout"
```

---

### Task 10: Update `tests/unit/test_translations.py`

**Files:**
- Modify: `tests/unit/test_translations.py` (`_write_translations` helper at lines 29-39; every subsequent test)

**Interfaces:**
- Consumes: Task 3's `translations.py` changes (`add_translation`/`edit_translation`/`delete_translation` now read/write `entries/translations.csv` and pass `"entries/translations.csv"` to `git_commit`/`is_file_dirty`).

- [ ] **Step 1: Update the shared `_write_translations` helper**

Replace:

```python
def _write_translations(tmp_path, rows):
    import csv
    from io import StringIO
    path = tmp_path / "translations.csv"
    output = StringIO()
```

with:

```python
def _write_translations(tmp_path, rows):
    import csv
    from io import StringIO
    (tmp_path / "entries").mkdir(exist_ok=True)
    path = tmp_path / "entries" / "translations.csv"
    output = StringIO()
```

(`exist_ok=True` because some tests call this helper more than once against the same `tmp_path`.)

- [ ] **Step 2: Update the two tests that construct the path directly instead of via the helper**

Replace (line 65):

```python
    path = tmp_path / "translations.csv"
```

with:

```python
    (tmp_path / "entries").mkdir()
    path = tmp_path / "entries" / "translations.csv"
```

inside `test_load_translations_tolerates_utf8_bom`. Apply the identical two-line replacement inside `test_missing_translations_does_not_crash_on_a_ragged_row` (line 75).

- [ ] **Step 3: Update every `add_translation`/`edit_translation`/`delete_translation` test's read-back path and `calls` assertion**

Worked example — `test_add_translation_creates_translations_csv_with_header_and_row` (lines 100-109):

Replace:

```python
def test_add_translation_creates_translations_csv_with_header_and_row(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)

    entry = add_translation(tmp_path, "location", "montreal", "Montreal", "Montréal")

    assert entry.id == "montreal"
    content = (tmp_path / "translations.csv").read_text(encoding="utf-8")
    assert content.splitlines()[0] == "id,category,en,fr"
    assert "montreal,location,Montreal,Montréal" in content
    assert calls == [(tmp_path, "translations.csv", "Added translation location:montreal", False)]
```

with:

```python
def test_add_translation_creates_translations_csv_with_header_and_row(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)

    entry = add_translation(tmp_path, "location", "montreal", "Montreal", "Montréal")

    assert entry.id == "montreal"
    content = (tmp_path / "entries" / "translations.csv").read_text(encoding="utf-8")
    assert content.splitlines()[0] == "id,category,en,fr"
    assert "montreal,location,Montreal,Montréal" in content
    assert calls == [(tmp_path, "entries/translations.csv", "Added translation location:montreal", False)]
```

Apply the same `(tmp_path / "translations.csv")` → `(tmp_path / "entries" / "translations.csv")` substitution (as a bare read, or inside `load_translations(...)`) at every remaining occurrence: lines 118, 141, 164, 203, 216. Apply the same `"translations.csv"` → `"entries/translations.csv"` substitution inside every remaining `calls == [...]` assertion: lines 144, 167.

- [ ] **Step 4: Run the test file**

Run: `./venv/bin/python -m pytest tests/unit/test_translations.py -q`
Expected: PASS (all tests)

- [ ] **Step 5: Commit**

```bash
git add tests/unit/test_translations.py
git commit -m "Updated test_translations.py for the entries/ layout"
```

---

### Task 11: Update `tests/integration/test_init.py`

**Files:**
- Modify: `tests/integration/test_init.py:37-56` (`test_scaffold_repo_creates_every_expected_file`)

**Interfaces:**
- Consumes: Task 4's `init.py` changes.

- [ ] **Step 1: Update the assertions**

Replace:

```python
    assert (repo / "parco.yaml").is_file()
    assert (repo / "vocab.yaml").is_file()
    assert (repo / "translations.csv").is_file()
    assert (repo / "views.yaml").is_file()
    assert (repo / "identity.yaml").is_file()
    assert (repo / "profiles" / "academic-en.yaml").is_file()

    schemas = load_all_schemas(repo / "categories")
    assert len(schemas) == 19
    for name, schema in schemas.items():
        csv_path = repo / f"{name}.csv"
        assert csv_path.is_file()
        header = csv_path.read_text(encoding="utf-8").splitlines()[0]
        assert header.split(",") == schema.field_names()
```

with:

```python
    assert (repo / "parco.yaml").is_file()
    assert (repo / "vocab.yaml").is_file()
    assert (repo / "entries" / "translations.csv").is_file()
    assert (repo / "views.yaml").is_file()
    assert (repo / "identity.yaml").is_file()
    assert (repo / "profiles" / "academic-en.yaml").is_file()

    schemas = load_all_schemas(repo / "categories")
    assert len(schemas) == 19
    for name, schema in schemas.items():
        csv_path = repo / "entries" / f"{name}.csv"
        assert csv_path.is_file()
        header = csv_path.read_text(encoding="utf-8").splitlines()[0]
        assert header.split(",") == schema.field_names()
```

- [ ] **Step 2: Run the test file**

Run: `./venv/bin/python -m pytest tests/integration/test_init.py -q`
Expected: PASS (all tests) — every other test in this file asserts on `parco.yaml`/`vocab.yaml`/`profiles/`/identity content and needs no change.

- [ ] **Step 3: Commit**

```bash
git add tests/integration/test_init.py
git commit -m "Updated test_init.py for the entries/ layout"
```

---

### Task 12: Update `tests/unit/test_import_ccv.py`

**Files:**
- Modify: `tests/unit/test_import_ccv.py:680-714` (`_minimal_data_dir`), `:792-858` (dedup and write_import tests), `:861-887` (`_add_publications_category`), `:921-945` (missing-export-warning test), `:948-981` (distinct-ids test)

**Interfaces:**
- Consumes: Task 5's `import_ccv.py` changes.

- [ ] **Step 1: Update `_minimal_data_dir`**

Replace:

```python
    (tmp_path / "education.csv").write_text(
        "id,degree_type,degree_name_en,degree_name_fr,specialization_en,specialization_fr,"
        "organization,degree_status,start_date,end_date,thesis_title,advisor,note_en,note_fr\n",
        encoding="utf-8",
    )
```

(at line 705, inside `_minimal_data_dir`) with:

```python
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "education.csv").write_text(
        "id,degree_type,degree_name_en,degree_name_fr,specialization_en,specialization_fr,"
        "organization,degree_status,start_date,end_date,thesis_title,advisor,note_en,note_fr\n",
        encoding="utf-8",
    )
```

- [ ] **Step 2: Update `test_plan_import_flags_dedup_duplicate_but_still_writes_it` (lines 799-804)**

Replace:

```python
        (data_dir / "education.csv").write_text(
            "id,degree_type,degree_name_en,degree_name_fr,specialization_en,specialization_fr,"
            "organization,degree_status,start_date,end_date,thesis_title,advisor,note_en,note_fr\n"
            "exist1,doctorate,,,,,Test University,completed,2018-09,,,,,\n",
            encoding="utf-8",
        )
```

with:

```python
        (data_dir / "entries" / "education.csv").write_text(
            "id,degree_type,degree_name_en,degree_name_fr,specialization_en,specialization_fr,"
            "organization,degree_status,start_date,end_date,thesis_title,advisor,note_en,note_fr\n"
            "exist1,doctorate,,,,,Test University,completed,2018-09,,,,,\n",
            encoding="utf-8",
        )
```

(`entries/` already exists from `_minimal_data_dir`, called immediately before this line — no additional `mkdir` needed.)

- [ ] **Step 3: Update `test_write_import_writes_rows_and_never_commits` (lines 853-858)**

Replace:

```python
        assert touched == ["education.csv"]
        content = (data_dir / "education.csv").read_text(encoding="utf-8")
        assert "doctorate" in content

        status = subprocess.run(["git", "status", "--porcelain"], cwd=data_dir, check=True, capture_output=True, text=True)
        assert "education.csv" in status.stdout  # uncommitted
```

with:

```python
        assert touched == ["entries/education.csv"]
        content = (data_dir / "entries" / "education.csv").read_text(encoding="utf-8")
        assert "doctorate" in content

        status = subprocess.run(["git", "status", "--porcelain"], cwd=data_dir, check=True, capture_output=True, text=True)
        assert "entries/education.csv" in status.stdout  # uncommitted
```

- [ ] **Step 4: Update `_add_publications_category`**

Replace:

```python
    (data_dir / "publications.csv").write_text(
        "id,weight,citekey,status,refereed,invited,featured,note_en,note_fr\n",
        encoding="utf-8",
    )
```

with:

```python
    (data_dir / "entries" / "publications.csv").write_text(
        "id,weight,citekey,status,refereed,invited,featured,note_en,note_fr\n",
        encoding="utf-8",
    )
```

(`entries/` already exists — every caller of `_add_publications_category` calls `_minimal_data_dir` first. `reference_dir = data_dir / "reference"` and everything below it in this function is unrelated to this migration and stays unchanged.)

- [ ] **Step 5: Update `test_plan_import_warns_once_when_citation_export_file_is_missing` (line 935)**

Replace:

```python
        (data_dir / "publications.csv").write_text("id,citekey\n", encoding="utf-8")
```

with:

```python
        (data_dir / "entries" / "publications.csv").write_text("id,citekey\n", encoding="utf-8")
```

- [ ] **Step 6: Update `test_write_import_generates_distinct_ids_for_multiple_new_rows_same_category`**

Find the line reading back the written rows near the end of this test (currently `rows = (data_dir / "education.csv").read_text(encoding="utf-8").splitlines()[1:]`) and change it to:

```python
        rows = (data_dir / "entries" / "education.csv").read_text(encoding="utf-8").splitlines()[1:]
```

- [ ] **Step 7: Run the test file**

Run: `./venv/bin/python -m pytest tests/unit/test_import_ccv.py -q`
Expected: PASS (all tests)

- [ ] **Step 8: Commit**

```bash
git add tests/unit/test_import_ccv.py
git commit -m "Updated test_import_ccv.py for the entries/ layout"
```

---

### Task 13: Update `tests/integration/test_cli_lint.py`

**Files:**
- Modify: `tests/integration/test_cli_lint.py` (`_setup_data_repo` at lines 8-21; every test function's `widgets.csv`/`translations.csv` references)

**Interfaces:**
- Consumes: Task 7's `cli/main.py` changes (the `lint`/`lint --fix-interactive` commands now read/write under `entries/`).

- [ ] **Step 1: Update `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\nwidgets,section,Widgets,Widgets\n")
    return tmp_path
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\nwidgets,section,Widgets,Widgets\n")
    return tmp_path
```

- [ ] **Step 2: Update every `(repo / "widgets.csv")` reference**

Every remaining reference to `(repo / "widgets.csv")` in this file (currently at lines 26, 37, 58, 70, 89-91, 111, 119, 134-136, 147, 153, 161, 167-169, 176-178) becomes `(repo / "entries" / "widgets.csv")`. `entries/` already exists from `_setup_data_repo`'s Step 1 change, so no test function needs an additional `mkdir`.

Worked example — `test_lint_command_reports_no_issues_with_exit_code_zero`:

Replace:

```python
def test_lint_command_reports_no_issues_with_exit_code_zero(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n")
```

with:

```python
def test_lint_command_reports_no_issues_with_exit_code_zero(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n")
```

Apply the identical `(repo / "widgets.csv")` → `(repo / "entries" / "widgets.csv")` substitution at every other listed line, including the two multi-line `.write_text(` calls (lines 89-91 and 134-136 — only the path expression on the first line changes, the CSV content on subsequent lines is untouched) and the two `translations` variable reads inside `test_fix_interactive_adds_a_translation_for_a_glossary_warning` (line 144, `(repo / "translations.csv")` → `(repo / "entries" / "translations.csv")`).

- [ ] **Step 3: Run the test file**

Run: `./venv/bin/python -m pytest tests/integration/test_cli_lint.py -q`
Expected: PASS (all 10 tests)

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_cli_lint.py
git commit -m "Updated test_cli_lint.py for the entries/ layout"
```

---

### Task 14: Update `tests/integration/test_cli_add.py`, `test_cli_edit.py`, `test_cli_delete.py`

**Files:**
- Modify: `tests/integration/test_cli_add.py` (`_setup_data_repo` + lines 38, 53, 58, 68, 84)
- Modify: `tests/integration/test_cli_edit.py` (`_setup_data_repo` + widget-csv references)
- Modify: `tests/integration/test_cli_delete.py` (`_setup_data_repo` + widget-csv references)

**Interfaces:**
- Consumes: Task 7's `cli/main.py` changes (`add`/`edit`/`delete` commands).

All three files share the identical `_setup_data_repo` shape. Apply the same transformation to each.

- [ ] **Step 1: Update `test_cli_add.py`'s `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
dedup:
  - when: [{exact: title_en}]
    as: duplicate
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    return tmp_path
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
dedup:
  - when: [{exact: title_en}]
    as: duplicate
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    return tmp_path
```

- [ ] **Step 2: Update `test_cli_add.py`'s remaining CSV references**

`entries/` now always exists after `_setup_data_repo` runs. Every remaining `(repo / "widgets.csv")` in this file (lines 38, 53, 58, 68, 84) becomes `(repo / "entries" / "widgets.csv")`. Line 58 (`test_add_warns_on_duplicate_and_can_proceed_anyway`) pre-writes the CSV directly — since `entries/` already exists, no additional `mkdir` is needed there either:

```python
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nabc123,A Widget,draft\n", encoding="utf-8")
```

- [ ] **Step 3: Update `test_cli_edit.py`'s `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,draft\n",
        encoding="utf-8",
    )
    return tmp_path
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,draft\n",
        encoding="utf-8",
    )
    return tmp_path
```

- [ ] **Step 4: Update `test_cli_edit.py`'s remaining CSV references**

Every remaining `(repo / "widgets.csv")` read in this file becomes `(repo / "entries" / "widgets.csv")` (the two `content = (repo / "widgets.csv").read_text(...)` lines inside `test_edit_finds_by_search_and_updates` and `test_edit_prefills_wizard_with_existing_values`).

- [ ] **Step 5: Update `test_cli_delete.py`'s `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
""")
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "widgets.csv").write_text(
        "id,title_en\nabc123,First Widget\ndef456,Second Widget\n", encoding="utf-8"
    )
    return tmp_path
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
""")
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en\nabc123,First Widget\ndef456,Second Widget\n", encoding="utf-8"
    )
    return tmp_path
```

- [ ] **Step 6: Update `test_cli_delete.py`'s remaining CSV references**

The two `content = (repo / "widgets.csv").read_text(...)` lines (inside `test_delete_confirms_and_removes_the_row` and `test_delete_aborts_when_confirm_declined`) become `content = (repo / "entries" / "widgets.csv").read_text(...)`.

- [ ] **Step 7: Run all three files**

Run: `./venv/bin/python -m pytest tests/integration/test_cli_add.py tests/integration/test_cli_edit.py tests/integration/test_cli_delete.py -q`
Expected: PASS (all tests)

- [ ] **Step 8: Commit**

```bash
git add tests/integration/test_cli_add.py tests/integration/test_cli_edit.py tests/integration/test_cli_delete.py
git commit -m "Updated test_cli_add/edit/delete.py for the entries/ layout"
```

---

### Task 15: Update `tests/integration/test_cli_list.py`

**Files:**
- Modify: `tests/integration/test_cli_list.py` — four fixture helpers: `_setup_data_repo` (lines 8-25), `_setup_ordering_repo` (lines 106-128), `_setup_publications_repo` (lines 191-227), `_setup_date_filter_repo` (lines 348-374); plus scattered inline reads

**Interfaces:**
- Consumes: Task 7's `cli/main.py` changes (`list` command).

- [ ] **Step 1: Update `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,published\n",
        encoding="utf-8",
    )
    return tmp_path
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
""")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,published\n",
        encoding="utf-8",
    )
    return tmp_path
```

Then update its three direct consumers: `test_list_reports_no_entries_for_empty_category`'s `(repo / "widgets.csv").unlink()` → `(repo / "entries" / "widgets.csv").unlink()`, and `test_list_is_read_only_and_does_not_write_or_commit`'s two `(repo / "widgets.csv").read_bytes()` → `(repo / "entries" / "widgets.csv").read_bytes()`.

- [ ] **Step 2: Update `_setup_ordering_repo`**

Replace:

```python
def _setup_ordering_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "presentations.yaml").write_text("""
name: presentations
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: event_date, type: date, precision: year}
  - {name: weight, type: int}
""")
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "presentations.csv").write_text(
        "id,title_en,event_date,weight\n"
        "a1,Middle Talk,2022,5\n"
        "b2,Oldest Talk,2019,\n"
        "c3,Newest Talk,2024,\n"
        "d4,No Date Talk,,10\n",
        encoding="utf-8",
    )
    return tmp_path
```

with:

```python
def _setup_ordering_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "presentations.yaml").write_text("""
name: presentations
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: event_date, type: date, precision: year}
  - {name: weight, type: int}
""")
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "presentations.csv").write_text(
        "id,title_en,event_date,weight\n"
        "a1,Middle Talk,2022,5\n"
        "b2,Oldest Talk,2019,\n"
        "c3,Newest Talk,2024,\n"
        "d4,No Date Talk,,10\n",
        encoding="utf-8",
    )
    return tmp_path
```

- [ ] **Step 3: Update `_setup_publications_repo`**

Replace:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "widgets.csv").write_text("id,title_en\nw1,A Widget\n", encoding="utf-8")
    (tmp_path / "publications.csv").write_text(
        "id,citekey\np1,doe2024widgets\np2,nonexistent-key\n", encoding="utf-8"
    )
    (tmp_path / "reference").mkdir()
```

with:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "widgets.csv").write_text("id,title_en\nw1,A Widget\n", encoding="utf-8")
    (tmp_path / "entries" / "publications.csv").write_text(
        "id,citekey\np1,doe2024widgets\np2,nonexistent-key\n", encoding="utf-8"
    )
    (tmp_path / "reference").mkdir()
```

(`reference/library.json` and everything after stays unchanged — `reference/` is not part of this migration.) Then update the two tests that append to `publications.csv` directly (`test_list_format_citation_handles_duplicate_citekeys_without_crashing`, `test_list_format_citation_blank_citekey_does_not_print_the_word_none`): both `open(repo / "publications.csv", "a", ...)` become `open(repo / "entries" / "publications.csv", "a", ...)`.

- [ ] **Step 4: Update `_setup_date_filter_repo`**

Replace:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "presentations.csv").write_text(
        "id,title_en,date\n"
        "a1,Middle Talk,2022\n"
        "b2,Oldest Talk,2019\n"
        "c3,Newest Talk,2024\n",
        encoding="utf-8",
    )
    return tmp_path
```

with:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "presentations.csv").write_text(
        "id,title_en,date\n"
        "a1,Middle Talk,2022\n"
        "b2,Oldest Talk,2019\n"
        "c3,Newest Talk,2024\n",
        encoding="utf-8",
    )
    return tmp_path
```

- [ ] **Step 5: Run the test file**

Run: `./venv/bin/python -m pytest tests/integration/test_cli_list.py -q`
Expected: PASS (all tests)

- [ ] **Step 6: Commit**

```bash
git add tests/integration/test_cli_list.py
git commit -m "Updated test_cli_list.py for the entries/ layout"
```

---

### Task 16: Update `tests/integration/test_cli_build.py`, `test_cli_stats.py`, `test_cli_commit.py`, `test_cli_query.py`

**Files:**
- Modify: `tests/integration/test_cli_build.py` (`_setup_data_repo` + `grants.csv` references at lines 61, 82, 96, 115, 139)
- Modify: `tests/integration/test_cli_stats.py` (`_setup_data_repo` + inline second setup at lines 154-168)
- Modify: `tests/integration/test_cli_commit.py` (`_setup_data_repo`)
- Modify: `tests/integration/test_cli_query.py` (`_setup_data_repo`)

**Interfaces:**
- Consumes: Task 7's `cli/main.py` changes and Task 1's `data.py` changes (`build`/`stats`/`commit`/`query` commands).

- [ ] **Step 1: Update `test_cli_build.py`'s `_setup_data_repo`**

Replace:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "translations.csv").write_text(
        "id,category,en,fr\ngrants,section,Grants,Subventions\n"
    )
```

with:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text(
        "id,category,en,fr\ngrants,section,Grants,Subventions\n"
    )
```

Then update every `(repo / "grants.csv")` occurrence in the file (lines 61, 82, 96, 115, 139) to `(repo / "entries" / "grants.csv")` — `entries/` already exists after `_setup_data_repo`, so no additional `mkdir` needed at any of these sites.

- [ ] **Step 2: Update `test_cli_stats.py`'s `_setup_data_repo`**

Replace:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "widgets.csv").write_text(
        "id,title_en,status,start_date\n"
        "p1,First,published,2020\n"
        "p2,Second,published,2020\n"
        "p3,Third,under-review,2024\n",
        encoding="utf-8",
    )
    return tmp_path
```

with:

```python
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status,start_date\n"
        "p1,First,published,2020\n"
        "p2,Second,published,2020\n"
        "p3,Third,under-review,2024\n",
        encoding="utf-8",
    )
    return tmp_path
```

- [ ] **Step 3: Update `test_cli_stats.py`'s inline second setup (lines 154-168)**

Replace:

```python
    (repo / "vocab.yaml").write_text("{}\n")
    (repo / "translations.csv").write_text("id,category,en,fr\n")
    (repo / "publications.csv").write_text("id,citekey\np1,doe2024\n", encoding="utf-8")
```

with:

```python
    (repo / "vocab.yaml").write_text("{}\n")
    (repo / "entries").mkdir()
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (repo / "entries" / "publications.csv").write_text("id,citekey\np1,doe2024\n", encoding="utf-8")
```

- [ ] **Step 4: Update `test_cli_commit.py`'s `_setup_data_repo`**

Replace:

```python
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,published\n",
        encoding="utf-8",
    )
    return tmp_path
```

with:

```python
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,published\n",
        encoding="utf-8",
    )
    return tmp_path
```

Then update the two tests that overwrite `widgets.csv` after `_init_git_repo` (`test_commit_stages_and_commits_pending_changes`, `test_commit_accepts_custom_message`): both `(repo / "widgets.csv").write_text(...)` become `(repo / "entries" / "widgets.csv").write_text(...)`. The `assert "widgets.csv" in log.stdout` assertion needs no change — `commit_pending` derives its message from `git status --porcelain`'s own reported paths (already `entries/widgets.csv` once the file moves), and `"widgets.csv"` remains a true substring of `"entries/widgets.csv"`.

- [ ] **Step 5: Update `test_cli_query.py`'s `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "widgets.csv").write_text(
        "id,title_en,status\nw1,First,draft\nw2,Second,published\n", encoding="utf-8"
    )
    return tmp_path
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nw1,First,draft\nw2,Second,published\n", encoding="utf-8"
    )
    return tmp_path
```

- [ ] **Step 6: Run all four files**

Run: `./venv/bin/python -m pytest tests/integration/test_cli_build.py tests/integration/test_cli_stats.py tests/integration/test_cli_commit.py tests/integration/test_cli_query.py -q`
Expected: PASS (all tests)

- [ ] **Step 7: Commit**

```bash
git add tests/integration/test_cli_build.py tests/integration/test_cli_stats.py tests/integration/test_cli_commit.py tests/integration/test_cli_query.py
git commit -m "Updated test_cli_build/stats/commit/query.py for the entries/ layout"
```

---

### Task 17: Update `tests/integration/test_cli_translation.py`

**Files:**
- Modify: `tests/integration/test_cli_translation.py` — every `(repo / "translations.csv")` reference

**Interfaces:**
- Consumes: Task 7's `cli/main.py` changes (`translation add`/`edit`/`delete`/`list` commands).

`_setup_data_repo` here only writes `parco.yaml` (no `translations.csv`, no `entries/` dir) — `add_translation`'s own defensive `mkdir` (from Task 2, reused by `write_all_rows`) creates `entries/` on first write, so tests that only call `translation add` need no fixture change beyond relocating their *read-back* assertions. Tests that pre-write `translations.csv` by hand (to simulate an existing entry before calling `edit`/`delete`) need an explicit `mkdir` first, since their `.write_text()` runs before any code under test has a chance to create the directory.

- [ ] **Step 1: Update the read-back-only tests**

`test_translation_add_creates_translations_csv_and_commits` and `test_translation_add_prompts_for_missing_en_fr` each end with `content = (repo / "translations.csv").read_text(encoding="utf-8")` — change both to `(repo / "entries" / "translations.csv").read_text(encoding="utf-8")`. No `mkdir` needed (created by `add_translation` itself).

- [ ] **Step 2: Update the pre-write-then-act tests**

`test_translation_edit_updates_an_existing_pair` (pre-writes at line 44), `test_translation_edit_prompts_for_missing_en_fr_using_current_as_default` (line 56, then reads back at line 65), `test_translation_delete_confirms_and_removes` (line 81, then reads back at line 93), `test_translation_delete_aborts_when_confirm_declined` (line 100, reads bytes before/after at lines 102 and 108), and `test_translation_list_*` tests that pre-write at line 124/139: every one of these currently does

```python
    (repo / "translations.csv").write_text("id,category,en,fr\nmontreal,location,Montreal,Montréal\n", encoding="utf-8")
```

(exact row content varies by test — keep each test's own row content unchanged, only the path changes). Replace each with:

```python
    (repo / "entries").mkdir()
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\nmontreal,location,Montreal,Montréal\n", encoding="utf-8")
```

and change every subsequent `(repo / "translations.csv")` read in the same test (`.read_text()`, `.read_bytes()`) to `(repo / "entries" / "translations.csv")`.

- [ ] **Step 3: Run the test file**

Run: `./venv/bin/python -m pytest tests/integration/test_cli_translation.py -q`
Expected: PASS (all tests)

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_cli_translation.py
git commit -m "Updated test_cli_translation.py for the entries/ layout"
```

---

### Task 18: Update `tests/unit/test_build.py`

**Files:**
- Modify: `tests/unit/test_build.py:7-48` (`_setup_data_repo`); lines 93, 111, 137, 159, 188, 210, 237, 255, 351, 372, 404, 409, 445 (category CSV and overriding `translations.csv` writes)

**Interfaces:**
- Consumes: Task 1's `data.py` change (`query_category_rows` now reads `entries/<category>.csv`) and Task 6's `build.py` change (`load_translations` now reads `entries/translations.csv`).

- [ ] **Step 1: Update `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text("""
name: grants
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: funder, required: true}
  - {name: role, required: true}
  - {name: start_date, type: date, precision: month, required: true}
  - {name: end_date, type: date, precision: month}
  - {name: amount}
  - {name: currency}
  - {name: co_investigators}
""")
    (tmp_path / "categories" / "publications.yaml").write_text("""
name: publications
handler: publications
options:
  json: reference/library.json
fields:
  - {name: id, generated: true}
  - {name: citekey, required: true}
""")
    (tmp_path / "translations.csv").write_text(
        "id,category,en,fr\n"
        "grants,section,Grants,Subventions\n"
        "publications,section,Publications,Publications\n"
    )
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text("""
name: grants
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: funder, required: true}
  - {name: role, required: true}
  - {name: start_date, type: date, precision: month, required: true}
  - {name: end_date, type: date, precision: month}
  - {name: amount}
  - {name: currency}
  - {name: co_investigators}
""")
    (tmp_path / "categories" / "publications.yaml").write_text("""
name: publications
handler: publications
options:
  json: reference/library.json
fields:
  - {name: id, generated: true}
  - {name: citekey, required: true}
""")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text(
        "id,category,en,fr\n"
        "grants,section,Grants,Subventions\n"
        "publications,section,Publications,Publications\n"
    )
```

- [ ] **Step 2: Update every `(repo / "grants.csv")` and `(repo / "publications.csv")` write**

`entries/` now always exists after `_setup_data_repo` runs, so no additional `mkdir` is needed at any of these sites — only the path itself changes. Worked example (line 93):

Replace:

```python
    (repo / "grants.csv").write_text(
```

with:

```python
    (repo / "entries" / "grants.csv").write_text(
```

Apply the identical substitution at lines 111, 137, 159, 237, 255, 351, 372 (all `(repo / "grants.csv").write_text(`) and lines 188, 210 (`(repo / "publications.csv").write_text(`).

- [ ] **Step 3: Update the two glossary-resolution tests' overriding `translations.csv` and `exhibitions.csv` writes**

In `test_build_resolves_a_glossary_backed_field_through_translations`, replace:

```python
    (repo / "translations.csv").write_text(
        "id,category,en,fr\n"
        "exhibitions,section,Exhibitions,Expositions\n"
        "montreal,location,\"Montreal, Canada\",\"Montréal, Canada\"\n"
    )
    (repo / "exhibitions.csv").write_text("id,title_en,location\ne1,A Show,montreal\n")
```

with:

```python
    (repo / "entries" / "translations.csv").write_text(
        "id,category,en,fr\n"
        "exhibitions,section,Exhibitions,Expositions\n"
        "montreal,location,\"Montreal, Canada\",\"Montréal, Canada\"\n"
    )
    (repo / "entries" / "exhibitions.csv").write_text("id,title_en,location\ne1,A Show,montreal\n")
```

In `test_build_leaves_a_glossary_value_literal_when_unmatched`, replace:

```python
    (repo / "exhibitions.csv").write_text("id,title_en,location\ne1,A Show,Reykjavik Iceland\n")
```

with:

```python
    (repo / "entries" / "exhibitions.csv").write_text("id,title_en,location\ne1,A Show,Reykjavik Iceland\n")
```

- [ ] **Step 4: Run the test file**

Run: `./venv/bin/python -m pytest tests/unit/test_build.py -q`
Expected: PASS (all tests)

- [ ] **Step 5: Commit**

```bash
git add tests/unit/test_build.py
git commit -m "Updated test_build.py for the entries/ layout"
```

---

### Task 19: Update `tests/integration/test_cli_import.py`

**Files:**
- Modify: `tests/integration/test_cli_import.py:45-60` (`_setup_data_repo`); lines 89, 92 (`education.csv` read-back and git-status assertion)

**Interfaces:**
- Consumes: Task 5's `import_ccv.py` change and Task 7's `cli/main.py` change (`import ccv` command).

- [ ] **Step 1: Update `_setup_data_repo`**

Replace:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("currency:\n  default: CAD\n  report: CAD\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "education.yaml").write_text(_EDUCATION_SCHEMA, encoding="utf-8")
    (tmp_path / "education.csv").write_text(
        "id,degree_type,degree_name_en,degree_name_fr,specialization_en,specialization_fr,"
        "organization,degree_status,start_date,end_date,thesis_title,advisor,note_en,note_fr\n",
        encoding="utf-8",
    )
    (tmp_path / "identity.yaml").write_text("name:\n  first: Jane\n  last: Doe\n", encoding="utf-8")
```

with:

```python
def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("currency:\n  default: CAD\n  report: CAD\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "education.yaml").write_text(_EDUCATION_SCHEMA, encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "education.csv").write_text(
        "id,degree_type,degree_name_en,degree_name_fr,specialization_en,specialization_fr,"
        "organization,degree_status,start_date,end_date,thesis_title,advisor,note_en,note_fr\n",
        encoding="utf-8",
    )
    (tmp_path / "identity.yaml").write_text("name:\n  first: Jane\n  last: Doe\n", encoding="utf-8")
```

Note this fixture also creates a real git repo via `subprocess.run(["git", "init"], ...)` immediately below — unchanged, since it commits whatever is on disk at that point (now including `entries/education.csv` instead of a root-level one).

- [ ] **Step 2: Update `test_import_ccv_confirm_writes_uncommitted`**

Replace:

```python
    content = (repo / "education.csv").read_text(encoding="utf-8")
    assert "doctorate" in content
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True)
    assert "education.csv" in status.stdout
```

with:

```python
    content = (repo / "entries" / "education.csv").read_text(encoding="utf-8")
    assert "doctorate" in content
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True)
    assert "entries/education.csv" in status.stdout
```

- [ ] **Step 3: Check the remaining tests in this file for any other `education.csv` reference**

Run: `grep -n "education.csv" tests/integration/test_cli_import.py`
Expected: only the two lines just changed in Step 2 reference it directly; every other test in this file (`test_import_ccv_dry_run_writes_nothing`, `test_import_ccv_decline_writes_nothing`, and any further down) only asserts on `git status --porcelain` being empty or on CLI stdout text, neither of which names the file path — no further changes needed. If this grep finds additional matches beyond Step 2's two lines, apply the same `"education.csv"` → `"entries/education.csv"` treatment to each.

- [ ] **Step 4: Run the test file**

Run: `./venv/bin/python -m pytest tests/integration/test_cli_import.py -q`
Expected: PASS (all tests)

- [ ] **Step 5: Commit**

```bash
git add tests/integration/test_cli_import.py
git commit -m "Updated test_cli_import.py for the entries/ layout"
```

---

### Task 20: Full suite, manual smoke test, and a note on untouched files

**Files:** none modified — verification only.

- [ ] **Step 1: Run the complete test suite**

Run: `./venv/bin/python -m pytest tests/ -q`
Expected: `414 passed` (same count as the pre-migration baseline — this migration relocates files, it doesn't add or remove test cases).

- [ ] **Step 2: Confirm the following files were correctly left untouched, and why**

- `tests/unit/test_commit.py` and `tests/unit/test_entries.py` lines 136-229: test `commit_pending`/`git_commit`/`is_file_dirty` directly against their own self-contained root-level CSV example — generic git mechanics, agnostic to the `entries/` convention.
- `tests/unit/test_schema.py`'s synthetic `widgets.yaml` fixture and `tests/unit/test_lint.py`'s synthetic `widgets`-schema fixtures (already confirmed synthetic and self-contained in earlier work this session) — untouched by this migration; `test_cli_lint.py`'s real `_setup_data_repo` fixture (Task 13) and `test_build.py`'s real category-CSV fixtures (Task 18) needed updating instead, since those two actually exercise the real `entries/`-reading code paths.
- `tests/unit/test_starter_categories.py` — reads `_STARTER_DIR / "translations.csv"`, the bundled SOURCE file inside `parcours/starter_config/`, never the scaffolded data repo. This file does not move.
- `parcours/starter_config/` itself — its own internal layout is unaffected; only `core/init.py`'s scaffold *destination* changed (Task 4).

- [ ] **Step 3: Manual smoke test — scaffold a fresh repo and exercise the main commands**

```bash
rm -rf /tmp/entries-migration-smoke
mkdir /tmp/entries-migration-smoke
cd /tmp/entries-migration-smoke
/home/tats/Documents/workspace/parcours/venv/bin/python -m parcours.cli.main init . <<'EOF'
Jane
Doe

1
Associate Professor
jane@example.edu


CAD

y
EOF
ls entries/ | head -5
test -f entries/translations.csv && echo "translations.csv present"
test -f entries/publications.csv && echo "publications.csv present"
```

Expected: `entries/` contains 19 category CSVs plus `translations.csv`; both echoed confirmations print.

- [ ] **Step 4: Exercise `add`, `lint`, and `query` against the freshly scaffolded repo**

```bash
cd /tmp/entries-migration-smoke
/home/tats/Documents/workspace/parcours/venv/bin/python -m parcours.cli.main add software <<'EOF'
A Test Tool

y
EOF
/home/tats/Documents/workspace/parcours/venv/bin/python -m parcours.cli.main lint
/home/tats/Documents/workspace/parcours/venv/bin/python -m parcours.cli.main query "SELECT title FROM software"
git -C /tmp/entries-migration-smoke log --oneline
```

Expected: `add` reports a written row and auto-commits; `lint` runs cleanly (or reports only pre-existing, unrelated issues); `query`'s result includes "A Test Tool" — confirming `parco query`'s `entries/*.csv` glob (Task 1, Step 3) picks up the new file; `git log` shows the `init` commit followed by an `Added software entry ...` commit.

- [ ] **Step 5: Report completion**

No commit for this task (verification only). Report the final test count and smoke-test outcome back to the user.
