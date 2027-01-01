# Lighter Translations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `translations.csv` keeps only what needs translating: organizations carry their own names, and the tool knows the countries and the cities whose French and English names differ.

**Architecture:** A new `core/glossaries.py` answers every question about a `glossary:` value (how it reads in a language, whether it is known, what can be suggested), over three sources: the category that `provides:` it, `translations.csv`, and the tables shipped in `parcours/data/`. Rendering, lint, suggestions and the form call it instead of `TranslationsTable`. Entries can be written with new organizations and translations in one commit.

**Tech Stack:** Python ≥3.12, Typer, Textual, PyYAML, DuckDB, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-31-lighter-translations-design.md`

## Global Constraints

- `parcours/core/` never prints, prompts or exits, and never imports `textual`.
- No category is special-cased in code: `organizations` appears only in configuration.
- The tool never contacts GeoNames or ROR; only `tools/build_cities.py` does, run by hand.
- Lint warnings of this slice never block. Typed text is never replaced.
- Tests use invented data and no network. Never run a writing `parco` command inside `tests/fixtures/sample_repo/`.
- `starter_config/` and the sample repo's `categories/`, `vocab.yaml`, `views.yaml` stay identical.
- Files are opened with `encoding="utf-8"`; CSV output keeps `\n`.
- Commits: one short line, past tense, capitalized, no `Co-Authored-By`. Nothing is pushed, and the real data repo is not touched, without the maintainer's go-ahead.
- Run tests with `venv/bin/python -m pytest` (`.venv` lacks Textual).

## Review Focus

1. **An entry is cancelled, or refused, after a new organization was typed**: nothing may be written, in any file. Pinned in Tasks 6 and 7.
2. **`organizations.csv` or `translations.csv` has pending hand edits when the form saves**: they must not be swept into the entry's commit. Pinned in Task 6.
3. **A data repo whose `organizations` schema has no `provides:` yet**: CVs still build, with names as typed. Pinned in Task 3.
4. **The same city name in two countries, or no country**: London, Canada stays "London"; a city without a country is left as typed. Pinned in Task 3.
5. **Case differs between an entry and its organization row** (`sshrc` / `SSHRC`): name, `funder_type` and lint must agree. Pinned in Tasks 3 and 4.

---

### Task 1: `provides:` in schemas

**Files:**
- Modify: `parcours/core/schema.py`, `parcours/starter_config/categories/organizations.yaml`, its copy in `tests/fixtures/sample_repo/categories/`
- Test: `tests/unit/test_schema.py`, `tests/unit/test_starter_categories.py`

**Interfaces — produces:**
- `@dataclass Provides(glossary: str, name: str)`
- `CategorySchema.provides: Provides | None = None`

- [ ] **Step 1: Failing tests.** `provides: {glossary: organization, name: name}` loads as `Provides("organization", "name")`; absent gives `None`; `SchemaError` when `glossary` or `name` is missing, when `name_en` / `name_fr` are not both fields, and, from `load_all_schemas`, when two categories provide the same glossary. The starter `organizations` schema provides `organization` and has `name_en`, `name_fr` right after `weight`.
- [ ] **Step 2: Run them.** `venv/bin/python -m pytest tests/unit/test_schema.py tests/unit/test_starter_categories.py -q` — Expected: FAIL (`provides` unknown).
- [ ] **Step 3: Implement.** In the YAML, `name_en` help: "Its full name in English. Fill in one language only if the name is the same in both."; `name_fr` the same with "French". The `id` help becomes "The short value other categories use, e.g. SSHRC." `list_fields: [name, type, city, country]`.
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit** `Added provides to category schemas`.

### Task 2: City and country tables

**Files:**
- Create: `parcours/data/countries.csv`, `parcours/data/cities.csv`, `tools/build_cities.py`, `tools/city_corrections.csv`
- Modify: `pyproject.toml` (package data `data/*.csv`), `README.md` (credit)
- Test: `tests/unit/test_build_cities.py`, `tests/unit/test_shipped_tables.py`

**Interfaces — produces:**
- `countries.csv`: header `en,fr`; the 208 starter rows, in their order.
- `cities.csv`: header `city_en,city_fr,country`, sorted by country then city.
- `tools/build_cities.py OUTPUT [--cache DIR] [--min-organizations 3]` (argparse, `ArgumentDefaultsHelpFormatter`), built on pure functions: `choose_names(main: str, names: list[AltName]) -> tuple[str, str] | None`, `select(cities, organizations_per_city, minimum) -> set[str]`, `apply_corrections(rows, corrections) -> list[dict]`.

Rules the builder follows:
- Sources: GeoNames `cities500.zip`, `alternateNamesV2.zip`, `countryInfo.txt`; the latest ROR release on Zenodo (concept record 6347574).
- Feature codes `PPLX PPLH PPLQ PPLW PPLCH` are skipped. Names flagged colloquial or historic, or with an end date, are ignored. A preferred name wins, then the lowest id.
- The English name is the first one that is not also a French name; no French name, or an equal one, means no row.
- Kept: `PPLC`, the most populous city of each country, or at least 3 active ROR organizations by `geonames_id`.
- Country names go through the ISO code to `countries.csv`, with a small mapping in the script where GeoNames' name differs (`NL` → Netherlands). A country absent from `countries.csv` stops the script with its name.
- Corrections: `city_en,city_fr,country`; an existing pair (city_en, country) is replaced, a new one added, a blank `city_fr` removes it.

- [ ] **Step 1: Failing tests for the builder**, on a handful of invented lines per source: each rule above has one assertion, including "Quebec City"/"Québec" when English also lists "Québec", and a correction of each sort surviving a second run.
- [ ] **Step 2: Run them.** `venv/bin/python -m pytest tests/unit/test_build_cities.py -q` — Expected: FAIL (no module).
- [ ] **Step 3: Implement** the script; run the tests. Expected: PASS.
- [ ] **Step 4: Build and proofread.** Run it with the files already downloaded in the scratch folder as `--cache`. Read every row; put each fix in `city_corrections.csv`, never in `cities.csv`. Known ones: no row for Regina (Canada), San Jose (United States) or Weil am Rhein; add Mantua/Mantoue, Trier/Trèves, Dover/Douvres if missing. Rebuild.
- [ ] **Step 5: Tests on the shipped tables** (`test_shipped_tables.py`): no blank cell, no duplicate (city, country) ignoring case, no row whose two names are equal, every `country` in `countries.csv`; Montréal, Londres (United Kingdom only), La Haye, Québec, Varsovie, Sienne present; both files found through `importlib.resources`.
- [ ] **Step 6: Run them.** Expected: PASS. Build a wheel (`venv/bin/python -m pip wheel . --no-deps -w <scratch>`) and check both files are inside.
- [ ] **Step 7: Commit** in two: `Added the city table builder`, `Added city and country tables`.

### Task 3: `core/glossaries.py` and rendering

**Files:**
- Create: `parcours/core/glossaries.py`
- Modify: `parcours/core/build.py`, `parcours/core/text_format.py`
- Test: `tests/unit/test_glossaries.py`, `tests/unit/test_build.py`

**Interfaces:**
- Consumes: `CategorySchema.provides` (Task 1), the tables (Task 2).
- Produces:
  - `load_glossaries(data_dir: Path, schemas: dict[str, CategorySchema]) -> Glossaries`; a missing `translations.csv` raises `FileNotFoundError`, as `load_translations` does.
  - `Glossaries.translations: TranslationsTable`
  - `Glossaries.holds_names(glossary: str) -> bool`
  - `Glossaries.provider(glossary: str) -> str | None` (category name)
  - `Glossaries.is_known(glossary: str, value: str, country: str = "") -> bool`
  - `Glossaries.text(glossary: str, value: str, language: str, country: str = "") -> str`
  - `Glossaries.known_values(glossary: str) -> list[str]`
  - `Glossaries.resolve_row(schema: CategorySchema, row: dict, language: str) -> dict`

Order of sources for `text`: a provided glossary uses its category's rows only (asked language, else the other language, else the `id`); any other uses `translations.csv`, then the shipped table, then the value itself. `resolve_row` reads the country from the row's first field with `glossary: country`, before translating it.

- [ ] **Step 1: Failing tests.** Word found / not found. Organization: both names, one name, no name, no row, other case. `translations.csv` row ignored for a provided glossary. City: exception first; English or French typed; London in Canada, in United Kingdom, with no country; country typed in French. Country in both languages. A schema without `provides:`: value as typed, `holds_names("organization")` false. `known_values("country")` gives the English names.
- [ ] **Step 2: Run them.** `venv/bin/python -m pytest tests/unit/test_glossaries.py -q` — Expected: FAIL (no module).
- [ ] **Step 3: Implement**, matching with `casefold()` on stripped values and reading the shipped tables once (`functools.cache`).
- [ ] **Step 4: Use it.** `_resolve_glossary_fields` goes; `prepare_view_rows(schema, handler, rows, glossaries, language)` takes `Glossaries` and calls `resolve_row`; labels and section titles use `glossaries.translations`. Update its callers in `build.py`, `text_format.py`. Add one build test: a French CV showing an organization's French name, "Londres" and "Royaume-Uni" with an empty glossary in `translations.csv`.
- [ ] **Step 5: Run** the three test files, then the whole suite. Expected: PASS.
- [ ] **Step 6: Commit** `Read names from organizations and shipped tables`.

### Task 4: Lookups, suggestions and lint

**Files:**
- Modify: `parcours/core/lookups.py`, `parcours/core/data.py` (the SQL join), `parcours/core/suggest.py`, `parcours/core/lint.py`
- Test: `tests/unit/test_lookups.py`, `test_suggest.py`, `test_lint.py`

**Interfaces:**
- Consumes: `Glossaries` (Task 3).
- Produces: `suggest.alike(values: list[str]) -> list[tuple[str, str]]`; `LintIssue.kind == "untranslated"` for a word with no translation.

- [ ] **Step 1: Failing tests.**
  - Lookups: a grant with funder `sshrc` gets the `SSHRC` row's type in `lookup_value`, in a query, and in `references`.
  - Suggestions: a `glossary: organization` field offers used values, then organization ids; `glossary: country` offers the shipped countries.
  - `alike`: "Media Center" / "Media Centre", "Perte" / "perte", and "École" / "Ecole" are pairs; "ISEA 2020" / "ISEA 2021", "TENT Gallery" / "TTC Gallery" and "Orono" / "Toronto" are not.
  - Lint: unknown organization or city gives nothing; unknown country and untranslated word warn; a pair warns once, on the first entry holding the less used value, and names the other; a pair whose two values each have their own row does not; a `translations.csv` row of a provided glossary warns and names the category; with a category filter, only pairs with a value used there.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `alike` compares folded text with `difflib` at `_ALIKE = 0.9`, using `quick_ratio` first, and skips pairs that differ only by digits. `KnownValues` uses `Glossaries.known_values` instead of `_looked_up` and `_glossary_ids`. Messages:
  - `'{value}' has no '{glossary}' translation in translations.csv`
  - `'{value}' is not a known country: check its spelling, or add it to translations.csv`, worded from the glossary's name
  - `'{value}' looks like '{other}', used {n} times`
  - `belongs in {category}.csv, which holds the '{glossary}' names`
- [ ] **Step 4: Run** the files, then the suite. Expected: PASS.
- [ ] **Step 5: Commit** in three: lookups, suggestions, lint.

### Task 5: Commands, `init` and sample data

**Files:**
- Modify: `parcours/cli/main.py` (`lint --fix`, `translation add`), `parcours/starter_config/translations.csv`, `tests/fixtures/sample_repo/entries/{organizations,translations}.csv`
- Test: `tests/integration/test_cli_lint.py`, `test_cli_translation.py`, `test_init.py`, `test_cli_build.py`

**Interfaces — consumes:** `LintIssue.kind` (Task 4), `Glossaries.provider` (Task 3).

- [ ] **Step 1: Failing tests.**
  - `lint --fix` offers a translation for an untranslated word, and the field's own prompt for an unknown country or a name that looks like another.
  - `translation add organization X` exits 2, writes nothing, and says `'organization' names are kept in organizations: run `parco add organizations`.`
  - After `init`, `translations.csv` has no `country` row, `organizations.csv` has the name columns, and lint is clean.
  - The sample repo builds the same English and French text as before the change (captured from `main` first, as an expected file in the test).
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement;** convert the sample repo's rows by hand.
- [ ] **Step 4: Run** the files, then the suite, then `parco lint` and `parco build` on a copy of the sample repo. Expected: PASS, no warning that was not there before.
- [ ] **Step 5: Commit** in two: commands, starter and sample data.

### Task 6: Writing an entry with its new names

**Files:**
- Create: `parcours/core/additions.py`
- Modify: `parcours/core/entries.py`
- Test: `tests/unit/test_additions.py`, `tests/unit/test_entries.py`

**Interfaces — produces:**
- `@dataclass NewName(glossary: str, value: str, category: str | None)`: `category` is where its row goes, None for `translations.csv`.
- `new_name(glossaries: Glossaries, schema: CategorySchema, field_name: str, value: str) -> NewName | None`: None for a blank or known value, or a field whose names come from a shipped table.
- `@dataclass Addition(name: NewName, values: dict[str, str])`: `{"en", "fr"}` for a translation, the category's fields for an organization.
- `add_entry(..., additions: Sequence[Addition] = ())` and `edit_entry(..., additions=())`.

- [ ] **Step 1: Failing tests** in a temporary git repo:
  - an entry with one organization and one translation gives one commit touching three files, with the usual message;
  - an invalid entry key, or an organization id already taken, raises `InvalidKey` and leaves every file byte for byte the same;
  - `translations.csv` already modified: all is written, nothing is committed, and the hand edit is still only in the working tree;
  - an addition whose value is no longer used by the saved values is dropped;
  - `new_name` for each kind of field.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** Check everything, then read every file's dirty state, then write, then commit. `git_commit` takes one file name or a list; any file dirty beforehand means no commit, and the CLI's existing "not committed" message covers all of them.
- [ ] **Step 4: Run** the files, then the suite. Expected: PASS.
- [ ] **Step 5: Commit** `Saved new names along with an entry`.

### Task 7: The form and `--plain`

**Files:**
- Modify: `parcours/cli/form.py`, `parcours/cli/form_widgets.py`, `parcours/cli/wizard.py`, `parcours/cli/main.py`
- Test: `tests/integration/test_form.py`, `test_cli_add.py`, `test_cli_edit.py`

**Interfaces:**
- Consumes: `new_name`, `Addition`, `additions=` (Task 6), `Glossaries` (Task 3).
- Produces: `FormContext.glossaries: Glossaries`; `FormResult.additions: list[Addition]`; `NamePanel(ModalScreen[dict[str, str] | None])` in `form_widgets.py`; `wizard.ask_additions(schema, schemas, vocab, glossaries, values) -> list[Addition]`.

Behaviour:
- A new organization shows `New organization. F3 adds its names` under its field. If the value also looks like a known one, that note comes first on the same line. The word "organization" comes from the glossary's name.
- `F3` opens the panel for the current field, or reopens it filled with what was already typed there. It does nothing on a field with no new name.
- Leaving a field that holds a new word opens the panel, both languages filled with the text. `Esc` skips, and that value is not asked about again.
- Panel: id shown but fixed; organization asks name (en), name (fr), type; a word asks English, French. `Ctrl+S` or `Enter` on the last line accepts. Usable at 80 × 24.
- `F3 Names` appears in the footer.

- [ ] **Step 1: Failing tests** (Textual pilot, 80 × 24): the hint and its absence for a known organization; `F3`, fill, save, and the three files; `Esc` in the panel then save, entry alone; leaving a new role opens the panel once; the field changed after the panel, addition dropped; `Esc` on the whole form, nothing written; `InvalidKey` on save, the panel's text still there; `Ctrl+S` from a field holding a new word saves after the panel. For `--plain`: each question, and skipping each.
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement**, guarding handlers with `self.screen_stack` as `focused` does.
- [ ] **Step 4: Run** the files five times (timing), then the suite. Expected: PASS each time.
- [ ] **Step 5: Try it** in a real terminal on a copy of the sample repo, `add` and `edit`, and save a text capture of both panels.
- [ ] **Step 6: Commit** in two: form, plain questions.

### Task 8: Documentation and real data

**Files:**
- Modify: `SPECS.md` (Translations, organizations, Lint, Init, data entry, layout of `core/`), `CLAUDE.md` (place names, organizations, `translations.csv`), `README.md`, `ROADMAP.md`
- Scratch only: the conversion script

- [ ] **Step 1: Update the docs** to describe what is, removing what no longer holds (the seeded countries, organization rows in the glossary). Commit `Updated docs for lighter translations`.
- [ ] **Step 2: Convert a copy** of the real data repo in the scratch folder, as the spec's "Converting the real data" says.
- [ ] **Step 3: Compare** before and after: text of all four CVs, `parco lint`, and row counts. Expected: differences only for Augsbourg, Groningue and Abou Dabi; about 130 rows in `translations.csv`.
- [ ] **Step 4: Stop and ask.** Show the maintainer the comparison, the four pairs of alike names and the roles still to translate. The real repo changes only after a yes, in a local commit, never pushed.
- [ ] **Step 5: Mark slice 2 `done`** in `ROADMAP.md` once the data is converted. Commit `Marked lighter translations done`.
