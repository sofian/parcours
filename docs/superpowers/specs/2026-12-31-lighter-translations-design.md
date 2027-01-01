# Lighter translations and organizations: design

Slice 2 of `ROADMAP.md`. Discussed with the maintainer on 2026-12-31;
the measurements below come from trials on real data.

## Why

`translations.csv` holds about 600 rows, and few of them translate
anything: 209 countries (23 used), 128 organizations and 69 cities whose
name is the same in both languages. Those rows exist only to silence a
warning. Adding a funder means editing two files.

## Goals

- Write a row only when there is something to translate.
- Keep everything about an organization in one place.
- Get common city and country names right without typing them.
- Still notice misspelled names and forgotten translations.

## Non-goals

- Filling in the country from the city, and a list of all cities
  (slice 4).
- Languages other than English and French (slice 13).
- Full names of organizations from an outside source (see Approaches).
- A command to migrate old data: there is one user, whose data is
  converted once by a throwaway script.

It fails if a CV silently shows a wrong name, or if `parco lint` reports
so many harmless names that nobody reads it.

## Two kinds of text

A `glossary:` is one of two kinds. The kind is deduced, never declared:

| Kind | Glossaries today | No translation found |
|---|---|---|
| **Names** | `organization`, `city`, `country` | Same in every language, no warning |
| **Words** | `role`, `program`, `grant_role`, and any other | Shown as typed, and `parco lint` warns, as today |

A glossary holds names when a category provides it (organizations) or
when the tool ships a table for it (cities, countries). A word that is
deliberately the same in both languages is written in both columns of
`translations.csv`.

Interface strings (`section`, `subsection`, `label`) keep the strict
rule: a blank side is reported.

## Organizations

The `organizations` category gains `name_en` and `name_fr`, and its
schema says which glossary it provides:

```yaml
name: organizations
key: given
provides: {glossary: organization, name: name}   # reads name_en / name_fr
```

`provides:` works for any category; no code names `organizations`.

- An organization has a row when its name is translated, when entries
  store an acronym, or when it carries a fact (type, city). Otherwise it
  is only typed in the entries.
- One name filled: it serves both languages. None: the `id` is shown.
- Ids match ignoring case, as `translations.csv` does today. Lookups
  (`funder_type`) follow the same rule.
- Departments and faculties are organizations too, as today.
- `translations.csv` no longer holds this glossary. `parco lint` reports
  a leftover row, and `parco translation add organization ...` refuses
  and names the command to use.

## Cities and countries

The tool ships two tables, read from the package and never copied into
the data repo. `parco init` stops seeding countries.

- `countries.csv`: `en, fr`, the rows seeded today.
- `cities.csv`: `city_en, city_fr, country`, only cities whose names
  differ, where `country` is the English name in `countries.csv`.

A value matches on either language's name, ignoring case, so "Montréal"
typed in an entry still gives "Montreal" on an English CV. A city also
needs its country, read from the field of the same entry that has
`glossary: country`: London in Canada stays "London" in French. No
country, no match.

A `translations.csv` row of category `city` or `country` comes first. It
serves for exceptions: "Online", or another spelling than the table's.

**Countries are a closed list**, so `parco lint` still warns when one is
neither in the table nor in `translations.csv`.

### Making the city table

`tools/build_cities.py` builds it and is run by hand, rarely. It
downloads two public sources, which the tool itself never contacts:

- **GeoNames** for the names (CC BY 4.0: credited in the README).
- **ROR**, the Research Organization Registry (CC0), to tell which
  cities are likely on an academic or artistic CV.

A city is kept when it is its country's capital or largest city, or has
at least 3 active organizations in ROR, and when its names differ. That
gives about 670. `tools/city_corrections.csv` then adds, replaces or
removes names, so a rebuild never loses them. The result is proofread
before shipping; GeoNames is often wrong on accents ("Régina") and keeps
outdated names.

## `parco lint`

- **Names too much alike.** Within a names glossary, two values used in
  the data are reported, once per pair, when they differ only by case,
  accents or punctuation, or are at least 90% similar ("Media Center" /
  "Media Centre"). Names that differ only by digits are not. Two
  organizations that each have a row are known to be distinct and never
  reported. On real data this finds 4 pairs, all true mistakes; at 80%,
  half of the 8 are false.
- Words with no translation, countries not in the list and leftover
  organization rows, as said above.

All are warnings and never block. `parco lint --fix` keeps offering to
add a missing translation, for words only.

## The form

```
 Venue             [ Fonderie Exemple                     ]
                     New organization. F3 adds its names
 Role              [ Jury member                          ]
   In French       [ Membre du jury                       ]
```

- **New organization:** a hint under the field. `F3` opens a small panel
  with its id, name in each language and type. Ignoring it is fine.
- **New word** (role, program): leaving the field opens the panel with
  the text already in both languages' place, to correct. `Esc` skips it,
  and lint will remind.
- Nothing is written before the entry itself is saved. The entry, the
  organization and the translation then go in one commit; cancelling the
  entry drops them all.
- `--plain` asks the same things as questions, each skippable.

The rules (what is new, what to ask) live in the core, for the MCP
server and a later graphical interface.

## Converting the real data

On a copy first, then compared: all CVs must read the same except for
names the maintainer agreed to change (Augsbourg, Groningue, Abou Dabi).

- Organization rows that translate or expand something move to
  `organizations.csv`; the others go.
- Country and city rows that say what the tables say go. Those that
  differ stay as exceptions, except the three names above.
- The misspelled pairs lint finds are shown to the maintainer, who
  decides.

`translations.csv` should end near 130 rows.

## Approaches considered

| Question | Options | Choice |
|---|---|---|
| Untranslated names | Warn (today); a "same everywhere" mark; **silence, and compare names** | Silence: a mark is one more row to write for nothing |
| Organization names | Keep two files; **names in `organizations`** | One place to edit |
| Which cities | Over 100,000 people (misses Venice, Siena); regional capitals and a share of the largest (1,187 names, still misses Mantua); **3 organizations in ROR** (671, misses none of those tested) | The shortest and the most complete |
| Organizations from ROR | Tried: 17 of 179 found, 6 with both languages; art venues are absent | Set aside |

## Tests

- Invented data only. The builder is tested on a tiny sample of each
  source, never on the network.
- Resolution: names, words, exceptions first, either language typed, two
  cities of the same name, no country, one name filled.
- Lint: each warning, and silence for an ordinary untranslated name.
- Form: both panels, skipping, cancelling, one commit.
- The sample repo and `starter_config/` follow the new layout.

## Left to the builder

- How the tables are loaded and cached, and the exact wording of hints.
- The panel's layout, as long as nothing typed is lost.

Calls made while writing, for the maintainer to check: countries still
warn when unknown; the 90% threshold; `F3` for the panel; a city without
a country is left as typed.
