# Entry Form Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `parco add` and `parco edit` open a full-screen form with suggestions, duplicate and spelling warnings, help on demand, and room for incomplete entries.

**Architecture:** The rules live in the core as plain functions over rows and schemas: `core/suggest.py` (known, matching, similar and filled values), `core/draft.py` (what is invalid, missing or doubtful in an entry being written) and `core/names.py` (how to read a typed name). `cli/form.py` is a Textual app that calls them and returns values; `cli/main.py` still does the writing. The present wizard remains as `--plain`.

**Tech Stack:** Python ≥3.12, Typer, Textual (new, `>=8.2,<9`), PyYAML, DuckDB, pytest.

**Spec:** `docs/superpowers/specs/2026-12-31-entry-form-design.md`

## Global Constraints

- `parcours/core/` never prints, prompts or exits, and never imports `textual`.
- `textual` is imported only when a form opens; `parco list` must not load it.
- No category is special-cased in code: everything comes from the schema.
- No suggestion is ever selected in advance; typed text is never replaced by a suggestion nobody chose.
- Keys: `↑` `↓` fields, `Enter` keeps text and goes on, `F2` help, `Ctrl+S` save, `Esc` close or cancel, `Tab` / `Shift+Tab`.
- Usable at 80 × 24.
- Nothing person-specific in the repo: tests use invented data (Ada Exemple).
- Never run a writing `parco` command inside `tests/fixtures/sample_repo/`.
- `starter_config/` and the sample repo's `categories/`, `vocab.yaml`, `views.yaml` stay identical.
- Files are opened with `encoding="utf-8"`; CSV output keeps `\n` line endings.
- Commits: one short line, past tense, capitalized, no `Co-Authored-By`. Nothing is pushed without the maintainer's go-ahead.

## Review Focus

1. **The CSV changes while the form is open** (another terminal, LibreOffice): saving must not lose the other change, and a key taken meanwhile must be refused with the typed values still on screen. Pinned in Task 7.
2. **An old entry holds a value its list no longer has**: opening and saving it must keep that value, never blank it. Pinned in Task 5.
3. **Square brackets in a title** (`Work [remix]`): Textual reads them as markup; they must show and save literally. Pinned in Task 5.
4. **A name typed but not yet added when `Ctrl+S` is pressed**: it must be added or asked about, never dropped. Pinned in Task 6.
5. **A column the schema doesn't know**, or an empty category: the form opens, and a first entry can be added. Pinned in Tasks 3 and 7.

---

### Task 1: Schema keys and field help

**Files:** Modify `parcours/core/schema.py`, `parcours/core/describe.py`, `parcours/cli/main.py` (`schema`). Test `tests/unit/test_schema.py`, `tests/unit/test_describe.py`, `tests/integration/test_cli_discovery.py`.

**Produces:** `FieldSpec.help: str | None`, `.collapsed: bool`, `.suggest: bool`, `.fill_from: str | None`; `FieldInfo.help: str | None`; `CategorySchema.label(name) -> str` ("Title (en)", "Co-presenters" from `co_presenters`, "URL"); `CategorySchema.source_fields(name) -> list[str]` (`event` → `event_en`, `event_fr`; `city` → `city`).

- [ ] **Step 1: Failing tests.** The four keys load and default to `None`/`False`. `fill_from: nowhere` raises `SchemaError` naming the field. `label("title_en") == "Title (en)"`, `label("start_date") == "Start date"`, `label("url") == "URL"`, `label("co_presenters") == "Co-presenters"`. `parco schema widgets` prints a `help` text under the table as `status: What stage it is at.`; `--format json` has it under `help`.
- [ ] **Step 2:** `pytest tests/unit/test_schema.py tests/unit/test_describe.py tests/integration/test_cli_discovery.py` — Expected: the new tests FAIL (`unexpected keyword argument 'help'`).
- [ ] **Step 3:** Implement. A `co_` prefix becomes `Co-`.
- [ ] **Step 4:** Same command — Expected: PASS.
- [ ] **Step 5:** Commit `Added form settings to category schemas`.

### Task 2: Names and original language

**Files:** Modify `parcours/core/names.py`, `parcours/core/keys.py`, `parcours/core/lint.py`, `parcours/cli/wizard.py`. Test `tests/unit/test_names.py`, `test_keys.py`, `test_lint.py`, `test_wizard.py`.

**Produces:** `NameOption(value: str, family: str | None)`; `name_options(text: str) -> list[NameOption]`. One option means "add it directly".

- [ ] **Step 1: Failing tests.**

