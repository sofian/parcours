# Readable Keys Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace random ids with readable keys built from templates, which follow corrections by default and can always be typed by hand.

**Architecture:** A new pure module, `parcours/core/keys.py`, turns a row and a category's templates into a key and decides whether a key is automatic. `core/entries.py` stays the only writer and gains a rename. The CLI asks for the key at the end of `add`/`edit` and gets a `parco rename` command. Publications and organizations then store their citekey or acronym directly in `id`.

**Tech Stack:** Python ≥3.12, Typer, PyYAML, DuckDB, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-29-readable-keys-design.md`

## Global Constraints

- `parcours/core/` never prints, prompts or exits.
- The column stays named `id`, unique within its category ignoring case.
- A category without `key:` keeps random six-character ids and gets no key prompt.
- `key: given` is typed, required, never generated and never renamed automatically.
- Typed keys may contain anything except `;`, line breaks, and spaces at either end.
- No migration command and no support for the old `citekey` / `key` columns.
- Nothing person-specific in the repo: tests use invented data (Ada Exemple).
- Never run a writing `parco` command inside `tests/fixtures/sample_repo/`.
- `starter_config/` and the sample repo's `categories/`, `vocab.yaml`, `views.yaml` stay identical.
- Files are opened with `encoding="utf-8"`; CSV output keeps `\n` line endings.
- Commits: one short line, past tense, capitalized, no `Co-Authored-By`. Nothing is pushed without the maintainer's go-ahead.

## Review Focus

1. **Two rows share an id** (typed in the CSV): editing, renaming or deleting must refuse, never change both rows. Pinned in Task 3.
2. **Title in a script with no ASCII form** (`Светлый`, `展`): no empty key, no lone hyphen. Pinned in Task 1.
3. **An edit that doesn't affect the key, on an entry holding a `-b` suffix or a longer template**: the key must not change. Pinned in Task 2.
4. **`parco.yaml` with an empty or malformed `keys:`**: a clear configuration error or the defaults, never a traceback. Pinned in Task 1.
5. **A bulk rename where keys swap or chain** (`a→b` while `b→c`): the result is right and no row is lost. Pinned in Task 3.

---

### Task 1: Settings, schema fields and template rendering

**Files:**
- Create: `parcours/core/keys.py`, `tests/unit/test_keys.py`
- Modify: `parcours/core/schema.py`, `tests/unit/test_schema.py`

**Interfaces:**
- Produces in `schema.py`: `CategorySchema.key: str | list[str] | None = None`, `CategorySchema.key_rename: str | None = None` (`auto`/`manual`), `FieldSpec.language_of: str | None = None`; `CategorySchema.language_field() -> FieldSpec | None`.
- Produces in `keys.py`:
  - `GIVEN = "given"`; `class KeyConfigError(ValueError)`
  - `@dataclass KeySettings(language: str = "en", rename: str = "auto", templates: dict[str, list[str]] = <titled>)`
  - `load_key_settings(repo_config: dict) -> KeySettings`
  - `key_templates(schema, settings) -> list[str]` (empty for `given` or no `key:`)
  - `row_language(schema, settings, row) -> str`
  - `render_key(template: str, row: dict, schema, language: str) -> str`
  - `key_config_errors(schema, settings) -> list[str]`

- [ ] **Step 0: Mark the slice** `in progress` in `ROADMAP.md`. Commit: `Marked readable keys slice in progress`.

- [ ] **Step 1: Write the failing tests** in `test_keys.py`, one parametrized test over `(template, row, language, expected)`:

| Template | Row | Expected |
|---|---|---|
| `{title:2}-{start_date:year}` | fr, `title_fr: Table ronde conclusive`, `2026-03-27` | `table-ronde-2026` |
| `{title:2}` | `Super-Objects: A More-Than-Human Approach` | `super-objects` |
| `{title:2}` | `Points de fusion – recherche` | `points-fusion` |
| `{title:2}` | `L'été à l'œuvre` | `ete-oeuvre` |
| `{title:2}` | `Au-delà de l’humain` | `humain` |
| `{title:2}` | `Trace L` | `trace-l` |
| `{title:2}` | `The Of` (small words only) | `the-of` |
| `{title:2}` | `AGENCY·IES meetings` | `agency-ies` |
| `{title\|event\|venue:2}-{event\|venue:2}` | no title, event `Nuit Blanche`, venue `Galerie Modèle` | `nuit-blanche-galerie-modele` |
| `{organization:2}-{detail:2}` | `Hexagram`, `Executive committee, Hexagram` | `hexagram-executive-committee` |
| `{organization:2}-{detail:3}` | `Hexagram`, `Hexagram committee chair` | `hexagram-committee-chair` |
| `{name:last}` | `Exemple, Ada` and `Ada Exemple` | `exemple` |
| `{course_label}-{start_date:month}` | `EDM1000`, `2024-09-03` | `edm1000-2024-09` |
| `{start_date:month}` | `2024` | `2024` |
| `{title:2}-{date:year}` | blank date | no trailing hyphen |
| `{title:2}` | `Светлый` | category name |

Also: `test_language_comes_from_the_row_then_settings` (row `language: fr` wins; one title falls back to the other language); `test_missing_keys_section_uses_defaults`; `test_malformed_keys_section_is_a_config_error` (`keys: 3`, `rename: maybe`, `language: de`, a template that isn't text); `test_key_config_errors_name_the_problem` (unknown shared template, unknown field, unknown filter `:foo`, `key_rename: x`); in `test_schema.py`, that `key`, `key_rename` and `language_of` load, and that `language_of` naming an unknown bilingual base raises `SchemaError`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/unit/test_keys.py tests/unit/test_schema.py -q`. Expected: FAIL (no module `keys`, unknown keyword `language_of`).

