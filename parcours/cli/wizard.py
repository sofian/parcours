"""Every interactive piece of the add/edit/delete wizard: per-field
prompting, the confirm-before-write screen, the duplicate-check prompt,
and search/pick. CLI layer only — nothing here is imported by core (see
SPECS.md, "Data entry" and "Finding a row to edit or delete")."""

from dataclasses import replace
from datetime import date

import typer

from ..core.additions import Addition, addition_problem, asked_fields, first_values, new_name
from ..core.describe import UNSEARCHED_FIELDS
from ..core.dates import InvalidDateError, date_format_hint, date_input_problem, parse_partial_date
from ..core.glossaries import Glossaries
from ..core.keys import GIVEN, KeySettings, key_after_edit, key_problem, propose_key
from ..core.listing import known_list_names, list_cells, list_columns
from ..core.schema import CategorySchema, FieldSpec
from ..core.suggest import KnownValues
from ..core.text import fold
from .table import render_table, terminal_width


def _require_one_of_group(schema: CategorySchema, field_name: str) -> list[str] | None:
    for group in schema.require_one_of:
        if field_name in group:
            return group
    return None


def _ask_vocab_field(field: FieldSpec, choices: list[str], current: str | None, required: bool) -> str:
    typer.echo(f"{field.name}:")
    for i, choice in enumerate(choices, start=1):
        typer.echo(f"  {i}. {choice}")
    if not required:
        typer.echo("  0. [skip]")

    # `current` (edit's existing value, or add's --field prefill) wins
    # over the schema's own static `default:` when both are present. A
    # `$`-prefixed default (e.g. `$currency.default`) is a template
    # placeholder resolved elsewhere, not a literal vocab choice — skip
    # it here rather than offering it as a nonsense numbered option.
    preselected = current or (field.default if isinstance(field.default, str) and not field.default.startswith("$") else None)
    default_number = None
    if preselected and preselected in choices:
        default_number = choices.index(preselected) + 1

    while True:
        answer = typer.prompt("Choice", default=default_number, show_default=default_number is not None)
        try:
            number = int(answer)
        except (TypeError, ValueError):
            typer.echo("Please enter a number.")
            continue
        if number == 0 and not required:
            return ""
        if 1 <= number <= len(choices):
            return choices[number - 1]
        typer.echo("Not a valid choice.")


def _ask_plain_field(field: FieldSpec, current: str | None, required: bool) -> str:
    default = current or ""
    if not current and field.type == "date" and required:
        # Pre-fill today at the field's own precision floor, so accepting
        # the default with Enter always passes validation.
        default = {"month": date.today().strftime("%Y-%m"), "day": date.today().isoformat()}.get(
            field.precision, str(date.today().year)
        )
    prompt_suffix = "" if required else " ([Enter] to skip)"
    label = field.name
    if field.type == "date":
        label = f"{field.name} ({date_format_hint(field.precision)})"

    while True:
        answer = typer.prompt(f"{label}{prompt_suffix}", default=default, show_default=bool(default)).strip()
        if required and not answer:
            typer.echo(f"'{field.name}' is required.")
            continue
        if answer and field.type == "date":
            problem = date_input_problem(answer, field.precision)
            if problem:
                typer.echo(problem)
                continue
        return answer


def _ask_field(field: FieldSpec, vocab: dict, current: str | None, required: bool | None = None) -> str:
    """`required` overrides `field.required` — the full wizard passes the
    answers so far through `field.is_required()` so a `required_unless`
    condition met by an earlier answer makes this field skippable."""
    if required is None:
        required = field.required
    if field.vocab:
        choices = vocab.get(field.vocab, [])
        if not choices:
            raise typer.BadParameter(
                f"vocab list '{field.vocab}' for field '{field.name}' is empty or undefined in vocab.yaml"
            )
        return _ask_vocab_field(field, choices, current, required)
    return _ask_plain_field(field, current, required)


def ask_field_by_name(schema: CategorySchema, vocab: dict, field_name: str, current: str | None) -> str:
    """Prompts for a single named field, reusing the same vocab/date/plain
    logic as the full wizard. Used by `parco lint --fix-interactive` to
    correct just the field(s) lint flagged, without walking the whole row."""
    field = schema.get_field(field_name)
    return _ask_field(field, vocab, current)


def ask_group_fields(
    schema: CategorySchema, vocab: dict, group: list[str], prefill: dict[str, str] | None = None
) -> dict[str, str]:
    """Prompts for every field in a `require_one_of` group, re-looping
    until at least one is filled in. Shared by the full wizard
    (`collect_field_values`) and `parco lint --fix-interactive`, which
    targets just this group when a require_one_of issue is flagged."""
    prefill = prefill or {}
    values: dict[str, str] = {}
    while True:
        for name in group:
            field = schema.get_field(name)
            values[name] = _ask_field(field, vocab, prefill.get(name))
        if any(values[name].strip() for name in group):
            return values
        typer.echo(f"At least one of {group} must be filled in.")