```python
def values(text):
    return [option.value for option in name_options(text)]

assert values("Rosa Sample") == ["Sample, Rosa", "Rosa Sample"]
assert values("Bruno Vert Modèle") == ["Modèle, Bruno Vert", "Vert Modèle, Bruno", "Bruno Vert Modèle"]
assert values("Sample,  Rosa") == ["Sample, Rosa"]
assert values("Björk") == ["Björk"]
assert values("  ") == []
assert name_options("Rosa Sample")[0].family == "Sample"
assert name_options("Rosa Sample")[-1].family is None   # exactly as written
```

  `row_language` returns `fr` for a row with only `title_fr` and no `language`, when the default is `en`; the default when both titles are filled; `language` always wins. Lint no longer warns about two different titles, and the plain wizard asks for `language` only when it was given a value or a flag.
- [ ] **Step 2:** Run the four files — Expected: new tests FAIL.
- [ ] **Step 3:** Implement; remove `unresolved_language` and `_check_language`. A `;` inside a name, or a second comma, raises `InvalidPersonListError`.
- [ ] **Step 4:** Run the four files — Expected: PASS.
- [ ] **Step 5:** Commit `Added name reading and language from the only title`.

### Task 3: Suggestions, similar names, filling

**Files:** Create `parcours/core/suggest.py`, `tests/unit/test_suggest.py`.

**Consumes:** `FieldSpec.suggest`, `.fill_from`, `CategorySchema.source_fields`.

**Produces:**

```python
class KnownValues:
    def __init__(self, data_dir: Path, schemas: dict[str, CategorySchema]): ...
    def suggests(self, schema: CategorySchema, name: str) -> bool
    def values(self, schema: CategorySchema, name: str) -> list[str]   # most used first, then unused; cached
def matching(text: str, values: list[str], limit: int = 8) -> list[str]
def similar(text: str, values: list[str]) -> list[str]                 # [] if the value is known
def filled_value(schema, rows: list[dict], name: str, entry: dict) -> str | None
```

- [ ] **Step 1: Failing tests.** `values`: two categories sharing `glossary: city` share their cities, most used first; ids of that glossary in `translations.csv` follow, and `organizations` ids for the `organization` glossary; people come from every `person_list` field of every category; `titles_in` gives that category's titles; `event_fr` also offers `event_en` values; a plain field without `suggest` gives `suggests() is False`; missing CSVs and unknown columns are ignored.
  `matching("ro sam", ["Sample, Rosa"])` finds it; `matching("montre", ["Montréal"])` finds it; `matching("eal", ["Montréal"])` is empty.
  `similar("Gallery Exemple", ["Galerie Exemple"])` finds it; `similar("Colloque 2027", ["Colloque 2026"]) == []`; `similar("montreal", ["Montreal"]) == []`; `similar("Rosa Sampl", ["Sample, Rosa"])` finds it.
  `filled_value`: country from a known city; `None` when past entries disagree, when the city is unknown, or when only the entry's own row matches; `series` from `Colloque 2027` when past rows have `Colloque 2026`.
- [ ] **Step 2:** `pytest tests/unit/test_suggest.py` — Expected: FAIL, no module `suggest`.
- [ ] **Step 3:** Implement. Fold with NFKD, casefold and split on non-letters/digits. `similar` compares sorted folded words with `difflib` (threshold 0.85), so word order and commas don't matter.
- [ ] **Step 4:** Same command — Expected: PASS.
- [ ] **Step 5:** Commit `Added suggestions from existing entries`.

### Task 4: What stops an entry, and what doesn't

**Files:** Create `parcours/core/draft.py`, `tests/unit/test_draft.py`.

**Produces:**

```python
@dataclass
class DraftCheck:
    invalid: dict[str, str]    # field -> message; blocks saving
    missing: dict[str, str]    # field (first of a group) -> message; can be saved
    warnings: dict[str, str]   # field ("" for the whole entry) -> message
def check_draft(schema, vocab: dict, handler, values: dict, original: dict | None = None) -> DraftCheck
def duplicates(handler, values: dict, rows: list[dict], own_id: str | None) -> list[Match]
```

- [ ] **Step 1: Failing tests.** Blank required text and blank required list → `missing`. Empty `require_one_of` group → `missing` on its first field. `required_unless` met → nothing. `2027-13`, a date below its precision, an end before its start, a non-number in an `int`/`number` field → `invalid`. The same bad date unchanged from `original` → `warnings`. A handler error → `warnings`. A value outside its vocab, unchanged → `warnings`. `duplicates` leaves out `own_id` and `related` matches keep their kind.
- [ ] **Step 2:** `pytest tests/unit/test_draft.py` — Expected: FAIL, no module `draft`.
- [ ] **Step 3:** Implement over `validate_common` and `handler.validate`. Give `LintIssue` a `kind: str = "invalid"` field, set to `"missing"` at the two places that report blanks, rather than reading messages.
- [ ] **Step 4:** `pytest tests/unit/test_draft.py tests/unit/test_validation.py tests/unit/test_lint.py` — Expected: PASS.
- [ ] **Step 5:** Commit `Added checks for entries being written`.

