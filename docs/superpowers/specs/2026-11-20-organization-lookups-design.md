# Organization lookups — design

## Intent

Grants need to be split by kind of funder (large research councils,
internal/institutional funding, arts councils, other public bodies or
foundations). The funder decides the kind, and there are few distinct
funders, so the kind belongs to the funder, entered once, rather than
repeated on every grant. Organizations behave like venues on
presentations: a small set of recurring institutions referenced from many
rows. The same mechanism should later give venues a type, city, etc.

## Goals

- Classify a grant by its funder's type without storing the type on the grant.
- Enter organizations by a short key (an acronym such as `FRQSC`, `CCA`,
  `SSHRC`), the same key used in `translations.csv` for the EN/FR names.
- `stats --by/--filter` and `query` work on the looked-up value.
- Generic: any category can look up any field of another category by key.

## Non-goals

- Real foreign keys: IDs, renames propagating, cascading, chained lookups.
- A pick-list of organizations in the add/edit wizard.
- `build` rendering derived fields (an existing gap, shared with `amount_cad`).
- Migrating every category's organization values to keys at once.

## Anti-goals

- Hardcoding grant- or user-specific types in the core or the starter.
- Blocking entry when a key has no organizations row (lint warns only).

## Approaches considered

1. **Ad-hoc SQL joins only** (`parco query` over an organizations view):
   no code, but `stats`, `list` and profiles never see the type.
2. **Declared lookups in the schema** (chosen): a field names the table,
   the matching field and the target field; computed like `amount_cad`.
   About 150 lines plus tests; reusable for venues.
3. **Real foreign keys**: IDs, wizard pickers, rename propagation. Too much
   machinery for the scale, and against the "users never type IDs" rule.

For the duplicated organization list, the chosen variant keeps EN/FR names
in `translations.csv` and attributes in `organizations.csv`; both share the
key. Moving names into `organizations.csv` and backing the glossary with it
was set aside as a larger refactor of build/lint/completion.

## Design

### `organizations` category

An ordinary category (`categories/organizations.yaml`,
`entries/organizations.csv`, generic handler, no starter view):

| field | notes |
|---|---|
| `id`, `weight` | standard |
| `key` | required; the value other categories store (e.g. `FRQSC`); dedup `exact` → duplicate |
| `type` | `vocab: organization_type` |
| `city` | `glossary: city` |
| `country` | `glossary: country` |
| `url` | |
| `comment` | text, last as in every schema |

`key` sits next to the 6-hex `id` so the ID convention stays uniform. The
EN/FR display names stay in `translations.csv` under `category:
organization`, keyed by the same `key` — the glossary mechanism already
works that way (its first column is the stored value).

Starter `organization_type` is generic: `university, research-council,
arts-council, government, foundation, cultural-organization, company,
other`. A data repo replaces it with its own list.

### `lookups` (schema-level)

```yaml
lookups:
  - {name: funder_type, table: organizations, match: funder, field: type}
```

Declared next to `fields`/`dedup` rather than as a field attribute, since
every reader of `fields` (wizard, CSV header, validation, `list_fields`)
would otherwise have to skip a field that is never stored.

- `name`: the derived column; must not collide with a field. `table`: the
  category to read; `match`: a field of this category whose value is
  compared with the target's `key`; `field`: the target field returned.
- Never stored in the CSV (like `amount_cad`): exposed through
  `derived_fields()`/`derive()` and as a `LEFT JOIN` in the DuckDB view, so
  `stats`, `list`, `query` and `--filter` see it with no further changes.
- Matching is exact on the stripped stored value; blank `match` gives no value.
- One hop only, by construction: a target `field` must be a stored field
  of the target, and lookups are not fields.
- Lint: a non-blank `match` value with no target row → warning; an unknown
  table, a target with no `key` field or an unknown target field → error.
- Completion/`parco schema`: the lookup's values are the target field's
  vocab when it has one.

### SPECS

Amend the "no foreign keys / joins" rule: declared lookups by key into
another category are allowed; foreign keys as above remain out of scope.
Document the `organizations` category and the `lookup` attribute.

### Data repo (after the code)

- A data-repo `organization_type` list matching how the user classifies funders.
- Create organizations rows for the grant funders; switch `grants.funder`
  to keys; add acronym-keyed `organization` rows to `translations.csv`
  (replacing the full-name rows for those funders).
- Add the `funder_type` lookup to `categories/grants.yaml`.
- Other categories migrate gradually; full names keep working as keys.

## Left to the builder

- Where lookup resolution lives (likely a small core module used by the
  base handler and by `data.py`'s view creation).
- Caching the target table per handler/context.
- Exact lint message wording and issue codes.
