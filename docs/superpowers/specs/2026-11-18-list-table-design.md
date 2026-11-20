# `parco list` as a real table, with per-category `list_fields`

## Intent

The default `parco list` output (`key=value` lines of `id` + required
fields) is hard to read and often omits what you're looking for (e.g. a
grant's `end_date`, or its title). Listing should read like `parco query`'s
table, show a sensible per-category set of columns in a chosen order, and
make it easy to switch to other fields or to the readable text format.

## Goals

- `--format table` prints a real column-aligned table (reusing
  `core/data.py:format_table`).
- Each category schema can declare `list_fields`: the default columns, in
  order.
- `--fields a,b,c` overrides the columns for one invocation; `--fields all`
  shows every schema field.
- `parco.yaml` can set the default list format (`list: {format: text}`);
  `--format` overrides it.
- `edit`/`delete` numbered pickers use the same columns, as a compact
  numbered table.

## Non-goals

- No change to `--format text|markdown|citation` rendering.
- No per-field `listed: true` flag (rejected: a single list also sets
  column order and keeps the setup in one place).
- No way to bring back the old `key=value` output; it is removed.

## Approaches considered

- **A. `list_fields` in each category schema** (chosen): configurable in
  the data repo, nothing hardcoded, sets order.
- B. Built-in heuristic (id + title + dates + required): no config, but
  not tunable per category.
- C. Reuse the `views.yaml` view: views are shaped for CV output, not for
  scanning entries.
- Per-field `listed: true` flag: can't express column order.

## Design

- **Schema:** optional `list_fields: [title, funder, start_date, end_date, amount]`
  at schema level (alongside `fields`, `dedup`, `require_one_of`).
  - `id` is always the first column, implicitly.
  - A bare bilingual name (`title`) resolves to `title_en`/`title_fr` by
    `--lang` (else `parco.yaml` language, else `en`), the same rule
    `views.yaml` uses (`core/templating.py:resolve_field`), including its
    fallback to the other language when the preferred one is blank (so a
    single-language title, as `require_one_of` allows, still shows). An
    explicit `title_fr` is shown as-is.
  - **Collision check:** schema loading rejects a schema that declares
    both a plain field and a bilingual pair of the same base name (`title`
    plus `title_en`/`title_fr`), since the bare name could never reach the
    plain field. This also protects `views.yaml`, which has the same
    blind spot today.
  - Derived fields (e.g. publications' Zotero-backed fields) are allowed;
    the handler loads only when one is named, as `--order-by` already does.
  - Missing `list_fields` → fall back to today's set (required +
    `require_one_of` fields), so older data repos keep working.
- **CLI `list`:**
  - `--fields` (comma-separated, or `all`) replaces `list_fields` for the
    call. The `--order-by` field and derived filter fields are appended
    when not already shown (existing rule kept).
  - `--lang` is now also accepted with `--format table`.
  - Default format: `parco.yaml` `list.format`, else `table`.
- **Pickers (`edit`/`delete`):** same column resolution, rendered as a
  table with a leading `#` column for the choice number.
- **Width (my call):** when stdout is a terminal, long cells are cut with
  `…` so the table fits `shutil.get_terminal_size()`, shrinking the widest
  columns first; when piped, nothing is truncated.
- **Lint (my call):** `parco lint` errors on a `list_fields` name that is
  neither a schema field, a bilingual base name, nor a handler-derived
  field.
- **Starter schemas:** `parco init`'s bundled schemas ship with
  `list_fields` filled in for every category.
- **Core/CLI split:** column resolution (schema + `--fields` + lang →
  column list) lives in core; truncation and printing stay in the CLI.
- **SPECS.md:** update the `list` section (summary line → table,
  `list_fields`, `--fields`, `list.format`) and the schema-level keys.
  Add an open question: bilingual fields are a naming convention
  (`<name>_en`/`<name>_fr`, detected at render time) with `en`/`fr`
  hardcoded; declared translatable fields (`{name: title, translatable: true}`)
  with languages from `parco.yaml` are a separate future design, out of
  scope here.

## Left to the builder

- Exact `list_fields` defaults for each of the twenty starter categories
  (aim: id-recognizable title/name first, then the date(s), then one or
  two distinguishing fields).
- Column header naming (raw field names, e.g. `title` for a resolved
  bilingual field).
