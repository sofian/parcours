# Organization Lookups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a category derive a column from another category's row by key (e.g. `grants.funder_type` from `organizations.type`), and ship an `organizations` starter category.

**Architecture:** A schema-level `lookups:` list is parsed into `Lookup` objects. A small core module builds `{key: value}` indexes from the target CSV. The base handler exposes each lookup as a derived field (like `amount_cad`), so `stats`/`list`/`--filter`/`parco schema` pick it up through existing derived-field plumbing; `run_select_query` adds a `LEFT JOIN` per lookup; lint checks configuration and unmatched keys.

**Tech Stack:** Python ≥3.11, DuckDB, PyYAML (SafeLoader), Typer, pytest.

**Spec:** `docs/superpowers/specs/2026-11-20-organization-lookups-design.md`

## Global Constraints

- Core never prints, prompts or exits; it returns values or raises typed exceptions.
- Lookup target key field is always named `key`; matching is exact on `.strip()`-ed values.
- A lookup `name` must not equal any field name of its own schema.
- Starter `organization_type`: `[university, research-council, arts-council, government, foundation, cultural-organization, company, other]`.
- No real CV data in tests, fixtures, SPECS or starter files.
- Commit messages: short, past tense, capitalized, one line, no Co-Authored-By.

## Review Focus

- Target CSV missing or empty → lookup values blank everywhere, no crash (Task 2, Task 3 tests).
- A `match` value with surrounding spaces (`" FRQSC "`) still matches (Task 2 test).
- Two organizations rows with the same key → first row wins in Python and SQL alike, and lint's dedup flags the duplicate (Task 3 test asserts SQL and handler agree).
- A category with both an amount (money view) and a lookup → both derived columns present in `query` (Task 3 test).
- `stats --by funder_type` groups rows with no match under the blank group, as with any blank field (Task 5 integration test).

---

### Task 1: Parse `lookups:` in schemas

**Files:**
- Modify: `parcours/core/schema.py`
- Test: `tests/unit/test_schema.py`

**Interfaces:**
- Produces: `@dataclass Lookup(name: str, table: str, match: str, field: str)`; `CategorySchema.lookups: list[Lookup]` (default empty).

- [ ] **Step 1: Write the failing tests**

```python
def test_schema_reads_lookups(tmp_path):
    path = tmp_path / "grants.yaml"
    path.write_text("name: grants\nfields:\n  - {name: id}\n  - {name: funder}\n"
                    "lookups:\n  - {name: funder_type, table: organizations, match: funder, field: type}\n")
    schema = load_category_schema(path)
    assert schema.lookups == [Lookup("funder_type", "organizations", "funder", "type")]

def test_schema_rejects_a_lookup_named_like_a_field(tmp_path):
    # lookups: [{name: funder, ...}] alongside a `funder` field
    with pytest.raises(SchemaError, match="funder"): ...

def test_schema_rejects_a_lookup_matching_an_unknown_field(tmp_path):
    # match: sponsor, no `sponsor` field
    with pytest.raises(SchemaError, match="sponsor"): ...
```

- [ ] **Step 2: Run** `venv/bin/pytest tests/unit/test_schema.py -v` — expect FAIL (`Lookup` not defined).
- [ ] **Step 3: Implement** `Lookup` and parsing in `load_category_schema`; raise `SchemaError` for a name collision or an unknown `match` field. A missing key in a lookup entry raises `SchemaError` naming the lookup.
- [ ] **Step 4: Run** the tests — expect PASS; run the full suite.
- [ ] **Step 5: Commit** — `git commit -m "Added lookups to category schemas"`

### Task 2: Lookup indexes in core

**Files:**
- Create: `parcours/core/lookups.py`
- Test: `tests/unit/test_lookups.py`

