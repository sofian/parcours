# Markdown Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `parco build --profile <name> --format markdown` writes one Markdown file of the CV, easy for an AI model to read whole or in chunks.

**Architecture:** The section loop in `build_rendercv_data` moves to a shared `resolve_sections`, so both outputs list the same entries in the same order. A new core module, `parcours/core/markdown.py`, composes the text from those sections with the existing `format_entry_line`. `run_build` branches to it after the lint gate.

**Tech Stack:** Python ≥3.11, Typer, DuckDB, pytest. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-28-markdown-export-design.md`

## Global Constraints

- The core never prints or prompts; the CLI only passes the format through.
- The Markdown path never calls RenderCV or Pandoc.
- A profile's settings all apply, `date_style` and `hide_repeated_dates` included. No format-specific exception.
- No change to the output of `parco list` or of the pdf/typst/html formats.
- Nothing person-specific in this repo; tests use fixture data only.
- Commits: one short past-tense line, capitalized, no `Co-Authored-By` line.
- Run tests with `.venv/bin/python -m pytest` (baseline: 830 passed).

## Review Focus

- A field holding a line break (a pasted artwork description): the entry stays on one line. Task 2.
- A citekey missing from the export: the note shows in place of the citation, no empty bullet. Tasks 1 and 2.
- A profile without `meta.theme`: Markdown builds anyway. Task 2.
- An entry whose view fields are all blank: no bare `- ` line. Task 2.
- Accents and non-breaking spaces on Windows: the file is UTF-8 with `\n` endings, French `\u00a0` kept. Tasks 2 and 3.

---

### Task 1: Shared section resolution

**Files:**
- Modify: `parcours/core/build.py` (`_build_section_entries`, `build_rendercv_data`)
- Test: `tests/unit/test_build.py`

**Interfaces:**
- Produces: `resolve_sections(data_dir: Path, profile: Profile, citation_entries: bool = False) -> list[tuple[str, list[dict]]]`: `(title, entries)` in profile order, date options applied, `subsection_of` sections nested, empty sections left out. Heading entries stay `{"name": "*Title*", "subsection": "true"}`.
- With `citation_entries=True`, each row of a citation-backed section that has a `citation_style` becomes exactly `{"citation": <text>}`, the text being the formatted citation or `[citekey 'xyz' not found in citation export]`.

- [ ] **Step 1: Write the failing tests**

Move the setup of `test_citation_style_adds_a_formatted_citation_to_each_row` into a helper `_cited_repo(tmp_path, monkeypatch) -> (repo, profile)`, then add:

```python
def test_resolve_sections_lists_titles_and_entries_in_profile_order(tmp_path, monkeypatch):
    repo, profile = _curatorship_repo(tmp_path, monkeypatch)
    profile.sections = [
        {"id": "curatorship", "source": "curatorship"},
        {"id": "exhibitions", "source": "exhibitions", "order_by": "venue"},
    ]
    sections = resolve_sections(repo, profile)
    assert [title for title, _ in sections] == ["Curatorship", "Exhibitions"]
    assert [e["name"] for e in sections[1][1]] == ["Gallery", "Museum", "Theatre"]


def test_citation_entries_hold_only_the_citation_or_a_note(tmp_path, monkeypatch):
    repo, profile = _cited_repo(tmp_path, monkeypatch)
    with open(repo / "entries" / "publications.csv", "a") as fh:
        fh.write("p3,gone\n")
    [(title, entries)] = resolve_sections(repo, profile, citation_entries=True)
    assert [list(e) for e in entries] == [["citation"]] * 3
    assert "Gadgets" in entries[0]["citation"]
    assert entries[2]["citation"] == "[citekey 'gone' not found in citation export]"
```

- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest tests/unit/test_build.py -q`. Expected: import error on `resolve_sections`.

- [ ] **Step 3: Implement.** Move everything in `build_rendercv_data` from loading schemas to nesting sections into `resolve_sections`; `build_rendercv_data` sets `cv["sections"] = dict(resolve_sections(data_dir, profile))`. Pass `citation_entries` down to `_build_section_entries`. There, after `add_citations`, fill blank citations with the note and swap the view for `dataclasses.replace(view, fields={"citation": "{zotero_citation}"}, group_by=None)`, so subsections keep working. Move the note's wording, now in `text_format.entry_lines`, to a `missing_citation_note(citekey: str) -> str` in `build.py` that both use.

- [ ] **Step 4: Run the full suite.** `.venv/bin/python -m pytest -q`. Expected: 832 passed.

- [ ] **Step 5: Commit** the two files, the spec and this plan: `Extracted section resolution from build_rendercv_data`

---