### Task 5: The form: fields, movement, saving

**Files:** Create `parcours/cli/form.py`, `parcours/cli/form_widgets.py`, `tests/integration/test_form.py`. Modify `pyproject.toml`.

**Consumes:** Tasks 1 and 4.

**Produces:**

```python
@dataclass
class FormContext:
    data_dir: Path; schema: CategorySchema; schemas: dict; vocab: dict
    handler: CategoryHandler; settings: KeySettings; rows: list[dict]
@dataclass
class FormResult:
    key: str | None      # None for a category without `key:`
    values: dict[str, str]
class EntryForm(App[FormResult | None]):
    def __init__(self, context: FormContext, prefill: dict[str, str], original: dict | None = None,
                 save: Callable[[FormResult], str | None] | None = None): ...
```

  `save` writes the entry and returns an error message to show, or `None` when done. Widget ids are `field-<name>`.

- [ ] **Step 1: Failing tests**, driving the app with `run_test(size=(80, 24))` inside `asyncio.run` (no new test dependency), on an invented schema:
  - `↓`, `↑`, `Enter`, `Tab` move as in the design's table; `Enter` opens a list, choosing goes to the next field;
  - an optional list shows `default` and saves blank; `default: draft` is preselected on a new entry only;
  - an unlisted old value is shown in its list and saved unchanged (Review Focus 2);
  - `Work [remix]` typed or prefilled is shown and saved literally (Review Focus 3);
  - choosing `fr` puts `title_fr` before `title_en` and keeps both values;
  - collapsed fields are hidden, and shown when prefilled or invalid;
  - a `skip_when` field disappears and saves blank;
  - an invalid date blocks `Ctrl+S` and gets the cursor; nothing is flagged before a field is left;
  - a missing field offers *Go back* / *Save incomplete*, and both work;
  - `Esc` leaves at once when nothing changed, asks otherwise; every field can be reached at 80 × 24.
- [ ] **Step 2:** Add `textual>=8.2,<9`, `pip install -e ".[dev]"`, then `pytest tests/integration/test_form.py` — Expected: FAIL, no module `form`.
- [ ] **Step 3:** Implement. `.superpowers/prototype-formulaire/form.py` shows the look and movement the maintainer approved; rewrite it, don't import it. `type: text` fields wrap over up to four lines. `bool` is a list with `yes`/`no`, stored as the CSV already stores it.
- [ ] **Step 4:** Same command — Expected: PASS.
- [ ] **Step 5:** Commit `Added the entry form`.

### Task 6: Suggestions and lists of values in the form

**Files:** Modify `parcours/cli/form.py`, `parcours/cli/form_widgets.py`, `tests/integration/test_form.py`.

**Consumes:** Tasks 2, 3 and 5.

- [ ] **Step 1: Failing tests.**
  - Typing shows matches with none selected; `Enter` keeps the text; `↓` `Enter` takes the first match and goes on; `↑` from the first returns to the text.
  - People: `Rosa Sample` `Enter` opens the two readings, `Enter` again adds `Sample, Rosa`; `↓` `Enter` keeps `Rosa Sample`; a known name, a comma or a single word adds directly; `Esc` returns to the text; `Backspace` on an empty line removes the last; clicking a name removes it.
  - `Ctrl+S` or leaving the field with `Rosa Sample` pending asks first, then goes on (Review Focus 4).
  - Works (`titles_in`) are added one by one, without reordering names, and saved joined by `; `.
  - Leaving a field with an unknown, similar value shows `New name. Similar: ...`; it never blocks.
  - City typed → country filled; city corrected → country follows; country typed by hand → left alone; opening an old entry with a blank country and moving through it changes nothing.
- [ ] **Step 2:** `pytest tests/integration/test_form.py` — Expected: new tests FAIL.
- [ ] **Step 3:** Implement; one widget for both kinds of lists, one suggestion list for all fields.
- [ ] **Step 4:** Same command — Expected: PASS.
- [ ] **Step 5:** Commit `Added suggestions to the entry form`.

### Task 7: Key, duplicates, help, and the commands

**Files:** Modify `parcours/cli/form.py`, `parcours/cli/main.py` (`add`, `edit`). Test `tests/integration/test_form.py`, `test_cli_add.py`, `test_cli_edit.py`.