**Interfaces:**
- Consumes: `Lookup`, `load_category_rows(data_dir, name)`, `load_all_schemas`.
- Produces:
  - `lookup_index(data_dir: Path, lookup: Lookup) -> dict[str, str]` — `{key.strip(): row[field]}` over the target CSV, first row wins, blank keys skipped; `{}` when the CSV is missing.
  - `lookup_value(index: dict[str, str], row: dict, lookup: Lookup) -> str | None` — `None` for a blank `match` or no entry; blank target value → `None`.
  - `lookup_config_errors(schemas: dict[str, CategorySchema], schema: CategorySchema) -> list[tuple[str, str]]` — `(lookup name, message)` for an unknown `table`, a target with no `key` field, or a `field` not in the target's fields.

- [ ] **Step 1: Write the failing tests** — `test_index_maps_keys_to_the_target_field`, `test_index_skips_blank_keys_and_keeps_the_first_duplicate`, `test_index_is_empty_when_the_target_csv_is_missing`, `test_value_matches_a_stripped_key` (`" FRQSC "` → `"research-council"`), `test_value_is_none_for_blank_or_unknown_keys`, `test_config_errors_name_unknown_table_missing_key_and_unknown_field` (three schemas, three messages naming `organisations`, `key`, `kind` respectively).
- [ ] **Step 2: Run** `venv/bin/pytest tests/unit/test_lookups.py -v` — expect FAIL (module missing).
- [ ] **Step 3: Implement** the three functions.
- [ ] **Step 4: Run** — expect PASS.
- [ ] **Step 5: Commit** — `git commit -m "Added lookup indexes"`

### Task 3: Lookups as derived fields and in SQL

**Files:**
- Modify: `parcours/core/handlers/base.py` (`derived_fields`, `derive`, `derived_values`)
- Modify: `parcours/core/data.py` (`run_select_query` view creation)
- Test: `tests/unit/test_handler_generic.py`, `tests/unit/test_data.py`

**Interfaces:**
- Consumes: Task 2 functions.
- Produces: `handler.derived_fields()` includes each lookup `name` after the converted-amount field; `handler.derive(row)` includes `{name: value}` when found; `handler.derived_values(name)` returns the target field's vocab list (loaded from `context.data_dir / "vocab.yaml"`), `[]` if it has none. Indexes are built once per handler and cached.

- [ ] **Step 1: Write the failing tests**

```python
def test_handler_derives_a_lookup(tmp_path):
    repo = _lookup_repo(tmp_path)   # grants(funder) + organizations(key,type) + vocab organization_type
    handler = load_handler(grants_schema, HandlerContext(data_dir=repo))
    assert "funder_type" in handler.derived_fields()
    assert handler.derive({"funder": "FRQSC"})["funder_type"] == "research-council"
    assert "funder_type" not in handler.derive({"funder": "Nobody"})
    assert handler.derived_values("funder_type") == ["research-council", "arts-council"]

def test_query_exposes_lookup_columns(tmp_path):
    repo = _lookup_repo(tmp_path)
    _, rows = run_select_query(repo, "SELECT id, funder_type FROM grants ORDER BY id")
    assert [(r["id"], r["funder_type"]) for r in rows] == [("g1", "research-council"), ("g2", None)]

def test_query_lookup_works_alongside_converted_amounts(tmp_path):
    # grants also has amount/currency and parco.yaml currency; both amount_cad and funder_type selectable

def test_query_and_handler_agree_on_lookups_with_duplicate_keys(tmp_path):
    # two organizations rows with key FRQSC; SQL value == handler value (first row)

def test_query_lookup_is_null_when_the_target_csv_is_missing(tmp_path): ...
```

- [ ] **Step 2: Run** the new tests — expect FAIL.
- [ ] **Step 3: Implement** the handler methods, then in `run_select_query` wrap each category's view source (plain or `_converted_select`) as `SELECT src.*, l0."field" AS "name", ... FROM (<source>) src LEFT JOIN (<first row per trimmed key from target CSV>) l0 ON l0.k = trim(src."match")`. Use `row_number()` over file order (`read_csv_auto(..., ALL_VARCHAR=TRUE)` with a `row_number() OVER ()` column) to keep the first duplicate; a missing target CSV gives `NULL AS "name"`.
- [ ] **Step 4: Run** the full suite — expect PASS.
- [ ] **Step 5: Commit** — `git commit -m "Added lookups as derived fields and query columns"`

