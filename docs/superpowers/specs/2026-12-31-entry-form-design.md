# Entry form: design

Slice 1b of `ROADMAP.md`. Agreed with the maintainer on 2026-12-30/31,
after trying a throwaway prototype in a real terminal.

## Why

`parco add` and `parco edit` ask one question at a time (22 for a
presentation). There is no way back, no completion and no list to pick
from, and duplicates are only checked at the end. Slices 2, 3 and 4 each
add something to data entry, so the form comes first.

## Goals

- See and fill a whole entry on one screen, in any order.
- Reuse what the data already knows: people, places, events.
- Notice near-duplicates and spelling variants while typing.
- Understand a field without leaving the form.
- Keep every rule in the core, so the MCP server (slice 7) and a later
  graphical interface use the same ones.

## Non-goals

- Understanding a sentence ("round table at ISEA with..."). That is the
  assistant's part (slices 6 and 7).
- Creating an organization from the form (slice 2), linked entries
  (slice 3), a world city list (slice 4).
- A searchable list to pick the entry to edit or delete, and
  `lint --fix` in the form. Both come later; they stay as they are.

It fails if the form gets in the way: text replaced by a suggestion
nobody chose, or an entry that cannot be saved because one fact is
still unknown.

## Approaches considered

| Approach | Trade-off |
|---|---|
| Better one-by-one prompts (`questionary`, `prompt_toolkit`) | Smallest change; still 22 steps with no overview |
| **Full-screen form (`Textual`)**, chosen | Everything visible, free movement; more work and one more dependency |

## The form

```
 New presentation                            ia-creative-2027
 ─────────────────────────────────────────────────────────────
 Language          [ default                            ▾ ]
 Title (en)        [                                      ]
 Title (fr)        [ IA créative                          ]
 Event (en)        [ ISEA 2027                            ]
 Event (fr)        [                                      ]
 Series            [ ISEA                                 ]
 City *            [                                      ]
 ...
 Co-presenters     [ Exemple, Ada ✕ ]
                   [ Rosa Sampel                          ]
                     New name. Similar: Sample, Rosa
 ▸ More fields: session, end date, url, weight, comment
 ─────────────────────────────────────────────────────────────
 Looks like: ...
 ↑↓ fields   F2 help   Ctrl+S save   Esc cancel
```

(The people and event are examples from the discussion.)

**Layout**
- One field per line, in the schema's order. The language is written in
  the label, `(en)` or `(fr)`. `*` marks a required field. Every other
  line has a slightly different background.
- The `language_of` field comes first. Choosing a language puts that
  language first in every bilingual pair, without clearing anything.
- Fields marked `collapsed: true` sit under "More fields", which opens by
  itself when one of them holds a value or has a problem.
- A field that `skip_when` rules out is hidden, and saved blank.
- The key is shown at the top right and follows what is typed. It is also
  the last field under "More fields", where it can be changed. In a
  `key: given` category it is the first field instead, and required.

**Keys**

| Key | Effect |
|---|---|
| `↑` `↓` | Previous or next field; inside an open list, move in the list |
| `Enter` in text | Keep the text as typed, go to the next field |
| `↓` then `Enter` | Take a suggestion, go to the next field |
| `Enter` or `Space` on a list | Open it; choosing goes to the next field |
| `Enter` in a people field | Add the person and stay; on an empty line, next field |
| `Backspace` on an empty people line | Remove the last person |
| `Tab` `Shift+Tab` | Next, previous |
| `F2` | Show or hide help |
| `Ctrl+S` | Save |
| `Esc` | Close the open list; otherwise cancel, asking first if something changed |

No suggestion is ever selected in advance.

**Lists.** A field with a `vocab:` is a drop-down. An optional one starts
on `default`, which leaves the cell blank. A required one starts on
`choose`; left that way, it counts as missing (see Saving). `default:`
values of the schema are preselected on `add`, as today.

**Lists of several values.** `person_list` and `titles_in:` fields use
the same widget: values are added one by one and each can be removed.

**People.** A name is stored `Last, First` and shown "First Last". A name
stored without a comma is shown exactly as written, which already covers
stage names ("MC Dousey") and names whose family name comes first
("Li Modèle"). The form never guesses between the two:

- A known name, a name typed with a comma and a single word are added
  directly.
- A new name of several words without a comma opens a short list, the
  usual form already highlighted, so a second `Enter` accepts it:

```
 Co-presenters     [ Li Modèle                            ]
                   │ Modèle, Li  family name: Modèle       │
                   │ Li Modèle   keep exactly as written   │
```

- A name of three words or more offers each place the comma can go
  ("Exemple, Ada Modèle" / "Modèle Exemple, Ada"), the shortest family
  name first.
- `Esc` goes back to the text. Leaving the field or saving with such a
  name pending asks the same question first.

Names already in an entry are never rewritten.

