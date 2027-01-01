# Roadmap

Last updated: 2026-12-31

Parcours is built first for one person's daily use: flexible, and simple
to live with. Capabilities grow from there, and the tool opens up to more
people once it is comfortable for one.

The biggest cost today is entering and maintaining the data by hand, the
same problem the CCV has. The order below follows from that: make the
data lighter to handle by hand, give an assistant a safe way to help fill
and check it, finish the v1 outputs, then open the tool to others.

## How this roadmap works

- Work is cut into **slices**, each small enough to design, build and
  test on its own. Slices are listed in the order they will be taken up.
- **Before a slice starts, it is clarified** in an interactive session
  with the maintainer. The outcome is a design in
  `docs/superpowers/specs/`, then a plan in `docs/superpowers/plans/`.
  No code is written for a slice before that.
- The **To settle** lines list the questions already known for that
  session. They are a starting point for the discussion.
- `SPECS.md` stays the source of truth for how things work. This file
  says what comes next. When a slice lands, `SPECS.md` is updated and the
  slice is marked done here.

Status values: `planned` → `clarifying` → `defined` → `in progress` →
`done`.

## Phase 0: close what is open

### 0.1 Sync, push only (`done`)

`parco sync` pushes to every remote in `sync.yaml`, behind a lint gate,
with `--non-interactive` for unattended runs.

### 0.2 Continuous integration (`done`)

GitHub Actions runs the suite on Linux, macOS and Windows with Python
3.12 and 3.14, and checks a sample data repo (`tests/fixtures/sample_repo/`)
that later slices can test their migrations on.

## Phase 1: lighter data by hand

### 1. Readable keys (`done`)

Replace the random six-character ids with keys a person can read and
type, in the spirit of BibTeX citekeys (`2019-ars-electronica`).

- Each category declares how its keys are built; named key templates can
  be shared by several categories.
- A row added by hand without a key gets one automatically.
- A key follows corrections by default, unless it was chosen by hand or
  comes from elsewhere (a citekey, an acronym).
- Publications keep using their citekey.
- The existing data repo is converted once, by a throwaway script.

Why first: keys are how every later slice refers to an entry (links,
organizations, assistant tools), and a migration costs less the earlier
it happens.

### 1b. Entry form (`done`)

Replace the one-question-at-a-time wizard of `add` and `edit` with a
full-screen form in the terminal.

- Every field is visible, and the user moves between them freely.
- Fields with a fixed vocabulary are drop-down lists; places,
  organizations and other recurring values are suggested while typing.
- Possible duplicates show up while the entry is being filled in.
- Plain questions stay available for scripts and limited terminals.
- Suggestions and checks live in the core, so the MCP server (slice 7)
  uses the same ones.

Why before the next slices: 2, 3 and 4 each add something to data entry
(creating an organization, picking a linked entry, completing a city).

Depends on: 1.

- To settle: the library (Textual is the first candidate); which fields
  show first when a category has many; which existing values are
  suggested; what else moves to the form (`lint --fix`, the row picker).

### 2. Lighter translations and organizations (`done`)

Shrink `translations.csv` to what really needs translating.

- An organization's full names live in its own `organizations` row,
  under its acronym. Adding a funder touches one file.
- The entry form offers to create the organization when an unknown
  acronym is typed.
- The country table stays inside the tool; the data repo holds
  exceptions only.
- A proper noun that reads the same in every language needs no row and
  raises no warning. Strict translation stays for interface strings
  (section titles, labels).
- A migration removes the rows that are no longer needed.
- Decided for organizations: a name that is the same in both languages
  is only typed in the entry; a translated name or an acronym gets an
  `organizations` row holding its French and English names. The form
  offers to create it without requiring it, `parco lint` reports names
  that look too much alike, and `translations.csv` no longer holds any
  organization. ROR was tested as a source and set aside: it knows too
  few art venues.
- Decided for cities: the tool ships a small table of the cities whose
  French and English names differ, and `translations.csv` overrides it.
  Names come from GeoNames (CC BY 4.0, needs a credit). It covers each
  country's capital and largest city, plus every city with at least 3
  organizations in ROR (Research Organization Registry, CC0): 373
  names, proofread. A corrections file shipped with the tool adds or
  fixes names and survives regeneration. The country tells apart
  London (Canada) and London (United Kingdom).
- Added along the way: searches, filters and totals ignore case and
  accents; `parco lint --fix` is the one way to correct data, and gives a
  name written in several ways one spelling; `parco rename` updates the
  entries that use an organization.

Depends on: 1, 1b.

Design: `docs/superpowers/specs/2026-12-31-lighter-translations-design.md`.

### 3. Links between entries (`planned`)

A field can point to an entry of another category by its key: an
exhibition to its artworks, a publication to its grant.

