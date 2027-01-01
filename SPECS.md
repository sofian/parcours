# Academic CV Data System — Design Spec

**Project name:** Parcours. **CLI command:** `parco` (short alias for
daily typing; the project/package identity stays "Parcours"). The same
command is also installed as `parcours`, for users who prefer the full name.

**Contents:** [Purpose](#purpose) · [Architecture overview](#architecture-overview)
· [Data layer](#data-layer) · [Category handlers](#category-handlers)
· [Category schemas (drafts)](#category-schemas-drafts) · [Translations](#translations)
· [vocab.yaml (draft)](#vocabyaml-draft) · [Identity / personal-info config](#identity--personal-info-config)
· [Profiles](#profiles) · [views.yaml (draft)](#viewsyaml-draft)
· [Citation formatting](#citation-formatting) · [Output formats](#output-formats)
· [Code architecture](#code-architecture-modular-core--thin-interfaces) · [Testing & CI](#testing--ci)
· [CLI](#cli) · [Backup / hosting](#backup--hosting)
· [Deferred / out of scope](#explicitly-deferred--out-of-scope-for-v1)
· [Design status](#design-status) · [Open questions](#open-questions-to-resolve-during-implementation)

## Purpose

A personal, portable system for maintaining academic/artistic CV data as
structured, git-tracked plain text, with a CLI to generate CV documents
(multiple versions/languages), run statistics/queries, format citations,
and eventually support a read-only chatbot interface over the same data.

Designed for one user (Sofian Audry) but intended to be reusable by other
academics — no hardcoded assumptions specific to one person's data should
live in code; category lists, vocab, and profiles are all config.

---

## Architecture overview

```
CSV files (source of truth, git-tracked)
     │
        ▼
   DuckDB (SQL queries run directly on CSVs, no import step)
        │
        ├──► RenderCV (YAML) ──► PDF/Typst/HTML         (parco build)
        ├──► Pandoc            ──► DOCX                  (parco build --format docx)
        ├──► Markdown          ──► one file for AI agents (parco build --format markdown)
        ├──► citeproc + CSL    ──► formatted citations   (parco list --format citation)
        ├──► SQL result tables ──► stats / ad-hoc queries (parco stats / parco query)
        └──► (future) MCP-DuckDB server ──► chatbot querying (read-only)
```

A CSL-JSON export is the canonical source for full bibliographic
metadata — Zotero with Better BibTeX auto-export is the reference path
(the one this spec verifies against), but any citation manager able to
produce a CSL-JSON file works identically, since the tool only ever
reads that file. The publications CSV holds a citekey linking to it
plus CV-specific fields the export doesn't track.

---

## Data layer

- **Format:** plain CSV, UTF-8, one file per category (e.g.
  `publications.csv`, `grants.csv`, `artworks.csv`, `students.csv`).
  Chosen over YAML/ODS for portability, git-diffability, and native
  spreadsheet-app editability.
- **Location:** every category CSV, plus `translations.csv`, lives under
  `entries/` in the data repo (`entries/publications.csv`,
  `entries/translations.csv`, ...) — grouped together because both are
  literal CSVs the tool reads/writes as rows, as opposed to the
  structured config living at the repo root (`parco.yaml`, `vocab.yaml`,
  `views.yaml`, `identity.yaml`) or the schema definitions under
  `categories/`. `reference/` (citation export, future `rates.csv`) is
  deliberately separate: fetched/derived reference data the tool
  consults, not entries the user authors. The folder name matches
  `core/entries.py`'s existing add/edit/delete vocabulary and every
  auto-commit message's own wording ("Added `<category>` entry
  `<id>`"). One canonical path helper per file kind (`core/data.py`'s
  `category_csv_path()`, `core/translations.py`'s
  `translations_csv_path()`) is the single source of truth for this
  location — every reader/writer (including `parco query`'s raw-SQL
  view registration, which just globs `entries/*.csv`) goes through it
  rather than rebuilding the path locally. No migration tooling for
  pre-existing repos in the old layout — pre-1.0, no real data repo
  exists yet; move the files by hand.
- **No foreign keys between tables for v1** (explicit decision — no
  IDs typed into other tables, no renames propagating, no chained joins
  between e.g. publications and grants). Two soft links by plain text
  value are allowed (see Category schemas): `titles_in:`, a field
  holding `;`-separated titles from another category, and `lookups:`,
  a read-only column taken from another category's row by its `id`
  (e.g. a grant's funder type from `organizations`). Lint only warns
  when either finds no match.
- **IDs:** every row's `id` is a readable key, unique within its
  category ignoring case, built from the category's templates or typed
  by hand (see Keys, below). A category without a `key:` gets bare
  6-hex-character random tokens (e.g. `a3f9c2`) instead. The category is
  never part of the key: it is always shown alongside it.
- **Controlled vocabularies:** `vocab.yaml` — one list per constrained
  field (`publication_type`, `publication_status`, `grant_role`,
  `degree_status`, etc. — see the full compiled draft under vocab.yaml,
  after Category schemas). Enforced at write time (`add`/`edit` reject
  invalid values) and re-checked by `parco lint`.
- **Bilingual fields:** paired `_en`/`_fr` fields for content that's
  genuinely translated (most category titles are proper nouns and
  aren't — see `require_one_of` under Category schemas).
- **Status field is required for publications** — see `publication_status`
  in vocab.yaml (draft) — and determines what's CV-ready vs. in-progress.
- **Explicitly out of scope for v1:** foreign keys (beyond `lookups:` by `id`),
  CRediT contributor roles, media/image attachments.
- **Categories (v1):** twenty-one — publications, grants, artworks,
  students, teaching, service, outreach, presentations, press, review,
  catalog, education, positions, recognitions, exhibitions, curatorship,
  events, residencies, software, skills, organizations. All drafted (see Category schemas);
  each category's schema is a config file, not code.
- **Data repo discovery:** `parco` operates on a data repo separate from
  the code repo. It searches upward from the current directory for a
  marker file (`parco.yaml`), falling back to a path stored in
  `~/.config/parco/config.yaml`. `--data-dir` / `PARCO_DATA_DIR`
  override both. Auto-commit and sync act on the data repo.

## Category handlers

All categories are on equal footing: each is defined by a schema file in
the data repo, and none is special-cased in the core. What differs is
the **handler** — a module named in the schema (`handler: generic`, the
default) that defines how the category handles its fields. The tool ships
two: `generic` (used by most categories) and `publications` (citekey /
Zotero / citation behavior, DOI+fuzzy-title dedup, CSL `type_map`). A
schema may also name a custom handler by dotted import path
(`handler: mypackage.handlers:Residencies`).

- **A handler owns:** extra field validation beyond required/vocab checks,
  dedup matchers (the `generic` handler reads the declarative `dedup:`
  rules from the schema; `publications` implements DOI/citekey + fuzzy
  matching itself), defaults for data entry, and the mapping to
  view/RenderCV entry fields.
- **Optional capabilities:** a handler may expose extra operations.
  `parco list --format citation` and `parco refresh zotero` operate on
  whichever categories' handlers provide the capability, rather than
  naming `publications` in the core. Importers/refreshers likewise name
  their target category in config.
- **Zotero-citekey resolution is a shared capability, not exclusive to
  `publications`.** Any category using that handler, with Zotero
  `options` (bib/json paths), has its `id` (the citekey, `key: given`)
  resolved against the export and becomes `Citable`.
- **The `publications` handler is reused by categories other than
  `publications`.** `review`, `catalog` and `press` also use
  `handler: publications` — not just the shared citekey capability, but
  its full behavior (citekey required and must always resolve,
  DOI+fuzzy-title dedup) — because a review of your work or a catalog
  featuring it is authored by someone else, not you, so it doesn't
  belong in your own `publications` table, but is exactly as
  Zotero-linked. The handler's CSL `type_map` → `type` derivation is
  **optional**: it only runs when a schema declares `options.type_map`,
  which `review`/`catalog` don't (they need no further subdivision; the
  category itself says what they are). `type` is a derived, read-only
  field (never a CSV column): an unmapped CSL type passes through as-is
  (lint flags it), an unresolved citekey yields no value.
- **Interface stays interface-free:** handlers live in the core layer, so
  they never prompt or print. They describe the fields data entry should
  ask about, return structured validation and dedup results, and raise
  typed exceptions. The CLI does all asking.
- **Required fields are per-field schema config**, not handler code —
  e.g. `status` is a required field in the publications schema rather
  than a rule baked into the core.
- **Trust boundary:** custom handlers are resolved as importable Python
  modules only. `parco` never auto-executes code found in the data repo.
### Handler interface (draft)

A base class whose defaults are the generic behavior, plus separate
`runtime_checkable` Protocols for optional capabilities, discovered with
`isinstance` (so `parco list --format citation` finds any handler that
is `Citable`):

```python
class CategoryHandler:                        # generic behavior by default
    def __init__(self, schema, context): ...   # context: data dir + schema `options:`
    def field_specs(self, entry=None): ...     # what add/edit should ask
    def validate(self, entry): ...             # -> list[LintIssue]
    def find_matches(self, entry, existing):   # -> list[Match(kind=duplicate|related, ...)]
    def view_rows(self, view, rows): ...       # -> rows mapped to RenderCV entry fields

class Citable(Protocol):    def citation(self, key, style, lang) -> str
class Importable(Protocol): def plan_import(self, source, options) -> ImportPlan
```

Handler options (e.g. export paths) live in the schema's `options:` block.

## Category schemas (drafts)

One file per category at `categories/<name>.yaml` in the data repo.
Field keys: `name`, `type` (`string` default, `int`, `number`, `bool`,
`text`, `date`, `person_list`), `required`, `vocab`, `default`,
`generated`, `precision` (`date` fields only), `glossary`,
`required_unless`, `language_of`, `help`, `collapsed`, `suggest`,
`fill_from` (see below). Beside `fields`, `key` and
`key_rename` say how `id` is built (see Keys). `date` fields always
hold ISO partial dates (`2024`, `2024-09`, `2024-09-30`) — `precision`
sets the **minimum** acceptable granularity (`year`, `month`, or
`day`), never a maximum: a field declared `precision: year` still
accepts a full `2024-09-30` if you happen to know it, it just doesn't
require one. `add` and `edit` accept anything from that minimum up to the
day rather than demanding a fixed format, since real recall is uneven — some
dates you'll remember to the day, most only to the year.
Wherever a full date is needed (range overlap, currency conversion), a
partial date is read as the widest span it covers: a *start* date's
missing parts are the first day of the month/year, an *end* date's the
last (`2010-03`–`2010-03` → 2010-03-01 to 2010-03-31; `2011`–`2011` →
2011-01-01 to 2011-12-31; `2024-02` as an end → 2024-02-29). The CSV
keeps what you entered; the full date is only inferred when read
(`core/dates.py`'s `inferred_start`/`inferred_end`).
Every date question (`--plain`, `lint --fix-interactive`) shows the accepted
shapes for that field's floor — e.g. `start_date (YYYY-MM or
YYYY-MM-DD)` — pre-fills today at that precision, and rejects a malformed
(`06-09-18`), impossible (`2018-13`) or too-imprecise answer on the spot
with the reason, rather than writing it and leaving it for `lint`.
`lint`'s own date messages name the expected format the same way.

`lint` also rejects a range whose end comes before its start, for every
`*end_date` paired with its `*start_date` (or `*date`, as on
`recognitions`). It compares the way RenderCV does, each partial date
standing for its first day, so a passing `lint` can't fail on this at
build time: `2013-09`–`2013` is flagged, since `2013` renders as
2013-01-01, even though the widest-span reading above would allow it.

`person_list` fields always hold `"Last, First; Last, First"` —
semicolon-separated people, each `Last, First`, or a single name with
no comma for someone who goes by one name (a stage name such as
`MC Dousey`) or whose family name comes first; it is displayed as is. The
cost: a full name typed without its comma (`Jane Smith`) passes as a
one-name person, so lint can't catch it. The entry form therefore asks
about a new name without a comma (`core/names.py`'s `name_options`;
`parse_person_list` reads the field, and lint flags a malformed one). It exists so a future
citation-formatting step can sort people by last name and join them
correctly (e.g. "and" for co-authors, "in collaboration with" for
named collaborators) instead of just displaying whatever string was
typed — that joining/sorting logic isn't built yet, only the typed,
validated field shape is. Used by `artworks.co_authors`/
`.collaborators`, `grants.co_investigators`, `events.co_organizers`, and
`presentations.moderators`/`.co_presenters` — apply it to any other free-text
"list of names" field the same way.

**Dedup rules** (used by the `generic` handler): each rule is a list of
conditions that must all hold, plus an outcome (`duplicate` or
`related`). Matchers: `exact` (field), `fuzzy` (one or more fields;
matches if any does), `overlap` (start and end date fields, compared as
intervals; a blank end is ongoing), `same_year` (one date field; for
categories with a single point-in-time date rather than a range).

**`require_one_of`** (schema-level, alongside `fields`/`dedup`): a list
of field-name lists, each requiring **at least one** field in that
list to be non-blank, without forcing all of them. This is for content
that's often genuinely single-language rather than translated — most
artwork/exhibition titles are proper nouns given in whichever language
they were made or shown in, not translated pairs — as well as fields
like an exhibition's `event`/`venue`, which aren't always both tracked.
This is **distinct from `translations.csv`'s "missing translation = fail
loudly" rule** (see Translations below): that rule is about a
small, finite set of UI-facing strings (section names, vocab value
labels) that genuinely should exist in both languages, not about
per-row content fields on category data, where forcing both sides
would mean inventing translations that don't really exist. `lint` warns
only if **no** field in a `require_one_of` group is filled — not if
only one is.

**`list_fields`** (schema-level, alongside `fields`/`dedup`): the
columns `parco list` shows by default, in order — e.g. grants'
`[title, funder, role, start_date, end_date, amount, currency]`. `id` is
always the first column and is never listed. A bare bilingual base name
(`title`) resolves to `title_en`/`title_fr` by language, with the same
fallback to the other language `views.yaml` uses, so a single-language
title still shows; an explicit `title_fr` shows as-is. Handler-derived
fields (`amount_cad`, a publication's `type`) are allowed. A schema
without `list_fields` falls back to its `required` + `require_one_of`
fields. One list (rather than a per-field `listed: true` flag) also sets
column order and keeps the setup in one place. `parco lint` reports
names that are neither a schema field, a bilingual base name nor a
derived field.

**Bilingual names must not collide:** a schema can't declare both a
plain field and a bilingual pair of the same base name (`title` plus
`title_en`/`title_fr`) — schema loading rejects it, since a bare
`title` (in `list_fields` or a `views.yaml` template) would always
resolve to the pair and never reach the plain field.

**`required_unless`** (field-level, alongside `required`): a mapping of
field → value that waives `required` when every listed field holds that
value — e.g. `artworks.date` is `required: true, required_unless:
{status: in-progress}`, since a work still in progress has no production
year yet, while a finished work without one is still a lint error. An
explicit status was chosen over "a blank date means in progress" so that
an in-progress work stays distinguishable from a forgotten date. A value
that *is* given is still validated normally. Data entry applies the same
rule, so a field becomes skippable once an earlier answer meets the
condition (declare the condition field first).

**`skip_when`** (field-level): a mapping of field → value, matched the
same way as `required_unless`, for a field that doesn't apply at all
when the condition holds — e.g. `positions.position_status` is
`skip_when: {type: affiliation}`, since a membership has no
full-time/part-time status. Data entry leaves the field out and
clears any old value (declare the condition field first), and `lint`
flags a value that's there anyway, such as one typed into the CSV by
hand. `required_unless` differs in that the field can still be filled.

**`weight`** (a standard optional `int` field, present in every schema
right after `id`): a manual ordering hint, higher = appears earlier.
Not every CV entry has a precise date — decades-old material especially
often has only a rough date, or none at all — but the *relative order*
between entries is usually still known (e.g. from where they sat in a
previously hand-maintained CV document). `weight` captures that
knowledge explicitly rather than relying on CSV row order, which isn't
reliably preserved through edits. `order_by` in profiles/views can
reference it as a tiebreaker alongside date-based ordering (e.g.
`order_by: date desc, weight desc`), or, for `skills` (which has no
dates at all), as the only ordering mechanism. `order_by` takes any
number of comma-separated `field [asc|desc]` keys; since every column
loads as text, each key compares numerically when its values are
numbers (so `weight` 10 sorts above 9) and as text otherwise, with blank
values last in either direction. `weight desc, date desc` pins weighted
rows — e.g. a work still in progress, which has no date — above the
dated ones.

**`comment`** (a standard optional `text` field, last in every schema): a
note for whoever enters the data. No starter view shows it, though a view
can name `{comment}` like any other field. `--search` skips it, while
`parco query` reads it like any column (`WHERE comment ILIKE '%...%'`).
Lint never checks it.

**`help`, `collapsed`, `suggest`, `fill_from`** say how a field is entered,
and change nothing in the data:

```yaml
- {name: series, suggest: true, fill_from: event,
   help: "The recurring event, e.g. ISEA. For grouping; not shown on a CV."}
- {name: country, glossary: country, fill_from: city}
- {name: url, collapsed: true}
```

| Key | Meaning |
|---|---|
| `help: <text>` | What the field is for: shown by `F2` in the form and by `parco schema` |
| `collapsed: true` | Under "More fields" in the form |
| `suggest: true` | Suggest the values this field already has |
| `fill_from: <field>` | When blank, filled from past entries with the same `<field>`; a base name (`event`) stands for a bilingual pair |

The starter schemas have a `help` on every field; the listings below leave
these four keys out. What is collapsed is a choice written in the schema,
starting from what is rarely filled; nothing is computed.

**`titles_in: <category>`**: the field holds titles from another
category, `;`-separated (exhibitions' `artworks`). Lint warns, never
errors, on a title matching no `title`, `short_title` or `series` value
there (or a language variant such as `title_en`), ignoring case.

**`language_of: <field>`**: the field (`language`, on presentations,
exhibitions, curatorship, artworks, events and grants) says which
language the entry's title was first written in. Blank means the language
of the only title filled, otherwise the default in `parco.yaml`; see Keys.

**`lookups:`** (schema-level, beside `fields` and `dedup`): read-only
columns taken from another category's row by its `id`.

```yaml
lookups:
  - {name: funder_type, table: organizations, match: funder, field: type}
```

The grant's `funder_type` is the `type` of the `organizations` row whose
`id` equals the grant's `funder` (both stripped; the first row wins on a
duplicate key). Never stored in the CSV: like `amount_cad`, it is a
derived field, so `stats --by/--filter`, `list --filter`/`--order-by`,
`parco schema` (which offers the target field's vocab) and `parco query`
(a `LEFT JOIN` in the category's view) all see it. A blank `match` value,
or one with no target row, gives no value; lint warns on the latter and
reports a lookup naming an unknown table, a target with no `id` field
or an unknown target field as an error. `name` must not clash with a
field and `match` must be one. Lookups are one hop: the target `field`
is a stored field. Declared apart from `fields` because nothing about a
lookup is entered or written to the CSV.

### Keys

Each category's `key:` says how its rows' `id` is built (`core/keys.py`):

```yaml
# categories/exhibitions.yaml
key: titled                 # a shared template, from parco.yaml

# categories/teaching.yaml
key: ["{course_label}-{start_date:year}", "{course_label}-{start_date:month}"]

# categories/publications.yaml
key: given                  # comes from elsewhere: typed by hand

# parco.yaml — these are the defaults, and what `parco init` writes
keys:
  language: en              # when an entry doesn't say (en | fr)
  rename: auto              # auto | manual
  templates:
    titled:
      - "{title|event|venue:2}-{start_date:year}"
      - "{title|event|venue:2}-{event|venue:2}-{start_date:year}"
```

Generated keys are lowercase ASCII words joined by hyphens
(`village-numerique-2024`), about 30 characters with the shipped
templates. Typed keys are kept as written and may contain anything
except `;`, line breaks and spaces at either end.

**Templates** use the same `{field}` placeholders as `views.yaml`,
including `{a|b|c}` fallbacks and bilingual names, plus an optional
filter:

| Filter | Result |
|---|---|
| `:2` (any number) | first 2 significant words, before any subtitle |
| `:year`, `:month` | `2024`, `2024-09` |
| `:last` | a person's family name: the part before a comma, else the last word |
| none | the whole value |

Small English and French words (the, of, de, la…) and elisions (`l'`,
`d'`) aren't significant, unless the title has nothing else. A word
already in the key is not repeated. A blank field leaves no stray
hyphen, and a key with nothing left is the category's name. A subtitle
starts at a colon or at a dash with spaces around it.

**A key already taken**: the templates of a list are tried in order, then
`-b`, `-c`… is added to the last one. The existing entry keeps its key.

**Language**: bilingual fields resolve in the row's `language`, else the
language of its only title, else `keys.language`, and fall back to the other language when blank.

**Renaming**: keys follow corrections by default. A key is *automatic*
when the category's templates give it for the row as it was before the
edit, letter suffix included; any other key was chosen by someone and is
left alone, so no extra column is needed. When an edit makes an automatic
key outdated, saving offers the new key or the current one (another can be
typed). A key kept this way no longer matches its templates, so it
counts as chosen from then on. `keys.rename: manual`, or a category's own
`key_rename: auto|manual`, changes the default; `given` keys never
follow.

`parco rename <category> --auto` (or `--all --auto`) is for changes made
in the CSV or to a template. It lists every key its templates no longer
give, hand-chosen ones included, since the old values are gone, then asks
to apply all, choose one by one, or stop.

Every change of an existing `id` goes through `entries._with_new_ids`.
Nothing propagates yet: renaming a row other categories look up warns how
many entries still refer to the old key. Several rows sharing an id (only
possible by hand-editing the CSV) are refused by `edit`, `rename` and
`delete`, and reported by lint.

A category with no `key:` keeps random ids, so a custom one works without.

### CCV export structure (documented from a real export)

Grounds the CCV importer (see Import, under CLI) and every category
schema that mirrors it, below. The Tri-agency "generic CV" XML export
(`xmlns="http://www.cihr-irsc.gc.ca/generic-cv/1.0.0"`) is not a flat
per-category file — it is a tree of `<section>` elements, and **a record
is any `<section>` that carries a `recordId` attribute**, regardless of
nesting depth (some, like grants, are direct children of the root; others,
like publications, sit several wrapper-levels down, e.g. root →
Contributions → Publications → Journal Articles → record). The importer
walks the whole tree and treats every `recordId`-bearing section as one
record, using its chain of ancestor `label`s to identify its type. Inside
a record, `<field label="…">` values appear as plain text on
`<value type="String"|"Number"|"Year"|"YearMonth">` (dates as `yyyy` or
`yyyy/MM`, matching our `precision: year`/`month`), as `<lov>` (CCV's
own controlled-vocabulary display string, needing a translation table
into our `vocab.yaml`, the same pattern as the Zotero `type_map`), or as
`<refTable refValueId="…">` — a reference into CCV's own institution
database, resolved via nested `<linkedWith label="Organization"
value="…">` children (also carrying `Country`/`Subdivision`/
`Organization Type`), **not** by the `refTable` element's own text,
which is always empty.

Bilingual fields (`<field><value type="Bilingual">…`) have **two forms
on the wire**, and an importer must check both: the text can be split
into a sibling `<bilingual><french>text</french><english>text</english>
</bilingual>` element, **or** it can sit directly on the `<value
type="Bilingual">` element itself as one unsplit blob (used when
someone entered the field without the language-split UI). Checking only
the split form silently misses real content.

No CCV-specific parsing library is used — this is plain XML, parsed
with `lxml`/`ElementTree`; the CCV-specific knowledge (the section-label
paths and field mapping below) lives in one importer module
(`core/import_ccv.py`), not spread through the core.

Category ↔ CCV section mapping found by inspecting a real export:

| Category | CCV path |
|---|---|
| publications | Contributions → Publications → {Journal Articles, Conference Publications, Books, Book Chapters, Reports, Online Resources, Thesis/Dissertation, Magazine Entries} |
| grants | Research Funding History (each nests one Funding Sources record for funder/amount/currency) |
| artworks | Contributions → Artistic Contributions → {Visual Artworks, Audio Recordings} |
| students | Activities → Supervisory Activities → Student/Postdoctoral Supervision |
| teaching | Activities → Teaching Activities → Course Development |
| service | Activities → Assessment and Review Activities (→ Graduate Examination Activities, Research Funding Application Assessment Activities), Community and Volunteer Activities, Memberships, Teaching Activities → Program Development |
| outreach | Activities → Knowledge and Technology Translation |
| presentations | Contributions → Presentations |
| press | Contributions → Interviews and Media Relations (→ Broadcast Interviews, Text Interviews) (Zotero-backed, matched to a citekey like `catalog`) |
| review | *(none — Zotero-only; CCV tracks your own contributions, not third-party reception of them)* |
| catalog | Contributions → Artistic Contributions → Exhibition Catalogues (Zotero-backed, same as `publications`/`review` — the importer's job here is matching each record to a citekey, not field-mapping; see below) |
| education | Education → Degrees |
| positions | Employment → Academic Work Experience, Non-academic Work Experience, Affiliations |
| recognitions | Recognitions |
| exhibitions | Contributions → Artistic Contributions → Artistic Exhibitions |
| curatorship | *(none)* |
| residencies | *(none)* |
| software | *(none)* |
| skills | *(none — "User Profile → Research Specialization Keywords" is a structurally close near-miss, one-row-per-keyword like `skills` itself, but not imported in this first cut; a plausible future enhancement, not a mapping this importer builds) |

`service` and `outreach` were split from a single "service" candidate
after comparing actual field shapes: Assessment/Review, Community and
Volunteer, and Memberships share one role+organization+date-range shape;
Knowledge and Technology Translation has a distinct impact/engagement
shape (target stakeholder, outcome, evidence of uptake) and enough
records (30 in the reference export) to warrant its own category.
Similarly, CCV's "Teaching Activities" wrapper contains two genuinely
different record types — `Course Development` (an actual course taught)
and `Program Development` (developing/reviewing a program — service,
not teaching, and distinct from the everyday running of a program) —
identified by each record's own `label`, not by field-shape guessing,
once it was checked directly. By contrast, CCV's `Broadcast Interviews`
and `Text Interviews` (both under "Interviews and Media Relations")
stay merged into one `press` category rather than being split like
`service`/`outreach` or `teaching`/`service` — they're the same kind of
activity (third-party coverage) with a minor field difference
(`program`, only meaningful for broadcast, is simply left blank for
text pieces) rather than a distinct shape or purpose.

**"Contributions → Artistic Contributions" is not one homogeneous bucket** — an
earlier pass mapped the whole thing to `artworks`, but checking real field
shapes across its four real sub-types (in a reference export: 43 Artistic
Exhibitions, 9 Visual Artworks, 3 Exhibition Catalogues, 1 Audio
Recording) showed three genuinely different shapes:
- **Artistic Exhibitions** (`Title of Work`, `Venue`, `Date of First
  Performance`, `Contribution Role`, `Contributors`) is date-and-venue-shaped,
  describing a work *exhibited/performed somewhere* — this is `exhibitions`,
  not `artworks`, and by record count is the single largest chain in a real
  export, not a marginal case. `exhibitions`' own `title_en`/`title_fr`,
  `event`, and `curator` have no CCV source at all — `Title of Work` and
  `Contributors` name the *artwork* shown, which is already `artworks.csv`'s
  own data, so importing them again under an exhibition's own title/
  co_authors would misrepresent what the data means — so every imported row
  needs manual completion of title/event/curator; only `city`/`country`
  (split back out of the single `Venue` value) get populated from CCV — see
  the `exhibitions` schema section below.
- **Visual Artworks** and **Audio Recordings** (`Artwork/Piece Title`,
  `Publication/Release Date`, `Contribution Role`, `Contributors`) are
  authorship-shaped and match `artworks` as originally mapped — just a
  smaller pool than "all Artistic Contributions."
- **Exhibition Catalogues** (`Catalogue Title`, `Gallery/Publisher`,
  `Contribution Role`, `Contributors`, `Artists`) is genuinely ambiguous
  — its `Contribution Role`/`Contributors`/`Artists` fields read as
  real authorship, which would argue for `artworks`, but it's mapped to
  `catalog` here (a deliberate choice, not the only defensible one) —
  treated as a Zotero-backed citable item, the same way `publications`/
  `review` are, rather than as a directly-authored artwork record.

**Not imported, no clean category fit** (flagged for manual entry
rather than silently dropped or forced into the wrong bucket):
Activities → Supervisory Activities → Staff Supervision (pure aggregate
headcounts, no title/date/name); Personal Information → Address,
Language Skills; User Profile and its sub-sections (Areas of Research,
Disciplines Trained In, Fields of Application, Research Disciplines,
Research Specialization Keywords — all refTable-backed controlled-
vocabulary lists with no free structure); Most Significant Contributions
(CCV's own curated-highlights feature, pointing at other records rather
than being a record type of its own).

**`education`'s `advisor` field**: an earlier pass noted "CCV has no
equivalent field," which is wrong — CCV has a structured `Education →
Degrees → Supervisors` sub-record (`Supervisor Name`, `Start Date`,
`End Date`). The importer populates `advisor` by joining every
`Supervisor Name` present with `"; "`, **as CCV gives them, with no
reformatting attempted** — `advisor` is plain free text (unlike
`co_investigators` above, it's never validated as `person_list`), and
`Supervisor Name` has the same unsplit-free-text shape as
`Investigator Name` (no `Last, First` convention to preserve even if
we wanted to), so joining verbatim is both safe and sufficient. The
sub-record's own dates are dropped, since `advisor` has no date fields
to hold them.

**Bilingual wire form — corrected**: an earlier pass of this
verification checked for the split `<bilingual>` element in the wrong
place (as a child of `<value>`) and concluded the export used the
unsplit form exclusively; re-checking against the real structure
documented above (`<bilingual>` is a **sibling** of `<value>`, both
children of `<field>`) shows the opposite. Every one of the export's
483 `Bilingual` fields carries a `<bilingual>` sibling element
(present, though often empty); of the 108 actually populated, **all
108 carry real split content**, and the unsplit `<value>` blob is never
populated on its own — when it does carry text (105 of the 108), that
text is always an exact duplicate of the split form's `<english>`
value. The importer should therefore **prefer the split
`<bilingual>` sibling**, falling back to the unsplit `<value>` blob
only when the split sibling is absent or empty — assigning that
fallback text to whichever language the export's root `lang` attribute
declares (see below), since an unsplit blob carries no language marker
of its own. Both forms are still real, documented CCV output modes and
the importer must handle both; this correction is about which one
actually carries data in practice, not about removing either code path.

**Export default language**: the root `<generic-cv lang="en"|"fr" …>`
element carries the whole export's default language (confirmed present
on the real export). The importer uses it for exactly two things: as
the fallback assignment target for an unsplit Bilingual blob (above),
and for routing a single-language `String`-typed title field (e.g.
Artwork Title, Presentation Title, Catalogue Title) to `title_en` or
`title_fr` — these CCV fields carry one string with no per-field
language marker, so the export's own declared language is the only
signal available for which side to fill, leaving the other blank (safe
given every affected schema uses `require_one_of` for that pair).

**`grants`' `Funding Sources` sub-record isn't always exactly one per
grant** — a reference export had 33 Funding Sources for 32 parent
grant records, meaning at least one grant had two. `grants`' schema has
no multi-source list field (`funder`/`amount`/`currency` are flat,
single-valued), so the importer takes the first Funding Sources record
per grant and flags any grant with more than one in its post-import
report for manual review, rather than silently dropping the second
source or guessing how to merge them. `Project Description`/`Research
Uptake` (both Bilingual, no dedicated field) map to `grants`' existing
`note_en`/`note_fr` fields.

**`grants`' `Other Investigators` sub-record** (a real, previously-
unnoticed nested record: `Investigator Name`, `Role`) is **not**
auto-written into `grants.co_investigators` — checked against the real
export, CCV's `Investigator Name` is one unsplit free-text string with
no `Last, First` convention (0 of 15 reference values contain a comma,
same for `Supervisor Name`/`Student Name` elsewhere), so there's no
safe way to machine-split it into `person_list`'s required format
without risking a silently wrong first/last split on a multi-word name.
Instead, any grant with one or more `Other Investigators` records is
flagged in the import report (naming the raw investigator name(s)) for
manual entry into `co_investigators` — the same treatment as a grant
with more than one `Funding Sources` record, just for a different
reason (unsafe auto-format, not ambiguous choice).

**`person_list` import fields — parse-as-validation-gate**: rather than
a per-field reliability judgment call, the importer feeds every CCV
string headed for a `person_list` field through `core/names.py`'s own
`parse_person_list` in strict mode (`single_names=False`, since a
comma-less CCV value is far more likely an unsplit full name than a
one-name artist): it parses cleanly → write it verbatim
(no reformatting attempted); it raises `InvalidPersonListError` → leave
the field blank and flag that row in the report for manual entry. This
one mechanism correctly handles every case found in the real export
without per-field special-casing: `artworks`/`audio-recordings`'
`Contributors` field turns out to already follow the exact `Last,
First; Last, First` convention (verified: comma count is exactly
semicolon count + 1 across every one of 55 real populated values) and
parses cleanly; `presentations`' `Co-Presenters` is inconsistent (some
values fit the convention, some don't) and is flagged whenever it
doesn't parse, never partially imported. `grants`' joined `Other
Investigators` names (see above) always fail to parse, by the same
mechanism, since CCV's underlying `Investigator Name` never contains a
comma — so they're always flagged, consistent with the reasoning
above, just expressed as one general rule instead of a one-off.

**`artworks`' `Contributors` maps only to `co_authors`, never
`collaborators`**: CCV's own "Contribution Role"/"Contributors" split
has no equivalent of our primary-author-vs-named-collaborator
distinction — `Contributors` is one undifferentiated name list — so
import writes the whole parsed (or flagged) list into `co_authors` and
leaves `collaborators` blank; the user reclassifies specific names by
hand afterward if a real collaborator is mixed into that list. Your own
name, if present in `Contributors` (checked by exact match against
`identity.yaml`'s `name.first`/`name.last`), is filtered out before
parsing — `co_authors` never includes you (see the `artworks` schema
notes above).

Several nested reference-table list sub-records across categories
(Employment/Education's own "Areas of Research"/"Fields of
Application"/"Research Disciplines", Students' "Project Funding
Sources"/"Student Country of Citizenship") carry no corresponding
schema field anywhere and are simply dropped — mentioned here once
rather than repeated in every affected category's own notes.

### publications (handler: publications)

```yaml
name: publications
handler: publications
key: given                         # typed on `add`, never generated or renamed
options:
  bib: reference/library.bib        # Better BibTeX auto-exports; absolute or
  json: reference/library.json      # relative to the data repo
  type_map:                      # CSL type -> CV type; lint flags unmapped types
    article-journal: journal-article
    paper-conference: conference-paper
    chapter: book-chapter
    book: book
fields:
  - {name: id,       generated: true}    # the citekey, typed on `add`: must resolve in the export
  - {name: weight,   type: int}                             # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: status,   required: true, vocab: publication_status}
  - {name: selection, vocab: selection}                    # invited / refereed / organized — blank = not decided
  - {name: featured, type: bool}                            # "selected publications"
  - {name: note_en,  type: text}                            # e.g. "Best paper award"
  - {name: note_fr,  type: text}
```

- The CSV holds only the citekey (its `id`) and CV-only fields. Title, authors,
  year, venue, DOI and CV `type` (via `type_map`) are read from the
  exported CSL-JSON and joined on the citekey when building views. This
  is a join between the CSV and the export, not between tables.
- **Every row's citekey must resolve in the export** — no local fallback
  fields. In-progress work is added to your citation manager first
  (manuscript/preprint item types); `status` tracks the stage. `lint`
  flags unresolved keys. `parco import ccv` populates `status`
  automatically when it can: CCV's own "Publishing Status" field exists
  on every publication record type and maps directly (`Published` →
  `published`, `Accepted` → `accepted`, confirmed against a real ~24-
  record export) — any other/blank CCV value leaves `status` blank for
  manual completion, same as any other required-field gap `lint`
  catches, never guessed.
- For Zotero specifically, Better BibTeX keeps a pair of files in sync
  (BibTeX for citekeys, CSL-JSON for full metadata) — `parco` only
  reads the CSL-JSON one. No live connection to Zotero (or any other
  citation manager) is needed at any point; it's a plain file on disk.
  The export location is configurable (there is no fixed default);
  files inside the data repo are versioned and synced with it, files
  outside are not.
- **Dedup:** the same citekey twice in one category is refused, like any
  key (it may appear in two categories); a different
  citekey with the same DOI as an existing row → `duplicate` (usually a
  doubled Zotero item); fuzzy title + same year → `duplicate` (weaker
  secondary signal).
- `selection` (shared vocab with `presentations` and `events`) records
  how the work got in: `invited` (an editor asked for it), `refereed`
  (peer-reviewed or juried), or `organized` (a volume you or your
  organization edited); blank means neither (a magazine piece) or not
  yet decided.
  It replaced two booleans, `refereed` and `invited`, which allowed a
  both-true combination no CV uses — a real data set had three ordinary
  refereed conference papers flagged invited too. The rare invited paper
  that is still peer-reviewed (a special issue) takes `refereed`, the
  stronger claim.
- **Import:** CCV's `Refereed?` = Yes → `refereed`, `Invited?` = Yes →
  `invited`. Only conference publications carry both fields (journals,
  books and chapters have no `Invited?`). Both Yes → `refereed` plus an
  import note naming the citekey to check — a real export had 4 of 9
  conference papers marked both, all ordinary refereed papers. Both No →
  blank plus a note. A lone No, or nothing, stays blank silently.
- **Data entry (planned):** `add publication` lists exported items not yet in the CSV
  for you to pick, then asks for status, selection and the flags. It never asks you
  to type a title.

### grants (handler: generic)

```yaml
name: grants
handler: generic
key: "{short_title|title|program:2}-{funder:2}-{start_date:year}"   # then -b, -c... when the key is taken
fields:
  - {name: id,           generated: true}
  - {name: weight,       type: int}                         # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: title_en}
  - {name: title_fr}
  - {name: language, vocab: language, language_of: title}   # the original's, when the two titles differ; the key uses it
  - {name: short_title}                                      # the project's usual name, if shorter; only used for the key
  - {name: funder,       required: true, glossary: organization}  # free text
  - {name: program,      glossary: program}                  # e.g. "Concept to Realization"
  - {name: role,         required: true, vocab: grant_role, glossary: grant_role}  # PI / co-PI / co-applicant / collaborator
  - {name: status,       required: true, vocab: grant_status}   # submitted / awarded / declined
  - {name: start_date,   type: date, precision: year, required: true}  # partial = first day of the month/year
  - {name: end_date,     type: date, precision: year}       # blank = ongoing; partial = last day of the month/year
  - {name: amount,       type: number}
  - {name: currency,     default: $currency.default}         # from parco.yaml, e.g. CAD
  - {name: co_investigators, type: person_list}
  - {name: note_en}
  - {name: note_fr}
dedup:
  - when: [{exact: funder}, {overlap: [start_date, end_date]}, {fuzzy: [title_en, title_fr]}]
    as: duplicate
```

- Views resolve `title` to `title_en` / `title_fr` from the profile's
  language, so profiles never mention suffixes. `title_en`/`title_fr`
  were originally both `required: true`; loosened to `require_one_of`
  (see Category schemas above) for the same reason as `artworks` —
  the CCV importer can only ever fill one side per record, and forcing
  a translation would mean inventing one. Later dropped altogether: some
  grants (operating support, travel grants) have no title of their own,
  so the view names the entry `"{title|program|funder}"`. An untitled
  grant never fuzzy-matches another, so the dedup rule can't flag it.
- Dates: `precision` was `month` (for currency conversion) until real
  data showed older grants known only to the year. Lowered to `year`;
  a year-only `start_date` converts at January's rate (see Currency
  conversion).
- `role`: `pi`/`co-pi` follow research-council usage, where one PI
  administers the grant. Arts-council grants are often applied for by
  equal partners instead, hence `co-applicant` (CCV's own "Co-applicant",
  imported as-is). CCV's other roles (Co-director, Knowledge User,
  Decision/Policy maker, …) were left out as not worth the vocab weight.
  The field is also `glossary: grant_role`, so `build` renders the
  translated label (`Cocandidat·e`) instead of the raw value.
- Amounts are stored, which is one reason the data repo is private.
  Converted amounts are described under Currency conversion below.
- RenderCV mapping (in `views.yaml`): a grant becomes a `NormalEntry` —
  title as name, date range as date, funder/role/amount as highlights.

### service (handler: generic)

```yaml
name: service
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{organization:2}-{detail|role:2}-{start_date:year}"
  - "{organization:2}-{detail|role:2}-{start_date:month}"
fields:
  - {name: id,           generated: true}
  - {name: weight,       type: int}                             # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: type,         required: true, vocab: service_type}   # graduate-examination / funding-review / manuscript-review / volunteer / membership / committee / program-development
  - {name: role,         required: true, glossary: role}        # free text — CCV's own Role field is a controlled list for some
                                                                  # service types and free text for others, so a merged vocab
                                                                  # wouldn't correspond to any single real list
  - {name: organization, required: true, glossary: organization}  # free text — no vocab, too many distinct values
  - {name: start_date,   type: date, precision: year, required: true}
  - {name: end_date,     type: date, precision: year}          # blank = ongoing
  - {name: detail_en}
  - {name: detail_fr}                                            # student name (graduate-examination) / committee name
                                                                  # (funding-review) / which committee, e.g. "Hiring
                                                                  # Committee" (committee) / program title + description
                                                                  # (program-development) / activity description
                                                                  # (volunteer, membership) — meaning depends on `type`
dedup:
  - when: [{fuzzy: organization}, {fuzzy: role}, {overlap: [start_date, end_date]}]
    as: duplicate
```

- `type` unifies CCV's Graduate Examination Activities, Research Funding
  Application Assessment Activities, Community and Volunteer Activities,
  Memberships, and Program Development — one shared shape, several
  type-specific values. `manuscript-review` and `committee` are included
  even though the reference export has no such records, since they're
  real, distinct service activities:
  - **`committee`** — ongoing institutional committee membership of any
    kind (hiring, program, tenure, curriculum, admissions, …), one type
    rather than a new vocab value per committee kind, with the specific
    committee named in `detail`.
  - **`program-development`** — developing or reviewing a program
    (a bounded activity, distinct from ongoing `committee` membership;
    CCV's actual "Program Development" records map here, e.g. role
    "Member of the program revision committee").
- `Number of Applications Assessed` and `Funding Organization` (from
  CCV's funding-review fields) are dropped — the latter duplicates
  `organization`, and the former isn't worth a field.
- `program-development` (from CCV's Program Development records, filed
  under CCV's "Teaching Activities" wrapper but service in substance —
  see CCV export structure) uses CCV's "Date First Taught" field as
  `start_date` — a mislabeled field for this record type, an artifact of
  the shared CCV wrapper — with `end_date` left blank, since CCV doesn't
  track when this kind of review work ended. Program title and
  description fold into `detail_en`/`detail_fr`.
- `detail` is a bilingual pair (`detail_en`/`detail_fr`): a committee
  or program name usually has a real name in each language, while a
  student's name just goes in the export's own language side (a view's
  `{detail}` falls back to the other side when one is blank).

### outreach (handler: generic)

```yaml
name: outreach
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{organization:2}-{description|activity_type:2}-{start_date:year}"
  - "{organization:2}-{description|activity_type:2}-{start_date:month}"
fields:
  - {name: id,                 generated: true}
  - {name: weight,             type: int}                                    # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: activity_type,      required: true, vocab: outreach_activity_type} # community-engagement / consulting-for-industry / ...
  - {name: target_stakeholder, vocab: outreach_stakeholder}                   # general-public / industry / ...
  - {name: organization,       required: true, glossary: organization}  # free text — "Group/Organization/Business Serviced"
  - {name: role, glossary: role}                                              # free text
  - {name: start_date,         type: date, precision: month, required: true}
  - {name: end_date,           type: date, precision: month}                 # blank = ongoing
  - {name: description_en}
  - {name: description_fr}                                                   # free-form; unused in the reference export, kept for reuse
  - {name: url}                                                              # References / Citations / Web Sites
dedup:
  - when: [{fuzzy: organization}, {overlap: [start_date, end_date]}]
    as: duplicate
```

- `activity_type` and `target_stakeholder` are small, CCV-controlled
  lists (5 distinct values each in the reference export) — good vocab
  candidates, unlike `organization`.
- CCV's `Outcome / Deliverable` and `Evidence of Uptake/Impact` fields
  (bilingual; 30/30 and 22/30 filled in the reference export
  respectively) are dropped, along with the earlier note about keeping
  them separate rather than merged — not tracked here.

### artworks (handler: generic)

```yaml
name: artworks
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{short_title|title:2}-{date:year}"
  - "{title}-{date:year}"
fields:
  - {name: id,             generated: true}
  - {name: weight,         type: int}                           # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: title_en}
  - {name: title_fr}                                             # usually only one filled — see require_one_of
  - {name: language, vocab: language, language_of: title}   # the original's, when the two titles differ; the key uses it
  - {name: short_title}                                          # the name the work usually goes by, if shorter than its title
  - {name: series}                                               # the project several works belong to
  - {name: role,           required: true, vocab: artwork_role, default: author}  # author / collaborator
  - {name: status,         vocab: artwork_status, glossary: artwork_status}  # in-progress / completed — blank = completed
  - {name: date,           type: date, precision: year, required: true, required_unless: {status: in-progress}}  # production year
  - {name: description_en}
  - {name: description_fr}                                       # CCV's "Description / Contribution Value"
  - {name: co_authors,     type: person_list}                    # other primary authors (not you) — "Last, First; Last, First"
  - {name: collaborators,  type: person_list}                    # named collaborators, credited separately from primary authorship — same format
  - {name: url}
require_one_of:
  - [title_en, title_fr]
dedup:
  - when: [{fuzzy: [title_en, title_fr]}, {same_year: date}]
    as: duplicate
```

- `short_title` and `series` exist for exhibitions' `artworks` list
  (`titles_in: artworks`), which may name a work by its short title or
  a whole series at once (one series name standing for all its works).
  Neither is printed by the starter views. Both are single fields:
  a short title or series name is a proper noun, like most titles.
- `title_en`/`title_fr` were originally both `required: true`; loosened
  to `require_one_of` (see Category schemas above) once it became clear
  most artwork titles are proper nouns in one language only, and forcing
  a translation would mean inventing one.
- `role` is vocab-constrained to just `author`/`collaborator` — CCV's
  actual values (Author, Auteur, Artist, Principal investigator,
  Collaborator, Artist collaborator) collapse to those two on import
  (`Auteur`/`Artist`/`Principal investigator` → `author`; `Artist
  collaborator` → `collaborator`).
- CCV's `Artwork Title`/`Piece Title` (Visual Artworks/Audio Recordings
  — see CCV export structure, above, for why `artworks` maps only to
  these two, not the whole "Artistic Contributions" bucket) is a single
  field, not bilingual — import fills whichever of `title_en`/`title_fr`
  matches the export's language and leaves the other blank, which is
  fine given `require_one_of` above.
- No separate medium/type field: CCV has none, and the bilingual
  `description` carries whatever detail is needed instead.
- `Number of Contributors` is dropped — derivable from `co_authors`/
  `collaborators` anyway.
- No `venue` field here — that concept belongs to `exhibitions`
  (see CCV export structure, above), not `artworks`.
- **`co_authors`/`collaborators` are `type: person_list`** (see
  Category schemas (drafts) intro, above, for the field type itself).
  `co_authors` never includes you: your own name comes from
  `identity.yaml` and gets combined with `co_authors` and alphabetized
  by last name together when a work is cited (e.g. "Audry, Sofian" +
  "Gagné, Rosalie D." → "Sofian Audry and Rosalie D. Gagné, ..."), so
  you never retype your own name on every artwork. `collaborators` is
  cited separately (e.g. "... in collaboration with Etienne
  Montenegro"). The name-sorting/joining logic itself isn't built yet —
  `parco lint` validates the *shape*, not the eventual citation output.
- `date` is the **production year**, not a performance/exhibition date —
  `precision: year` (a floor, not a ceiling, per Category schemas above:
  a more precise date is still fine if known, just not required).
- `status` (`artwork_status`: `in-progress`/`completed`, blank meaning
  completed) marks a work still being made. Its `date` is then optional
  (`required_unless`, see Category schemas above) — a planned year may
  still be given — and the view prints the status ("in progress" / "en
  cours", via the `artwork_status` glossary rows seeded at `init`) when
  there's no date: `date: "{date|status}"`.

### students (handler: generic)

```yaml
name: students
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{student_name:last}-{supervision_start_date:year}"
  - "{student_name}-{supervision_start_date:year}"
fields:
  - {name: id,                     generated: true}
  - {name: weight,                 type: int}                             # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: student_name,           required: true}                        # free text
  - {name: role,                   required: true, vocab: student_role}   # principal-supervisor / co-supervisor
  - {name: institution, glossary: organization}                              # free text
  - {name: degree_type,            required: true, vocab: degree_type}    # bachelors-honours / masters / doctorate / postdoc
  - {name: degree_status,          required: true, vocab: degree_status}  # completed / in-progress / withdrawn / all-but-degree
  - {name: supervision_start_date, type: date, precision: month, required: true}
  - {name: supervision_end_date,   type: date, precision: month}          # blank = ongoing
  - {name: degree_start_date,      type: date, precision: month}
  - {name: degree_end_date,        type: date, precision: month}          # actual completion; blank until finished
  - {name: thesis_title}                                                   # no translation
  - {name: present_position}                                               # free text — outcome tracking
  - {name: present_organization}
dedup:
  - when: [{exact: student_name}]
    as: related
```

- **Dedup is `related`, not `duplicate`** — a repeat student name flags
  "existing person, new record" (e.g. a new degree), never a hard
  duplicate.
- `degree_status` is what the original spec called `student_outcome` —
  renamed to match the actual CCV field
  (`completed`/`in-progress`/`withdrawn`/`all-but-degree`).
- `thesis_title` is a single, untranslated field — a thesis title isn't
  translated, unlike some other single-CCV-field titles elsewhere.
- **Dropped:** CCV's `Degree Name` and `Specialization` (bilingual,
  near-empty in the reference export, redundant with `degree_type`),
  `Degree Expected Date` (sparse; a blank `degree_end_date` already
  conveys "still in progress"), `Student Canadian Residency Status`, and
  `Project Description` (bilingual).

### teaching (handler: generic)

```yaml
name: teaching
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{course_label}-{start_date:year}"
  - "{course_label}-{start_date:month}"
fields:
  - {name: id,           generated: true}
  - {name: weight,       type: int}                      # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: course_label, required: true}                 # e.g. EDM1600, COM1001 — CCV has no equivalent, filled in manually
  - {name: title_en}
  - {name: title_fr}
  - {name: role, glossary: role}                          # free text, e.g. Professor
  - {name: organization, required: true, glossary: organization}  # resolved from CCV's refTable (see CCV export structure)
  - {name: department, glossary: organization}
  - {name: start_date,   type: date, precision: month, required: true}  # first month of this specific offering
  - {name: end_date,     type: date, precision: month, required: true}  # last month of this specific offering
dedup:
  - when: [{exact: course_label}, {exact: organization}, {overlap: [start_date, end_date]}]
    as: duplicate
```

- **One row per offering, not per course** — the same `course_label`
  legitimately repeats across rows for different years it was taught
  (e.g. 2022, 2023, 2025). `overlap` in the dedup rule catches an
  accidental re-entry of the same term without flagging genuine repeat
  offerings, including two terms of one year.
- CCV's "Course Development" records are the source (not "Program
  Development", which is service work — see the `service` schema); CCV
  itself only records one date per course record ("Date First Taught"),
  so importing multiple years taught, beyond the one CCV gives, is a
  manual follow-up, not something the importer can do alone. That date
  fills `start_date`; `end_date` has no CCV source, so an imported row
  fails lint until it is entered by hand.
- `description_en`/`description_fr` and `level` (undergraduate/graduate)
  are dropped, despite being present in CCV, as not worth tracking here.

### presentations (handler: generic)

```yaml
name: presentations
handler: generic
key: titled                        # a shared template, in parco.yaml
fields:
  - {name: id,        generated: true}
  - {name: weight,    type: int}                                        # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: title_en}
  - {name: title_fr}                                                    # usually only one filled
  - {name: language, vocab: language, language_of: title}   # the original's, when the two titles differ; the key uses it
  - {name: event_en}
  - {name: event_fr}                                                    # the edition, as cited — e.g. "ISEA2020", "92e Congrès de l'Acfas"; usually only one filled
  - {name: session_en}
  - {name: session_fr}                                                  # panel, colloquium or special session within the event, if any
  - {name: series}                                                      # the recurring event it's an edition of, e.g. "ISEA" — for grouping and counting, not displayed
  - {name: venue,     glossary: organization}                           # hosting institution, e.g. "Goethe-Institut"
  - {name: city,      required: true, glossary: city}                                        # e.g. "The Hague"
  - {name: country,   required: true, required_unless: {city: Online}, glossary: country}                                     # e.g. "Netherlands" — pre-populated in translations.csv at `init`, see Translations
  - {name: selection, vocab: selection}                               # invited / refereed / organized — blank = not decided
  - {name: role,      vocab: presentation_role}                       # speaker / organizer / moderator / facilitator
  - {name: format,    vocab: presentation_format}                     # talk / keynote / panel / round-table / workshop / poster
  - {name: start_date, type: date, precision: year, required: true}     # a year is enough; add month/day when known
  - {name: end_date,  type: date, precision: year}                     # multi-day events only; blank = a single day
  - {name: description_en}
  - {name: description_fr}
  - {name: moderators,      type: person_list}                            # who moderated the session; "Moderated by ..." on a CV
  - {name: co_presenters,   type: person_list}                            # "Last, First; Last, First"
  - {name: url}
require_one_of:
  - [event_en, event_fr]                                               # title is optional: a panel/festival may only have an event name
dedup:
  - when: [{fuzzy: [title_en, title_fr]}, {same_year: start_date}]
    as: duplicate
```

- `start_date` + optional `end_date` (was a single `date`), named like
  `exhibitions`/`curatorship`. A workshop or symposium can run over
  several days; a blank `end_date` means a single day, never "ongoing"
  — the starter view maps `end_date: "{end_date|start_date}"`, and
  `build` shows any range whose start equals its end as one date.
  CCV records only a year, so import leaves `end_date` blank.
- `start_date`'s `precision: year` — a floor, not a ceiling (see Category
  schemas above), so a month or full day is still fine when known. It
  was `month` (matching `grants.start_date`) until a real import: CCV's
  own `Presentation Year` is year-only and a real LaTeX CV dates talks by
  year, so ~90 of ~95 imported talks failed a month floor with no source
  to fix them from — permanent lint noise drowning out real gaps. The
  same reasoning lowered `exhibitions`, `curatorship`, `residencies`,
  `software` and `service` dates to `year`. `teaching` keeps `month` (the
  month identifies the term). `grants` kept `month` for currency
  conversion until it too was lowered to `year` (see grants above).
- **Event, session, series.** A presentation sits inside up to three
  nested levels, kept in separate fields the way conference databases
  separate them (Wikidata and DBLP split a conference series from each
  edition; Crossref records series and edition apart; schema.org nests
  `superEvent`/`subEvent`): `event` is the edition as you'd cite it
  ("ISEA2020", "92e Congrès de l'Acfas"), `session` the panel,
  colloquium or special session inside it, if any ("Matters Mattering:
  Collective Interactions and Play"), and `series` the recurring event
  it's an edition of ("ISEA", "Acfas"). Before `session` existed, a
  panel's name had to go in `event` beside the edition, or in `title`
  in place of the talk's own title. `series` isn't displayed (the
  edition's name already says it); it's for `stats --by series`,
  filtering, and spotting the same conference entered under different
  names. It's plain text with no glossary, since it's never shown and
  needs no translation. The session's kind ("panel", "colloque") has no
  field: `format` already describes your own contribution (a talk inside
  a panel), and the session's name is usually enough. `events` has
  `series` too, for an organized event that's an edition of a recurring
  one. CCV has a single "Conference / Event Name", so import fills
  `event` and leaves the other two blank.
- **`moderators`** names who moderated the session. The starter view gives
  it a line of its own, `"[[{label_moderated_by} {moderators_display}.]]"`,
  with the `moderated_by` label from `translations.csv`. If you moderated,
  that is your `role`.
- `title` follows the artworks pattern: CCV's single `Presentation
  Title` splits to `title_en`/`title_fr`, import fills the matching side
  and leaves the other blank. Unlike artworks, a title isn't required at
  all — a real CV lists panels and festival appearances by event only —
  so only `event` is under `require_one_of`, and the view names the entry
  `"{title|event}"`.
- **`location` split back into `city` + `country`** (see Translations
  for the full mechanism). This was tried both ways: originally two
  fields matching CCV's own split, then collapsed into one combined
  glossary value on the (mistaken) reasoning that a split "couldn't"
  handle a city name changing between languages (The Hague / La Haye)
  — it can, since `city` keeps the exact same glossary-backed,
  literal-fallback behavior on its own that the combined field had.
  Splitting back adds something the combined design genuinely couldn't
  do: `country` gets pre-populated automatically at `parco init` from a
  bundled EN/FR table (~195 countries, see Translations), so nearly
  every country already resolves correctly with zero manual work —
  `city` has no such bounded list and stays entirely manual, same as
  before. Rendered as `"{city}, {country}"` in `views.yaml`. CCV's
  fixed internal country list is not replicated in `vocab.yaml` —
  `country`'s own pre-populated glossary makes that unnecessary.
  `"Online"` (one of CCV's actual location values, entered in the free-
  text `City` field since CCV's own `Location` is a closed country
  list) writes into `city` as-is; `country` comes back blank from CCV
  for these rows. `country` is `required_unless: {city: Online}` on
  `presentations`, `exhibitions` and `curatorship`, so an online event
  needs no country, and `"{city}, {country}"` renders as just "Online"
  ("En ligne" via the `city` glossary): compound templates trim a
  separator left dangling by a blank field.
- `format` records what kind of session it was — a real CV tags
  nearly every entry this way ("Panel", "Round table", "Workshop"…),
  and it has no CCV equivalent, so import leaves it blank, except that
  CCV's `Keynote?` = Yes imports as `format: keynote`. A keynote was
  first a `keynote: true` flag beside `format`, dropped because it only
  ever applied to talks. A lecture or contributed paper is just a
  `talk`. `special-session` was dropped from the list: it described who
  organized the session, not what kind it was, so it migrates to
  `format: panel` (or `workshop`) with `role: organizer`.
- `format`, `selection` and `role` answer three separate questions, the
  way academic CVs (and tenure files especially) separate them: what
  kind of session it was, how you got on the programme, and what you did
  there. Two booleans for selection, or role notes in a description,
  can't be filtered into the usual sections ("Invited talks", "Refereed
  presentations", "Sessions organized", "Workshops given").
- `selection` (shared vocab with `publications` and `events`): `invited`
  — the organizers asked you; `refereed` — selected through a call with
  peer review or a jury; `organized` — your own or your organization's
  event, so nobody outside selected you (a round table at a symposium
  your network put on, even if you didn't organize that session); blank
  — neither (an open hackerspace evening), or not yet decided. Without
  `organized`, a talk at your own event could only be blank, which a
  tenure file can't tell from "not reviewed yet". It is named for what
  happened (the event was organized from inside), not for your part in
  it — that's `role`. Other names considered: `own-event`, `in-house`,
  `self-programmed`, `affiliated`, `hosted`.
  **Nested events:** `selection` follows the first outside gatekeeper.
  A colloquium your organization got accepted through a congress's call
  (a research network's colloquium at a national congress) makes a round table
  inside it `refereed`; a round table at a symposium your organization
  put on itself is `organized`. It replaced an `invited` boolean whose `false` mostly
  marked panels proposed through a call, i.e. refereed. Import maps
  CCV's `Invited?` = Yes to `invited` (same rule as `publications`,
  but CCV presentations have no `Refereed?`); `No` stays blank, since
  it can't tell refereed from neither. "Contributed" (submitted, lightly
  reviewed) was considered and left out: it's a sciences term that
  blurs into `refereed` in arts and humanities CVs.
- `role`: `speaker` (talk, panelist, round-table participant),
  `organizer` (proposed or organized the session *and* took part),
  `moderator` (moderated or chaired), `facilitator` (led a workshop).
  One value, not a list — organizing and speaking is the common case, so
  `organizer` implies taking part. `role` describes the session the row
  is about, never the enclosing event: speaking on a panel you didn't
  organize, at a symposium you did, is `speaker` here plus an `events`
  row for the symposium. Organizing a whole event — whether or not you
  spoke — goes in `events`; a session you organized and spoke in stays
  here as `organizer`, so it isn't recorded twice. A workshop you
  taught (rather than a conference workshop session) can stay here as
  `format: workshop, role: facilitator` or move to `teaching`/`outreach`
  — a case-by-case call. Not printed by the starter view; profiles
  filter on `selection`/`role`. CCV has no source, so import leaves it
  blank.
- `venue` (optional, `glossary: organization`, as on `exhibitions`) is
  the hosting institution, when it's worth naming beside the event.
- `Competitive?` is dropped — blank in 44 of 45 reference records.
- `Main Audience` (CCV's `researcher`/`knowledge-user`/`general-public`
  list) is dropped — not tracked here.

### press (handler: publications)

```yaml
name: press
handler: publications
key: given                         # typed on `add`, never generated or renamed
options:
  bib: reference/library.bib
  json: reference/library.json
fields:
  - {name: id,           generated: true}    # the citekey, typed on `add`: must resolve in the export;
                                                               # date, title, author and outlet all come from there
  - {name: weight,       type: int}                          # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: program}                                            # free text — the specific show/program, if any
                                                               # (blank for print/text pieces)
  - {name: description_en}
  - {name: description_fr}
```

- Zotero-backed like `review` and `catalog`: every press item, broadcast
  ones included, is expected to be in the citation export, so the date,
  title, author and outlet aren't stored here. The CSV holds a citekey (its `id`)
  plus what CSL-JSON has no field for: `program` and the descriptions.
- `build` reads an outlet from `container-title`, then `collection-title`,
  then `publisher`, and an author from `author`, then `editor`, `director`
  and `host`, since interviews are often catalogued with a director or
  host and no author (see `zotero_outlet`/`zotero_authors`).
- The view is a `NormalEntry`, unlike `review`'s `PublicationEntry`,
  because RenderCV rejects a `PublicationEntry` with no authors and some
  broadcast items have none at all.
- Sections sort with `order_by: zotero_date desc`, applied by `build`
  after the export is merged, since no date column exists to sort on.
  `lint` warns when a record has no `issued` date, for every category
  using this handler.
- No `type` field — CCV's Broadcast/Text distinction is captured well
  enough by `program` being blank for text pieces, without needing a
  controlled value; can be added later if needed.
- CCV import matches `Topic` plus the date's year to a citekey, keeping
  `Program` and `Description / Contribution Value`. A record with no
  match is flagged, not written, the same as `catalog`.

### review (handler: publications)

```yaml
name: review
handler: publications
key: given                         # typed on `add`, never generated or renamed
options:
  bib: reference/library.bib
  json: reference/library.json
fields:
  - {name: id,       generated: true}    # the citekey, typed on `add`: must resolve in the export
  - {name: weight,   type: int}             # optional; higher = appears earlier, refines/overrides date-based ordering
```

A review of your work, authored by someone else — same shape as
`publications` (title/authors/venue/year read from Zotero via citekey,
DOI+fuzzy-title dedup), just a different table, since these aren't your
own authored output. No CCV equivalent (CCV tracks your own
contributions, not third-party reception of them) — Zotero-only.

### catalog (handler: publications)

```yaml
name: catalog
handler: publications
key: given                         # typed on `add`, never generated or renamed
options:
  bib: reference/library.bib
  json: reference/library.json
fields:
  - {name: id,       generated: true}    # the citekey, typed on `add`: must resolve in the export
  - {name: weight,   type: int}             # optional; higher = appears earlier, refines/overrides date-based ordering
```

An exhibition/museum catalog that documents your work as part of an
exhibition or body of work, generally not authored (or co-authored) by
you. Same reasoning and handler reuse as `review`. No CCV equivalent.

### education (handler: generic)

```yaml
name: education
handler: generic
key: "{organization:2}-{degree_type}-{start_date:year}"
fields:
  - {name: id,                generated: true}
  - {name: weight,            type: int}                             # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: degree_type,       required: true, vocab: degree_type}     # bachelors / bachelors-honours / masters / doctorate / postdoc — shared vocab with students
  - {name: degree_name_en,    required: true}
  - {name: degree_name_fr,    required: true}                         # e.g. "Ph. D. Humanities" / "Ph. D. Sciences humaines"
  - {name: specialization_en}
  - {name: specialization_fr}                                         # e.g. "Fine Arts" / "Beaux-arts"
  - {name: organization,      required: true, glossary: organization}  # resolved from CCV's refTable
  - {name: degree_status,     required: true, vocab: degree_status}   # completed / in-progress / withdrawn / all-but-degree — shared vocab with students
  - {name: start_date,        type: date, precision: month, required: true}
  - {name: end_date,          type: date, precision: month}           # blank = ongoing
  - {name: thesis_title}                                              # no translation; blank for degrees without a thesis (e.g. postdoc, bachelor's)
  - {name: advisor}                                                    # free text — CCV's Supervisors sub-record (name+dates) is joined into this one field on import
  - {name: note_en}
  - {name: note_fr}                                                    # e.g. "Completed with honours"
dedup:
  - when: [{exact: organization}, {exact: degree_type}, {same_year: start_date}]
    as: duplicate
```

- `degree_type`/`degree_status` deliberately reuse the same vocab lists
  as `students.degree_type`/`students.degree_status` — same real-world
  concept (degree types and outcomes), just applied to you instead of
  someone you supervised, so one `vocab.yaml` entry serves both schemas.
- `degree_name` and `specialization` are kept as two fields, matching
  CCV, even though the CV typically renders them combined (e.g.
  "Humanities (Fine Arts)") — that combination is a `views.yaml`
  rendering concern, not a schema one.
- **Dropped:** CCV's `Other Organization`/`Other Organization Type`
  (organization resolves via `refTable`), `Degree Expected Date`
  (mirrors the same drop in `students`), and "Transferred to PhD
  without completing Masters?" — all blank across all 5 reference
  records.
- `advisor` is free text (not structured per-person), consistent with
  how other schemas keep named collaborators as plain text rather than
  their own rows.

### positions (handler: generic)

```yaml
name: positions
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{organization:2}-{start_date:year}"
  - "{organization:2}-{title:2}-{start_date:year}"
fields:
  - {name: id,               generated: true}
  - {name: weight,           type: int}                             # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: type,             required: true, vocab: position_type}   # academic / non-academic / affiliation
  - {name: title_en}
  - {name: title_fr}
  - {name: organization,     required: true, glossary: organization}  # free text — CCV mostly supplies "Other Organization" here, not the refTable
  - {name: unit, glossary: organization}                                # free text — narrowest group: a lab, department, company division
  - {name: parent_unit, glossary: organization}                         # free text — the level above `unit`, e.g. a school or faculty
  - {name: position_status,  vocab: position_status, skip_when: {type: affiliation}}  # e.g. full-time / part-time
  - {name: start_date,       type: date, precision: month, required: true}
  - {name: end_date,         type: date, precision: month}            # blank = ongoing
  - {name: description_en}
  - {name: description_fr}                                            # free-form, e.g. the research project a research-assistant post was for
require_one_of:
  - [title_en, title_fr]
dedup:
  - when: [{exact: organization}, {fuzzy: [title_en, title_fr]}, {overlap: [start_date, end_date]}]
    as: duplicate
```

- One category unified with a `type` (academic/non-academic/affiliation),
  the same unify-with-type pattern as `service`/`outreach`. CCV's
  `Leaves of Absence` record type is **not** included — only 1 reference
  record, and it's a genuinely different shape (a sabbatical, not a
  position held) not worth building for now.
- `organization` is free text rather than resolved-only-via-`refTable`
  — checked against the data: non-academic and affiliation rows almost
  always use CCV's free-text `Other Organization` field instead (Hexagram,
  mXlab, Perte de Signal, Koumbit aren't in CCV's institution list), so
  the importer should read whichever CCV field actually has a value.
- `unit` and `parent_unit` are deliberately neutral: positions sit in
  labs, departments, company divisions and research centres as well as
  faculties, and a CV lists these narrowest to broadest with no labels,
  so the schema doesn't record what kind of group each one is. Two
  levels below `organization` are enough; a longer chain drops its
  broadest level. Import maps CCV's `Department` (or `Unit / Division`)
  to `unit` and `Faculty / School / Campus` to `parent_unit`, promoting
  the faculty to `unit` when a record has no department. They stay
  separate rather than merged because each is backed by the glossary
  on its own, and CCV fills both at once in most academic records.
- **Dropped:** `Academic Rank`, `Tenure Status` and tenure dates.
- `description_en`/`description_fr` hold the free-form text a real
  LaTeX CV attaches to positions (the research project behind a
  research-assistant post, a founding role at a cooperative). CCV's own
  `Work Description`/`Activity Description` would map here but is 0%
  filled across all 26 reference records regardless of type, so import
  leaves it blank and the text is entered by hand. Teaching and service
  lines that a LaTeX CV often folds into a position's text belong in
  `teaching`/`service` instead.
- `title` is bilingual (`title_en`/`title_fr`), even though CCV's
  academic/non-academic subtypes use a single string (`Affiliations`
  is already bilingual in CCV). Unlike `education`'s
  `degree_name_en`/`degree_name_fr` (both `required: true`, since
  CCV's Degree Name field is genuinely bilingual there), `title_en`/
  `title_fr` here use `require_one_of` — matching `artworks`/
  `presentations` — since the importer can only ever fill one side per
  record.

### recognitions (handler: generic)

```yaml
name: recognitions
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{name:2}-{date:year}"
  - "{name:2}-{organization:2}-{date:year}"
fields:
  - {name: id,               generated: true}
  - {name: weight,           type: int}                                # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: recognition_type, required: true, vocab: recognition_type}   # citation / distinction / prize
  - {name: name_en}
  - {name: name_fr}                                                     # free text — usually only one filled, see require_one_of
  - {name: organization,     required: true, glossary: organization}  # free text — refTable or "Other Organization" fallback, same pattern as positions/education
  - {name: role,             vocab: recognition_role, default: recipient}  # recipient / educator — for an award given to a student you supervised
  - {name: date,             type: date, precision: month, required: true}
  - {name: end_date,         type: date, precision: month}              # blank for one-time citations; set for fellowship-like awards with a disbursement period
  - {name: amount,           type: number}
  - {name: currency,         default: $currency.default}
  - {name: description_en}
  - {name: description_fr}
require_one_of:
  - [name_en, name_fr]
dedup:
  - when: [{exact: organization}, {fuzzy: [name_en, name_fr]}, {same_year: date}]
    as: duplicate
```

- `name` is a bilingual pair (`name_en`/`name_fr`) under
  `require_one_of`, like titles elsewhere — an award usually has an
  official name in each language ("Doctoral Award of Excellence" / "Prix
  doctoral d'excellence"), but CCV's `Recognition Name` is one
  single-language string, so import fills only the export's side.
- `recognition_type` (Citation/Distinction/Prize-Award) is a small,
  confirmed set from the reference export (all 7 records fall into one
  of three values).
- `end_date` and `amount`/`currency` are only set together, and only for
  3 of the 7 reference records — the ones that are effectively
  fellowship-like awards with a disbursement period (a postdoctoral
  fellowship, a doctoral award, an entrance scholarship), as opposed to
  a one-time citation/mention with neither. `amount`/`currency` follow
  the same shape as `grants`, so the same currency-conversion machinery
  (see Currency conversion) applies without change.
- `description_en`/`description_fr` are genuinely used (7/7 in the
  reference export, once the bilingual-extraction bug above was fixed)
  — unlike `positions`, where the equivalent field really was unused.
- `role` defaults to `recipient` so it rarely needs setting; `educator`
  is the one real exception the LaTeX CV shows (an award given to a
  student you supervised, with you credited as their mentor).
- `organization` follows the same free-text-with-refTable-or-fallback
  pattern as `positions`/`education`, since CCV again mixes the two
  sources across records.

### exhibitions (handler: generic)

Maps from CCV's Artistic Exhibitions (see CCV export structure, above)
— the single largest record chain in a real export (43 records) — with
`title_en`/`title_fr`, `event`, and `curator` left blank on import for
manual completion afterward. Only `city`/`country` have an effective
CCV source, despite CCV having no dedicated fields for them either —
see the bullet below.

```yaml
name: exhibitions
handler: generic
key: titled                        # a shared template, in parco.yaml
fields:
  - {name: id,           generated: true}
  - {name: weight,       type: int}                                # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: title_en}
  - {name: title_fr}                                                # usually only one filled
  - {name: language, vocab: language, language_of: title}   # the original's, when the two titles differ; the key uses it
  - {name: event, glossary: organization}                              # free text — festival/series, e.g. "MUTEK Forum"
  - {name: venue, glossary: organization}                              # free text — hosting institution, e.g. "National Gallery"
  - {name: city,         required: true, glossary: city}
  - {name: country,      required: true, required_unless: {city: Online}, glossary: country}                              # pre-populated in translations.csv at `init`, see Translations
  - {name: curator}                                                  # free text — credited curator(s)
  - {name: start_date,   type: date, precision: year, required: true}
  - {name: end_date,     type: date, precision: year, required: true}  # same as start_date for a single-day event
  - {name: format,       vocab: exhibition_format, default: exhibition}  # blank counts as exhibition; showcase/performance get their own CV sections
  - {name: artworks,     titles_in: artworks}                      # titles of the works shown, `;`-separated; lint warns on a title not in artworks
  - {name: comment,      type: text}
require_one_of:
  - [event, venue]                                                   # title is optional: festival appearances are named by event
dedup:
  - when: [{fuzzy: [title_en, title_fr]}, {fuzzy: [event, venue]}, {same_year: start_date}]
    as: duplicate
```

- `format` (`exhibition_format: [exhibition, showcase, performance]`) sorts
  the rare non-exhibition rows into their own CV sections: a showcase is a
  one-day presentation of a work (e.g. closing a residency), a performance
  a live piece. The starter `views.yaml` has an `exhibitions`, `showcases`
  and `performances` view over this one category, each with a `filter`; an
  online exhibition stays an exhibition, with `city: Online`.
- `artworks` is a soft link (`titles_in: artworks`), not printed by the
  starter views.

- `city`/`country` are each their own glossary-backed field (see
  Translations) — `country`'s translations are pre-populated
  automatically at `init`, `city`'s stay manual. CCV itself has no
  separate City/Country field for exhibitions (unlike `presentations`),
  so both arrive baked into the single free-text `Venue` value — import
  splits them back out (see the `_split_venue_city_country` note under
  Import) when the raw value follows one of a few known conventions
  ("Venue, City, Country", "Venue (City, Country)", "Venue; City,
  Country"), verified against a real ~43-record export (27 matched the
  comma form outright; the other 16 are left as a single `venue` string
  with `city`/`country` blank, same as any other required-field gap
  `parco lint` catches afterward).
- `title_en`/`title_fr` are always left blank on import, deliberately:
  CCV's "Title of Work" and "Contributors" name the *artwork* shown, not
  the exhibition itself, and that's already `artworks.csv`'s own data —
  importing it again here under an exhibition's own title (or a
  `co_authors` field) would duplicate `artworks.csv` under a label that
  misrepresents what the data means. CCV has no field for an
  exhibition's own name at all, so this is genuinely manual, same as
  `event`/`curator`.
- Scoped strictly to exhibitions **you exhibited in** — no `role`
  field; a separate `curatorship` category below covers when you were
  the curator instead.
- Modeled as a **date range** (`start_date`/`end_date`), not a single
  point in time like `artworks` — the LaTeX source's own comments show
  real multi-month exhibition runs (e.g. a show spanning several
  months), unlike a single performance date. CCV has no end-date field
  for exhibitions at all, so `end_date` is always blank on import and
  each imported row fails lint until it is entered by hand.
- `event`/`venue` are kept separate (a festival like MUTEK is not the
  same thing as the gallery hosting a given show within it) but neither
  is individually required — `require_one_of` covers the common case
  where historically only one was tracked.
- `title_en`/`title_fr` are optional (only one side is usually filled,
  and festival participations often have no exhibition title at all — a
  real CV had 14 such entries); the view names the entry
  `"{title|event|venue}"`, so it always has a heading.

### curatorship (handler: generic)

Same shape as `exhibitions` — a curated show is still an exhibition,
just one where you're credited as curator rather than as the exhibiting
artist, so it gets its own table rather than a `role` field mixed into
`exhibitions`.

```yaml
name: curatorship
handler: generic
key: titled                        # a shared template, in parco.yaml
fields:
  - {name: id,           generated: true}
  - {name: weight,       type: int}                                # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: title_en}
  - {name: title_fr}
  - {name: language, vocab: language, language_of: title}   # the original's, when the two titles differ; the key uses it
  - {name: event, glossary: organization}
  - {name: venue, glossary: organization}
  - {name: city,         required: true, glossary: city}
  - {name: country,      required: true, required_unless: {city: Online}, glossary: country}                              # pre-populated in translations.csv at `init`, see Translations
  - {name: curator}                                                  # free text — co-curator(s), if any (your own curatorial role is implicit)
  - {name: start_date,   type: date, precision: year, required: true}
  - {name: end_date,     type: date, precision: year}
require_one_of:
  - [event, venue]                                                   # title is optional: festival appearances are named by event
dedup:
  - when: [{fuzzy: [title_en, title_fr]}, {fuzzy: [event, venue]}, {same_year: start_date}]
    as: duplicate
```

### events (handler: generic)

Events you organized — conferences, symposia, colloquia, study days,
seminar series — related to `presentations` the way `curatorship` is to
`exhibitions`: a separate table for when you're credited as organizer
rather than as presenter.

```yaml
name: events
handler: generic
key: titled                        # a shared template, in parco.yaml
fields:
  - {name: id,            generated: true}
  - {name: weight,        type: int}                                # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: title_en}
  - {name: title_fr}                                                # the event's own name — usually only one filled
  - {name: language, vocab: language, language_of: title}   # the original's, when the two titles differ; the key uses it
  - {name: event_en}
  - {name: event_fr}                                                # enclosing event, if any (e.g. a colloquium inside a congress)
  - {name: series}                                                  # the recurring event it's an edition of, if any — for grouping and counting, not displayed
  - {name: format,        vocab: event_format}                      # conference / symposium / colloquium / study-day / workshop / seminar-series / festival / exhibition / program
  - {name: organization,  glossary: organization}                   # who officially organized it, e.g. a research centre or network
  - {name: role,          glossary: role}                           # free text — your part, e.g. "Co-organizer, as co-director"
  - {name: selection,     vocab: selection}                         # refereed when accepted through a call; organized when nobody outside selected it
  - {name: venue,         glossary: organization}
  - {name: city,          required: true, glossary: city}
  - {name: country,       required: true, required_unless: {city: Online}, glossary: country}
  - {name: start_date,    type: date, precision: year, required: true}
  - {name: end_date,      type: date, precision: year}              # multi-day events; blank = a single day
  - {name: co_organizers, type: person_list}                        # "Last, First; Last, First"
  - {name: description_en}
  - {name: description_fr}
  - {name: url}
  - {name: comment,       type: text}
require_one_of:
  - [title_en, title_fr]
dedup:
  - when: [{fuzzy: [title_en, title_fr]}, {same_year: start_date}]
    as: duplicate
```

- Added after the v1 design was otherwise complete, when sorting real
  presentations into invited/refereed showed that organizing an event
  had nowhere to go: `service` (type / role / organization / dates /
  detail) has no event name, place, URL or co-organizers, and
  `presentations`' `role: organizer` means you also took part.
- `organization` is who officially organized it and `role` your part in
  that, since the two often differ: a symposium organized by a research
  network you co-direct, programme built with a coordinator and a
  scientific committee, is `organization: <the network>`, `role: Co-director`.
- `selection` uses the shared vocab: `refereed` when the event itself
  went through a call (a colloquium accepted by a congress), `organized`
  when nobody outside selected it. Same nested rule as `presentations`.
- Scope: whole events only. A panel or session you organized and spoke
  in stays in `presentations` (`role: organizer`); serving on a
  scientific or programme committee stays in `service` (`committee`).
- Speaking at an event you organized is two rows — one here, one in
  `presentations` — with no link between them (no cross-references in
  v1); a CV lists them in separate sections anyway.
- CCV has an "Event Administration" section that would map here; the
  reference export has no such records, so there is no importer yet.

### residencies (handler: generic)

No CCV equivalent. Simpler than `exhibitions` — every LaTeX entry is
just organization + place + year(s), no title/curator/event needed (the
organization name doubles as the program name).

```yaml
name: residencies
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{organization:2}-{start_date:year}"
  - "{organization:2}-{start_date:month}"
fields:
  - {name: id,           generated: true}
  - {name: weight,       type: int}                             # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: organization, required: true, glossary: organization}  # free text — e.g. "Hexagram", "LABoral"
  - {name: city,         required: true, glossary: city}
  - {name: country,      required: true, glossary: country}                          # pre-populated in translations.csv at `init`, see Translations
  - {name: start_date,   type: date, precision: month, required: true}
  - {name: end_date,     type: date, precision: month, required: true}
dedup:
  - when: [{exact: organization}, {overlap: [start_date, end_date]}]
    as: duplicate
```

### software (handler: generic)

No CCV equivalent, grounded in the LaTeX CV's "Software development"
section (6 entries).

```yaml
name: software
handler: generic
key: "{title:2}-{start_date:year}"
fields:
  - {name: id,             generated: true}
  - {name: weight,         type: int}                             # optional; higher = appears earlier, refines/overrides date-based ordering
  - {name: role,           required: true, vocab: software_role}   # lead-developer / co-developer / developer / contributor
  - {name: title,          required: true}                         # project name, e.g. "Plaquette" — a proper noun, no translation
  - {name: description_en, required: true}
  - {name: description_fr, required: true}                         # e.g. "open source framework for creative physical computing" / French
  - {name: start_date,     type: date, precision: year, required: true}
  - {name: end_date,       type: date, precision: year}           # blank = ongoing
  - {name: url}
dedup:
  - when: [{fuzzy: title}, {overlap: [start_date, end_date]}]
    as: duplicate
```

- `title` is a single field, not `title_en`/`title_fr` — a project
  name like "Plaquette" or "MapMap" doesn't get translated, unlike
  `description`, which genuinely is bilingual in all 6 reference
  entries (unlike `artworks`/`exhibitions`, where titles are the
  untranslated part and descriptions are the bilingual part — the
  opposite split, but the same underlying principle: only translate
  what's actually written in two languages).
- `role` is confirmed from the user's own `.trsl` glossary: exactly
  `Lead developer`/`Co-developer`/`Developer`/`Contributor`, no other
  values in decades of entries.
- `url` is set for 3 of 6 reference entries (the singular, nameable
  projects); the other 3 (a general "several libraries for Arduino"
  entry, a list of contributed-to frameworks) don't have one clean URL,
  which is fine since it's optional.

### organizations (handler: generic)

Recurring institutions referenced from other categories (funders,
venues, employers), entered once with what other rows look up about
them. Each row's `id` is the short value other categories store
(often an acronym such as `SSHRC`); the EN/FR names stay in
`translations.csv` as `organization` glossary rows with that same id,
so the glossary and the lookup share one key. No CCV equivalent and no
starter view: it is reference data for `lookups:`, not a CV section.

```yaml
name: organizations
handler: generic
key: given                         # typed on `add`, never generated or renamed
fields:
  - {name: id,      generated: true}    # the value other categories store (e.g. a funder's acronym); also its `organization` id in translations.csv, which holds the EN/FR names
  - {name: weight,  type: int}
  - {name: type,    vocab: organization_type}           # university / research-council / arts-council / government / foundation / cultural-organization / company / other
  - {name: city,    glossary: city}
  - {name: country, glossary: country}
  - {name: url}
  - {name: comment, type: text}
list_fields: [type, city, country]
```

- The starter grants schema declares no lookup; a data repo adds
  `lookups: [{name: funder_type, table: organizations, match: funder,
  field: type}]` and replaces `organization_type` with its own list
  when it classifies funders differently.
- Values not yet migrated to keys keep working: a full name is a valid
  glossary id, and simply has no lookup value until it has an
  organizations row.

### skills (handler: generic)

No CCV equivalent found. One row per skill, not per skill-group —
the quirk is that some content translates (expertise areas, spoken
languages, soft-skill notes) and some doesn't (programming languages,
frameworks, platforms, software names — "Python" is "Python" in French
too).

```yaml
name: skills
handler: generic
key:                               # tried in order; the next one when the key is taken
  - "{name:2}"
  - "{name:2}-{category}"
fields:
  - {name: id,        generated: true}
  - {name: weight,    type: int}                              # optional; higher = appears earlier — the ordering mechanism here, since skills have no dates at all
  - {name: category,  required: true, vocab: skill_category}   # expertise / programming / framework / platform / software / spoken-language / other
  - {name: name_en}                                             # untranslated technical terms just go here, name_fr left blank
  - {name: name_fr}
  - {name: level,     vocab: language_level}                    # native / fluent / intermediate / basic — spoken-language only
require_one_of:
  - [name_en, name_fr]
dedup:
  - when: [{exact: category}, {fuzzy: [name_en, name_fr]}]
    as: duplicate
```

- No separate untranslated `name` field — since `require_one_of`
  already means only one side needs filling, an untranslated technical
  term (e.g. "Python") just goes in `name_en` and leaves `name_fr`
  blank, rather than needing a third field for that case.
- No dates — unlike every other category, skills aren't dated CV
  entries, so `weight` is the *only* ordering mechanism here (elsewhere
  it refines or overrides date-based order; here it's the whole story),
  matching how the original LaTeX lists them in a curated,
  non-alphabetical order.
- `level` only applies to `spoken-language` rows; blank otherwise.

**identity/personal-info config (not a CSV category)**: needed
regardless of category count — see Identity / personal-info config,
below Translations, for the confirmed design (name, alias,
address, phone, email, title, with three variants: artist/
job-application/academic).

### Currency conversion

Amounts can be converted to a reporting currency, mainly for statistics.

- **Config:** `parco.yaml` has `currency: {default: CAD, report: CAD}`.
  `default` is the `currency` field's default value; `report` is the
  currency statistics convert into. Both are configurable.
- **Rates are reference data, not a category:** a tracked
  `reference/rates.csv` in the data repo (`month, from, to, rate`) —
  grouped under `reference/` alongside other external-tool data the
  software consults but doesn't own as a category (e.g. a citation
  export, see "publications"). No data entry, no dedup.
- **Source:** the ECB's published historical euro reference-rate file
  (42 currencies against the euro, since 1999). `parco` downloads it,
  averages the daily rates per month, and writes monthly rows to
  `rates.csv`; cross-rates between two non-euro currencies are computed
  as `amount / rate_from × rate_to`. No conversion library is used —
  conversion has to run as a SQL join in DuckDB, and rates must be
  versioned in the data repo rather than embedded in a package.
  Currencies outside the ECB list are unsupported in v1.
- **Fetched on demand by whatever needs it:** `stats`, `build` and
  `query` (anything that reads a converted `amount_<report>` value)
  fetch before computing if a needed (currency, month) rate is missing,
  then proceed. Since the source is one bulk historical file rather than
  a per-date API, a fetch redownloads it, recomputes all monthly
  averages, and appends any new **complete months** not already in
  `rates.csv` — existing rows are never rewritten, so numbers already
  computed cannot change. New rates auto-commit to the data repo
  (`Updated exchange rates`). `parco refresh rates` runs the same fetch
  explicitly, with no other command involved.
- **`parco lint` stays network-free:** it only warns for each grant whose
  start month has no rate for its currency and names the grants — it
  never fetches. This keeps `lint` fast and reproducible for CI (see
  Testing & CI). `stats`/`build` print a one-line notice if, after
  fetching, an amount is still missing (e.g. the month hasn't ended yet),
  so totals are never silently understated.
- **Core boundary:** fetching lives in core as a function that returns a
  structured result (rows added, failure reason); the CLI reports it.
  Tests mock the HTTP call.
- **Convention:** a grant is converted at the monthly rate for its
  `start_date` month (always defined, since `start_date` is required; a
  year-only start is read as January, per the partial-date rule under
  Category schemas). One rate per grant, even over a multi-year term:
  `stats` spreads the converted amount across the years (see Stats),
  never re-converting each year's share at that year's rate.
- **Lookup:** a core `convert(amount, from, to, month)` function, plus a
  derived `amount_<report>` column (e.g. `amount_cad`) in the `grants`
  view, computed by joining on (currency, month) in DuckDB. Like the
  Zotero join, this is a join with reference data, not between tables.
- **Implementation:** `core/rates.py`.
  - `rates.csv` keeps every ECB currency, not just those in use (about
    10,000 rows for 1999 onward), so a new currency never needs a
    refetch; rates are written with 6 significant digits.
  - A month counts as complete once the ECB file has a later date, so
    the month still running is never averaged.
  - Which categories convert is decided by the schema (an `amount` plus
    a `currency` field), never by category name; the base
    `CategoryHandler` derives `amount_<report>` for them, so `stats`,
    `--filter`, `parco schema` and completion see it like any derived
    field. `parco query` gets the same column from a DuckDB join on
    (month, currency) against the rates; a test checks both paths agree.
  - On-demand fetching only happens for **complete** months still
    missing a rate, so a grant starting this month doesn't trigger a
    download on every command; `query` only fetches when the SQL names
    the converted column. Notices go to stderr, keeping `query --format
    csv/json` output clean.
  - The auto-commit (`Updated exchange rates`) touches only
    `reference/rates.csv`, and is skipped when that file already had
    uncommitted changes (the rows are still written), or when the data
    dir isn't a git repo.
  - `build` doesn't fetch or expose converted amounts yet.
- **Missing rates:** the converted value is blank (NULL) and `parco lint`
  warns — surfaced at the sync lint gate. Nothing is guessed or
  estimated; it resolves automatically next time a rate-needing command
  runs after the month ends and ECB publishes (or immediately via
  `parco refresh rates`).

## Translations

- `translations.csv` — flat lookup table for **all** UI-facing strings, not just
  section titles: section names, field labels, category value labels.
  Fields: `id, category, en, fr` (category distinguishes e.g. `section`
  vs `role` vs `pub-type` so the flat table stays organized).
- **Missing translation = fail loudly** (or at minimum warn), never
  silently fall back to another language — checked by `parco lint`. This
  rule applies to `translations.csv`'s own finite set of UI-facing strings; it
  does **not** apply to per-row content fields on category data (see
  `require_one_of` under Category schemas), where a missing translation
  is often not an oversight at all.
- **`translations.csv` also serves as a content glossary**, not just UI chrome
  — e.g. `category: city` rows translate a single city name (id
  `the-hague`: en "The Hague", fr "La Haye"), the same pattern as the
  user's existing LaTeX `\gtr{}` glossary. A field declares which
  glossary it's backed by with `glossary: <category>` (parallel to
  `vocab: <name>` — see `city`/`country` on `exhibitions`,
  `curatorship`, `residencies`, `presentations`, rendered together as
  `"{city}, {country}"` in `views.yaml`); the
  value is looked up against `translations.csv` rows of that category
  when rendering, falling back to the literal text as typed when
  unmatched (an obscure place with no glossary entry) — the glossary is
  an enhancement, never a requirement, so an unrecognized value never
  blocks data entry. This is why the "missing translation" lint rule
  above doesn't extend to these fields: most places will never have a
  glossary entry, and that's expected, not an error. `parco lint` does
  still surface it, at `severity: warning` only (never affects `lint`'s
  exit code) — a glossary-backed field's value with no matching
  `translations.csv` entry is worth noticing before you build a
  French-language CV and it silently shows the English text, but never
  worth blocking on. `(category, id)` matching is case-insensitive
  throughout (`TranslationsTable`, and `add`/`edit`/`delete translation`)
  — "Montreal" and "montreal" are the same glossary entry, since a human
  would never expect capitalization alone to create two different
  places; the originally-typed casing is preserved for display, and
  `edit` never silently renames a glossary entry's stored casing.
- **`category: country` is pre-populated, `category: city` never is:**
  `city` and `country` are both plain glossary categories using the
  exact same lookup/fallback mechanism above — no separate code path
  for either — but `parco init` seeds `translations.csv` with ~195
  `category: country` rows up front, from a small EN/FR table bundled
  with `parco` itself (`starter_config/`, the same place `vocab.yaml`/
  `views.yaml` come from). Country names are a small, closed, and
  effectively unchanging set, so this makes nearly every country
  already resolve correctly with zero manual work. `city` has no such
  bounded list — there's no complete "every city in every language"
  table worth bundling — so it stays entirely manual, exactly as before
  the `location` split: you add an entry only for the specific cities
  that actually need one (most don't — "Paris"/"Berlin"/"Montreal" are
  the same in French), via the same `parco translation add city ...`
  command as any other glossary category. Because the seeded rows
  become part of *your* `translations.csv` the moment `init` copies
  them, a future `parco` release with corrected/expanded country data
  won't automatically reach an already-initialized repo — a rare,
  minor cost given country names essentially never change, not an
  ongoing sync mechanism this tool needs to build.
- **`category: organization`** backs every field naming an institution
  or venue: `organization` on `education`, `positions`, `teaching`,
  `service`, `outreach`, `recognitions` and `residencies`; `positions`'
  `unit`/`parent_unit` and `teaching`'s `department`; `grants.funder`;
  `students.institution`; and `event`/`venue` on `exhibitions` and
  `curatorship`. Institution names are a real bilingual pain point in a
  Quebec CV (Concordia University / Université Concordia, Canada
  Council for the Arts / Conseil des arts du Canada, Musée d'art
  contemporain de Montréal / Montreal Museum of Contemporary Art) that
  the user's LaTeX CV already handled with `\gtr{}` keys. Not
  pre-populated, same as `city`: the stored value is whatever name you
  type (conventionally the institution's own official name), and only
  names whose form differs between languages need a row.
- **`category: program` and `category: role`** cover the other short,
  repeated free-text values a bilingual CV renders in both languages:
  `grants.program` ("Concept to Realization" / "Du concept à la
  réalisation"), and `role` on `teaching`, `service` and `outreach`
  ("Evaluation committee" / "Comité d'évaluation"). They stay free text
  rather than `vocab:` lists for the reasons in each schema's notes;
  the glossary only supplies the other language's wording.
- **Managing translations:** `translations.csv` has no `categories/*.yaml`
  schema (it's a fixed shape: `id, category, en, fr`), so it gets its own
  small command group rather than reusing `add`/`edit`/`delete`/`list`:
  ```
  parco translation add <category> <id> [--en TEXT] [--fr TEXT]
  parco translation edit <category> <id> [--en TEXT] [--fr TEXT]
  parco translation delete <category> <id>
  parco translation list [--category TEXT] [--search TEXT]
  ```
  `(category, id)` is the composite key — `add` rejects a pair that
  already exists (use `edit` instead); `--en`/`--fr` prompt for the
  missing side when omitted (pre-filled with the current value on
  `edit`), so a translation can be entered in one language and completed
  later without `parco lint` being satisfied in between. Every write
  auto-commits, same as the category commands, reusing the same generic
  CSV-write and git-commit helpers (`core/entries.py`) rather than
  duplicating them.

## vocab.yaml (draft)

`language: [en, fr]` lists what a title can first have been written in.

Compiled from every `vocab:` reference across the 20 category schemas.
Two lists were found to disagree between two schemas that are meant to
share them (`degree_type`, `degree_status` — `students` vs. `education`
had drifted to slightly different comment text over the course of
drafting); reconciled here to one canonical list each, used by both.
Values are the union of what real CCV data showed, kept even where only
one schema's reference records happened to use them.

```yaml
publication_status: [submitted, under-review, accepted, in-press, published]
publication_type: [journal-article, conference-paper, book, book-chapter, report, thesis, magazine-entry, online-resource]

grant_role: [pi, co-pi, co-applicant, collaborator]
grant_status: [submitted, awarded, declined]

artwork_role: [author, collaborator]
artwork_status: [in-progress, completed]

presentation_format: [talk, keynote, panel, round-table, workshop, poster]
presentation_role: [speaker, organizer, moderator, facilitator]
selection: [invited, refereed, organized]                        # shared: publications, presentations, events
event_format: [conference, symposium, colloquium, study-day, workshop, seminar-series, festival, exhibition, program]
organization_type: [university, research-council, arts-council, government, foundation, cultural-organization, company, other]
exhibition_format: [exhibition, showcase, performance]

student_role: [principal-supervisor, co-supervisor]
degree_type: [bachelors, bachelors-honours, masters, doctorate, postdoc]        # shared: students, education
degree_status: [completed, in-progress, withdrawn, all-but-degree]              # shared: students, education

service_type: [graduate-examination, funding-review, manuscript-review, volunteer, membership, committee, program-development]

outreach_activity_type: [community-engagement, startup-involvement, technology-improvement, business-innovation, industry-consulting]
outreach_stakeholder: [general-public, private-nonprofit, utility, industry-association, industry-business]

position_type: [academic, non-academic, affiliation]
position_status: [full-time, part-time]

recognition_type: [citation, distinction, prize]
recognition_role: [recipient, educator]

software_role: [lead-developer, co-developer, developer, contributor]

skill_category: [expertise, programming, framework, platform, software, spoken-language, other]
language_level: [native, fluent, intermediate, basic]
```

Notes on values not directly lifted from a CCV `lov` list:

- `publication_status` and `publication_type` predate the CCV audit —
  `publication_type` is the CSL-type-derived list documented under
  `publications`'s `type_map`; `publication_status` keeps the original
  spec's four CV-readiness stages plus `in-press`, a real intermediate
  stage the original four didn't cover. `review`/`catalog` are excluded
  here since they moved to their own categories.
- `outreach_activity_type`/`outreach_stakeholder` are lightly
  generalized from the reference export's exact `lov` text (e.g.
  CCV's overly specific "Industry/Business-Medium (100 to 500
  employees)" collapses to `industry-business`, dropping the
  company-size qualifier — too granular for a personal CV tool, and
  not tracked anywhere else in this schema).
- `position_status` — `full-time`/`part-time` are confirmed from the
  reference export (4 and 7 records respectively); no third value was
  observed, so none is guessed here. `parco lint`/`vocab.yaml` are
  meant to be edited by hand as real gaps show up, so adding a value
  later (e.g. `casual`) is a one-line change, not a schema change.
- `presentation_format` has no CCV source; it's lifted from the
  session types a real LaTeX CV uses (see `presentations`).
  `presentation_role` has no CCV source either; `selection` is fed by
  CCV's `Invited?` (see `presentations`/`publications`).
- `recognition_type`'s `prize` collapses CCV's own `"Prize / Award"`
  label to one slug.
- `service_type`'s `manuscript-review` and `committee`'s `program-development`
  companion value have no reference-export record (see their schema
  notes) but are included as real, expected activities.

Not vocab-constrained even though `degree_type` might suggest it should
be: `organization`, `venue`, `city`, and other free-text fields
throughout — deliberately open, per each schema's own notes (too many
distinct real-world values to enumerate, e.g. every institution or
venue that's ever hosted something). `country` is the one exception
worth naming: still not `vocab:`-constrained (no hard rejection of an
unrecognized value), but its `glossary: country` pre-population means
it behaves like a soft, warn-only vocab in practice.

## Identity / personal-info config

Not a CSV category — a small singleton config, `identity.yaml` in the
data repo, holding what every CV needs regardless of section content:
name, alias, address, phone, email, homepage, and a job title. Grounded
in the LaTeX CV's own header, which has **three distinct variants**
(not one static block) depending on audience: artist-facing,
job-application, and academic/default — differing in email, address,
phone, and title.

```yaml
name:
  first: Jane
  last: Doe
alias: J. R. Doe               # shown as an "aka" note

variants:
  artist:
    email: contact@example.com
    homepage: example.com
    # no title — falls back to a generic "Curriculum Vitae" heading (from translations.csv), not a fake job title
  job-application:
    email: jobs@example.com
    homepage: example.com
    address_line1: "123 Example Street"
    address_line2: "Example City, EX"
    address_line3: "A1A 1A1 (Country)"
    phone: "+1 555-000-0000"
    title_en: "Associate Professor of Interactive Media"
    title_fr: "Professeure agrégée en Médias interactifs"
  academic:
    email: jane.doe@example.edu
    homepage: example.com
    address_line1_en: "456 Example Ave"
    address_line1_fr: "456 avenue Exemple"
    address_line2: "Department of Media, Example University"
    address_line3: "Example City, EX A2A 2A2 (Country)"
    phone: "+1 555-000-1111 ext 1234"
    title_en: "Associate Professor"
    title_fr: "Professeur agrégé"
```

(Real values — your own name, address, and contact info — go in the
actual `identity.yaml`, in the private data repo, not here.)

- Each `profiles/*.yaml` names which variant to use (e.g.
  `identity_variant: academic`) in its `meta` block.
- The rarer `\ifjss` legacy toggle in the LaTeX source (flipping to the
  birth name as primary) is deliberately **not** modeled — it's
  commented out in the user's own source and adds real complexity for a
  case not currently in use.

## Profiles

- YAML config files, one per CV variant/language combination
  (`profiles/academic-en.yaml`, `profiles/short-fr.yaml`, etc.).
- Each profile has `meta` (name, language, format, RenderCV theme,
  `identity_variant`, `output` — see below) and a `sections` list. Each
  section references a `source` (a named, fixed view over the data —
  never raw SQL in profile files), plus optional `filter` (simple
  key→value, not arbitrary SQL), `order_by`, `limit`, `group_by`,
  `citation_style`. A view can carry a `filter` too, merged under the
  section's, so one category can feed several views. A filter on a value
  that is a field's `default:` also matches blank cells. A blank cell
  also falls in the `subsections` group of its field's default.
- `subsection_of: <section id>` puts a section at the end of another, under
  its own title as a subsection heading, so one section can gather
  several categories. Both must use the same entry type.
- Section `title` is **not** hardcoded per profile — resolved from
  `translations.csv` via the section's `id`, keyed to `meta.language`.
- **Views are defined in `views.yaml` in the data repo**, not in code.
  Each named view maps to a table, its fields, and a RenderCV entry
  type (see views.yaml (draft), below). The tool ships a starter
  `views.yaml`; no category names are hardcoded.
- **`extends`:** a profile may name a base file (`extends: _academic`,
  resolving to `profiles/_academic.yaml`) holding everything that isn't
  language-specific — `meta.name`/`format`/`theme`/`identity_variant`
  and the full `sections` list. The language-specific profile itself
  then only needs `extends` plus `meta.language` (and anything else it
  genuinely wants to override). Merging is a single, shallow level — no
  chained `extends`, no per-section deep merge: `meta` merges key-by-key
  (the child overrides only the keys it sets — e.g. a language child
  setting only `meta.language` still inherits the base's `meta.name`/
  `format`/`theme`/`identity_variant` individually); every other
  top-level key (`sections`, ...) replaces the base's wholesale when
  present, otherwise the base's value is inherited untouched. A base
  file's leading underscore is a naming convention, not enforced — it's
  never meant to be built directly (it has no `meta.language`).
- **`meta.output`:** the base filename `parco build` writes to (the
  format's extension is added automatically, based on what's being
  built — never part of `output` itself). Supports the same `{field}`
  template substitution as `views.yaml`'s field mappings (see views.yaml
  (draft), below), resolved against the profile's own `meta` fields —
  e.g. `output: "cv-{name}-{language}"` on a base profile produces
  `cv-academic-en`/`cv-academic-fr` for each language child
  automatically, with nothing to override per child. Defaults to
  `"cv-{name}-{language}"` when omitted entirely.

Example:
```yaml
# profiles/_academic.yaml (a base — never built directly)
meta:
  name: academic
  format: pdf
  theme: sb2nov
  identity_variant: academic
  output: "cv-{name}-{language}"
sections:
  - id: publications
    source: publications
    filter: { type: [journal-article], status: [published] }
    order_by: year desc
    limit: 10
    citation_style: apa
```
```yaml
# profiles/academic-en.yaml
extends: _academic
meta:
  language: en
```

### Presentation options

A profile controls how a CV looks without new code:

- `meta.design` is passed to RenderCV as its `design` block (page,
  typography, templates, spacing), merged under `meta.theme`.
- `meta.theme` may name a custom RenderCV theme (`rendercv create-theme`)
  kept in the data repo as `themes/<name>/`; `build` copies it next to
  RenderCV's input. A variant's `extra:` block in `identity.yaml` reaches
  it as `design.extra`, for header details RenderCV's `cv` block rejects,
  so such a theme must declare an `extra` field.
- `date_style: year` (meta or section) shows dates as years, a range
  within one year as that year. `hide_repeated_dates: true` blanks the
  date under an entry with the same dates.
- A section's `subsections` splits it under subheadings, in the listed
  order: `field` names a column, or `zotero_type` for a citation-backed
  section, and each of `groups` gives an `id` (its title comes from
  `translations.csv`, category `subsection`) and the `values` it takes,
  compared to the stored value before any glossary. A row in no group
  fails the build rather than vanishing from the CV. Each heading is a
  `NormalEntry` flagged `subsection: true`, so a theme can style it.
- A section's `citation_style` (a bundled name or a `.csl` path relative
  to the data repo) adds `zotero_citation` to each row. Rendered one
  record at a time, so no `2025a` year suffixes appear.

Views have three helpers. `[[...]]` drops its literal text when every
field inside is blank. `{<field>_display}` is a `person_list` as "First
Last, First Last" or a `number` with thousands separators. `{label_<id>}`
is a `translations.csv` row of category `label`, so literal view text
stays translatable; it never counts as content inside `[[...]]`. A view's
`group_by` makes one entry per group, joining each field's distinct values
with commas.

A field marked `sentence: true` always ends in punctuation on a CV, whatever
the CSV holds. A blank end date reads as ongoing only when the schema allows
it: where `end_date` is required, lint flags the row, and a forced build
shows the start date alone.

## views.yaml (draft)

RenderCV's actual entry types and fields, verified against the
installed package source (RenderCV 2.8), not assumed from memory:
`EducationEntry` (institution, area, degree, +dates/location/summary/
highlights), `ExperienceEntry` (company, position, +same), `NormalEntry`
(name, +same), `PublicationEntry` (title, authors, summary, doi, url,
journal, +date only — no start/end range), `OneLineEntry` (label,
details — no dates), `BulletEntry` (bullet), `TextEntry` (a raw
string, not a structured entry).

**Mechanism:** each view maps a category's fields onto one entry
type's fields. A field value is either a literal field name (direct
copy) or a `"{field}"` template string (composed/formatted). A bare
`{title}` in a template auto-resolves to `title_en`/`title_fr` — or
just `title` if the field isn't a bilingual pair — based on the
profile's own language, the same resolution `translations.csv` already uses;
this is the general rule for every bilingual field, not something each
view has to spell out. A bare, single-placeholder template (`"{field}"`
with no surrounding literal text) whose resolved value is already a
Python list — not a string — passes that list through unchanged rather
than stringifying it; this is what lets `authors: "{zotero_authors}"`
populate `PublicationEntry.authors: list[str]` directly. Every other
template shape (a compound string mixing multiple `{field}`s and/or
literal text, or a value that isn't a list) always produces a string,
same as `highlights`' own list-of-separately-resolved-strings shape.
A placeholder can list fallbacks separated by `|` — `"{title|event|venue}"`
resolves to the first non-blank one — so a view can still name an entry
whose optional title is blank (a festival appearance listed by festival).
A fallback skips a value already printed earlier in the same template,
so `"**{venue|event}**[[, *{title|event}*]]"` names a festival with no
venue and no title once (`**Fest**`), and drops the optional segment
when nothing new is left for it. A placeholder with no fallbacks is
always printed, even if it repeats. A template's literal period after a
value that already ends with `.`, `?` or `!` is dropped
(`"**{title}**."` with a title ending in a period prints one period).
A compound template also trims separators left dangling at either end by
a blank field (`"{funder} — {role}"` with no role renders `FRQSC`, not
`FRQSC — `).

**Zotero-backed views (`publications`, `review`, `catalog`):** these
categories' `fields` templates reference the *resolved Zotero CSL-JSON
record*, not raw CSV columns — the row itself only really has its `id`, the
citekey. Before running the generic `{field}` template substitution
on such a row, `build` resolves it via the schema's own handler
(`PublicationsHandler.resolve()`, the same shared capability `parco
lint` already uses to validate citekeys) and merges a normalized subset
of the CSL-JSON record into the row under fixed keys the template
mapping can reference like any other field:
`zotero_title`, `zotero_authors` (the CSL-JSON `author` list of
`{family, given}` objects, converted to a Python `list[str]` of
`"Given Family"` strings — not joined into one string, so it maps
straight onto `PublicationEntry.authors: list[str]`, see Mechanism
above), `zotero_journal` (CSL-JSON's `container-title`), `zotero_doi`
(CSL-JSON's `DOI`), `zotero_url` (CSL-JSON's `URL`), `zotero_date`
(CSL-JSON's `issued.date-parts`, formatted to an ISO partial date
string). This
keeps the `{field}` template engine itself uniform — always a flat-dict
lookup, no branching on category — by pushing the one truly
category-specific step (Zotero resolution + shape normalization) into
`build`'s row-preparation step, gated on `isinstance(handler,
PublicationsHandler)`, before templating runs. A `citekey` that fails
to resolve (already an `error`-severity `parco lint` issue) means those
`zotero_*` keys are simply absent from the row — the affected fields
render blank rather than crashing, since `build` already refuses to run
past a lint error unless `--force`.

Entry type per category:

| Category | Entry type | Notes |
|---|---|---|
| publications, review, catalog | `PublicationEntry` | title/authors/journal/doi from Zotero via citekey |
| grants | `NormalEntry` | highlights: funder+role, amount+currency, co_investigators |
| artworks | `NormalEntry` | single `date` (production year); highlights: role, co_authors, collaborators |
| students | `NormalEntry` | start/end = supervision dates; highlights: degree_type/status, institution, thesis_title |
| teaching | `ExperienceEntry` | company=organization, position=course_label+title; start/end = first and last month of the offering |
| service | `ExperienceEntry` | company=organization, position=role; highlights: type, detail |
| outreach | `ExperienceEntry` | company=organization, position=role; summary=description (no highlights) |
| presentations | `NormalEntry` | `start_date`, `end_date` falling back to `start_date`; summary=event; highlights: venue, city, country |
| press | `NormalEntry` | name=zotero_title, date=zotero_date; highlights: zotero_author_text, zotero_outlet, program |
| education | `EducationEntry` | institution=organization, area=specialization, degree=degree_name; summary=thesis_title; highlights: advisor, note |
| positions | `ExperienceEntry` | company=organization, position=title; highlights: unit, parent_unit, position_status |
| recognitions | `NormalEntry` | highlights: organization, amount+currency, description |
| exhibitions, curatorship | `NormalEntry` | highlights: event, venue, curator |
| events | `NormalEntry` | `start_date`, `end_date` falling back to `start_date`; location; highlights: event, organization, co-organizers |
| residencies | `NormalEntry` | name=organization; no highlights needed |
| software | `NormalEntry` | summary=description; highlights: role, url |
| skills | `OneLineEntry` or `TextEntry` | **the one exception — see below** |

Worked example (`grants`):
```yaml
grants:
  source: grants
  entry_type: NormalEntry
  fields:
    name: "{title}"                        # resolves title_en/title_fr by profile language
    start_date: start_date
    end_date: end_date
    highlights:
      - "{funder} — {role}"
      - "{amount} {currency}"
      - "{co_investigators}"
```

Worked example (`publications`, Zotero-backed):
```yaml
publications:
  source: publications
  entry_type: PublicationEntry
  fields:
    title: "{zotero_title}"
    authors: "{zotero_authors}"
    journal: "{zotero_journal}"
    doi: "{zotero_doi}"
    url: "{zotero_url}"
    date: "{zotero_date}"
```

**`skills` is the one view that isn't a flat row-to-entry mapping.**
Every other view is 1:1 (one CSV row → one rendered entry); `skills`
has several rows per `category` value that need aggregating into one
entry per category, via `GROUP BY category` in the view — the row-level
data (one skill per row, matching everything else's grain) and the
rendered shape (one line per skill group) genuinely differ here:

```yaml
skills-terms:                              # programming / framework / platform / software
  source: skills
  filter: { category: [programming, framework, platform, software] }
  group_by: category
  entry_type: OneLineEntry
  fields:
    label: "{category}"                    # resolved via translations.csv, e.g. "Programming"
    details: "{name_en, joined by ', '}"   # GROUP_CONCAT over the group's rows, in row order
skills-language:
  source: skills
  filter: { category: [spoken-language] }
  group_by: category
  entry_type: OneLineEntry
  fields:
    label: "Languages"
    details: "{name_en} ({level}), joined by ', '"
skills-text:                               # expertise / other
  source: skills
  filter: { category: [expertise, other] }
  group_by: category
  entry_type: TextEntry
  fields:
    text: "{name_en, joined by '; '}"       # or name_fr, by profile language
```

## Citation formatting

- Standard stack: **CSL** (style definitions) + **citeproc-py**
  (rendering engine) — chosen over Pandoc's built-in citeproc because
  the job here is formatting *one citation at a time* from CSL-JSON,
  which citeproc-py does directly; Pandoc's citeproc operates on whole
  documents, so it would mean constructing a throwaway markdown
  document per citation and parsing the result back out. A normal pip
  dependency, like PyYAML/DuckDB — not an external CLI subprocess the
  way `rendercv`/Pandoc are.
- **Zotero + Better BibTeX auto-export** keeps a `.bib`/CSL-JSON file
  continuously in sync on disk — no manual export step required.
  Publications CSV stores a citekey as its `id` (linking to the Zotero/BBT record)
  plus fields Zotero doesn't track (CV-relevant flags). Grant
  association is deferred along with cross-references generally (see
  Explicitly deferred / out of scope for v1).
- **No standalone `parco cite` command.** Citation formatting surfaces
  entirely through `parco list <category> --format citation` (see
  CLI's "Data entry"), reusing `list`'s existing search/filter/sort
  rather than a parallel `--key`-based lookup mechanism — since the
  only sensible use case for citing something is citing an entry
  already tracked in your CV data, `list`'s search *is* the lookup.
  Zotero-backed categories only for v1, gated on `isinstance(handler,
  PublicationsHandler)` — concretely
  `publications`/`review`/`catalog`/`press` (all four declare
  `handler: publications`). Only
  `PublicationsHandler` implements citekey resolution today — the
  `Citable` protocol (see Category handlers) is declared but not
  implemented by anything yet. The category list this surfaces to a
  user is derived dynamically from which loaded handlers actually
  support resolution, never a hardcoded name list, so any future
  category picks this up automatically the moment that capability gets
  built, with no doc/code drift to fix later. `artworks` (which would need a
  synthesized CSL item from `co_authors`/`collaborators`/
  `identity.yaml` rather than a real Zotero record) is a separate,
  clean, deliberate follow-up, not built here either.
- **Bundled CSL styles**: `apa`, `chicago-author-date`, `mla` ship
  inside `starter_config/` (or a sibling `csl_styles/` — same "bundled,
  survives a pip install" requirement as `starter_config/`'s other
  content, see CLI's "Init"), so the common case needs no network
  access. `--style path/to/custom.csl` for anything else. Default style
  comes from `parco.yaml`'s `citation_style` key (e.g.
  `citation_style: apa`); `--style` overrides per-invocation; `apa` is
  the fallback if neither is set.
- **Terminal output uses Markdown-style markup** for italics/bold
  (`*Journal Name*`, not HTML tags or ANSI escape codes) — readable
  directly in a terminal, and pasteable into Markdown docs, GitHub, and
  most web forms/chat apps without garbling, unlike ANSI codes (which
  often leave literal escape sequences when pasted into a plain-text
  context) or raw HTML (unreadable as terminal text). citeproc-py's
  exact formatter mechanism for this (a built-in option vs. a small
  custom formatter) gets confirmed against the real installed package
  during implementation, not assumed here.
- **No doubled periods:** citeproc-py doesn't merge punctuation the way
  citeproc-js does, so a title that ends with its own period
  ("for the sleepers in that quiet earth.") came out followed by the
  style's period ("earth.."). Rendered citations and view templates both
  go through `core/punctuation.py`'s `collapse_doubled_periods`, which
  drops a period right after `.`, `?` or `!` (bold/italic markers or a
  closing quote may sit between) and leaves ellipses alone.
- **Known upstream limitation (citeproc-py 0.11.1, not a bug here):**
  the bundled Chicago and MLA styles set `initialize-with=". "` at the
  top-level `<style>` element but then try to turn it back off for most
  name elements via `initialize="false"`; citeproc-py's `Name.get_option`
  (`citeproc/model.py`) only ever consults `initialize-with`, walking up
  to the nearest `cs:citation`/`cs:bibliography` ancestor and ultimately
  the top-level `<style>` value — it never reads a local `initialize`
  attribute. So author given names render abbreviated to initials
  ("Doe, J.") in Chicago/MLA output even though those real styles want
  them spelled out in full ("Doe, Jane"). Verified empirically against
  the installed package; nothing to fix in this codebase.

## Output formats

- **PDF/Typst/HTML** via **RenderCV** (YAML data → chosen theme).
  RenderCV 2.8's own CLI (`rendercv render --help`, verified against the
  real installed package, not assumed) has no LaTeX output path at all
  — it renders through Typst, not LaTeX, so an earlier draft's "PDF/
  LaTeX/Typst/HTML" was simply wrong for this version.
- **DOCX** via **Pandoc**, converting RenderCV's Markdown output with a
  user-editable `reference.docx` for styling — some funding agencies
  require Word, not PDF. Pandoc is an external dependency (CI must
  install it on all three OSes).
- **Spike result (RenderCV 2.8 → Pandoc 3.11, a representative sample
  covering all entry types):** viable. Section/entry titles map to real
  Word `Heading 1`/`Heading 2` styles (restylable via `reference.docx`);
  bold/italic survive; DOI/URL links become real clickable Word
  hyperlinks, not plain text; highlight bullets use genuine Word list
  numbering (`w:numPr`), not literal dashes; numbered lists (patents,
  talks) renumber correctly even though RenderCV repeats `1.` for every
  item in the Markdown source; no stray empty paragraphs from the
  source's blank-line spacing; `OneLineEntry` (the shape `skills` uses)
  renders as one clean line — bold label, plain details.
  **One real limitation:** `EducationEntry`/`ExperienceEntry`/
  `NormalEntry`/`PublicationEntry` put each sub-field (location, date
  range, thesis/authors/DOI) on its own paragraph rather than composing
  them onto one compact line (e.g. "Princeton, NJ" and
  "Sept 2018 – May 2023" are two separate lines, not one joined by a
  separator) — content and structure are intact, but the DOCX reads
  more vertically spread out than a typical polished one-page CV.
  Acceptable for v1 as-is (funders generally need legible, correctly
  structured content, not a specific visual density); a cheap partial
  mitigation is a zero-space-after tweak on the `Body Text`/
  `First Paragraph` styles in `reference.docx`; a fuller fix (`parco`
  composing its own compact Markdown from view data instead of using
  RenderCV's literal `.md` file) is a bigger lift and a second render
  path to maintain — worth it only if a real funder submission is
  rejected or criticized for the spacing.
- **Markdown** (`--format markdown`), one file for an AI model: attached
  whole to a conversation, or split by a local RAG tool. `parco` composes
  it itself, without RenderCV or Pandoc: name, headline and contact
  details, the output name and build date, then `##` per section, `###`
  per subsection, and one line per entry, written like `list --format
  markdown`. A section with a `citation_style` prints the citation alone,
  or a note when the citekey isn't in the export. Every profile setting
  applies, `date_style` and `hide_repeated_dates` included; a profile meant
  for an agent leaves both out, so each entry carries its own full dates.
  `meta.theme` and `meta.design` have no effect here.

---

## Code architecture: modular core + thin interfaces

The CLI is one interface among several planned (CLI now; web API and/or
GUI later). To keep that possible without a rewrite, the codebase splits
into a **core library with no interface baked in**, and thin per-interface
clients that call into it.

- **Core layer never does interactive I/O** — no `print()`, `input()`,
  `sys.exit()`. Functions take structured arguments, return structured
  results, or raise typed exceptions (e.g. `DuplicateCandidates(matches=[...])`
  rather than printing a warning and prompting).
- **All prompting/confirmation/output formatting lives in the interface
  layer.** The entry form, the step-by-step prompts, the duplicate-match picker,
  the "Sync anyway? [y/N]" confirmation — all CLI-only. A future web API
  would return the same structured data (e.g. duplicate candidates as
  JSON) and let its own frontend decide how to ask the equivalent
  question.
- **Test for the boundary:** could a web API return this as JSON, or a
  GUI show it as a dialog, without touching this function? If yes → core.
  If the function's whole job is asking the user something and reading
  their answer → interface-layer only.

```
parcours/
  core/
    data.py           # CSV/DuckDB access, queries (implemented)
    schema.py         # categories/<name>.yaml loading (implemented)
    vocab.py          # loads/validates against vocab.yaml (implemented)
    translations.py   # translations.csv + glossary lookups (implemented)
    dates.py          # ISO partial dates (implemented)
    matching.py       # fuzzy string matching (implemented)
    validation.py     # common field validation (implemented)
    lint.py           # returns a list of LintIssue objects (implemented)
    entries.py        # add/edit/delete logic (implemented)
    draft.py          # what is invalid, missing or doubtful in an entry being written
    suggest.py        # suggested, similar and filled-in values, from existing entries
    repo.py           # data-repo discovery (implemented)
    handlers/         # per-category behavior: generic.py, publications.py (implemented)
    identity.py       # identity.yaml + variant resolution (planned, build)
    profiles.py       # profiles/*.yaml loading + `extends` merge (planned, build)
    views.py          # views.yaml loading (planned, build)
    build.py          # profile → RenderCV YAML → rendered output (planned)
    cite.py           # citeproc wrapper (planned)
    sync.py           # git operations, remote reconciliation
  cli/
    main.py       # Typer app — thin, owns all prompts/printing (implemented)
    form.py       # the full-screen form of add/edit (Textual, loaded only when it opens)
    form_widgets.py  # its fields: text with suggestions, lists of values, choices
    wizard.py     # plain questions (--plain, init, lint), search/pick, confirm+dedup
  web/            # future: FastAPI wrapping the same core functions
  gui/            # future: same core functions, different frontend
```

This is the standard hexagonal/ports-and-adapters pattern — no exotic
tooling required, just discipline about the boundary from day one.

## Testing & CI

- **pytest**, with unit tests against the core layer and integration
  tests against the CLI (using Typer's `CliRunner` to simulate input
  non-interactively).
- **All tests run against temporary, fixture-based CSVs/vocab/translations**
  — never real data. Core-layer tests never touch git or the real
  filesystem beyond a temp directory; sync/git tests use mocked git
  operations.
- Suggested layout:
  ```
  tests/
    unit/          # test_entries.py, test_dedup.py, test_lint.py,
                    # test_vocab.py, test_build.py, test_cite.py
    integration/   # test_cli_add.py, test_sync.py
    fixtures/      # sample_repo/ (a complete data repo, see below)
  ```
- **Cross-platform CI via GitHub Actions** (`.github/workflows/tests.yml`):
  `ubuntu-latest` / `macos-latest` / `windows-latest`, each with Python
  3.12 and 3.14, on every push to `main`, every pull request, and on
  demand (RenderCV 2.8 needs Python 3.12). Free on GitHub's public
  runners, since the code (not the data) is public. Pandoc isn't installed. Tests replace the RenderCV
  call, except one that has it write the sample CV's Typst source; no PDF
  is rendered.
- **Output encoding:** output redirected to a file or another program is
  always UTF-8, on every platform; a terminal keeps its own encoding.
- **Cross-platform-specific test worth including:** CSV read/write
  round-tripping and line-ending handling, since this is a common source
  of subtle Windows-vs-Unix bugs that unit tests on Linux alone won't
  catch.
- **Sample data repo** (`tests/fixtures/sample_repo/`): a complete data
  repo as `parco init` produces it, for an invented person, with rows in
  every category. pytest checks that it lints with no errors or warnings,
  that both its profiles build as Markdown, and that its schemas, vocab
  and views are identical to the starter config. CI also runs
  `parco lint`, `list` and `build` on it through the installed command.
  It has no `.git` of its own, so **writing commands must never be run
  inside it** (git would commit to the code repo): copy it to a temp dir
  first.

## CLI

Python-based (Typer), single package, no server/daemon — reads
CSVs + runs DuckDB fresh on each invocation, no persistent state to get
out of sync.

### Init
```
parco init [path]                          # defaults to cwd; wizard-driven
```
Scaffolds a brand-new parco data repo. Refuses if `path/parco.yaml`
already exists — re-running `init` to "add missing pieces" to an
existing repo isn't supported in v1; start fresh in a new directory or
edit files by hand. Also refuses (before any prompt) if `path` is the
parcours source checkout itself, or nested inside it — for an
editable/dev install, `parcours/`'s own files sit inside a real git
checkout, and `parco init .` run there would silently reuse that
checkout's own `.git` (see "Repo split" in CLAUDE.md: the code is
public, real CV data must live in a separate private repo). Detected
by walking up from the running package's own file location to find its
nearest `.git`, then checking whether the requested `path` is that
directory or below it; a normal packaged install has no such checkout
to collide with, so the check is a no-op there. Runs as a wizard (the same field-by-field,
confirm-before-write pattern as `add`/`edit` — see Data entry), asking
for:
- your name (first/last)
- one starting `identity_variant` name (default `"academic"`) plus its
  headline/title, email, phone (optional), homepage (optional)
- which language(s) you want profiles for: `en`, `fr`, or both
- your currency (e.g. `CAD`) — written to *both* `parco.yaml`'s
  `currency.default` and `currency.report` (see Currency conversion);
  diverge them later by hand if you ever report in a different
  currency than you're normally paid/funded in
- path to an existing citation export (CSL-JSON), if you already have
  one set up (optional — `[Enter]` skips and leaves the starter
  default, `reference/library.json`, in place). A real path here is
  written as a targeted text replace of the `json:` line in
  `publications.yaml`/`catalog.yaml`/`review.yaml` — not a full YAML
  re-dump, which would silently drop those files' hand-written
  comments — so it works regardless of whether the path is inside or
  outside the data repo, absolute or relative.
- a private git remote to back up to (optional), written to `sync.yaml`
  as `origin`. `init` never pushes; it points to `parco sync`.

**What gets written**, all folded into one `git init` + one commit
("Initialized parco data repo"):
- `parco.yaml` (the repo marker + `currency` config)
- all 20 categories, always, regardless of which you'll actually use:
  an empty (header-only) CSV under `entries/<name>.csv` plus a
  `categories/<name>.yaml` schema for each — an unused category costs
  nothing: `lint` has nothing to flag on an empty category, though
  `build` currently still emits an (empty) section heading for it
  rather than omitting it; that's a cosmetic gap in `build`'s own
  section-assembly step, tracked as a follow-up, not something `init`
  needs to work around
- `vocab.yaml`, `entries/translations.csv` — copied verbatim from the
  tool's bundled starter config, not wizard-generated (these are broad,
  reusable defaults, not personal to any one user); `translations.csv`
  additionally ships pre-populated with 209 `category: country`
  glossary rows (see Translations) — the ~195 sovereign states, plus a
  handful of official ISO long-form names and common acronyms (USA,
  UK, UAE, ...) that real-world data sources use in place of the short
  form — so `city`/`country`-backed fields on
  `presentations`/`exhibitions`/`curatorship`/`residencies` mostly
  resolve correctly with no manual translation work
- `views.yaml` — copied verbatim from the already-built
  `starter_config/views.yaml` (see Build)
- `identity.yaml` — generated from the wizard's name/variant answers
- `profiles/`: one language chosen → a single flat
  `profiles/academic-<lang>.yaml`; both chosen → a
  `profiles/_academic.yaml` base (`name`/`format`/`theme`/
  `identity_variant`/`sections`) plus `profiles/academic-en.yaml`/
  `academic-fr.yaml` children via `extends` (see Profiles) —
  exercising that mechanism from the very first repo a user creates,
  not only as a hand-written example

**New bundled starter content this requires** (doesn't exist as real
files yet — only as prose/YAML already fully drafted elsewhere in this
document): `starter_config/categories/<name>.yaml` (all 19),
`starter_config/vocab.yaml`, `starter_config/translations.csv`. These
get transcribed faithfully from this spec's Category schemas /
vocab.yaml (draft) sections, the same way `starter_config/views.yaml`
already was — no new schema design, just getting the already-agreed
shapes into real files `init` can copy.

### Build
```
parco build --profile <name> [--format pdf|typst|html|markdown] [--force] [--output-dir <dir>]
```
No `--lang` flag — a profile's own `meta.language` (and its filename,
by convention, e.g. `academic-en.yaml`) is the one source of truth for
which language it renders; `extends` (see Profiles) is how two
language variants share everything else without duplicating it.
`--format` stays independent of `--profile`/language, since output
format genuinely is a separate, later decision (the same profile might
reasonably be built as both PDF and — once supported — DOCX); it
defaults to the profile's own `meta.format` when omitted. Output lands
in a `build/` directory at the data repo's root by default (git-ignored
— rendered CVs are generated artifacts, not source data),
overridable with `--output-dir`.

**`build`'s pipeline, in order:** load the profile (resolving `extends`
if present) → run `parco lint` scoped to the categories the profile's
sections reference, aborting on any `error`-severity issue unless
`--force` (warnings, e.g. the `glossary:` check, never block) → load
`identity.yaml` and resolve the variant named by
`meta.identity_variant` into RenderCV's `cv:` name/email/phone/
location/social_networks → for each section, run its `filter`/
`order_by`/`limit` as a DuckDB query against the view's `source` table
(translated to parameterized `WHERE`/`ORDER BY`/`LIMIT` — never raw
SQL) → map each row to an entry dict via the view's `fields` (see
views.yaml (draft)): a plain field name copies directly, a `{field}`
template auto-resolves a bilingual pair by `meta.language` — falling
back to the other language if the profile's own is blank, the same
"never blank just from a language mismatch" principle the glossary
fallback already uses — and a `glossary:`-marked field resolves through
`TranslationsTable.resolve_or_literal` instead of the raw value (this
is `build` actually consuming the glossary mechanism, not just linting
it) → resolve each section's displayed title from `translations.csv`
by its `id` + `meta.language` (RenderCV's `sections` dict is keyed by
the literal displayed title, so this must happen before assembly) →
assemble the full RenderCV YAML (`cv`, `design: {theme: meta.theme}`,
minimal `locale`/`settings`) to a temp file → shell out to the
`rendercv render` CLI (an external dependency, like Pandoc — its PDF
path needs an extra `rendercv_fonts` package a plain `pip install
rendercv` doesn't pull in, so importing its internals directly would be
fragile against a package never meant as a stable public API),
targeting only the requested format's output flag (`--pdf-path`
etc., others disabled), writing to `meta.output`'s resolved filename.
`--format markdown` shares every step up to the resolved sections, then
writes the text directly instead of calling RenderCV (see Output formats).

`init`'s design is now complete too — see CLI's "Init": a wizard
(name, one identity variant, language(s), currency) that scaffolds a
fresh repo (`parco.yaml`, all 20 categories, `vocab.yaml`,
`translations.csv`, `views.yaml`, `identity.yaml`, `profiles/`) and
`git init`s it. It needs new bundled starter content that doesn't
exist as real files yet — `starter_config/categories/*.yaml` (19),
`starter_config/vocab.yaml`, `starter_config/translations.csv` — all
straightforward transcription from already-drafted sections of this
document, not new design.

**First-cut scope:** all 18 non-skills categories get real views (once
the pipeline above works for one category, the rest are config, not
new code or new risk). Also deferred: `docx` (rejected with a clear
"not yet supported" message pending the Pandoc integration this
already has a working spike for — see Output formats), and currency conversion (`grants.amount` renders
as-is; no `rates.csv`
fetching exists yet in any form).

### Query
```
parco query "<SQL>" [--format table|csv|json]
```
Runs directly against the CSVs via DuckDB (`ALL_VARCHAR`), the same
read path `list`/`lint` already use — no import step, no separate
database. **SELECT-only**: anything else (`INSERT`/`UPDATE`/`DELETE`/
`DROP`/`COPY`/...) is rejected with a clear error before it runs. Data
mutation stays exclusively through `add`/`edit`/`delete`, which
auto-commit to git — an ad-hoc write via `query` would touch a CSV with
no git-history undo path, since DuckDB has no idea `sync`/auto-commit
exist. `--format` defaults to a human-readable table; `csv`/`json` for
piping into something else. No citation-formatting support here (see
Citation formatting, under `list`) — a raw `SELECT` result carries no
schema/handler awareness to resolve a citekey against.

### Stats
```
parco stats <category> [--by <field>] [--of <field> [--stat <name>]... [--per year] [--no-spread]] [filtering options — see Filtering, below]
```
Without `--by`, prints just the number of entries that survive the
filters (`Total: 43`). With it, one `value: count` line per group,
ending with the same `Total:` line; `--by year` also prints a
`(no date): N` line for rows without a usable date, so the groups
always add up to the total.
Positional `<category>`, matching `list`/`add`/`edit`/`delete` (not a
`--type` flag). Counting is `SELECT <field>, COUNT(*) ... GROUP BY
<field> ORDER BY <field>` against the named category, applied *after*
whichever filtering options are given — `--by` aggregates whatever
subset of rows survives the filters, not the whole table (e.g. `parco
stats grants --by year --filter status=awarded` counts only awarded
grants, per year). `<field>` is validated against the
category's real schema fields, the same way `list --order-by` already
validates — an unknown field is a clean error, not a DuckDB traceback.
One special case: `--by year` is recognized whenever the category has
a `date` or `start_date` field, grouping by the year extracted via
`core/dates.py`'s existing `parse_partial_date` rather than the raw
string value (so `2024-03` and `2024-09` count as the same group) —
this is the flagship use case (a category with a real local date
field, per year — `publications`' and `press`' own dates live in
Zotero, not a local column, so `stats publications --by year` genuinely
doesn't apply to them) and worth a small special-case rather than making everyone
write `parco query` by hand for it. `--by` also accepts a handler's
derived fields (`CategoryHandler.derived_fields()` / `derive(row)`),
merged into the filtered rows before counting — currently just
`publications`' `type` from `type_map`, so `parco stats publications
--by type` gives counts per journal article, book chapter, etc. (rows
whose citekey doesn't resolve count under `(blank)`). It also accepts
the converted amount every category with `amount` + `currency` gets
(e.g. `amount_ca**Statistics on a number field.** `--of <field>` names a number field
(`type: number`/`int`) or the converted `amount_<report>`; `--stat`
(repeatable) picks what to compute on it: `sum`, `mean`, `median`,
`min`, `max`, `stddev` (sample, n−1), or `all`. With `--of` and no
`--stat`, it's `sum`; `--sum <field>` is shorthand for `--of <field>
--stat sum`. Rows with no value are left out of every statistic (never
read as 0) and counted on their own line: `Sum of amount_cad:
1,284,500.00`, `Mean of amount_cad: 42,816.67`, then `(4 entries with
no amount_cad, not counted)`. A statistic undefined for the values at
hand (anything on none, a standard deviation on one) prints as `—`.
With `--by`, each group line ends with its own statistics, `(amount_cad
sum: 1,500.00, mean: 750.00)`, plus `; N without` when some of the
group's rows have no value, or `(no amount_cad)` for a group with none
at all, so a missing amount never looks like a real zero. Summing a raw
`amount` mixes currencies unless a `--filter currency=…` narrows it,
which is why the converted field exists: `parco stats grants --filter
role=pi --filter status=awarded --by funder --of amount_cad --stat sum
--stat mean`. When a statistic or a group needs the converted field,
`stats` fetches missing rates first and prints a notice listing any
amount still unconverted (see Currency conversion).

**`--per year`** totals the `--of` field per year of the category's
date field first, then computes the statistics across those yearly
totals ("on average, $195k a year"), so its default statistic is `mean`.
A year with no value counts as 0 — leaving empty years out would
inflate every average — which makes the span explicit: the years of
`--after`/`--before` when given, otherwise the first through the last
year that has a value, printed as `Per year, 2015–2025 (11 years; a
year with no amount_cad counts as 0):`. Combined with `--by`, every
group is zero-filled over that same shared span, so groups stay
comparable.

**Spreading** (the default whenever the category has a `start_date` to
`end_date` range; `--no-spread` turns it off, `--spread` on a category
without that range is an error) divides each `--of` value across the
years from its start to its end, in proportion to the days falling in
each year, so a $300k three-year grant counts as about $100k a year
instead of $300k in its first — usually what a per-year figure means,
since that's how the money is paid out. Partial dates read as their
widest span (`2020-09`–`2022-08` is 4/24, 12/24 and 8/24); a row with no
usable end date (blank, or before its start) keeps its whole value in
its start year, with a notice counting those rows, since stretching a
fixed amount up to today would make the figure drift over time.
Spreading changes three things: `--by year` puts each share in its own
year, and a year's count becomes the entries active that year, marked
on the line (`2021: 10 active (amount_cad sum: …)`) since such counts
needn't add up to the total; `--per year` totals the shares; and
`--after`/`--before` keep every entry whose dates overlap them,
counting only the share inside them, rather than comparing the start
date alone. Without `--by year` or `--per year` and without bounds,
spreading leaves every value whole. It only applies with `--of`:
counting alone (`stats grants --by year`) still counts each entry in
its start year.

ed (see Currency
conversion).

### Schema (discovering categories and fields)
```
parco schema                         # every category, its entry count and date field
parco schema <category>              # its fields: type, required, allowed values, notes
parco schema <category> --format json
```
Lets a user find out what to type without reading `categories/*.yaml`.
For each field it shows the type; whether it's required (`yes`,
`generated`, or `unless <field>=<value>` for `required_unless`); its
allowed values (vocab name and values, glossary category, `true, false`
for a bool, the date precision floor); and notes for the special cases:
the category's date field (the one `--by year`/`--after`/`--before`
use) and handler-derived fields such as `publications`' `type` (listed
with their expected values from `derived_values()`; usable with
`--filter`, `--order-by` and `--by`, but not settable). It ends with any `require_one_of` groups and
the fields `--search` skips. The structured description comes from
`core/describe.py` (`describe_category`, `category_summaries`), the one
source shared by the three other discoverability aids below:

- **Errors suggest.** An unknown category, `--filter`/`--order-by`/
  `--by` field, or `add`/`edit` `--field` flag answers "Did you mean …?"
  (via `difflib`), lists the valid names, and points to `parco schema
  <category>`.
- **Incomplete commands show help.** `parco` alone, or a command that
  needs arguments and got none (`parco build`, `parco add`, `parco
  refresh`), prints its help with no error. Any other usage error
  (unknown command or option, missing argument) prints the help of the
  command concerned, then the error, both on stderr with exit code 2. A
  category typed as a command (`parco grants`) points to `parco list`
  and `parco schema`. Commands that work without arguments (`lint`,
  `list`, `schema`, `stats`…) still just run.
- **`--help` knows the category.** `list`, `stats`, `add`, `edit` and
  `delete` end their help with the fields of the category on the same
  command line (`parco stats grants --help`), or with the category names
  and a pointer to `parco schema` when none is given. `--help` fires mid-parse, before
  the category argument is stored, so the command class keeps the raw
  tokens to find it.
- **Shell completion.** Category arguments complete to category names;
  `--order-by` to fields; `--by` to fields plus `year` and derived
  fields; `--filter` to `field=` and then, after the `=`, to that
  field's vocab values (or `true`/`false`). The shell only asks parco
  for completions once a script is registered in its startup file, which
  a pip/pipx install can't do, so `parco init` ends by offering to run
  the same setup as `parco --install-completion` (default yes; skipped
  when the shell is unsupported or completion is already installed; a
  failed install is reported, never fatal). The `--field value` flags of
  `add`/`edit` are free-form extra arguments, so they don't complete.

All four fail quietly outside a data repo or on a broken config (no
completions, the generic help pointer), never with a traceback.

### Filtering (shared by `list` and `stats`)
```
--search "<text>"          # free-text substring across every field
--filter <field>=<value>   # exact match; repeatable — same field ORs its values, different fields AND together
--after <date>             # inclusive lower bound on the category's date field
--before <date>            # inclusive upper bound on the category's date field
```
`list` and `stats` take the same filtering options — `list` is really
just a query that happens to print rows instead of aggregating them,
so a second, differently-shaped filtering vocabulary for `stats` would
be pure duplication.

- **`--search`** is unchanged from `list`'s existing behavior: a
  case-insensitive Python-level substring scan across every field's
  value except `comment` (`wizard.py`'s existing `search_rows`), applied
  after the DB-level filters below.
- **`--filter <field>=<value>`** is exact-match, DB-level, via
  `core/data.py`'s existing `query_category_rows(filters=...)` — the
  same mechanism `build` already uses for a profile section's own
  `filter:` key. Repeating `--filter` for the *same* field ORs its
  values (`--filter status=published --filter status=in-press` →
  `status IN ('published', 'in-press')`); different fields AND
  together — matching `views.yaml`'s existing `filter: {field: [...]}`
  shape exactly, since a CLI flag here is just a more ad-hoc way to
  write the same thing a profile section already writes declaratively.
  A filter on a handler-derived field (`--filter type=book` on
  `publications`) can't run in SQL, since the value isn't in the CSV:
  the stored-field filters run first, then the handler's `derive(row)`
  fills in the derived values and `core/data.py`'s `filter_rows` applies
  the rest with the same OR/AND rules. `list --order-by` accepts derived
  fields the same way, and the summary line shows the derived fields
  used. The handler is only loaded when a named field isn't a schema
  field, since that can mean reading a large citation export. (Profile
  `filter:` keys in `build` don't support derived fields yet.)
- **`--after`/`--before`** are new: `query_category_rows` currently
  only supports exact-match `IN (...)`, not range comparison, so this
  needs a real (small) addition — a `>=`/`<=` clause against whichever
  field is the category's designated date field, using the same
  `date`/`start_date` auto-detection `stats --by year` and `init`'s
  generated `order_by` already use (worth consolidating into one
  shared `CategorySchema.default_date_field()` helper rather than
  re-implementing the same two-line check a third time). A category
  with neither field name rejects `--after`/`--before` with a clear
  error ("no date field to filter on"), the same way an unknown
  `--order-by` field already does.

### Data entry (form first, not flag-required)
```
parco add <category>                       # full-screen form; --plain asks one question at a time
parco add <category> --field value ...     # flags fill the form in advance, don't replace it
parco edit <category> --search "<text>"    # substring search, pick from numbered matches
parco rename <category> <old> <new>        # change one key (see Keys, under Category schemas)
parco rename <category>|--all --auto       # bring outdated keys in line with their templates
parco delete <category> --search "<text>"  # confirm once; git history is the undo mechanism
parco list <category>                             # read-only: a table of the category's list_fields
parco list <category> --fields <a,b,c>|all [--lang en|fr]  # other columns, for this call only
parco list <category> --order-by <field> [--desc] # read-only: sorted by any one field
parco list <category> --format citation [--style apa|chicago-author-date|mla|<path.csl>]
parco list <category> --format text|markdown [--view <view>] [--lang en|fr]
parco list <category> [filtering options — see Filtering, above: --search/--filter/--after/--before]
```
`list` is purely read-only and shares
`edit`/`delete`'s substring search. Its default `--format table` prints a
column-aligned table (the same layout as `parco query`) whose columns
are the schema's `list_fields` (see Category schemas); `--fields a,b,c`
replaces them for one call and `--fields all` shows every field. If
`--order-by` or a derived `--filter` names a field outside those
columns, `list` adds it, so the sort criterion is always visible.
`--lang` picks the language bilingual columns resolve to (default:
`parco.yaml`'s `language`, else `en`). When stdout is a terminal, long
cells are cut with `…` (widest column first) so the table fits; piped
output is never truncated. `parco.yaml` can set the default format —
`list: {format: text}` — which `--format` overrides; `text`/`markdown`
for a category no view reads fall back to the table. `--order-by` is
type-aware — numeric for `type: int`, chronological (via the same ISO
partial-date parsing used everywhere else) for `type: date`, otherwise a
case-insensitive string sort — and a blank/unparseable value always sorts
last regardless of `--desc`, rather than landing arbitrarily first or in
the middle. This is a simple, generic single-field sort for browsing data
day to day; it is not the `weight`-refines-date ordering `build`'s
`views.yaml`/profiles will eventually need (see `views.yaml (draft)`,
under Profiles) — that's a distinct, more opinionated ordering rule for
CV *rendering*, not for this ad hoc listing command.

**`--format citation`** (see Citation formatting, below, for the engine
and style details) composes with `--search`/`--filter`/`--after`/
`--before`/`--order-by` rather than replacing them — it changes how
each matched row prints, not which rows match. Only valid for a
category whose loaded handler actually implements citekey resolution
(`isinstance(handler, PublicationsHandler)` today — concretely
`publications`/`review`/`catalog`/`press` — see Citation formatting);
any other category exits cleanly with an error
naming which categories *do* support it, derived dynamically rather
than hardcoded, rather than a confusing empty/garbled attempt. A row
whose citekey
doesn't resolve in Zotero prints a clear inline note in its place
(`[citekey 'xyz' not found in citation export]`) instead of blocking the rest of
the listing — matches this codebase's general "never let one bad row
stop the others" posture (e.g. `build`'s Zotero merge leaves fields
blank rather than crashing).

**`--format text`** prints each matched row as one readable line, to paste
into an email or a form, e.g. `XPANSE, Abu Dhabi, United Arab Emirates,
Nov 20–22, 2024.` It adds no per-category formatting of its own: rows go
through the same `views.yaml` field mapping and row preparation as `build`
(glossary translation, `<field>_display`, `label_*`, bilingual resolution,
a required-but-blank end date closed to its start), so a category reads the
way it does on the CV. The view is the one named after the category, else
the first view whose `source` is the category; `--view` picks another one
of that category's views and, since a picked view selects rows the way a
profile section would, also applies its `filter` (the default view's
`filter` is not applied, so `list exhibitions --format text` still shows
every row, as the table does). With no view reading the category, `list`
prints a notice and falls back to its summary lines. Each entry flattens to
its naming fields in view order, then `location`, then a readable date
range sharing what both ends have in common (`Nov 20–22, 2024`, `20–22 nov.
2024`, `2022–2024`, an open range as `Sep 2020–`; English and French month
names, ISO dates for any other language), as one sentence; then `summary`;
then `highlights`, `;`-separated. A part a template already ends with a
period is followed by a space instead of a comma, and a value already shown
on the line is skipped. A citation-capable category prints its formatted
citation instead (style from `--style`, else `parco.yaml`'s
`citation_style`). Template and citation Markdown emphasis is stripped;
**`--format markdown`** keeps it and prefixes each line with `- `.
`--lang` defaults to `parco.yaml`'s optional `language` key, else `en`.
`--view`/`--lang` with any other format exit with an error.

**The form** (`cli/form.py`, built with Textual) is what `add` and `edit`
open on a terminal. Every field is on one screen, in the schema's order.

- `↑`/`↓` and `Tab` change fields, `Enter` goes to the next one, `F2` shows
  or hides help on the current field, `Ctrl+S` saves, `Esc` cancels (and
  asks first if something was typed).
- **More fields**: fields marked `collapsed: true`, and a generated key,
  sit in a closed box at the end. It opens by itself when one of those
  fields has a value or a problem.
- **Suggestions** come from what is already entered (`core/suggest.py`). None
  is ever selected in advance, so `Enter` keeps what was typed. Fields
  sharing a `glossary:` share their values across categories, all
  `person_list` fields share one list of people, `titles_in:` suggests that
  category's titles, and other fields suggest their own past values with
  `suggest: true`. Leaving a field with an unknown value close to a known
  one says so ("New name. Similar: ..."); values that differ only by their
  digits are not reported.
- **Lists** (`person_list`, `titles_in`) hold one item at a time: `Enter`
  adds what is typed, `Backspace` on an empty line removes the last one. A
  new name written without a comma is asked about once: which part is the
  family name, or keep it as written.
- **Filling**: a blank `fill_from:` field takes the value past entries of
  the category have for the same source, ignoring digits, when they all
  agree. It follows its source until the user changes it. Opening an old
  entry fills nothing.
- **The key** shows at the top and follows the values until someone types
  one under "More fields"; clearing it makes it follow again. For a `key:
  given` category it is the first field. When an edit makes an automatic
  key outdated, saving offers the new key or the current one.
- **Problems**: an invalid value is shown under its field when leaving it.
  Missing required fields show on saving; the entry can then be **saved
  incomplete** after one question, and `parco lint` reports it until it is
  completed. An invalid value or an unusable key does block saving.
- **Duplicates** are looked for while typing and named with their key and
  title. Saving asks once about a `duplicate`; `related` only informs.
- The row is written while the form is still open, so what was typed is
  not lost if the CSV can't be written, the key was taken meanwhile, or
  the edited row was changed by another program.

`--field value` flags fill the form in advance, and `--id` the key.

**Plain questions** (`cli/wizard.py`): `--plain` asks one question at a time
instead, as `add` and `edit` do by themselves when input or output is not
a terminal, or when `TERM` is `dumb`. `init` and `lint --fix-interactive`
always use them.

- Fields come in declared order, then `weight`, `comment` and the key (first
  for a `key: given` category, with no default on `add`). A category without
  `key:` gets no key prompt. A `language_of` field is asked only when a flag
  or the edited entry already has a value.
- `[skip]` on optional fields. A `require_one_of` group is asked again if
  every field in it ends up blank.
- Numbered choices for `vocab.yaml` fields.
- Flags and current values are the defaults: every question is still asked,
  and Enter accepts. A required date defaults to today at its precision; an
  optional one stays blank.
- A review screen shows every field before writing (`[y/N]`), then possible
  duplicates are shown, never blocking.

Both write through the same `core/entries.py` functions, which commit each
write to the data repo (see Auto-commit, below). Columns the schema doesn't
have are kept in the CSV, after the others.

### Finding a row to edit or delete (substring search, picked from a table)
`--search "<text>"` matches case-insensitively as a substring against
every field's value except `comment` — no per-category "display field"
concept needed.
Matches are shown as a numbered table with the same columns as `parco
list` (the schema's `list_fields`, minus derived fields, which pickers
don't compute, and any unknown names, so a bad `list_fields` never
blocks editing). The user
picks a number; `edit` opens the form filled with that row's
values, `delete` asks one confirmation and removes the row.

### Duplicate detection (per-category matching, not generic)
Rules are **declared in each category's schema file** (see each
category under Category schemas for its actual rule), built from a
small matcher set — `exact`, `fuzzy`, `overlap`, `same_year` (defined
under Category schemas). Each rule declares an outcome: `duplicate`
(soft warning, "add anyway" allowed) or `related` (informational —
`students` is the one category that uses this, for "existing person,
new record" rather than a true duplicate). Same logic reused
non-interactively during `parco refresh` and `parco import` (auto-skip
high-confidence matches, flag ambiguous ones for review rather than
blocking the whole run).

### Auto-commit (per-write, not the same thing as `sync`) — conditional on a clean file
Every `add`/`edit`/`rename`/`delete` that reaches a write commits it to the data
repo immediately — `git add entries/<category>.csv && git commit -m "..."` —
because git history *is* the undo mechanism (see Behavioral requirements
in CLAUDE.md; no soft-delete exists anywhere in this tool). This is a
plain local commit with no remote interaction, owned by `entries.py`
itself (not `sync.py`, which is the separate, larger, future piece that
reconciles remotes and prompts "Sync anyway? [y/N]"). Commit messages
are generated, not user-authored: `Added <category> entry <id>`,
`Edited <category> entry <id>` (with ` (was <old id>)` when the edit also
renamed it), `Renamed <category> entry <old> to <new>` (`Renamed 3
<category> entries` for several), `Deleted <category> entry <id>`.

**Exception — the target file was already dirty before this write**
(e.g. `parco import` left uncommitted rows pending review, or the user
hand-edited a CSV): `git_commit` checks `git status --porcelain --
<file>` *before* the row is rewritten. If the file was already dirty,
the write still happens but the auto-commit is skipped — committing
now would silently fold every other pending change in that file into a
commit message that only mentions the one row just touched. Instead it
reports that the file has other uncommitted changes and points at
`parco commit`. If the file was clean beforehand, behavior is unchanged
from above. This is the only conditional in the auto-commit path; a
clean repo behaves exactly as before this was added.

### Commit (manually finalize pending changes — hand-edits, or after `parco import`)
```
parco commit                    # stage + commit pending parco-managed changes in the data repo
parco commit -m "<message>"     # same, with a custom commit message
```
A thin wrapper around `git add` + `git commit` scoped to the data repo,
but selective about what it stages, so scratch files sitting in the
repo don't get swept in:
- **Tracked files:** every modification and deletion is staged.
- **New (untracked) files:** staged only if they're a known root config
  file (`parco.yaml`, `vocab.yaml`, `views.yaml`, `identity.yaml`,
  `sync.yaml`, `.gitignore`), live under a parco-managed directory
  (`categories/`, `entries/`, `profiles/`, `themes/`, `reference/`), or
  sit in a directory that already holds tracked files (e.g. a user's own
  `csl/` folder). Anything else — a working CSV dropped at the repo
  root — is left untracked and listed as skipped; `git add` it by hand
  to start tracking it.
- **Junk files** (office/editor locks and backups such as LibreOffice's
  `.~lock.<name>#`, Excel's `~$<name>`, `*~`, `.*.swp`, `.DS_Store`) are
  never staged anywhere, except that deleting one that was committed by
  mistake is staged so it drops out of the repo. `parco init` also
  writes a starter `.gitignore` covering these plus `build/`.

With no `-m`, the message is generated from the staged filenames (e.g.
`"Updated entries/education.csv, entries/grants.csv"`). This is the
general-purpose "make it official" step for anything that was written
without an immediate auto-commit: a hand-edit to a CSV made outside
`parco` entirely, or (the main case) finishing a review pass after
`parco import` — see Import below. It does nothing (no commit, no
error) if the working tree is already clean.

### Refresh (catch up with an external source that updates on its own)
```
parco refresh zotero --collection "<name>"   # sync entries/publications.csv against a Zotero collection
parco refresh rates                           # (re-)fetch monthly exchange rates into reference/rates.csv
parco refresh all                             # run every refreshable source
```
- **What "refresh" means here:** the source updates on its own schedule
  (Better BibTeX auto-exports continuously; the ECB publishes new months)
  and `parco` just needs to catch up with it — no file to hand it. This
  is distinct from `parco import` below, which seeds data from a
  one-time file you provide.
- **`refresh zotero`:** dedup via DOI/citekey matching against the named
  collection (insert new publication rows, update changed CV-only
  linkage, skip identical) — always explicit, since ambiguous matches
  need review; never triggered as a side effect of another command.
- **`refresh rates`:** downloads the ECB historical file, recomputes
  monthly averages, and appends any new **complete months** not already
  in `reference/rates.csv` (existing rows are never rewritten). Unlike
  `refresh zotero`, this one is also triggered **automatically on
  demand** by `stats`, `build` and `query` when a needed rate is missing
  — see Currency conversion. `parco lint` never triggers it, staying
  network-free (see Testing & CI).
- **`refresh all`:** runs every refreshable source in sequence
  (currently `zotero` and `rates`), reporting each result; safe to script
  since both are already non-interactive (auto-skip/flag rather than
  block).

### Import (one-time/periodic bulk-seed from a file you provide)
```
parco import ccv --file <export.xml> [--dry-run]
```
CCV XML importer, seeding data from a one-time file you provide (see
CCV export structure, under Category schemas, for the real export's
structure and the category mapping table, both verified against an
actual export). Always runs the same full parse → map → dedup pipeline;
`--dry-run` only controls whether anything is written at the end.

**Flow:**
1. Parse the export, map every record it recognizes to a category row,
   and run it through that category's dedup rules (same per-category
   matcher rules as `refresh` and data entry — see Duplicate detection).
2. Print a per-category report: counts imported, records flagged for
   manual review (with why), and records skipped for having no category
   mapping at all.
3. `--dry-run` stops here — exit 0, nothing written, repo untouched.
4. Otherwise, a confirm prompt: `Write N entries across M categories to
   your working tree? [y/N]`. Declining writes nothing.
5. On confirm: writes every non-flagged row to its category's CSV —
   **uncommitted**. This is the one deliberate exception to "every write
   auto-commits" (see Auto-commit) — a bulk import needs a real review
   window before it's locked into git history, and git's own working
   tree (diff, checkout, reset) is a better review mechanism than
   anything `parco` could build on top of it. The report ends with
   next steps: check `parco lint`, fix rows with `parco edit <category>
   --search ...` or by hand, then `parco commit` (see Commit) when
   satisfied — or `git checkout -- .` to discard the import entirely.

**What gets written but flagged for a manual fix** (a soft warning,
never a hard block — matches every other dedup check in this tool): a
`duplicate`/`related` dedup match against an existing row still gets
written to its category's CSV, with the match reported so it can be
reviewed afterward; likewise a `person_list` field (`co_authors`,
`co_presenters`, `co_investigators`) that fails to parse gets left
blank on an otherwise-written row, with the raw value reported for
manual entry.

**What gets excluded and never written** (the record is listed in the
report instead): for `publications`/`catalog` specifically, no
confident Zotero match (fuzzy title, reusing
`core/matching.py::fuzzy_match`, plus year when both sides have one —
within 1 year counts as a match, since a CV's own recorded year and
Zotero's `issued` date commonly disagree by one, e.g. an
accepted/presented year vs. an actual publication year; a confident
match writes the row with that citekey as its `id` — or flags it when
the category already has it — and no match flags it as "needs a
Zotero citekey"). More than one fuzzy hit is ambiguous unless exactly
one of them has the identical title once case, spacing before
punctuation, and a trailing period are normalized — a real thesis
titled "Machines That Learn: Aesthetics of …" fuzzy-matches both itself
and a paper titled just "Aesthetics of …", and CCV writes it as
"Machines That Learn : Aesthetics of ….". Real-world CSL-JSON exports don't reliably agree on
whether `issued.date-parts`' year is an int or a numeric string
(confirmed against a real ~1800-item Better BibTeX export mixing
both) — the year is normalized to `int` before any comparison, so this
never silently blocks an otherwise-confident match. A record that's
merely missing a required field still gets imported blank — that's
exactly what `parco lint` exists to catch afterward, not something
import should block on.

**What gets silently skipped** (counted and reported, never imported
as one of the categories): any record whose CCV section doesn't map to
a category at all.

**Known per-category handling, already settled:**
- `grants`: a record with multiple Funding Sources takes the first as
  the row's value and flags the rest in the report (no multi-value
  field, no cross-references — see Out of scope for v1).
- `catalog` (Exhibition Catalogues) reuses the full `publications`
  handler, including its Zotero-citekey resolution — CCV never
  supplies a citekey for these records, so every one goes through the
  same fuzzy-match-or-flag path as `publications`.

### Validation
```
parco lint                # check all tables
parco lint <category>      # check one table
parco lint --fix           # only unambiguous fixes (e.g. whitespace) — never guesses vocab/translation values
```
`--fix` currently generates an `id` for every row that has none (rows
typed straight into a CSV) and reports `key: given` rows, whose key must
be typed. It never renames. It commits each file it changed the way `add`
does, then lints. `--fix-interactive` proposes a new key as `edit` does
when a fix changes what the key is built from. A CSV that is open in LibreOffice (a `.~lock.<name>#`
next to it) is left alone and reported. Plain `lint` reports a row with
no `id` as an error pointing at `--fix`.
Checks: keys (missing, badly formed, or used twice ignoring case; a
`key:` naming an unknown template, field or filter; and, as a warning,
two different titles with no `language`), vocab conformance, `translations.csv` completeness against all profile
section ids, date sanity, required fields non-blank, (warning) a
`glossary:`-backed field's value with no matching `translations.csv`
entry (see Translations), and (warning) money amounts whose month has
no exchange rate in `reference/rates.csv`.

**Expected to pass silently almost always** — `add`/`edit` already
validate at entry time, so lint failures should mainly come from paths
that bypass the CLI: manual CSV edits, imports, or a new profile section
added without its label.

### Sync / remotes
```
parco sync                     # commit pending changes, push to every remote in sync.yaml
parco sync --remote <name>     # push to just one
parco sync --add <url> [--name <name>]   # add a remote (default name: origin) to sync.yaml, then sync
parco sync --non-interactive   # never wait for input; proceeds automatically past lint warnings if needed
```
- Remotes live in `sync.yaml`, written by `parco init` (which asks for an
  optional one) or `parco sync --add`, and editable by hand. `--add`
  keeps the file's comments and refuses a name already used. There are
  no `parco remote` commands; removing a remote is a hand edit:
  ```yaml
  remotes:
    - {name: origin, url: git@github.com:<you>/parcours-data.git}
    - {name: drive,  url: /media/<drive>/parcours-data.git}
  ```
  Unknown keys are ignored, leaving room for later options.
- **Push only.** Pulling and merging are out of scope for now. A push is
  never forced: if a remote has commits this repo doesn't, that remote is
  reported and the others are still pushed. The exit code is non-zero if
  any remote failed or was skipped.
- `sync.yaml` is declarative; `parco sync` reconciles git's actual remotes
  to match it: **missing remote → add automatically** (no prompt);
  **mismatched URL → warn and confirm** (`--non-interactive`: skip that
  remote); **extra remote not in config →
  leave alone**. Additive, never silently destructive.
- "Commit pending changes" reuses the same stage-and-commit mechanism as
  `parco commit` (see Commit) — so a pending `parco import` review is
  swept up by `sync` too, not just by running `parco commit` by hand.
- **`parco sync` is gated by `parco lint`:** if lint reports errors (warnings
  don't count), show the problems
  and prompt "Sync anyway? [y/N]" — interactive by default, since lint
  failures should be rare enough that this is a meaningful checkpoint,
  not routine friction.
- `--non-interactive` is for unattended runs (cron etc.) — same lint
  output, but proceeds automatically instead of waiting for a prompt
  that will never come. Overridden lint failures are also appended to a
  log in the platform user state dir (e.g. `~/.local/state/parco/sync.log`,
  via `platformdirs`) — never in the data repo — and printed to stderr
  (e.g. for cron mail).
- Every `add`/`edit`/`delete` auto-commits to git with a descriptive
  message — this **is** the undo/audit mechanism; no separate trash or
  soft-delete needed.

---

## Backup / hosting

- **Multiple git remotes**, not a single point of failure:
  - Private repo (data — grant amounts, student outcomes are sensitive)
  - Self-hosted remote (Gitea/Forgejo on existing Tailscale
    infrastructure) as an option, given Sofian already self-hosts
  - GitHub/GitLab private repo as an additional off-site mirror
- **Code (the CLI tool itself) can be public**; **data repo stays
  private** — two separate repos, not one with mixed visibility.

---

## Explicitly deferred / out of scope for v1

- Foreign keys between tables (IDs, rename propagation, chained joins;
  `lookups:` by `id` are in scope), including grant
  association on publications and project-based extraction
  (`parco extract --project`)
- CRediT contributor-role taxonomy
- Media/image attachments (artwork documentation photos, etc.)
- Hosted/multi-user MCP chatbot server (local-only querying is the v1
  target; the read-only `mcp-server-duckdb` project is the reference
  implementation to adopt when this is revisited)

## Design status

All schema and config design for v1 is complete: twenty category
schemas (see Category schemas), `vocab.yaml` (draft), `views.yaml`
(draft), and `identity.yaml` (see Identity / personal-info config) are
all drafted, cross-checked against a real CCV export and the user's own
LaTeX CV. The foundation layer is implemented (see Code architecture):
schema/vocab/translations loading, ISO partial dates, common field validation,
the handler architecture (`GenericHandler`, `PublicationsHandler`),
DuckDB-backed CSV access, and `parco lint`. `add`/`edit`/`delete` are also
implemented (see CLI's "Data entry"): the entry form and its plain
questions (`--plain`), substring search + numbered pick for
`edit`/`delete`, duplicate checks, and per-write git
auto-commit (`core/entries.py`). `parco list --order-by`/`--desc` and
`parco translation add/edit/delete/list` (managing `translations.csv`)
are implemented too, along with a `glossary: <category>` field marker
and its warning-level `parco lint` check.

`build`'s design (first cut) is now complete — see CLI's "Build":
profile loading with `extends`, `meta.output` templating, lint-gating
with `--force`, the full pipeline from DuckDB query through
`{field}`/`glossary:` resolution to `rendercv render` invocation, and
its deferred-scope boundary (skills aggregation, `docx`, citation
styles, currency conversion). Verified against the real installed
RenderCV 2.8 package (`Cv`/`Section`/entry-type field shapes, and that
`rendercv render`'s CLI needs an extra `rendercv_fonts` package for its
PDF path — hence treating `rendercv` as an external CLI dependency, not
a Python import), not assumed from memory.

`query`/`stats`/citation formatting's design is now complete too — see
CLI's "Query", "Stats", "Filtering", and "Data entry" (`--format
citation`), and "Citation formatting": `query` is a SELECT-only DuckDB
passthrough with `table`/`csv`/`json` output; `stats` takes a
positional `<category>` (not `--type`, matching `list`/`add`/`edit`/
`delete`) and counts with a `--by year` special case, plus statistics
on a number field (`--of`/`--stat`/`--per year`, see Stats); `list` and
`stats` share one filtering vocabulary (`--search`/`--filter
field=value`/`--after`/`--before`) rather than each inventing their
own, since `list` is really just a query that prints rows instead of
aggregating them; there's no standalone `parco cite` — citation
formatting is `parco list --format citation`, using citeproc-py against
three bundled CSL styles, Markdown-style italic/bold output, and only
categories whose handler actually resolves a citekey today
(`publications`/`review`/`catalog`/`press`; the shared `Citable`
capability is declared but unimplemented) — `artworks`' `person_list`-based citation (see Category
schemas: `artworks`) is a separate, clean, deliberate follow-up. `sync` is
implemented too (push only) — see CLI's "Sync / remotes".

`import`'s design (and a small commit-mechanics change it needed) is
now complete too — see CLI's "Auto-commit", "Commit", and "Import":
`add`/`edit`/`delete` only auto-commit when their target file was clean
beforehand, skipping the commit (not the write) when it wasn't; a new
`parco commit [-m MESSAGE]` stages and commits whatever's pending, for
hand-edits or to finalize a review; and `parco import ccv [--dry-run]`
always runs the full parse → map → dedup pipeline and prints a report,
writing everything **uncommitted** on confirmation rather than
committing immediately — the one deliberate exception to the
auto-commit rule, since a bulk import needs a real review window
before it's locked into git history. A genuine dedup ambiguity or an
unparseable `person_list` field still gets written, just flagged for a
manual fix afterward; only a `publications`/`catalog` record with no
confident Zotero fuzzy-match is excluded outright; records with no
category mapping at all are skipped and reported, never imported.

`query`/`stats`/`list --format citation`'s implementation is now
complete too: `query` is a SELECT-only passthrough (validated with
DuckDB's own statement parser, not a regex) with `table`/`csv`/`json`
output; `stats` counts (and computes statistics on a number field), sharing `list`'s `--search`/`--filter`/
`--after`/`--before` filtering, with the `--by year` special case
(applicable only to categories with a real local date field — see
Stats); and citation formatting is `list --format citation`, rendering
resolved citekeys through citeproc-py against the three bundled CSL
styles (APA, Chicago author-date, MLA) as Markdown-style output, for
Zotero-backed categories only.

## Known limitations / follow-up from prior plans' final reviews

Parked as Minor (non-blocking) findings during final review — pick these
up in whichever future plan next touches the area:

- Several core loaders disagree on error handling for missing/malformed
  *config* files (some raise raw `OSError`/`KeyError`, one path
  (`load_all_schemas` on a missing `categories/` dir) silently succeeds
  with no schemas at all, meaning a misconfigured repo can lint clean).
  `parco lint`'s own config errors are caught (`ConfigError`, exit code
  2); the wizard's `add`/`edit` commands now catch the same for
  vocab/handler loading (`Config error: ...`, exit 2), but a malformed
  category schema YAML (e.g. missing `name:`) still crashes `add`/`edit`/
  `delete` with an uncaught `KeyError` — `_load_schema_or_exit` sits
  outside that boundary, unlike `lint`'s, which wraps schema loading too.
  Not reachable via normal use (requires a hand-corrupted schema file).
  Worth a documented, uniform loader contract — and extending
  `_load_schema_or_exit` to catch the same exceptions — before the next
  loader or data entry command is added.
- `DedupRule.outcome` (from a schema's `dedup: - when: ... as: ...`) is
  not validated against `{"duplicate", "related"}` at load time — a typo
  (`as: duplicat`) silently produces a `Match.kind` the duplicate-picker
  (built, but only warns/confirms — doesn't branch on `kind` beyond
  `duplicate` vs. anything-else) won't recognize as `related`.
- `validate_common` only checks date validity for a `type: date` field
  when the field also declares `precision:` — currently harmless since
  every real schema's date fields declare one, but worth tightening.
- `run_lint`'s translations-completeness check constructs `LintIssue` with the
  label's `category` column in the `field` position, which means
  something different (a CSV column name) at every other call site.
- No lint check yet for duplicate `id` values within a single category,
  even though `id` is the primary key `find_matches` relies on.
- `education.specialization` is optional in the starter schema, but
  RenderCV requires an `area` for every education entry: a row without
  one passes lint, then fails a PDF, Typst or HTML build.
- `parco`'s CSV output may show blank lines on Windows when redirected
  (`\r\r\n` line ends); seen in review, not reproduced.
- ~~No `.github/workflows/` CI exists yet~~ — see Testing & CI
  (resolved).
- With `--plain`, the dedup-warning screen prints the matched rule's raw Python
  `repr` (e.g. `Matched dedup rule [{'fuzzy': 'title_en'}]`) plus the
  existing row's bare id, with no summary of what that existing entry
  actually is — `_row_summary` (already used by the search/pick screen)
  would make this warning actionable instead of just a soft block the
  user can't meaningfully judge.
- `confirm_and_check_duplicates`'s second confirmation always reads
  "Add anyway?", including during `edit` (where nothing is being
  "added") — should read differently depending on the calling command.
- `pick_row` re-prompting: every other plain question (vocab
  choices, required fields) re-asks on invalid input; `pick_row` aborts
  the whole `edit`/`delete` command on one mistyped number instead of
  re-prompting — an inconsistency within the same tool, not a crash.
- `--field value` prefill flags require a space (`--title_en "A Widget"`)
  — the more common `--title_en="A Widget"` equals-sign form is rejected
  with a confusing "missing value" error rather than being parsed.
- ~~`find_data_repo`'s try/except-`DataRepoNotFound` block was duplicated
  across every command in `cli/main.py`~~ — factored into a shared
  `_find_repo_or_exit`, matching the existing `_load_schema_or_exit`/
  `_load_vocab_and_handler_or_exit` naming pattern, when the `list` and
  `translation` commands were added (resolved).
- ~~Tests don't isolate `PARCO_DATA_DIR`~~ — an autouse fixture in
  `tests/conftest.py` clears it (resolved).
- `core/entries.py`'s auto-commit does `git add <file>` then a bare
  `git commit -m <message>` (no `-- <file>` scoping), so any other
  already-staged file in the data repo rides along into the same commit.
  This matches this doc's own literal example commands, so it's
  spec-faithful as shipped — but arguably should be scoped
  (`git commit -m <message> -- <file>`) to guarantee "one logical change
  per commit" regardless of what else might be staged. Needs an explicit
  decision, not a silent code change, since it's a spec choice.

## Open questions to resolve during implementation

1. ~~Whether RenderCV's Markdown output is good enough as the Pandoc
   input for DOCX~~ — resolved by a spike (see Output formats): viable,
   with one known, acceptable-for-v1 limitation (vertical spacing, not
   data loss).
2. ~~The CCV importer (`core/import_ccv.py`, see CCV export structure)
   still needs to be built and tested against a real exported file~~ —
   resolved: `parco import ccv` is implemented (see CLI's "Import").
3. **Declared translatable fields.** Bilingual fields are a naming
   convention today — `<name>_en`/`<name>_fr`, detected at render time
   by `templating.resolve_field` — with `en`/`fr` hardcoded. A cleaner
   model would declare them (`{name: title, translatable: true}`),
   expand them to one column per language taken from `parco.yaml`, and
   give lint and data entry a real answer to "is this field bilingual?".
   It touches every schema, the CSV columns, import, data entry and
   views, so it needs its own design.