def collect_field_values(
    schema: CategorySchema, vocab: dict, prefill: dict[str, str] | None = None
) -> dict[str, str]:
    prefill = prefill or {}
    values: dict[str, str] = {}
    handled_groups: set[tuple[str, ...]] = set()

    # `weight` is a manual ordering hint, filled in last if at all — every
    # schema conventionally declares it right after `id` for CSV column
    # layout, which is not the order it makes sense to prompt for it in.
    # `comment`, the data-entry note, comes after it.
    trailing = ("weight", "comment")
    ordered_fields = [f for f in schema.fields if f.name not in trailing]
    for name in trailing:
        ordered_fields += [f for f in schema.fields if f.name == name]

    for field in ordered_fields:
        if field.generated:
            continue

        group = _require_one_of_group(schema, field.name)
        if group is not None:
            group_key = tuple(group)
            if group_key in handled_groups:
                continue
            handled_groups.add(group_key)
            values.update(ask_group_fields(schema, vocab, group, prefill))
            continue

        # Goes through `values` rather than dropping the key, so that an
        # edit into the skipped state clears the old value instead of
        # leaving it behind.
        if field.is_skipped({**prefill, **values}):
            values[field.name] = ""
            continue

        # Blank means the language of the only title, or the repo's default.
        if field.language_of and not prefill.get(field.name):
            values[field.name] = ""
            continue

        values[field.name] = _ask_field(
            field, vocab, prefill.get(field.name), required=field.is_required({**prefill, **values})
        )

    return values


def ask_additions(
    schema: CategorySchema, schemas: dict[str, CategorySchema], vocab: dict, glossaries: Glossaries,
    known: KnownValues, values: dict[str, str], original: dict | None = None,
) -> list[Addition]:
    """Asks about the new organizations and words of an entry, each one
    skippable. Names other entries use, and what an edit left as it was,
    aren't asked about."""
    additions: dict[tuple[str, str], Addition] = {}
    for spec in schema.fields:
        value = values.get(spec.name) or ""
        new = new_name(glossaries, schema, spec.name, value)
        if new is None or (original is not None and value == (original.get(spec.name) or "")):
            continue
        identity = (new.glossary.casefold(), new.value.casefold())
        if identity in additions:
            continue
        if new.category is None:
            question = f"'{new.value}' has no translation. Add it?"
        elif new.value.casefold() in {name.casefold() for name in known.values(schema, spec.name)}:
            continue
        else:
            question = f"'{new.value}' is a new {new.glossary}. Add its names?"
        if not typer.confirm(question, default=False):
            continue
        first = first_values(new, schemas)
        while True:
            answers = {
                field.name: _ask_field(field, vocab, first[field.name], required=False)
                for _, field in asked_fields(new, schemas)
            }
            problem = addition_problem(new, answers)
            if problem is None:
                break
            typer.echo(f"{problem}.")
        additions[identity] = Addition(new, answers)
    return list(additions.values())


def _ask_key(taken: list[str], default: str | None) -> str:
    while True:
        key = typer.prompt("id", default=default, show_default=bool(default)).strip()
        problem = key_problem(key, taken)
        if problem is None:
            return key
        typer.echo(problem)


def ask_new_key(
    schema: CategorySchema, settings: KeySettings, values: dict, taken: list[str], prefill: str | None = None
) -> str:
    """The `id` prompt of a new entry, filled with the templates' key (or
    `prefill`). A `given` key has no default."""
    if prefill:
        problem = key_problem(prefill, taken)
        if problem is None:
            return _ask_key(taken, prefill)
        typer.echo(problem)
    default = propose_key(schema, settings, values, taken) if schema.key not in (None, GIVEN) else None
    return _ask_key(taken, default)


def ask_key_after_edit(
    schema: CategorySchema, settings: KeySettings, old_row: dict, values: dict, taken: list[str],
    prefill: str | None = None,
) -> str:
    """The key of an edited entry. `taken` leaves out its own. When its key
    no longer fits, the new one is only offered: keeping the old one makes
    it a chosen key, which later edits leave alone."""
    current = old_row.get("id") or ""
    if prefill or not current.strip():
        return ask_new_key(schema, settings, values, taken, prefill)
    proposed = key_after_edit(schema, settings, old_row, values, taken)
    if proposed == current:
        return _ask_key(taken, current)

    typer.echo(f"Key: {current} → {proposed}")
    typer.echo("  1. use the new key")
    typer.echo("  2. keep the current one")
    typer.echo("  3. type another")
    while True:
        choice = typer.prompt("Choice", default="1").strip()
        if choice == "1":
            return proposed
        if choice == "2":
            return current
        if choice == "3":
            return _ask_key(taken, None)
        typer.echo("Not a valid choice.")