- `parco lint` checks that the target exists.
- The entry form offers a picker.
- Views can show fields of the linked entry.

This is the cross-reference mechanism `SPECS.md` deferred past v1; it
opens the way to project-based extraction.

Depends on: 1.

- To settle: how this relates to the existing `titles_in:` and
  `lookups:`; lists of links; what happens when a linked entry is
  deleted.

### 4. City directory (`planned`)

A world city list shipped with the tool. Typing a city fills in its
country; the entry form asks only when the name is ambiguous (London,
Ontario or London, United Kingdom). Translated names come from slice 2.

- To settle: data source and licence, size of the bundled file, cities
  missing from the list.

## Phase 2: an assistant that helps fill and check

The research itself (dates, venues, amounts, co-presenters) is done by
whatever assistant the user already has. Parcours' part is to say what
is missing, to accept answers safely, and to keep a trace.

### 5. Gaps and consistency checks (`planned`)

- A way to mark a field as "nothing to put here", so an empty cell means
  "still to find".
- `parco gaps`: what is missing or imprecise (year-only dates, no
  venue), by category.
- Consistency rules declared in a schema, checked by `parco lint` (a
  student whose degree is in progress has no end date).
- Lint checks for duplicate keys and for invalid dedup outcomes.

Useful on its own, and it is what the assistant reads first.

- To settle: how "nothing to put here" is written in a CSV; the rule
  syntax; which fields count as worth filling.

### 6. Proposals and review (`planned`)

A change can be proposed without being written.

- Proposals wait in a queue; each shows before and after.
- `parco review` goes through them: accept, refuse or adjust, one key
  each.
- An accepted proposal goes through the same validation as `add` and
  `edit`, and is committed with its source in the commit message.

This is the guarantee that nothing is written without the user's
agreement, whatever client or model is on the other side.

- To settle: where the queue lives; batch approval; the open question
  on scoping auto-commits (`SPECS.md`, Known limitations).

### 7. MCP server (`planned`)

A local server exposing the core to any MCP client (Claude Code, Open
WebUI, LM Studio and others), so entries can be completed and checked in
conversation, by voice where the client allows.

- Read tools: schema, list and search, gaps, lint, stats.
- Write tools produce proposals. When the client supports elicitation,
  the confirmation appears in the conversation; otherwise the proposal
  goes to the queue from slice 6.
- Every tool carries annotations (read-only, destructive).
- Direct writing is an explicit setting, off by default.

Depends on: 5, 6. Better after 1.

- To settle: SDK and transport; which clients to test against; how much
  guidance the server gives the model about the data.

### 8. Freshness review (`planned`)

A periodic pass over entries likely to have changed: students still in
progress, ongoing positions, submitted publications. Parcours lists
them, the user or the assistant confirms or updates.

Depends on: 5. Works best with 7.

- To settle: what marks an entry as worth rechecking; whether a "last
  checked" date is stored, and where.

## Phase 3: complete the v1 outputs

### 9. `parco refresh zotero` (`planned`)

Bring new Zotero items into the publication-like categories, with
DOI and citekey matching, and `refresh all`. Designed in `SPECS.md`
("Refresh").

### 10. Skills section (`planned`)

The grouped view that turns one row per skill into a CV section.

### 10b. Original titles (`planned`)

Show a work's original title next to its translation on a CV, using the
`language` recorded since slice 1.

### 11. DOCX output (`planned`)

`parco build --format docx` through Pandoc. The spike is done (see
`SPECS.md`, "Output formats").

## Phase 4: open to more people

### 12. Viewer (`planned`)

A local, read-only graphical interface over the same core: browse
entries, see stats and reports, preview a built CV. Later it can take
over the review queue from slice 6, then data entry.

### 13. Declared languages (`planned`)

Translatable fields are declared in schemas and expand to one column
per language listed in `parco.yaml`, so the tool is no longer tied to
English and French. See `SPECS.md`, Open questions.

### 14. Built-in chat (`planned`)

`parco chat`: an interactive prompt inside the tool, talking to any
model with an OpenAI-compatible endpoint (Ollama, LM Studio) through
the same tools as the MCP server.

### 15. More ways in (`planned`)

Importers beyond the Canadian CCV (ORCID, BibTeX), and pulling in
`parco sync` for work across machines.

### 16. Packaging and onboarding (`planned`)

A published package, a getting-started guide, and a first run that
does not require knowing git or YAML.

## Small fixes

Listed in `SPECS.md` under "Known limitations". Each is picked up by
the slice that next touches its area: uniform handling of config
errors, a readable duplicate warning, re-prompting in the row picker,
the `--field=value` form, isolating `PARCO_DATA_DIR` in tests, citations
for `artworks`.

## Not planned

- CRediT contributor roles
- Media attachments (documentation photos)
- A hosted, multi-user server
