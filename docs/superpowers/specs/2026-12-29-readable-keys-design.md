# Readable keys: design

Roadmap slice 1. Status: approved 2026-12-29.

## Intent

Replace the random ids (`a3f9c2`) with keys a person can read, type and
remember. They will later link entries to each other (slice 3), and a
migration costs less now than after links exist.

**Goals**

- Every entry has a readable key, built from templates that ship with
  sensible defaults and that anyone can change per category.
- A key can always be typed by hand.
- Keys follow corrections by default, except where they come from
  somewhere else (citekeys, acronyms).
- All outdated keys can be corrected in one go.

**Non-goals**: links between entries (slice 3); showing the original
title next to its translation on a CV (roadmap, later); languages other
than `en`/`fr` (slice 13); lighter organizations (slice 2); a migration
command or support for the old format (there is one real data repo, and
its owner is the maintainer).

**Anti-goals**: silently replacing a key someone chose; a second template
language; anything specific to one person's data in the tool.

## Approaches considered

- **A. Extend parcours' `{field}` templates** with a few filters. One
  language for the whole tool, covers every case seen in real data.
  **Chosen by the user.**
- **B. Better BibTeX formulas.** Powerful and familiar to Zotero users,
  but a second language to build that would never quite match.
- **C. A list of fields** (`[title, year]`). Easiest to read, but no word
  count and no fallback for an empty field.

## The key

- The column is still called `id`. It is unique within its category,
  ignoring case.
- Generated keys are lowercase ASCII words joined by hyphens
  (`village-numerique-2024`).
- Typed keys are kept as written. They may contain anything except `;`,
  line breaks, and spaces at either end (real acronyms include
  `Pôle IA`).
- `lint` reports a duplicate or invalid key as an error.

## Templates

A category names a shared template, or writes its own. Shared ones live
in `parco.yaml`:

```yaml
# parco.yaml
keys:
  language: en        # used when an entry doesn't say (see below)
  rename: auto        # auto | manual
  templates:
    titled:
      - "{title|event|venue:2}-{start_date:year}"
      - "{title|event|venue:2}-{event|venue:2}-{start_date:year}"
```

```yaml
# categories/exhibitions.yaml
key: titled

# categories/teaching.yaml
key: ["{course_label}-{start_date:year}", "{course_label}-{start_date:month}"]

# categories/publications.yaml
key: given
```

- `{a|b|c}` works as it does in views: the first non-blank field, bilingual
  fields resolved by language, a value already used in the same template
  skipped.
- A filter follows the field list and applies to whichever field was
  used:

| Filter | Result |
|---|---|
| `:2` (any number) | first 2 significant words, before any subtitle |
| `:year`, `:month` | `2024`, `2024-09` |
| `:last` | family name of a person: the part before a comma, else the last word |
| none | the whole value |

- "Significant" leaves out small English and French words (the, of, de,
  la, au-delà…), from one built-in list. If nothing is left, the small
  words are kept. A lone letter counts as small only when elided
  (`l'humain`, but `Trace L` keeps its `l`). A subtitle starts at `: ` or at a dash with spaces
  around it.
- A word already in the key is not repeated.
- Accents are removed, and any other punctuation separates words.
- A blank field leaves no stray hyphen. If the whole key is blank, the
  category name is used.
- **`key: given`** means the key comes from outside: it is typed,
  required, never generated and never renamed automatically.
- **No `key:` at all** keeps today's random ids, so a custom category
  works without one.
- An unknown template, field or filter is a configuration error that
  names the category and the bad part.

### When a key is already taken

The templates of a list are tried in order. If all are taken, `-b`, `-c`…
is added to the last one. The existing entry's key does not change:
`absences-2009` stays, and the new one becomes `absences-compeung-2009`.

### Length

Shipped templates aim for about 30 characters: two words per part, more
only when the short form is taken. It is a guideline, not a limit; nothing
is cut in the middle. Long organization names are the main exception and
shrink once organizations have acronyms (slice 2).

### Short titles for grants

Grants get an optional `short_title`, as artworks already have, for the
project's usual name when the full title starts with something generic
("Finalisation de l'installation…"). It is used for the key only.

### Shipped defaults

| Category | First template | If taken |
|---|---|---|
| exhibitions, curatorship, presentations, events | `titled`, above | `titled`, above |
| artworks | `{short_title\|title:2}-{date:year}` | `{title}-{date:year}` |
| software | `{title:2}-{start_date:year}` | |
| grants | `{short_title\|title\|program:2}-{funder:2}-{start_date:year}` | `{title:3}` instead, program if untitled |
| teaching | `{course_label}-{start_date:year}` | month instead of year |
| students | `{student_name:last}-{supervision_start_date:year}` | full name |
| positions | `{organization:2}-{start_date:year}` | adds `{title:2}` |
| service | `{organization:2}-{detail\|role:2}-{start_date:year}` | month instead of year |
| outreach | `{organization:2}-{description\|activity_type:2}-{start_date:year}` | month instead of year |
| education | `{organization:2}-{degree_type}-{start_date:year}` | |
| recognitions | `{name:2}-{date:year}` | adds `{organization:2}` |
| residencies | `{organization:2}-{start_date:year}` | month instead of year |
| skills | `{name:2}` | adds `{category}` |
| publications, press, review, catalog, organizations | `given` | |