### Task 2: Markdown composer

**Files:**
- Create: `parcours/core/markdown.py`
- Test: `tests/unit/test_markdown.py`

**Interfaces:**
- Consumes: `resolve_sections(..., citation_entries=True)` (Task 1); `format_entry_line(entry, language)` and `strip_markup(text)` from `text_format`; `load_identity`, `resolve_identity` from `identity`; `Profile.output`.
- Produces: `build_markdown(data_dir: Path, profile: Profile, generated_on: datetime.date) -> str`.

- [ ] **Step 1: Write the failing tests**

Use a fixture `_repo(tmp_path, rows, language="en", **meta) -> (repo, profile)` that writes real files: `identity.yaml` (Jane Doe; `title_en: Associate Professor`; email `jane@example.edu`; homepage `example.edu`), a `shows` category (`id`, `venue`, `kind`, `start_date`, `end_date`, `note`), its view (`name: "**{venue}**"`, both dates, `summary: "{note}"`), `translations.csv` rows (`shows,section,Shows,Expositions`; `solo,subsection,Solo shows,Expositions individuelles`), and a profile with `name: agent`, the language, `identity_variant: academic` and **no** `theme`. `rows` are the CSV lines.

```python
XPANSE = "a,XPANSE,solo,2024-11-20,2024-11-22,"

def _build(tmp_path, rows, sections=None, **kwargs):
    repo, profile = _repo(tmp_path, rows, **kwargs)
    if sections is not None:
        profile.sections = sections
    return build_markdown(repo, profile, date(2026, 12, 28))

def test_whole_document(tmp_path):
    assert _build(tmp_path, [XPANSE]) == (
        "# Jane Doe\n\nAssociate Professor\n\n"
        "- jane@example.edu\n- https://example.edu\n\n"
        "`cv-agent-en` · 2026-12-28\n\n"
        "## Shows\n\n- **XPANSE**, Nov 20–22, 2024.\n"
    )

def test_subsections_become_headings(tmp_path):
    text = _build(tmp_path, [XPANSE], sections=[{"id": "shows", "source": "shows", "subsections": {
        "field": "kind", "groups": [{"id": "solo", "values": ["solo"]}]}}])
    assert "## Shows\n\n### Solo shows\n\n- **XPANSE**" in text

def test_french_titles_and_dates(tmp_path):
    text = _build(tmp_path, [XPANSE], language="fr")
    assert "## Expositions\n\n- **XPANSE**, 20–22 nov. 2024.\n" in text

def test_profile_date_options_apply(tmp_path):
    rows = [XPANSE, "b,Biennale,solo,2024-03-01,2024-03-02,"]
    text = _build(tmp_path, rows, date_style="year", hide_repeated_dates=True)
    assert "- **XPANSE**, 2024.\n- **Biennale**.\n" in text

def test_empty_section_is_left_out(tmp_path):
    assert "## " not in _build(tmp_path, [])

def test_line_breaks_in_a_field_stay_on_one_line(tmp_path):
    text = _build(tmp_path, ['a,XPANSE,solo,2024,2024,"One\n\ntwo\u00a0!"'])
    assert "- **XPANSE**, 2024. One two\u00a0!\n" in text

def test_an_entry_with_nothing_to_show_gets_no_bullet(tmp_path):
    text = _build(tmp_path, [XPANSE, "b,,solo,,,"])
    assert text.count("\n- **") == 1 and "\n- \n" not in text and "\n- .\n" not in text
```

Also `test_citations_are_printed_verbatim`: a `publications` category with a one-record CSL-JSON export, a row whose citekey is missing from it, and `citation_style: apa`. Assert the resolved bullet equals `"- " + ` the text `resolve_sections(..., citation_entries=True)` returned (no added date or period), and that `- [citekey 'gone' not found in citation export]` is in the text.

- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest tests/unit/test_markdown.py -q`. Expected: `No module named 'parcours.core.markdown'`.

- [ ] **Step 3: Implement `build_markdown`.** Collect blocks (heading, paragraph or bullet list) and join them with a blank line, ending with one `\n`. Header order: name, headline, then email, phone, website; skip what is unset. A `subsection` entry gives `### ` plus its name through `strip_markup`; a `citation` entry gives its text verbatim; any other entry goes through `format_entry_line`. Collapse line breaks with `re.sub(r"\s*[\r\n]+\s*", " ", line)`; plain `split()` would destroy `\u00a0`. Skip empty lines.

- [ ] **Step 4: Run the full suite.** Expected: 840 passed.

- [ ] **Step 5: Commit** both files: `Added Markdown CV composer`

---

### Task 3: `--format markdown` and docs

