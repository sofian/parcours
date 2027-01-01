# Parcours

[![Tests](https://github.com/sofian/parcours/actions/workflows/tests.yml/badge.svg)](https://github.com/sofian/parcours/actions/workflows/tests.yml)

A personal, portable system for maintaining academic and artistic CV data as structured, git-tracked plain text — with a command-line tool (`parco`) to enter data through a form, validate it, and generate CV documents in multiple versions and languages.

> **Status:** the core is implemented and usable today — scaffold a new data repo with `parco init`, enter data with `parco add`/`edit`/`delete`/`list`, validate it with `parco lint`, render a CV with `parco build`, run ad-hoc SQL with `parco query`, count entries with `parco stats`, format citations with `parco list --format citation`, and back everything up to your git remotes with `parco sync`. `parco refresh zotero` isn't built yet — see [`SPECS.md`](SPECS.md)'s "Design status" section for the current, authoritative breakdown of what's built vs. planned.

## Why

Academic and artistic CVs get rebuilt from scratch for every grant, job, and institution, each wanting a different length, language, and format — or a specific number or list rather than a CV at all: total funding since a given year for a tenure file, first-author publications for a grant panel, service hours for an evaluation. Parcours keeps the data in one place as plain CSV files and treats each CV — or extract — as a *view* over that data.

- **Plain text, git-tracked:** every change is diffable, and git history is the undo mechanism.
- **Multiple CVs from one dataset:** a long academic CV, a short one, English, French — each defined by a small YAML profile, sharing whatever isn't language-specific via `extends`.
- **Extracts on demand:** `parco query` and `parco stats` pull the specific figures a grant application, tenure committee, or job posting asks for, straight from the same data, without building a whole extra CV variant for a one-off question.
- **Bilingual by design:** every UI-facing string comes from a translation table, and a missing translation fails loudly instead of silently falling back.
- **Reusable:** built for one user, but categories, vocabularies, translations, and profiles are all configuration, so other academics can use it with their own data.

## How it works

```
CSV files (source of truth, git-tracked)
        │
        ▼
   DuckDB (SQL directly on the CSVs, no import step)
        │
        ├──► RenderCV (YAML) ──► PDF / Typst / HTML         (parco build)
        ├──► Pandoc          ──► DOCX                        (parco build --format docx, planned)
        ├──► Markdown        ──► one file for AI agents      (parco build --format markdown)
        ├──► citeproc + CSL  ──► formatted citations         (parco list --format citation)
        ├──► SQL result tables ──► stats / ad-hoc queries    (parco stats / parco query)
        └──► (future) MCP-DuckDB server ──► read-only chatbot
```

Bibliographic metadata lives in [Zotero](https://www.zotero.org/) (kept in sync on disk with Better BibTeX auto-export). The publications CSV uses the citekey as each entry's key, plus CV-specific fields Zotero doesn't track.

## Installation

```bash
pipx install git+https://github.com/sofian/parcours  # or: pip install -e . from a checkout
parco --install-completion                           # optional, once: tab completion (see below)
```

**Tab completion** lets <kbd>Tab</kbd> fill in category names, field names
(`--order-by`, `stats --by`) and filter values (`--filter status=<Tab>` lists
that field's allowed values). Your shell only offers it once a small
completion script is registered in its startup file, which installing a
Python package can't do for you. `parco init` offers to set it up at the end
of its wizard; otherwise run `parco --install-completion` once (bash, zsh,
fish or PowerShell) and open a new terminal.

**`parcours` works too:** the command is installed under both names, so
`parcours list grants` and `parco list grants` are the same. Tab completion is
registered per name: run `parcours --install-completion` if you use the long one.

## Usage

```bash
# Scaffold a brand-new data repo (wizard-driven: name, identity, language(s), currency)
parco init ~/my-cv

# Add, edit, delete, and browse entries (add and edit open a form; --plain asks questions instead)
parco add publications
parco edit grants --search "FRQSC"
parco delete presentations --search "ACFAS"
parco rename exhibitions marees-2022 marees-galerie   # change an entry's key
parco rename --all --auto           # fix keys left behind by hand edits
parco list                          # no category given: shows what's available
parco list artworks --order-by date --desc

# Discover categories and their fields (types, required, allowed values)
parco schema                        # every category, with entry counts
parco schema grants                 # one category's fields
parco stats grants --help           # any command's help lists the named category's fields

# Validate your data
parco lint
parco lint grants                   # scope to one category

# Render a CV
parco build --profile academic-en --format pdf
parco build --profile academic-en --format markdown   # one text file for an AI agent

# Manage translations.csv (section titles, roles, programs)
parco translation add role Juror --en "Juror" --fr "Membre du jury"
parco translation list

# Find problems, then fix them one question at a time (names written in several ways, missing translations, ...)
parco lint
parco lint --fix

# Rename an organization, in the entries that use it too
parco rename organizations SSHRC SSHRC-CRSH

# Ad-hoc SQL, counts, and formatted citations
parco query "SELECT status, count(*) FROM grants GROUP BY status"
parco stats publications            # just the total
parco stats grants --by year
parco stats publications --by type  # journal articles, book chapters, … (from Zotero via type_map)
parco stats grants --filter role=pi --by funder --sum amount_cad   # totals converted to the report currency
parco stats grants --of amount_cad --stat mean --stat median      # also min, max, stddev, or --stat all
parco stats grants --of amount_cad --per year --after 2015       # average funding per year, empty years as 0
parco stats grants --of amount_cad --per year --no-spread        # each grant whole in its start year (spread is the default)
parco refresh rates                 # fetch new monthly ECB exchange rates (also done on demand)
parco list publications --format citation --style apa
parco list exhibitions --format text      # one readable line per entry, through views.yaml
```

`add`/`edit`/`delete`/`list` never hardcode a category list — `categories/*.yaml` in your data repo defines what exists. `parco schema` shows what's there, every command lists the available categories if you omit one, and a mistyped category or field name gets a "Did you mean …?" suggestion with the valid choices. `add`/`edit` also accept `--field value` flags that fill the form in advance (e.g. `parco add grants --funder FRQSC`). `stats`' `--by year` special-case only applies to categories with a real local date field — the shipped `publications` schema keeps its dates in Zotero rather than a local column, so use a category like `grants` for that example.

`add` and `edit` open a full-screen form. Move with the arrows or <kbd>Tab</kbd>, press <kbd>F2</kbd> for help on a field, <kbd>F3</kbd> to give the names of a new organization or the translation of a new word, <kbd>Ctrl</kbd>+<kbd>S</kbd> to save and <kbd>Esc</kbd> to leave. It suggests the places, people and events you already entered, warns about likely duplicates, and lets you save an entry you will complete later (`parco lint` keeps track of it). With `--plain`, or when it isn't run in a terminal, `parco` asks one question at a time.

Every entry has a readable key, such as `village-numerique-2024`, built from its title and year. The form proposes it, and you can type your own instead. When you correct a title or a date, it offers the matching key, except for one you chose yourself. Each category's `key:` line sets the recipe (see "Keys" in [`SPECS.md`](SPECS.md)).

**Not built yet** — designed in [`SPECS.md`](SPECS.md) but not implemented:

```bash
parco refresh zotero --collection "CV"
```

### Backing up with `parco sync`

`parco init` asks for a git remote; you can also add one any time. Only use
**private** ones:

```bash
parco sync --add git@github.com:<you>/parcours-data.git          # named origin
parco sync --add /media/<drive>/parcours-data.git --name drive
```

They are listed in the data repo's `sync.yaml`, which you can edit by hand:

```yaml
remotes:
  - {name: origin, url: git@github.com:<you>/parcours-data.git}
  - {name: drive,  url: /media/<drive>/parcours-data.git}
```

```bash
parco sync                          # lint, commit pending changes, push to every remote
parco sync --remote origin          # just one
parco sync --non-interactive        # for cron: never asks anything
```

It only pushes (no pull yet) and never forces: a remote that has commits you
don't is reported and left as it is.

## Data layout

Your data lives in a **separate, private repository** (grant amounts and student outcomes are sensitive); this repo holds only the tool. `parco init` scaffolds one for you.

| File | Purpose |
|------|---------|
| `parco.yaml` | Marker file: `parco` finds your data by searching upward from the current directory for it (falling back to `~/.config/parco/config.yaml`; `--data-dir` / `PARCO_DATA_DIR` override) |
| `categories/*.yaml` | One schema per category — all 20: publications, grants, artworks, students, teaching, service, outreach, presentations, press, review, catalog, education, positions, recognitions, exhibitions, curatorship, events, residencies, software, skills |
| `entries/*.csv` (one per category) | The actual entries, one row per record |
| `vocab.yaml` | Controlled vocabularies (publication type, grant role, …), enforced on write and by `parco lint` |
| `entries/translations.csv` | Translations (`id, category, en, fr`) for section titles, labels, and words such as roles and programs. Names of organizations are in `organizations.csv`; those of countries and many cities come with the tool |
| `identity.yaml` | Your name and one or more identity variants (e.g. "academic") — email, phone, headline per variant |
| `views.yaml` | Named views that profiles draw from: table, field mapping, and RenderCV entry type |
| `profiles/*.yaml` | One file per CV variant/language: metadata, theme, and an ordered list of sections — a base profile can hold everything a language doesn't need to repeat, via `extends` |

A profile section references a named data view with simple filters, never raw SQL:

```yaml
meta:
  name: academic
  language: en
  format: pdf
  theme: sb2nov
  identity_variant: academic
sections:
  - id: publications
    source: publications
    filter: { status: [published] }
    order_by: date desc
    limit: 10
```

## Architecture

The code is a core library with no interface baked in, plus thin clients on top, so a web API or GUI can be added later without a rewrite.

```
parcours/
  core/            # schema/vocab/data access, lint, entries, build,
                   # init, identity, profiles, views, dates, names,
                   # matching, handlers — no printing or prompting
  cli/             # Typer app: owns the entry form, prompts, and output
  starter_config/  # bundled starter categories/vocab/translations/
                   # views, copied into a repo by `parco init`
  web/             # future: FastAPI over the same core
  gui/             # future
```

## Development

Python 3.12+, Typer, DuckDB, PyYAML, [RenderCV](https://rendercv.com/) (an external CLI, invoked via subprocess — like Pandoc for the planned DOCX output), pytest.

```bash
python3 -m venv venv
venv/bin/pip install -e ".[dev]"
venv/bin/pytest tests/ -v
```

Tests use fixture data only — never real CV data — and core tests touch no git repo beyond a temp dir except where the module under test *is* git integration (e.g. `init`'s own `git init`). GitHub Actions runs the suite on Linux, macOS and Windows with Python 3.12 and 3.14, and checks the sample data repo in [`tests/fixtures/sample_repo/`](tests/fixtures/README.md).

## Roadmap

See [`ROADMAP.md`](ROADMAP.md) for what comes next, in order, cut into slices. [`SPECS.md`](SPECS.md)'s "Design status" section says what is built today.

## License

GNU General Public License v3.0 — see [`LICENSE`](LICENSE).

The French and English city names in [`parcours/data/cities.csv`](parcours/data/cities.csv) come from [GeoNames](https://www.geonames.org), under the [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) license, with corrections. Which cities are listed depends on the [Research Organization Registry](https://ror.org) (CC0). `tools/build_cities.py` rebuilds the table.