A read-only simulation of close variants on a real data repo (about 600
rows) left no blank key. Only one pair of presentations and one of
artworks still needed a letter suffix. Two words instead of three took
the median grant key from 34 to 27 characters.

## Original language

Many titles exist in one language and were translated for readers. The key
uses the original.

- A new optional field, `language` (`en` or `fr`), on presentations,
  exhibitions, curatorship, artworks, events and grants:
  `{name: language, vocab: language, language_of: title}`.
- The key resolves every bilingual field in that language, and falls back
  to the other when it is blank. An entry with one title therefore needs
  nothing filled in.
- With two different titles and no language, the wizard asks and `lint`
  warns. The key uses `keys.language` meanwhile.
- The wizard doesn't ask when there is only one title.
- Categories whose names are official in both languages (positions,
  recognitions, education, skills, teaching) have no such field and use
  `keys.language`.
- No CV changes: `language` is not displayed in this slice.

## Renaming

`rename: auto` is the default, set in `parco.yaml`. A category can
override it with `key_rename: manual`; `given` always behaves as manual.

- **What counts as automatic:** a key equal to what the category's
  templates give for the entry *before* the edit, with or without a
  letter suffix. Any other key was chosen by someone and is left alone.
  No extra column is needed.
- **`parco add`** ends with an `id` prompt filled with the proposed key.
  Enter accepts it; typing replaces it.
- **`parco edit`** has the same prompt. It proposes the new key when the
  old one is automatic and renaming is on, and the current key otherwise.
  An entry whose current key is still one its templates give keeps it.
- When `edit` proposes a new key, it offers three numbered choices: use
  the new key (Enter), keep the current one, or type another. A key kept
  this way no longer matches its templates, so it counts as chosen and
  later edits leave it alone.
- For a `given` category, the `id` prompt comes first and has no default
  on `add`.
- **`parco rename CATEGORY OLD NEW`** changes one key.
- **`parco rename CATEGORY --auto`** (or `--all --auto` for every
  category) is for changes made directly in the CSV or to a template. It
  lists every key that differs from its template, custom ones included
  because the old values are gone, and asks to apply all, choose one by
  one, or stop. It skips `given` and `manual` categories.
- The interactive lint fix (`lint --fix-interactive`) edits entries, so it
  proposes a new key exactly as `parco edit` does.
- `lint --fix` still fills blank ids, now with readable keys. It never
  renames, and reports a blank `given` key as an error to fix by hand.
- `import ccv` generates keys the same way.

Every rename goes through one core function, so that slice 3 can update
links there. Until then, renaming an organization warns how many entries
still refer to the old value through `lookups:`.

Commits: `Renamed exhibitions entry old to new`; an edit that also renames
says `Edited exhibitions entry new (was old)`.

## Citekeys and organization keys

- `publications`, `press`, `review`, `catalog`: the citekey becomes the
  `id`, and the `citekey` column goes away. The same citekey twice in one
  category becomes an error instead of a warning; it may still appear in
  two categories.
- `organizations`: `key` becomes the `id`. `lookups:` match on `id`.

## Converting the existing data repo

No command ships for this. A throwaway script, kept out of the code repo,
converts the maintainer's data repo once:

1. It writes a spreadsheet of old and new keys, with a suggested
   `language` for each entry that has two different titles. The
   maintainer corrects it.
2. It applies the result in a single commit: entries, category files,
   `parco.yaml`, `vocab.yaml`, and any use of `citekey` or `key` in views
   and profiles. All entries sharing a first-choice key get the longer
   form, so none is arbitrarily the plain one.

It runs first on a **copy** of the repo. The CV builds before and after
must be identical, and `lint` must report no new issue.

## Checks

- Core: filters, both languages, blank fields, collisions, automatic
  versus chosen keys, `given`, missing `key:`.
- CLI: `add`, `edit`, `rename` on a temporary copy of the
  sample repo.
- The sample repo and `starter_config/` move to the new format together.

## Documentation

`SPECS.md` (ids, schemas, lookups, data entry), `CLAUDE.md`, `README.md`,
and `ROADMAP.md` (slice status; new item: show the original title with its
translation).

## Left to the builder

Module layout, the exact list of small words and message wording.