**Files:**
- Modify: `parcours/core/build.py` (`run_build`), `parcours/cli/main.py` (`build` help and docstring), `SPECS.md`, `README.md`
- Test: `tests/integration/test_cli_build.py`, `tests/unit/test_build.py`

**Interfaces:**
- Consumes: `build_markdown(data_dir, profile, generated_on)` (Task 2).
- Produces: `run_build(..., fmt="markdown", ...)` returns the path of `<output_dir>/<profile.output>.md`.

- [ ] **Step 1: Write the failing tests** in `test_cli_build.py`:

```python
def _grant_repo(tmp_path, monkeypatch, row="g1,Big Grant,Grande subvention,FRQSC,PI,2020-01,2022-01"):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "grants.csv").write_text(
        f"id,title_en,title_fr,funder,role,start_date,end_date\n{row}\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    def _no_render(*args, **kwargs):
        raise AssertionError("rendercv was called")
    monkeypatch.setattr("parcours.core.build.subprocess.run", _no_render)
    return repo

def test_build_markdown_writes_the_file_without_rendercv(tmp_path, monkeypatch):
    repo = _grant_repo(tmp_path, monkeypatch, "g1,Été,,FRQSC,PI,2020-01,2022-01")
    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "markdown"])
    assert result.exit_code == 0, result.stdout
    content = (repo / "build" / "cv-academic-en.md").read_bytes()
    assert "## Grants\n\n- Été, Jan 2020 – Jan 2022.\n".encode("utf-8") in content
    assert b"\r" not in content

def test_build_markdown_from_the_profiles_own_format(tmp_path, monkeypatch):
    repo = _grant_repo(tmp_path, monkeypatch)
    path = repo / "profiles" / "academic-en.yaml"
    path.write_text(path.read_text().replace("format: pdf", "format: markdown"))
    assert runner.invoke(app, ["build", "--profile", "academic-en"]).exit_code == 0
    assert (repo / "build" / "cv-academic-en.md").is_file()

def test_build_markdown_keeps_the_lint_gate(tmp_path, monkeypatch):
    _grant_repo(tmp_path, monkeypatch, "g1,,,,,2020-01,2022-01")
    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "markdown"])
    assert result.exit_code == 1 and "lint error" in result.stdout

def test_build_names_the_supported_formats(tmp_path, monkeypatch):
    _grant_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "odt"])
    assert result.exit_code == 1
    assert "Unknown format 'odt' (choose from pdf, typst, html, markdown)" in result.stdout
    assert "Pandoc" not in result.stdout
```

The existing `docx` tests must keep passing unchanged.

- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest tests/integration/test_cli_build.py -q`. Expected: the four new tests fail except the lint one, which fails on the format message.

- [ ] **Step 3: Implement.** Format check first (`docx` keeps today's message), then the lint gate, then the `markdown` branch: write with `encoding="utf-8", newline="\n"`, `generated_on=date.today()`, return the resolved path. Import `build_markdown` inside the branch, with a comment: `markdown.py` and `text_format.py` import from `build.py`. `--format` help: `Output format: pdf, typst, html, or markdown (defaults to the profile's own meta.format)`. Docstring: `Build a CV from a profile: via RenderCV, or as one Markdown file.`

- [ ] **Step 4: Update the docs.** `SPECS.md`: architecture diagram, "Output formats" (what the file holds, what it is for, that RenderCV is not involved), "Build" (synopsis, and where the pipeline branches). `README.md`: diagram line and one example command.

- [ ] **Step 5: Run the full suite.** Expected: 844 passed.

- [ ] **Step 6: Commit** all of it: `Added Markdown format to parco build`

---

### Task 4: Agent profile in the private data repo

Done by the main session in `~/Documents/schrift/cv/parcours`, never copied here. Left uncommitted there for the user to review.

- [ ] **Step 1:** Add an `outreach` view to `views.yaml` (the only CV category without one): name `**{role}**, *{organization}*.`, both dates, summary `{description}`.
- [ ] **Step 2:** Add `profiles/_agent.yaml`: `name: agent`, `format: markdown`, `identity_variant: academic`, no `theme`, no `date_style`, no `hide_repeated_dates`; the sections of `_academic.yaml` with their filters, plus `outreach`, no limits. Add `agent-fr.yaml` and `agent-en.yaml`, each `extends: _agent` plus its language.
- [ ] **Step 3:** From that repo, run `parco build --profile agent-fr` and `--profile agent-en` with this repo's `.venv/bin/parco`. Read both files: every section present, bullet counts matching the CSV rows after filters, no empty bullet, no `not found in citation export` left unexplained. Report lint errors rather than using `--force`.