**Consumes:** `propose_key`, `key_after_edit`, `key_problem`; `EntryForm`; `duplicates`.

- [ ] **Step 1: Failing tests.**
  - The key at the top follows the title until it is typed by hand; in a `key: given` category it comes first and is required; a category without `key:` shows none.
  - On `edit`, a change of key asks *Use the new key* / *Keep the current one*; a chosen key is never questioned.
  - A likely duplicate shows on the status line while typing and is confirmed once on saving.
  - `F2` shows label, required or optional, `help`, and the date form; it follows the cursor; `F2` again hides it.
  - `add` and `edit` open the form on a terminal; `--plain`, a redirected input or output, and `TERM=dumb` use the wizard; `--title_en X` fills the form.
  - A key taken, or a row added, by another process while the form is open: the first is refused with the values still shown, the second is kept (Review Focus 1).
  - The first entry of a category with no CSV yet can be added (Review Focus 5).
  - `parco list` does not import `textual` (checked in a subprocess through `sys.modules`).
- [ ] **Step 2:** Run the three files — Expected: new tests FAIL.
- [ ] **Step 3:** Implement. The existing success, "not committed" and renamed-reference messages stay, printed after the form closes. A failed commit closes the form and prints today's message, since the row is written.
- [ ] **Step 4:** Run the three files — Expected: PASS. Then the whole suite, in parallel parts — Expected: PASS.
- [ ] **Step 5:** Commit `Opened the entry form from add and edit`.

### Task 8: Starter schemas and moderators

**Files:** Modify every `parcours/starter_config/categories/*.yaml`, `views.yaml`, `translations.csv`, and their copies in `tests/fixtures/sample_repo/`. Test `tests/unit/test_starter_categories.py`, `test_starter_views.py`, `tests/integration/test_sample_repo.py`.

- [ ] **Step 1: Failing tests.** Every field of every starter schema except `id` and `weight` has a `help`; the collapsed fields are exactly the design's table plus `weight` and `comment`; `suggest` and `fill_from` are where the design puts them; `moderators` is a `person_list` just before `co_presenters`; the sample CVs show "Moderated by Ada Exemple." and "Modération : Ada Exemple.", and no such line for a presentation without one.
- [ ] **Step 2:** Run the three files — Expected: FAIL.
- [ ] **Step 3:** Turn the comments into `help:` texts, one or two sentences each, for someone who has never seen the schema. Label row: `moderated_by,label,Moderated by,Modération :`. Starter view: one more highlight, `"[[{label_moderated_by} {moderators_display}.]]"`. Give one sample presentation a moderator.
- [ ] **Step 4:** Run the three files, then `parco lint` and both Markdown builds in the sample repo — Expected: PASS, no new warning.
- [ ] **Step 5:** Commit `Added field help and moderators to starter schemas`.

### Task 9: Documentation

**Files:** Modify `SPECS.md` ("Data entry", schema field keys, "Keys", `person_list`, `presentations`, code layout), `README.md`, `CLAUDE.md`, `ROADMAP.md` (1b → `in progress`).

- [ ] **Step 1:** Describe what was built: the form, `--plain`, the four schema keys, names kept as written, the blank-language rule, incomplete entries. Remove what no longer holds (the review screen as the only path, the two-titles question).
- [ ] **Step 2:** `grep -n -i "wizard" SPECS.md README.md CLAUDE.md` — Expected: every remaining mention is about `--plain` or `init`.
- [ ] **Step 3:** Whole suite in parallel parts — Expected: PASS. Commit `Documented the entry form`.

### Task 10: The real data repo (with the maintainer)

Outside this code repo: nothing here is committed to it, and no real data enters it.

- [ ] **Step 1:** Build every profile from the current real data, as the "before".
- [ ] **Step 2:** Write a throwaway script in the scratchpad: add the four keys, the `help` texts and `moderators` to the real schemas as text edits that keep the maintainer's own lines; add the label; add the moderation after "With ..." in the presentations view; move the names out of "Moderator(s): ..." / "Modérateur·rice(s) : ..." / "Animation : ..." descriptions; write the reversed curator name without its comma; propose the one new key.
- [ ] **Step 3:** Run it on a copy. `parco lint` — Expected: no new issue. Build again and compare — Expected: only the added moderation and the corrected name.
- [ ] **Step 4:** Show the maintainer the names (family names first are theirs to confirm) and the CV differences. Let them try the form on the copy.
- [ ] **Step 5:** Only after their yes: run it on the real repo, one local commit, no push. Mark 1b `done` in `ROADMAP.md`.
