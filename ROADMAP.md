# Roadmap

Last updated: 2026-12-29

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

### 0.2 Continuous integration (`in progress`)

GitHub Actions running pytest on Ubuntu, macOS and Windows with Python
3.11, 3.12 and 3.14, plus `parco lint` against fixture data. It comes early
because the next slices migrate data files, and those migrations should
be tested on every platform.

- To settle: how Pandoc and RenderCV are installed on the runners.

## Phase 1: lighter data by hand

### 1. Readable keys (`planned`)

Replace the random six-character ids with keys a person can read and
type, in the spirit of BibTeX citekeys (`2019-ars-electronica`).

- Each category declares how its keys are built; named key templates can
  be shared by several categories.
- A row added by hand without a key gets one automatically.
- A key stays the same once assigned, even if the title is corrected.
- Publications keep using their citekey.
- A migration command converts an existing data repo.

Why first: keys are how every later slice refers to an entry (links,
organizations, assistant tools), and a migration costs less the earlier
it happens.

- To settle: template syntax and filters (the existing `{field}`
  templates plus a few filters inspired by Better BibTeX, or something
  else); what happens on a collision; whether the column is still called
  `id`; how `organizations`' existing `key` field folds in.

### 2. Lighter translations and organizations (`planned`)

Shrink `translations.csv` to what really needs translating.

- An organization's full names live in its own `organizations` row,
  under its acronym. Adding a funder touches one file.
- The wizard offers to create the organization when an unknown acronym
  is typed.
- The country table stays inside the tool; the data repo holds
  exceptions only.
- A proper noun that reads the same in every language needs no row and
  raises no warning. Strict translation stays for interface strings
  (section titles, labels).
- A migration removes the rows that are no longer needed.

Depends on: 1.

- To settle: which glossaries stay in `translations.csv` (programs,
  roles); how a deliberate "same in all languages" differs from a
  forgotten translation.

### 3. Links between entries (`planned`)

A field can point to an entry of another category by its key: an
exhibition to its artworks, a publication to its grant.

- `parco lint` checks that the target exists.
- The wizard offers a picker.
- Views can show fields of the linked entry.

This is the cross-reference mechanism `SPECS.md` deferred past v1; it
opens the way to project-based extraction.

Depends on: 1.

- To settle: how this relates to the existing `titles_in:` and
  `lookups:`; lists of links; what happens when a linked entry is
  deleted.

### 4. City directory (`planned`)

A world city list shipped with the tool. Typing a city fills in its
country and gives its translated name; the wizard asks only when the
name is ambiguous (London, Ontario or London, United Kingdom).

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