- [ ] **Step 3: Implement.** A `key:` string without `{` is a shared template name; with `{` it is a template; a list may mix both. `_SMALL_WORDS` is one frozenset of English and French words, including `dela` (from "au-delà"). `l'`, `d'`, `qu'` and the like are removed as elisions, so a lone letter elsewhere is kept. Accents go through NFKD after mapping `œ æ ø ł ß`; every other non-alphanumeric character separates words. Fields resolve through `templating.resolve_field`. The words of `:N` are counted before repeated words are dropped. `:month` is one word, so it is never partly dropped.

- [ ] **Step 4: Run the same command.** Expected: PASS.
- [ ] **Step 5: Commit** `Added key templates`.

### Task 2: Proposing keys and recognizing automatic ones

**Files:** Modify `parcours/core/keys.py`, `tests/unit/test_keys.py`

**Interfaces:**
- Produces:
  - `propose_key(schema, settings, row, taken: Iterable[str]) -> str`
  - `is_automatic(schema, settings, row, key: str) -> bool`
  - `renames_automatically(schema, settings) -> bool`
  - `key_after_edit(schema, settings, old_row, new_row, taken) -> str` (`taken` excludes the entry's own key; returns the current key when nothing should change)
  - `key_problem(key: str, taken: Iterable[str]) -> str | None` (a sentence to show, or None)
  - `unresolved_language(schema, row) -> bool` (two different titles, blank language)

- [ ] **Step 1: Write the failing tests**

```python
def test_propose_tries_each_template_then_letters(): ...
    # titled; "Absences" 2009 at Avatar, taken {} -> "absences-2009"
    # taken {"absences-2009"} -> "absences-avatar-2009"
    # both taken -> "absences-avatar-2009-b", then "-c"
def test_taken_ignores_case(): ...            # taken {"Absences-2009"}
def test_letters_continue_after_z(): ...      # "-aa"
def test_automatic_key_follows_a_corrected_title(): ...
def test_chosen_key_is_left_alone(): ...      # "my-show" stays
def test_suffixed_or_longer_key_survives_an_unrelated_edit(): ...
def test_manual_and_given_never_follow(): ... # settings.rename, key_rename, given
def test_category_can_turn_renaming_back_on(): ...  # settings manual, key_rename auto
def test_key_problem(): ...  # blank, "a;b", " a", "a\nb", taken; "Pôle IA" is fine
```

- [ ] **Step 2: Run** `pytest tests/unit/test_keys.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** A key is automatic when it equals one of the templates' results for the row, or the last result plus `-` and letters.
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit** `Added key proposals that follow corrections`.

### Task 3: Writing keys in the core

**Files:** Modify `parcours/core/entries.py`, `parcours/core/lint.py`, `parcours/core/lookups.py`, `parcours/core/import_ccv.py`; tests in `tests/unit/test_entries.py`, `test_lint.py`, `test_lookups.py`, `test_import_ccv.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - `new_id(data_dir, schema, row, taken) -> str`: proposed key, or random hex without `key:`; raises `KeyRequired` for `given`.
  - `add_entry(data_dir, schema, values, key: str | None = None) -> dict`
  - `edit_entry(data_dir, schema, row_id, values, new_id: str | None = None) -> dict`
  - `rename_entries(data_dir, schema, renames: dict[str, str]) -> None`: the only code that changes an existing id; `edit_entry` uses the same internal helper.
  - `outdated_keys(data_dir, schema) -> dict[str, str]`: `{current: proposed}`, empty for `given`, manual, or no `key:`.
  - Exceptions `KeyRequired`, `InvalidKey`, `AmbiguousKey`.
  - `IdFillResult.needs_key: list[str]`: `given` categories with blank ids.
  - `lookups.references(data_dir, schemas, category, key) -> dict[str, int]`: entries per category whose lookup points at `key`.

- [ ] **Step 1: Write the failing tests**
  - `add_entry` writes the proposed key, or the typed one; refuses a taken or invalid key and writes nothing.
  - Editing with `new_id` commits `Edited exhibitions entry new (was old)`; a rename commits `Renamed exhibitions entry old to new`; several at once commit `Renamed 3 exhibitions entries`.
  - `test_rename_handles_chains_and_swaps`: `{a: b, b: c}` and `{a: b, b: a}`.
  - `test_shared_id_is_refused`: edit, rename and delete raise `AmbiguousKey`, file unchanged.
  - `outdated_keys` lists chosen keys too, and gives distinct proposals to rows that share a first choice.
  - `fill_missing_ids` writes readable keys, and reports `given` categories in `needs_key` without touching them.
  - Lint errors: ids equal ignoring case, invalid key, blank `given` key ("type its key"), each message of `key_config_errors`. Lint warning: `unresolved_language`.
  - The CCV import writes readable keys, distinct within one import.
- [ ] **Step 2: Run** `pytest tests/unit -q`. Expected: the new tests FAIL, the others pass.
- [ ] **Step 3: Implement.** Existing callers without `key:` keep their behaviour, so no existing test should need a change here.
- [ ] **Step 4: Run** `pytest tests/unit -q`. Expected: PASS.
- [ ] **Step 5: Commit** `Wrote readable keys on add, edit, import and lint fix`.

### Task 4: Key prompts in the wizard, and `parco rename`

**Files:** Modify `parcours/cli/wizard.py`, `parcours/cli/main.py`; create `tests/integration/test_cli_rename.py`; modify `tests/integration/test_cli_add.py`, `test_cli_edit.py`, `test_cli_lint.py`

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces in `wizard.py`: `ask_new_key(schema, settings, values, taken, prefill=None) -> str`, `ask_key_after_edit(schema, settings, old_row, values, taken) -> str`.

- [ ] **Step 1: Write the failing tests**
  - `add`: Enter accepts `id [table-ronde-2026]`; typing replaces it; a taken key is explained and asked again; `--id my-key` pre-fills it; `given` asks for the key first, with no default.
  - `add` asks `language` only when both titles are filled and differ.
  - `edit`: when the key would change, shows

    ```
    Key: old-key-2023 → new-key-2023
      1. use the new key
      2. keep the current one
      3. type another
    ```
    with 1 as default; tests for each choice, and that a kept key isn't questioned at the next edit. When nothing changes, the plain `id` prompt defaults to the current key.
  - The review screen shows `id: old → new`.
  - `lint --fix-interactive` proposes the new key as `edit` does; a duplicated id is reported as something to fix in the CSV.
  - `rename exhibitions OLD NEW`; unknown OLD exits 1; taken NEW exits 1.
  - `rename exhibitions --auto` and `rename --all --auto`: list, then `[a]ll / [o]ne by one / [q]uit`; nothing outdated prints `All keys match their templates.`; missing or conflicting arguments exit 2.
  - Renaming a looked-up organization warns: `2 grants entries still refer to 'OLD'`.
  - A category without `key:` gets no key prompt (existing tests unchanged).
- [ ] **Step 2: Run** `pytest tests/integration -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** The key prompt comes after the fields and before the review screen. `--search` already covers `id`.
- [ ] **Step 4: Run** `pytest tests/unit -q` and `pytest tests/integration -q`. Expected: PASS.
- [ ] **Step 5: Commit** `Added key prompts and parco rename`.

### Task 5: Citekeys and organization keys move into `id`

**Files:** Modify `parcours/core/handlers/publications.py`, `core/build.py`, `core/text_format.py`, `core/lookups.py`, `core/data.py`, `core/import_ccv.py`, `cli/main.py`, `cli/wizard.py`; the tests that define `citekey` or `key` columns (`grep -rln "citekey\|name: key" tests`), including `tests/lookup_fixtures.py`

**Interfaces:**
- `lookups.KEY_FIELD = "id"`. Publications rows resolve through `row["id"]`.
- `find_matches` no longer skips a row with the same id; `confirm_and_check_duplicates` leaves the edited row out before calling it.

- [ ] **Step 1: Change the tests** to the new columns, and add: an import record whose citekey already exists is reported as a duplicate; two records of one import with the same citekey write one row and flag the other; editing a publication doesn't report it as its own duplicate.
- [ ] **Step 2: Run** `pytest tests/unit -q`. Expected: FAIL.
- [ ] **Step 3: Implement**, then check that `grep -rn 'get("citekey")\|"citekey"' parcours` finds nothing.
- [ ] **Step 4: Run both suites.** Expected: PASS except `test_sample_repo.py` and `test_starter_categories.py`, whose files move in Task 6.
- [ ] **Step 5:** Don't commit yet: Task 6 makes the tree green.

### Task 6: Starter configuration and sample repo

**Files:** Modify `parcours/starter_config/categories/*.yaml`, `vocab.yaml`, `views.yaml` if it names a removed column, `parcours/core/init.py`; the same files and `entries/*.csv`, `parco.yaml` in `tests/fixtures/sample_repo/`; `tests/unit/test_starter_categories.py`, `tests/integration/test_init.py`, `test_sample_repo.py`

- [ ] **Step 1: Write the failing tests**
  - `test_every_starter_category_declares_its_key`: `key:` present, `key_config_errors` empty.
  - `test_language_field_is_where_the_spec_says`: exactly presentations, exhibitions, curatorship, artworks, events, grants.
  - `parco init` writes `keys:` with `language: en`, `rename: auto` and `titled`.
  - `test_sample_repo_keys_match_their_templates`: `outdated_keys` empty for every category.
- [ ] **Step 2: Run** those three files. Expected: FAIL.
- [ ] **Step 3: Edit the configuration** from the spec's "Shipped defaults" table: `key:` per category; `{name: language, vocab: language, language_of: title}` right after the titles; `language: [en, fr]` in `vocab.yaml`; `short_title` in `grants`; `citekey`, `key` and the matching `dedup` and `list_fields` entries removed.
- [ ] **Step 4: Convert the sample CSVs** with a throwaway script in the scratchpad using `propose_key`; fill `language` on rows with two different titles; `git diff` shows only ids and the changed columns.
- [ ] **Step 5: Run both suites**, then `cd tests/fixtures/sample_repo && ../../../.venv/bin/parco lint` (reading only). Expected: PASS, no issue.
- [ ] **Step 6: Commit** Tasks 5 and 6 as `Moved citekeys and organization keys into id and gave every category a key template`.

### Task 7: Documentation

**Files:** Modify `SPECS.md`, `CLAUDE.md`, `README.md`, `ROADMAP.md`

- [ ] **Step 1:** `SPECS.md`: the ids paragraph, a "Keys" section (templates, filters, `given`, renaming, `language`), schema drafts, lookups, data entry, `parco rename`.
- [ ] **Step 2:** `CLAUDE.md`: the ids bullet, the citekey sentences, `lookups:` by `id`, `rename` in the command list. `README.md`: `rename`, and an example with a readable key.
- [ ] **Step 3:** `ROADMAP.md`: a later item, "show the original title with its translation". The slice stays `in progress` until the real data is converted.
- [ ] **Step 4:** `grep -n "6-hex\|a3f9c2\|citekey column" SPECS.md CLAUDE.md README.md` finds only the no-`key:` case.
- [ ] **Step 5: Commit** `Documented readable keys`.

### Final review

One fresh reviewer on the whole branch, then a single round of fixes.

### Task 8: Convert the maintainer's data (with the maintainer)

Nothing from this task is committed to the code repo. The script lives in the scratchpad.

- [ ] **Step 1:** Copy the data repo to the scratchpad and build every profile there with the **old** version of the tool, as the reference.
- [ ] **Step 2:** Write the review spreadsheet: category, current id, proposed key, titles, suggested language, suggested short title, and rows proposed for removal.
- [ ] **Step 3: Stop.** The maintainer reviews the spreadsheet.
- [ ] **Step 4:** Apply it to the copy, run `lint`, and rebuild every profile. Expected: no new lint issue, and builds identical except for removed rows.
- [ ] **Step 5: Ask** before applying it to the real repo, in one commit. Don't push that repo.
- [ ] **Step 6:** Mark the slice `done`, commit, and offer to push the branch and open a pull request.
