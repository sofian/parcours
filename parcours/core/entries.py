"""Row-level add/edit/rename/delete for a category's CSV: its keys, the
actual CSV rewrite, and the per-write auto-commit to the data repo (see
SPECS.md, "Data entry" and "Auto-commit"). Core layer: no prompting or
printing — the CLI wizard owns all of that."""

import csv
import secrets
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .data import category_csv_path, load_category_rows
from .keys import (
    GIVEN, KeySettings, is_automatic, key_problem, load_key_settings, propose_key, renames_automatically,
)
from .repo import load_repo_config
from .schema import CategorySchema

if TYPE_CHECKING:
    from .additions import Addition   # which builds on this module

_ID_BYTES = 3  # secrets.token_hex(3) -> 6 hex characters


class EntryNotFound(Exception):
    """Raised by edit_entry/delete_entry for an id that doesn't exist in
    that category's CSV."""


class CommitFailed(Exception):
    """Raised when git fails to commit a write for a reason other than there being
    nothing to commit (no repo, missing user.email/user.name, a rejecting
    pre-commit hook, another git command running, etc). The row has already been written to the CSV by
    the time this is raised."""


class KeyRequired(Exception):
    """Raised when a `key: given` category gets a new entry without a key."""


class InvalidKey(ValueError):
    """Raised for a key that is taken, blank or badly formed. Nothing has
    been written."""


class NameRefused(InvalidKey):
    """Raised when a new name the entry brings can't get its row, because
    it has one by now. Nothing has been written."""


class AmbiguousKey(Exception):
    """Raised when several rows share the id to act on, which only a hand
    edit of the CSV can cause (`parco lint` reports it)."""


class FileOpenElsewhere(Exception):
    """Raised before renaming in a CSV another program has open: saving
    there would undo it."""


def key_settings(data_dir: Path) -> KeySettings:
    return load_key_settings(load_repo_config(data_dir))


def new_id(data_dir: Path, schema: CategorySchema, row: dict, taken: Iterable[str]) -> str:
    """A free id for a new row: from the category's key templates, or
    random when it has none."""
    if schema.key == GIVEN:
        raise KeyRequired(f"{schema.name}: a key must be typed for each entry")
    taken = set(taken)
    if schema.key is not None:
        return propose_key(schema, key_settings(data_dir), row, taken)
    while (candidate := secrets.token_hex(_ID_BYTES)) in taken:
        pass
    return candidate


def check_exists_once(schema: CategorySchema, rows: list[dict], row_id: str) -> None:
    """Raises EntryNotFound or AmbiguousKey unless exactly one row has this id."""
    count = sum(row.get("id") == row_id for row in rows)
    if not count:
        raise EntryNotFound(f"No {schema.name} entry with id '{row_id}'")
    if count > 1 and not (row_id or "").strip():
        advice = (
            f"type their keys in entries/{schema.name}.csv" if schema.key == GIVEN
            else "run `parco lint --fix` to give them one"
        )
        raise AmbiguousKey(f"{count} {schema.name} entries have no id: {advice}")
    if count > 1:
        raise AmbiguousKey(
            f"{count} {schema.name} entries share the id '{row_id}': give each its own in entries/{schema.name}.csv"
        )


def _with_new_ids(schema: CategorySchema, rows: list[dict], renames: dict[str, str]) -> list[dict]:
    """`rows` with every `{old: new}` applied at once, so that keys can
    swap or chain. The only code that changes an existing id."""
    for old in renames:
        check_exists_once(schema, rows, old)
    taken = [row.get("id") for row in rows if row.get("id") not in renames]
    for new in renames.values():
        problem = key_problem(new, taken)
        if problem:
            raise InvalidKey(problem)
        taken.append(new)
    return [{**row, "id": renames.get(row.get("id"), row.get("id"))} for row in rows]


def write_all_rows(csv_path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    """Columns of `rows` that `fieldnames` leaves out (added by hand, or
    no longer in the schema) are kept, after the others."""
    fieldnames = list(dict.fromkeys([*fieldnames, *(name for row in rows for name in row)]))
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in fieldnames})


def is_file_dirty(data_dir: Path, filename: str) -> bool:
    """True if `filename` already had uncommitted changes relative to
    HEAD (staged or unstaged) *before* whatever write is about to
    happen. Callers MUST call this before `write_all_rows` — once the
    write has landed on disk, git can no longer distinguish "dirty
    before this write" from "dirty because of this write" for an
    already-tracked file. A brand-new, never-tracked file does not
    count as dirty (there's nothing pre-existing to protect against
    folding together)."""
    status = subprocess.run(
        ["git", "status", "--porcelain", "--", filename],
        cwd=data_dir, check=True, capture_output=True,
    )
    return bool(status.stdout) and not status.stdout.startswith(b"??")