**Help.** `F2` opens a short panel above the status line: the field's
`help:` text, the expected form (such as a date's precision) and
whether it is required. It stays open and follows the cursor until `F2`
is pressed again. (`F1` is taken by several terminals.)

**Saving**
- An invalid value (a malformed date, an end before its start) blocks
  saving and moves the cursor to it. On `edit`, a value that was already
  invalid and was not touched only shows a warning.
- A missing required value, lists and "at least one of" groups included,
  does not block: "Missing: City" offers *Go back* or *Save incomplete*.
  The cell stays blank and `parco lint` reports it until it is filled.
  The key itself is never optional.
- What a category's handler reports (a citekey not in the export yet) is
  shown as a warning and never blocks.
- If a duplicate is suspected, saving asks once to confirm.
- On `edit`, if the change gives the entry a new key, saving asks whether
  to use the new key or keep the current one.
- The form replaces the review screen: what is saved is what is shown.
- Errors appear under a field once it has been left or on saving, never
  before anything was typed.

## Schema additions

```yaml
- {name: series, suggest: true, fill_from: event,
   help: "The recurring event, e.g. ISEA. For grouping; not shown on a CV."}
- {name: country, glossary: country, fill_from: city}
- {name: url, collapsed: true}
```

| Key | Meaning |
|---|---|
| `help: <text>` | Shown by `F2`, by `parco schema`, and to assistants later |
| `collapsed: true` | Under "More fields" |
| `suggest: true` | Suggest the values this field already has |
| `fill_from: <field>` | When this field is blank, fill it from past entries |

The starter schemas get all four, their present comments becoming `help:`
texts. What is collapsed is a fixed choice in the schema; nothing is
computed while the form runs.

Starting choices, from what the real data rarely fills. `weight` and
`comment` are collapsed everywhere; besides them:

| Category | Collapsed |
|---|---|
| artworks | short_title, series, collaborators, url |
| education | note_en, note_fr |
| events | url |
| exhibitions | format |
| grants | short_title, note_en, note_fr |
| organizations | city, country, url |
| outreach | url |
| presentations | session_en, session_fr, end_date, url |
| press | program, description_en, description_fr |
| publications | featured, note_en, note_fr |
| recognitions | description_en, description_fr |
| skills | level |
| software | url |

`suggest: true` goes to recurring free text: `event`, `session`,
`series`, `program`, `department`, `unit`, `parent_unit`, `course_label`,
`specialization`, `degree_name`. `fill_from`: `country` from `city`,
`series` from `event`.

**Suggestions.** Fields with a `glossary:` share the values of every field
with the same glossary, in all categories. All `person_list` fields share
one list of people. `titles_in:` fields suggest that category's titles.
Other fields suggest only with `suggest: true`. Values a glossary or
`organizations.csv` already knows count as known even if no entry uses
them yet; they come after the used ones. A value matches when each
typed word starts one of its words, in any order, ignoring case and
accents; the most used come first.

**Similar names.** Leaving one of these fields with an unknown value that
resembles a known one shows "New name. Similar: ...". Values that differ
only by their digits (ISEA 2026, ISEA 2027) are not reported.

**Filling.** `fill_from` compares the source value with past entries of
the category, ignoring digits. If all the matches agree, the blank field
is filled, visibly, and can be changed. It follows its source while the
form is open: correcting the city corrects the country, or blanks it when
the new city is unknown. Once the user types in it or clears it, it is
left alone. Filling only happens when the source is changed, so going
through an old entry on `edit` alters nothing.

## Language

A blank `language` now means: the language of the only title filled,
otherwise the default in `parco.yaml`. This also applies to generated
keys. An entry with two different titles and no `language` is no longer
asked about, in the form, the plain wizard or `parco lint`.

Tried on a copy of the real data, the rule changes almost no key. The
conversion below proposes the new ones.

## Moderators

`presentations` gets `moderators`, a `person_list` placed before
`co_presenters`. A `moderated_by` label is added to `translations.csv`:
"Moderated by" / "Modération :". The starter view shows it on a line of
its own when it is filled: "Moderated by Ada Exemple." /
"Modération : Ada Exemple."

## The real data repo

Its schemas are a copy that `parco` does not update, so this slice
converts it once, with a throwaway script tried on a copy first:

- add `help`, `collapsed`, `suggest`, `fill_from` and `moderators` to its
  schemas, keeping the maintainer's own changes;
- add the label, and show the moderation in its presentations view, after
  "With ...";
- fill `moderators`;
- write without a comma a name whose family name comes first, which the
  CVs now show reversed.

The script moves the names out of the
sentences "Moderator: ..." / "Modératrice: ...".
The maintainer reviews the names, and the CVs before and after, before
anything is applied: some names put the family name first. The only
expected changes on the CVs are the added moderation and that name.

## Plain questions

The present wizard stays, for `--plain` and whenever input or output is
not a terminal. It ignores the new schema keys except `help:`, which it
does not show either. `--field value` flags fill the form as they fill
the wizard.

## Code

- Core, without any interface: suggestions, similar names, filling, the
  proposed key, and the list of problems split into *invalid* and
  *missing*. Plain functions over rows and schemas, tested on their own.
- `parcours/cli/form.py`: the Textual screen, loaded only by `add` and
  `edit` so other commands start as fast as before.
- `textual` becomes a dependency. The suggestion list is our own small
  widget: the prototype had to override private parts of
  `textual-autocomplete`.
- Form tests drive the real form with simulated key presses, on the three
  systems of the CI.
- `SPECS.md` ("Data entry", field keys, `presentations`), the sample
  repo and the README follow.

## Left to the builder

Colours, exact similarity threshold, how long text is wrapped, how the
form behaves in a very small window (it must scroll and stay usable at
80 × 24).