### Task 4: Lint lookups

**Files:**
- Modify: `parcours/core/lint.py`
- Test: `tests/unit/test_lint.py`

**Interfaces:**
- Consumes: `lookup_config_errors`, `lookup_index`.

- [ ] **Step 1: Write the failing tests** — `test_lint_warns_on_a_lookup_key_with_no_target_row` (severity `warning`, field `funder`, message contains `"no organizations row with key 'Nobody'"`); `test_lint_reports_a_misconfigured_lookup_as_an_error` (unknown table → one `error` issue with field `funder_type`, reported once per category, not per row); `test_lint_is_quiet_for_matched_and_blank_keys`.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** in `run_lint`: once per schema, config errors; if none, one index per lookup and a per-row warning check alongside the glossary check.
- [ ] **Step 4: Run** the full suite — expect PASS.
- [ ] **Step 5: Commit** — `git commit -m "Added lint checks for lookups"`

### Task 5: Starter `organizations` category, docs, end-to-end

**Files:**
- Create: `parcours/starter_config/categories/organizations.yaml`
- Modify: `parcours/starter_config/vocab.yaml` (add `organization_type`)
- Modify: `tests/unit/test_starter_categories.py` (expected set gains `organizations`; the section-row test excludes it like `skills`)
- Modify: `SPECS.md` (scope rule, `organizations` schema, `lookups:`), `CLAUDE.md` (category list/count, one bullet on lookups)
- Test: `tests/integration/test_cli_lookups.py`

**Interfaces:**
- Consumes: everything above.

Starter schema fields, in order: `id` (generated), `weight` (int), `key` (required), `type` (`vocab: organization_type`), `city` (`glossary: city`), `country` (`glossary: country`), `url`, `comment` (text). `dedup: [{when: [{exact: key}], as: duplicate}]`. `list_fields: [key, type, city, country]`. Comment on `key`: the value other categories store and the `organization` glossary id in `translations.csv`. No starter view and no section translation. The starter grants schema does **not** get a lookup (the data repo adds it).

- [ ] **Step 1: Write the failing tests** — starter: `test_organizations_are_keyed_and_typed` (key required, `type.vocab == "organization_type"`, vocab equals the Global Constraints list); integration with `CliRunner` on a temp repo whose grants schema declares the lookup: `stats grants --by funder_type` lists `research-council: 1` and a blank group for the unmatched row; `list grants --filter funder_type=research-council` shows only `g1`; `schema grants` lists `funder_type` as derived with its vocab values.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** starter files; update SPECS ("no foreign keys" → declared lookups by key allowed; FKs/IDs/renames/chains out of scope; `organizations` in Category schemas; `lookups:` under cross-cutting mechanisms) and CLAUDE.md.
- [ ] **Step 4: Run** the full suite and `venv/bin/parco lint` in a fresh `parco init` temp repo — expect PASS and no lint errors.
- [ ] **Step 5: Scan the diff for real data, then commit** — `git commit -m "Added organizations starter category and documented lookups"`

### Task 6: Data repo migration (manual, with the user)

Not a code task; run after Tasks 1–5 are committed. Check for `entries/.~lock.*#` first.

- [ ] Add the user's own `organization_type` list and copy `categories/organizations.yaml` (with that vocab) into the data repo; create `entries/organizations.csv`.
- [ ] Draft one row per grant funder with an acronym key and type (as agreed with the user); show the table to the user before writing.
- [ ] Switch `grants.funder` values to the keys; add/replace acronym-keyed `organization` rows in `entries/translations.csv` with the full EN/FR names.
- [ ] Add `lookups: [{name: funder_type, table: organizations, match: funder, field: type}]` to `categories/grants.yaml`.
- [ ] `parco lint` (no new errors), `parco stats grants --by funder_type --of amount_cad`; commit when the user asks.