def git_commit(data_dir: Path, filenames: str | list[str], message: str, was_already_dirty: bool) -> bool:
    """Commits the current content of these files and nothing else, unless
    `was_already_dirty` (computed by the caller via `is_file_dirty`, BEFORE
    writing) — in that case the write still happened, but committing now
    would silently fold every other pending change in them into a message
    that only names this one row. Returns whether it actually committed."""
    if was_already_dirty:
        return False
    filenames = [filenames] if isinstance(filenames, str) else filenames
    try:
        subprocess.run(["git", "add", "--", *filenames], cwd=data_dir, check=True, capture_output=True)

        status_after = subprocess.run(
            ["git", "status", "--porcelain", "--", *filenames],
            cwd=data_dir, check=True, capture_output=True,
        )
        if not status_after.stdout.strip():
            # Nothing changed (e.g. an edit with identical values) —
            # the row is already correctly on disk, so there's nothing to commit.
            return False

        subprocess.run(["git", "commit", "-m", message, "--", *filenames], cwd=data_dir, check=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode() if exc.stderr else str(exc)
        raise CommitFailed(f"git commit failed: {stderr}") from exc
    return True


def _filename(data_dir: Path, path: Path) -> str:
    return path.relative_to(data_dir).as_posix()


def dirty_files(data_dir: Path, schema: CategorySchema, values: dict, additions: "Iterable[Addition]" = ()) -> list[str]:
    """The files saving this entry would write that have pending changes of
    their own: with any, `add_entry` and `edit_entry` don't commit."""
    from .additions import addition_path, used_additions

    paths = [category_csv_path(data_dir, schema.name)]
    paths += [addition_path(data_dir, addition) for addition in used_additions(schema, values, additions)]
    return [name for name in dict.fromkeys(_filename(data_dir, path) for path in paths) if is_file_dirty(data_dir, name)]


def _write_entry(
    data_dir: Path, schema: CategorySchema, rows: list[dict], values: dict, additions: "Iterable[Addition]", message: str,
) -> None:
    """Writes the category's `rows` and the new names `values` uses, all in
    one commit. Whatever can be refused is, before the first write."""
    from .additions import NameTaken, rows_to_add, used_additions

    csv_path = category_csv_path(data_dir, schema.name)
    files = {csv_path: (schema.field_names(), rows)}
    try:
        for new in rows_to_add(data_dir, used_additions(schema, values, additions)):
            before = files[new.path][1] if new.path in files else load_category_rows(data_dir, new.path.stem)
            files[new.path] = (new.fieldnames, [*before, *new.rows])
    except NameTaken as exc:
        raise NameRefused(str(exc)) from exc

    filenames = [_filename(data_dir, path) for path in files]
    was_already_dirty = any([is_file_dirty(data_dir, name) for name in filenames])
    for path, (fieldnames, content) in files.items():
        write_all_rows(path, fieldnames, content)
    git_commit(data_dir, filenames, message, was_already_dirty)


def add_entry(
    data_dir: Path, schema: CategorySchema, values: dict, key: str | None = None, additions: "Iterable[Addition]" = (),
) -> dict:
    """`key` is the one the user typed or accepted; None generates it.
    `additions` are the new names it brings, written in the same commit."""
    rows = load_category_rows(data_dir, schema.name)
    taken = [row.get("id") for row in rows]
    row_id = new_id(data_dir, schema, values, taken) if key is None else key
    problem = key_problem(row_id, taken)
    if problem:
        raise InvalidKey(problem)
    row = {"id": row_id, **values}
    _write_entry(data_dir, schema, [*rows, row], values, additions, f"Added {schema.name} entry {row_id}")
    return row


def edit_entry(
    data_dir: Path, schema: CategorySchema, row_id: str, values: dict, new_id: str | None = None,
    additions: "Iterable[Addition]" = (),
) -> dict:
    """`new_id` also renames the entry, and `additions` are the new names
    it brings, all in the same commit."""
    rows = load_category_rows(data_dir, schema.name)
    check_exists_once(schema, rows, row_id)
    message = f"Edited {schema.name} entry {row_id}"
    if new_id is not None and new_id != row_id:
        rows = _with_new_ids(schema, rows, {row_id: new_id})
        message = f"Edited {schema.name} entry {new_id} " + (f"(was {row_id})" if row_id else "(had no id)")
        row_id = new_id

    updated_row = {"id": row_id, **values}
    new_rows = [{**row, **updated_row} if row.get("id") == row_id else row for row in rows]
    _write_entry(data_dir, schema, new_rows, values, additions, message)
    return updated_row


def rename_entries(data_dir: Path, schema: CategorySchema, renames: dict[str, str]) -> None:
    """Changes several ids at once (`{old: new}`), in one commit."""
    renames = {old: new for old, new in renames.items() if old != new}
    if not renames:
        return
    csv_path = category_csv_path(data_dir, schema.name)
    filename = csv_path.relative_to(data_dir).as_posix()
    if is_open_elsewhere(csv_path):
        raise FileOpenElsewhere(f"{filename} is open in another program. Close it and run again.")
    rows = _with_new_ids(schema, load_category_rows(data_dir, schema.name), renames)
    if len(renames) == 1:
        [(old, new)] = renames.items()
        message = f"Renamed {schema.name} entry {old} to {new}"
    else:
        message = f"Renamed {len(renames)} {schema.name} entries"

    was_already_dirty = is_file_dirty(data_dir, filename)
    write_all_rows(csv_path, schema.field_names(), rows)
    git_commit(data_dir, filename, message, was_already_dirty)


def outdated_keys(data_dir: Path, schema: CategorySchema) -> dict[str, str]:
    """`{current: proposed}` for every key its row's templates no longer
    give, hand-chosen ones included. Empty for a category whose keys don't
    follow. Rows without an id, or sharing one, are left to `parco lint`."""
    settings = key_settings(data_dir)
    if not renames_automatically(schema, settings):
        return {}
    rows = load_category_rows(data_dir, schema.name)
    ids = [row.get("id") or "" for row in rows]
    outdated = [
        row for row, row_id in zip(rows, ids)
        if row_id and ids.count(row_id) == 1 and not is_automatic(schema, settings, row, row_id)
    ]
    # A key about to be freed can be proposed to another row.
    taken = set(ids) - {row["id"] for row in outdated}
    proposals = {}
    for row in outdated:
        proposals[row["id"]] = propose_key(schema, settings, row, taken)
        taken.add(proposals[row["id"]])
    return proposals


def delete_entry(data_dir: Path, schema: CategorySchema, row_id: str) -> None:
    rows = load_category_rows(data_dir, schema.name)
    check_exists_once(schema, rows, row_id)

    filename = category_csv_path(data_dir, schema.name).relative_to(data_dir).as_posix()
    new_rows = [row for row in rows if row.get("id") != row_id]
    was_already_dirty = is_file_dirty(data_dir, filename)
    write_all_rows(category_csv_path(data_dir, schema.name), schema.field_names(), new_rows)
    git_commit(data_dir, filename, f"Deleted {schema.name} entry {row_id}", was_already_dirty)


@dataclass
class IdFillResult:
    """What `fill_missing_ids` did: the ids it generated, per category, and
    the categories it left alone because their CSV was open elsewhere or
    because their keys must be typed."""
    filled: dict[str, list[str]] = field(default_factory=dict)
    locked: list[str] = field(default_factory=list)
    needs_key: list[str] = field(default_factory=list)


def is_open_elsewhere(csv_path: Path) -> bool:
    """LibreOffice keeps `.~lock.<name>#` next to a file it has open;
    writing under it would be lost when the user saves."""
    return (csv_path.parent / f".~lock.{csv_path.name}#").exists()


def fill_missing_ids(
    data_dir: Path, schemas: dict[str, CategorySchema], category_filter: str | None = None
) -> IdFillResult:
    """Gives every row with a blank `id` (typically typed straight into
    the CSV) a fresh one, then commits each changed file like `add` does."""
    result = IdFillResult()
    for name, schema in schemas.items():
        if category_filter and name != category_filter:
            continue
        rows = load_category_rows(data_dir, name)
        blank = [row for row in rows if not (row.get("id") or "").strip()]
        if not blank:
            continue
        if schema.key == GIVEN:
            result.needs_key.append(name)
            continue
        csv_path = category_csv_path(data_dir, name)
        if is_open_elsewhere(csv_path):
            result.locked.append(name)
            continue

        taken = {row.get("id") for row in rows}
        for row in blank:
            row["id"] = new_id(data_dir, schema, row, taken)
            taken.add(row["id"])

        filename = csv_path.relative_to(data_dir).as_posix()
        was_already_dirty = is_file_dirty(data_dir, filename)
        write_all_rows(csv_path, schema.field_names(), rows)
        git_commit(data_dir, filename, f"Filled {len(blank)} missing {name} ids", was_already_dirty)
        result.filled[name] = [row["id"] for row in blank]
    return result