def confirm_and_check_duplicates(
    handler, values: dict[str, str], existing_rows: list[dict], self_id: str | None = None, key: str | None = None
) -> bool:
    """Show the confirm-before-write screen, then run the category
    handler's dedup check. Returns True if the write should proceed.
    `self_id` is the edited entry's id, `key` the one it will have."""
    typer.echo("\nReview:")
    if key is not None:
        typer.echo(f"  id: {key}" if not self_id or self_id == key else f"  id: {self_id} → {key}")
    for name, value in values.items():
        typer.echo(f"  {name}: {value or '(skip)'}")

    if not typer.confirm("Write this entry?"):
        return False

    candidate = {"id": key or self_id or "", **values}
    if self_id is not None:
        existing_rows = [row for row in existing_rows if row.get("id") != self_id]
    matches = handler.find_matches(candidate, existing_rows)

    for match in matches:
        if match.kind == "related":
            typer.echo(f"Related existing entry {match.existing_row_id}: {match.reason}")

    duplicates = [m for m in matches if m.kind == "duplicate"]
    if duplicates:
        typer.echo("\nPossible duplicates found:")
        for match in duplicates:
            typer.echo(f"  {match.existing_row_id}: {match.reason}")
        if not typer.confirm("Add anyway?"):
            return False

    return True


def picker_columns(schema: CategorySchema) -> list[str]:
    """The schema's list columns, minus names pickers can't show: unknown
    ones (which `parco lint` reports) and handler-derived ones (pickers
    don't load the handler) — so `list_fields` never blocks editing or
    deleting. Falls back to the required fields if nothing is left."""
    known = known_list_names(schema, [])
    usable = [name for name in schema.list_fields if name in known]
    return list_columns(replace(schema, list_fields=usable))


def row_label(schema: CategorySchema, row: dict, language: str = "en") -> str:
    """One-line description of a row from its list columns (id left out),
    e.g. for `lint --fix`'s per-row heading."""
    cells = list_cells(row, picker_columns(schema)[1:], language)
    return " · ".join(value for value in cells.values() if value)




def search_rows(rows: list[dict], search_text: str) -> list[dict]:
    needle = fold(search_text)
    return [
        row for row in rows
        if any(
            needle in fold(str(value))
            for name, value in row.items() if value and name not in UNSEARCHED_FIELDS
        )
    ]


def _sort_key(schema: CategorySchema, field_name: str, row: dict):
    """Returns None for a blank/unparseable value, so callers can push
    those to the end regardless of sort direction rather than letting them
    sort arbitrarily first or in the middle."""
    value = row.get(field_name)
    if not value:
        return None

    field = schema.get_field(field_name)
    if field and field.type == "date":
        try:
            return parse_partial_date(value).start_bound()
        except InvalidDateError:
            return None
    if field and field.type == "int":
        try:
            return int(value)
        except ValueError:
            return None
    return value.lower()


def order_rows(schema: CategorySchema, rows: list[dict], field_name: str, descending: bool = False) -> list[dict]:
    keyed = [(_sort_key(schema, field_name, row), row) for row in rows]
    sortable = [(key, row) for key, row in keyed if key is not None]
    unsortable = [row for key, row in keyed if key is None]

    sortable.sort(key=lambda pair: pair[0], reverse=descending)
    return [row for _, row in sortable] + unsortable


def pick_row(schema: CategorySchema, matches: list[dict], language: str = "en") -> dict | None:
    if not matches:
        # Defensive fallback: main.py checks `if not matches` itself before
        # calling pick_row, so this branch shouldn't currently be hit — but
        # keep it safe (and silent, so no caller can get a double message).
        return None

    columns = picker_columns(schema)
    cells = [{"#": str(i), **list_cells(row, columns, language)} for i, row in enumerate(matches, start=1)]
    typer.echo(render_table(["#", *columns], cells, terminal_width()))

    choice = typer.prompt("Pick a number ([Enter] to cancel)", default="", show_default=False)
    if not choice.strip():
        return None
    try:
        index = int(choice)
    except ValueError:
        typer.echo("Not a valid number.")
        return None
    if not (1 <= index <= len(matches)):
        typer.echo("Not a valid number.")
        return None
    return matches[index - 1]
