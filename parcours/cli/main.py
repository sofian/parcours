# parcours/cli/main.py
"""The Typer app — thin, owns all prompts/printing (see SPECS.md, "Code
architecture: modular core + thin interfaces")."""

import csv
import dataclasses
import datetime
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import platformdirs
import typer

from ..core.build import BuildError, run_build
from ..core.ccv_xml import CcvParseError
from ..core.citations import UnknownCitationStyle, render_citations, resolve_style
from ..core.commit import CommitResult, commit_pending
from ..core.data import (
    NotASelectQuery,
    category_csv_path,
    filter_rows,
    format_table,
    load_category_rows,
    query_category_rows,
    run_select_query,
)
from ..core.additions import Addition
from ..core.describe import category_summaries, close_matches, describe_category
from ..core.entries import (
    AmbiguousKey,
    CommitFailed,
    EntryNotFound,
    FileOpenElsewhere,
    InvalidKey,
    NameRefused,
    add_entry,
    check_exists_once,
    delete_entry,
    dirty_files,
    edit_entry,
    fill_missing_ids,
    is_file_dirty,
    key_settings,
    outdated_keys,
    rename_entries,
)
from ..core.glossaries import load_glossaries
from ..core.handlers import load_handler
from ..core.handlers.base import CategoryHandler, HandlerContext
from ..core.handlers.publications import PublicationsHandler
from ..core.import_ccv import ImportReport, plan_import, write_import
from ..core.init import (
    GitIdentityMissing,
    GitInitFailed,
    InitAnswers,
    RepoAlreadyExists,
    ScaffoldInsideSourceRepo,
    check_git_identity_configured,
    check_not_inside_source_repo,
    scaffold_repo,
)
from ..core.dates import InvalidDateError, inferred_end, inferred_start, parse_partial_date
from ..core.keys import GIVEN, KeyConfigError, KeySettings, key_after_edit, key_config_errors, key_problem
from ..core.lint import ConfigError, run_lint
from ..core.lookups import references
from ..core.listing import ALL_FIELDS, UnknownListField, list_cells, list_columns
from ..core.profiles import load_profile
from ..core.rates import (
    RefreshResult,
    converted_field,
    has_amount,
    load_rates,
    missing_rates,
    refresh_and_commit,
    unconverted_rows,
)
from ..core.repo import DataRepoNotFound, find_data_repo, load_repo_config
from ..core.schema import CategorySchema, SchemaError, load_all_schemas
from ..core.spellings import Unified, Use, find_variants, spelling_uses, unify, with_one_spelling
from ..core.stats import (
    STATISTICS, Measure, UnknownStatistic, UnknownStatsField, active_year_counts, aggregate_counts, group_key,
    has_end_date, number, overlaps_window, resolve_statistics, row_interval, row_year, summarize,
    values_by_group, year_span, yearly_totals,
)
from ..core.suggest import KnownValues
from ..core.sync import (
    SYNC_FILENAME, Remote, SyncConfigError, SyncError, add_remote, add_remote_to_config, current_branch,
    git_remote_url, load_remotes, push, select_remotes, set_remote_url,
)
from ..core.text import fold
from ..core.text_format import default_view_for, entry_lines
from ..core.translations import (
    TranslationExists,
    TranslationNotFound,
    add_translation,
    delete_translation,
    edit_translation,
    load_translations,
    translations_csv_path,
)
from ..core.views import load_views
from .table import render_table, terminal_width
from ..core.vocab import VocabError, load_vocab
from .discovery import (
    CategoryHelpCommand,
    HelpfulGroup,
    complete_by,
    complete_category,
    complete_field,
    complete_filter,
    complete_stat,
    completion_installed,
    derived_fields_for,
    derived_values_for,
    detect_shell,
    install_completion,
    SUPPORTED_SHELLS,
)
from .wizard import (
    ask_additions,
    ask_field_by_name,
    ask_group_fields,
    ask_key_after_edit,
    ask_new_key,
    collect_field_values,
    confirm_and_check_duplicates,
    order_rows,
    pick_row,
    row_label,
    search_rows,
)

app = typer.Typer(cls=HelpfulGroup, no_args_is_help=True)


@app.callback()
def main():
    """Parcours: a personal, git-tracked academic/artistic CV data system."""


def _find_repo_or_exit() -> Path:
    try:
        return find_data_repo()
    except DataRepoNotFound as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2)


@app.command()
def lint(
    category: str = typer.Argument(None, help="Only lint this category", autocompletion=complete_category),
    fix: bool = typer.Option(
        False, "--fix", help="Generate missing ids, then, on a terminal, ask how to fix each problem"
    ),
):
    """Check category data against its schema, vocab, and translations."""
    data_dir = _find_repo_or_exit()

    if fix:
        _run_lint_fix(data_dir, category)

    try:
        issues = run_lint(data_dir, category_filter=category)
    except ConfigError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2)

    if fix and _can_ask():
        if any(issue.kind == "spelling" for issue in issues):
            if not _fix_spellings(data_dir, category):
                return
            issues = run_lint(data_dir, category_filter=category)
        _fix_issues(data_dir, [issue for issue in issues if issue.kind != "spelling"])
        return

    if not issues:
        typer.echo("No lint issues found.")
        raise typer.Exit(code=0)

    for issue in issues:
        typer.echo(_issue_line(issue))

    error_count = sum(1 for i in issues if i.severity == "error")
    raise typer.Exit(code=1 if error_count else 0)


def _issue_line(issue) -> str:
    location = issue.category
    if issue.row_id:
        location += f"[{issue.row_id}]"
    if issue.field:
        location += f".{issue.field}"
    return f"{issue.severity.upper()}: {location}: {issue.message}"


def _run_lint_fix(data_dir: Path, category: str | None) -> None:
    schemas = _load_schemas_or_exit(data_dir)
    _key_settings_or_exit(data_dir, *(schema for name, schema in schemas.items() if category in (None, name)))
    try:
        result = fill_missing_ids(data_dir, schemas, category)
    except CommitFailed as exc:
        typer.echo(f"The ids were written but not committed: {exc}")
        raise typer.Exit(code=1)
    for name, ids in result.filled.items():
        typer.echo(f"Generated {len(ids)} missing id(s) in {name}.")
    for name in result.locked:
        typer.echo(f"Skipped {name}: entries/{name}.csv is open in another program. Close it and run again.")


def _ask_fix_choice(default: str = "f") -> str:
    prompt = "  [f]ix / [s]kip / [q]uit" if default == "f" else "  [a]dd translation / [s]kip / [q]uit"
    return typer.prompt(prompt, default=default).strip().lower()[:1]


def _fix_spellings(data_dir: Path, category: str | None) -> bool:
    """Asks about each name written in several ways, and uses the chosen
    spelling in every entry. False when the user stops there."""
    schemas = _load_schemas_or_exit(data_dir)
    asked: set[tuple[str, frozenset]] = set()
    while True:
        # Read again after each answer, which may settle another one too.
        glossaries = load_glossaries(data_dir, schemas, required=False)
        uses = spelling_uses(data_dir, schemas, glossaries)
        variants = next((
            v for v in find_variants(uses, glossaries)
            if (v.glossary, frozenset(v.spellings)) not in asked
            and (category is None or any(category in uses[v.glossary][name].first for name in v.spellings))
        ), None)
        if variants is None:
            return True
        asked.add((variants.glossary, frozenset(variants.spellings)))
        typer.echo(f"\n{variants.glossary}{'' if variants.certain else ' (maybe two different ones)'}:")
        for number, name in enumerate(variants.spellings, start=1):
            typer.echo(f"  {number}. {name} ({_describe_use(uses[variants.glossary][name])})")
        choice = _ask_spelling(len(variants.spellings))
        if choice is None:
            return False
        if choice:
            kept = variants.spellings[choice - 1]
            done = _unify_or_exit(data_dir, schemas, variants.glossary, [name for name in variants.spellings if name != kept], kept)
            count = "1 entry" if done.entries == 1 else f"{done.entries} entries"
            typer.echo(f"Now '{kept}' everywhere ({count} changed){_not_committed(done.dirty)}.")


def _describe_use(use: Use) -> str:
    count = "1 entry" if use.count == 1 else f"{use.count} entries"
    return f"{count}, has its own row" if use.listed else count


def _ask_spelling(count: int) -> int | None:
    """The number to keep, 0 to leave them as they are, None to stop."""
    while True:
        answer = typer.prompt("Keep which one, by number ([Enter] to leave as is, q to quit)", default="", show_default=False).strip()
        if answer.lower() == "q":
            return None
        if not answer:
            return 0
        if answer.isdecimal() and 1 <= int(answer) <= count:
            return int(answer)
        typer.echo(f"Type a number from 1 to {count}.")


def _unify_or_exit(
    data_dir: Path, schemas: dict[str, CategorySchema], glossary: str, old: list[str], new: str, message: str | None = None,
) -> Unified:
    try:
        return unify(data_dir, schemas, load_glossaries(data_dir, schemas, required=False), glossary, old, new, message)
    except (InvalidKey, FileOpenElsewhere) as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)
    except CommitFailed as exc:
        typer.echo(f"Names written, but the commit failed: {exc}")
        raise typer.Exit(code=1)


def _not_committed(dirty: list[str]) -> str:
    """What to add to a message when files had changes of their own."""
    if not dirty:
        return ""
    have = "has" if len(dirty) == 1 else "have"
    return f" (not committed — {' and '.join(dirty)} {have} other pending changes; run 'parco commit' when ready)"


def _fix_issues(data_dir: Path, issues: list) -> None:
    """Walks lint issues one row at a time, prompting only for the
    field(s) actually flagged rather than the whole schema (see SPECS.md-
    adjacent design discussion: bulk-fixing 40+ rows through the full
    add/edit wizard would mean re-confirming every untouched field too).
    A word with no translation gets an inline `parco translation
    add`-equivalent instead of a row edit, since the value itself isn't
    wrong. Issues of `translations.csv` itself have no row to edit, so
    they're listed at the end instead."""
    repo_wide = [i for i in issues if i.category == "translations"]
    row_issues = [i for i in issues if i.category != "translations"]

    if not row_issues and not repo_wide:
        typer.echo("No lint issues found.")
        return

    if not row_issues:
        typer.echo("No row-fixable issues found.")
    else:
        try:
            vocab = load_vocab(data_dir / "vocab.yaml")
        except (VocabError, FileNotFoundError, KeyError) as exc:
            typer.echo(f"Config error: {exc}")
            raise typer.Exit(code=2)

        schemas = _load_schemas_or_exit(data_dir)
        handlers: dict[str, CategoryHandler] = {}
        rows_by_category: dict[str, list[dict]] = {}
        groups: dict[tuple[str, str], list] = {}
        order: list[tuple[str, str]] = []
        for issue in row_issues:
            key = (issue.category, issue.row_id)
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(issue)

        fixed = 0
        skipped = 0
        translations_added = 0
        quit_requested = False

        for category, row_id in order:
            if quit_requested:
                break
            schema = schemas.get(category)
            if schema is None:
                continue
            if category not in handlers:
                handlers[category] = load_handler(schema, HandlerContext(data_dir=data_dir))
            if category not in rows_by_category:
                rows_by_category[category] = load_category_rows(data_dir, category)
            existing_rows = rows_by_category[category]
            original_row = next((r for r in existing_rows if r.get("id") == row_id), None)
            if original_row is None:
                continue
            row = dict(original_row)
            row_changed = False
            settings = _key_settings_or_exit(data_dir, schema)
            taken = [r.get("id") for r in existing_rows if r is not original_row]
            new_key = None

            typer.echo(f"\n{category}[{row_id}]: {row_label(schema, row, load_repo_config(data_dir).get('language', 'en'))}")

            try:
                check_exists_once(schema, existing_rows, row_id)
            except AmbiguousKey as exc:
                typer.echo(f"  {exc}")
                skipped += len(groups[(category, row_id)])
                continue

            for issue in groups[(category, row_id)]:
                field_spec = schema.get_field(issue.field) if issue.field else None

                if issue.kind == "untranslated":
                    translations_path = translations_csv_path(data_dir)
                    translations = load_translations(translations_path) if translations_path.is_file() else None
                    value = row.get(issue.field, "")
                    if translations is not None and translations.exists(field_spec.glossary, value):
                        continue  # resolved earlier this session
                    typer.echo(f"  {issue.message}")
                    choice = _ask_fix_choice(default="a")
                    if choice == "q":
                        quit_requested = True
                        break
                    if choice == "s":
                        skipped += 1
                        continue
                    en = typer.prompt("  en ([Enter] to skip)", default="", show_default=False)
                    fr = typer.prompt("  fr ([Enter] to skip)", default="", show_default=False)
                    try:
                        add_translation(data_dir, field_spec.glossary, value, en, fr)
                        translations_added += 1
                        typer.echo(f"  Added translation {field_spec.glossary}:{value}.")
                    except TranslationExists:
                        typer.echo("  Already exists — skipping.")
                    except CommitFailed as exc:
                        typer.echo(f"  Translation written, but the commit failed: {exc}")
                    continue

                if issue.field is None:
                    group = next(
                        (g for g in schema.require_one_of if not any((row.get(n) or "").strip() for n in g)),
                        None,
                    )
                    if group is None:
                        continue  # already resolved by an earlier fix on this row
                    typer.echo(f"  {issue.message}")
                    choice = _ask_fix_choice()
                    if choice == "q":
                        quit_requested = True
                        break
                    if choice == "s":
                        skipped += 1
                        continue
                    row.update(ask_group_fields(schema, vocab, group, prefill=row))
                    row_changed = True
                    continue

                typer.echo(f"  {issue.message}")
                choice = _ask_fix_choice()
                if choice == "q":
                    quit_requested = True
                    break
                if choice == "s":
                    skipped += 1
                    continue
                if issue.field == "id":
                    new_key = ask_new_key(schema, settings, row, taken)
                    row_changed = True
                    continue
                row[issue.field] = ask_field_by_name(schema, vocab, issue.field, row.get(issue.field))
                row_changed = True

            if row_changed:
                values = {
                    name: row.get(name, "")
                    for name in schema.field_names()
                    if schema.get_field(name) and not schema.get_field(name).generated
                }
                # Unlike `edit`, only asks about a key that would change.
                if new_key is None and key_after_edit(schema, settings, original_row, values, taken) != row_id:
                    new_key = ask_key_after_edit(schema, settings, original_row, values, taken)
                if confirm_and_check_duplicates(
                    handlers[category], values, existing_rows, self_id=row_id, key=new_key
                ):
                    try:
                        edit_entry(data_dir, schema, row_id, values, new_id=new_key)
                        fixed += 1
                        rows_by_category[category] = load_category_rows(data_dir, category)
                    except CommitFailed as exc:
                        typer.echo(f"  Row written, but the commit failed: {exc}")
                else:
                    typer.echo("  Discarded, nothing written for this row.")

        typer.echo(
            f"\n{fixed} row(s) fixed, {skipped} issue(s) skipped, {translations_added} translation(s) added."
        )

    if repo_wide:
        typer.echo(f"\n{len(repo_wide)} issue(s) in translations.csv need `parco translation edit` or `parco translation delete`:")
        for issue in repo_wide:
            typer.echo(f"  {issue.category}[{issue.row_id}].{issue.field}: {issue.message}")


@app.command()
def commit(
    message: str = typer.Option(None, "-m", "--message", help="Commit message (auto-generated from changed files if omitted)"),
):
    """Stage and commit whatever's currently pending in the data repo — for hand-edits, or to finalize a `parco import` review."""
    data_dir = _find_repo_or_exit()

    try:
        result = commit_pending(data_dir, message=message)
    except CommitFailed as exc:
        typer.echo(f"Commit failed: {exc}")
        raise typer.Exit(code=1)

    _echo_commit_result(result)


def _echo_commit_result(result: CommitResult) -> None:
    if result.committed:
        typer.echo(f"Committed: {', '.join(result.files)}")
    else:
        typer.echo("Nothing to commit.")
    if result.skipped:
        typer.echo(
            f"Skipped (not a parco-managed file — `git add` it yourself to track it): "
            f"{', '.join(result.skipped)}"
        )


@app.command()
def sync(
    remote: str = typer.Option(None, "--remote", help="Push to this sync.yaml remote only"),
    add_url: str = typer.Option(
        None, "--add", metavar="URL", help="First add this git remote to sync.yaml (private: it will hold your data)",
    ),
    name: str = typer.Option(None, "--name", help="Name of the remote given to --add [default: origin]"),
    non_interactive: bool = typer.Option(
        False, "--non-interactive", help="Never ask anything (for cron): sync past lint errors and log them",
    ),
):
    """Commit pending changes and push the data repo to every remote in sync.yaml."""
    if name and add_url is None:
        typer.echo("--name needs --add", err=True)
        raise typer.Exit(code=2)
    data_dir = _find_repo_or_exit()
    try:
        branch = current_branch(data_dir)
        if add_url is not None:
            new = Remote(name or "origin", _remote_location(add_url))
            _add_remote_to_config_or_exit(data_dir, new)
        remotes = load_remotes(data_dir)
        if not remotes:
            typer.echo(
                f"No remotes configured in {SYNC_FILENAME}. Add a private git remote with:\n"
                "  parco sync --add git@github.com:<you>/parcours-data.git",
                err=True,
            )
            raise typer.Exit(code=2)
        remotes = select_remotes(remotes, remote)
    except (SyncConfigError, SyncError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2)

    _sync_lint_gate(data_dir, non_interactive)

    try:
        _echo_commit_result(commit_pending(data_dir))
    except CommitFailed as exc:
        typer.echo(f"Commit failed, nothing pushed: {exc}", err=True)
        raise typer.Exit(code=1)

    failed = False
    for target in remotes:
        try:
            ready = _reconcile_remote(data_dir, target, non_interactive)
        except SyncError as exc:
            typer.echo(f"{target.name}: {exc}", err=True)
            ready = False
        if not ready:
            failed = True
            continue
        result = push(data_dir, target.name, branch, unattended=non_interactive)
        if result.ok:
            typer.echo(f"{target.name}: {'already up to date' if result.up_to_date else f'pushed {branch}'}")
            continue
        failed = True
        typer.echo(f"{target.name}: push failed\n{result.message}", err=True)
        if result.rejected:
            typer.echo(
                f"{target.name} has commits this repo doesn't. Nothing was overwritten: run "
                f"'git pull {target.name} {branch}' in {data_dir}, then sync again.",
                err=True,
            )
    if failed:
        raise typer.Exit(code=1)


def _remote_location(url: str) -> str:
    """git reads a relative path from the data repo, but on the command line
    it's relative to the current directory."""
    path = Path(url).expanduser()
    return str(path.resolve()) if path.exists() else url


def _add_remote_to_config_or_exit(data_dir: Path, remote: Remote) -> None:
    try:
        add_remote_to_config(data_dir, remote)
    except SyncConfigError as exc:
        typer.echo(str(exc), err=True)
        if any(other.name == remote.name for other in load_remotes(data_dir)):
            typer.echo("Pick another name with --name.", err=True)
        raise typer.Exit(code=2)
    typer.echo(f"Added {remote.name} ({remote.url}) to {SYNC_FILENAME}.")


def _sync_lint_gate(data_dir: Path, non_interactive: bool) -> None:
    """Stops on lint errors unless the user says to go on; unattended, goes
    on but leaves a trace on stderr and in the log. Warnings don't gate."""
    try:
        errors = [issue for issue in run_lint(data_dir) if issue.severity == "error"]
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2)
    if not errors:
        return

    lines = [_issue_line(issue) for issue in errors]
    typer.echo("\n".join(lines), err=True)
    if not non_interactive:
        if not typer.confirm(f"{len(errors)} lint error(s). Sync anyway?", default=False):
            typer.echo("Aborted, nothing committed or pushed.")
            raise typer.Exit(code=1)
        return

    log_path = _sync_log_path()
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.writelines(f"{stamp} {data_dir} {line}\n" for line in lines)
    except OSError as exc:
        typer.echo(f"Couldn't write {log_path}: {exc}", err=True)
    typer.echo(f"Syncing despite {len(errors)} lint error(s).", err=True)


def _sync_log_path() -> Path:
    return platformdirs.user_state_path("parco", appauthor=False) / "sync.log"


def _reconcile_remote(data_dir: Path, remote: Remote, non_interactive: bool) -> bool:
    """Makes git's remote match sync.yaml; False if it must be skipped."""
    current = git_remote_url(data_dir, remote.name)
    if current is None:
        add_remote(data_dir, remote)
        typer.echo(f"{remote.name}: added git remote {remote.url}")
        return True
    if current == remote.url:
        return True

    typer.echo(f"{remote.name}: git has {current}, but {SYNC_FILENAME} says {remote.url}", err=True)
    if non_interactive or not typer.confirm("Change git's URL to the one in sync.yaml?", default=False):
        typer.echo(f"{remote.name}: skipped", err=True)
        return False
    set_remote_url(data_dir, remote)
    return True


def _print_csv(columns: list[str], rows: list[dict]) -> None:
    writer = csv.writer(sys.stdout)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([row.get(col, "") for col in columns])


@app.command(no_args_is_help=True)
def query(
    sql: str = typer.Argument(..., help="A SELECT (or WITH...SELECT) query, e.g. \"SELECT year, count(*) FROM publications GROUP BY year\""),
    fmt: str = typer.Option("table", "--format", help="Output format: table, csv, or json"),
):
    """Run a read-only SQL query directly against your category CSVs."""
    data_dir = _find_repo_or_exit()

    if fmt not in ("table", "csv", "json"):
        typer.echo(f"Unknown format: '{fmt}' (expected table, csv, or json)")
        raise typer.Exit(code=2)

    converted = converted_field(data_dir)
    if converted and converted in sql:
        _ensure_rates_for_all(data_dir)

    try:
        columns, rows = run_select_query(data_dir, sql)
    except NotASelectQuery as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2)
    except ValueError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)

    if fmt == "table":
        typer.echo(format_table(columns, rows))
    elif fmt == "csv":
        _print_csv(columns, rows)
    else:
        typer.echo(json.dumps(rows, indent=2))


@app.command(cls=CategoryHelpCommand)
def stats(
    category: str = typer.Argument(None, help="Category to aggregate", autocompletion=complete_category),
    by: str = typer.Option(
        None, "--by", help="Field to group by, or 'year' for the category's date field (omit for just the total)",
        autocompletion=complete_by,
    ),
    search: str = typer.Option(None, "--search", help="Only count entries matching this text"),
    filter_flags: list[str] = typer.Option(
        None, "--filter", help="field=value, repeatable", autocompletion=complete_filter,
    ),
    after: str = typer.Option(None, "--after", help="Inclusive lower bound on the category's date field"),
    before: str = typer.Option(None, "--before", help="Inclusive upper bound on the category's date field"),
    of: str = typer.Option(
        None, "--of", help="Number field to compute statistics on, e.g. amount, or amount_cad converted to the report currency",
    ),
    stat_names: list[str] = typer.Option(
        None, "--stat", help=f"Statistic on the --of field, repeatable: {', '.join(STATISTICS)} or all "
        "(default: sum, or mean with --per)", autocompletion=complete_stat,
    ),
    per: str = typer.Option(
        None, "--per", help="'year': total the --of field per year first (empty years count as 0), "
        "then compute the statistics across years",
    ),
    spread: bool = typer.Option(
        None, "--spread/--no-spread", help="Divide each --of amount across the years from its start to its end "
        "date, in proportion to the days in each; with --after/--before, count only the share inside them. "
        "Default: on for a category with start_date and end_date",
        show_default=False,
    ),
    sum_field: str = typer.Option(None, "--sum", help="Shorthand for --of <field> --stat sum"),
):
    """Count entries in a category: the total, or grouped by a field (or 'year') with --by.
    --of adds statistics on a number field (--stat sum, mean, median, min, max, stddev);
    --per year computes them across yearly totals. Amounts are spread across their start-end dates
unless --no-spread."""
    data_dir = _find_repo_or_exit()
    schema = _require_category_or_exit(data_dir, category)

    value_field, stats_wanted = _resolve_stats_options_or_exit(schema, of, stat_names, per, sum_field, spread)
    if spread is None:  # the default: spread whenever there are amounts and a range to spread them over
        spread = bool(value_field and schema.end_date_field())
    filter_flags = filter_flags or []
    handler, derived_fields = _derived_handler(
        data_dir, schema,
        [*_filter_field_names(filter_flags), *([by] if by and by != "year" else []), *([value_field] if value_field else [])],
    )
    if value_field:
        _check_numeric_or_exit(schema, value_field, derived_fields)
    filters = _parse_filter_flags(schema, filter_flags, derived=derived_fields)
    stored_filters, derived_filters = _split_derived_filters(schema, filters)
    date_range = _resolve_date_range(schema, after, before)
    window = _date_window(after, before) if date_range else None

    # Spreading, --after/--before keep every entry whose dates overlap
    # them (a grant from 2014 to 2017 still counts for 2015), so the
    # window is applied below instead of on the start date alone.
    rows = query_category_rows(data_dir, category, filters=stored_filters, date_range=None if spread else date_range)
    if spread and window:
        rows = [row for row in rows if overlaps_window(schema, row, window)]
    if search:
        rows = search_rows(rows, search)
    measure = Measure(value_field, spread=spread, window=window) if value_field else None
    converted = converted_field(data_dir)
    needs_rates = has_amount(schema) and converted in (value_field, by, *derived_filters)
    if needs_rates:
        _ensure_rates(data_dir, schema, rows)
        handler = load_handler(schema, HandlerContext(data_dir=data_dir))  # re-reads any rates just fetched
    if handler is not None and (derived_filters or by in derived_fields or value_field in derived_fields):
        rows = _add_derived_values(handler, rows, derived_filters)

    if by and by != "year":
        spec = schema.get_field(by)
        listed = []
        if spec is not None and spec.glossary:
            listed = load_glossaries(data_dir, _load_schemas_or_exit(data_dir), required=False).own_values(spec.glossary)
        rows = with_one_spelling(rows, by, listed)

    span = None
    if per:
        span = year_span(schema, rows, measure, _bound_year(after), _bound_year(before))

    if by is None:
        typer.echo(f"Total: {len(rows)}")
        if value_field:
            _echo_statistics(schema, rows, measure, stats_wanted, span, per)
        if needs_rates:
            _notice_unconverted(data_dir, schema, rows)
        return

    try:
        if spread and by == "year":
            counts = active_year_counts(schema, rows, window)  # entries active each year
        else:
            counts = aggregate_counts(schema, rows, by, derived_fields=derived_fields)
    except UnknownStatsField as exc:
        if by == "year":
            typer.echo(str(exc))
            raise typer.Exit(code=2)
        extra = (["year"] if schema.default_date_field() else []) + derived_fields
        _exit_unknown_field(schema, by, extra=extra)

    if not counts:
        typer.echo("No entries found.")
        raise typer.Exit(code=0)

    if per and span:
        typer.echo(_span_line(value_field, span))
    groups = values_by_group(schema, rows, by, measure) if measure else {}
    for value, count in counts:
        suffix = ""
        if measure:
            group_rows = [row for row in rows if _in_group(schema, row, by, value, measure)]
            suffix = " " + _group_statistics(schema, group_rows, measure, stats_wanted, span, per, groups.get(value, []), count)
        # Spread by year, a year's count is the entries active that
        # year, which needn't add up to the total; say so on the line.
        active = " active" if spread and by == "year" else ""
        typer.echo(f"{value}: {count}{active}{suffix}")
    # `--by year` skips rows with no usable date; say so instead of
    # letting the groups silently add up to less than the total.
    if by == "year":
        undated = sum(1 for row in rows if row_year(schema, row) is None)
        if undated:
            typer.echo(f"(no date): {undated}")
    typer.echo(f"Total: {len(rows)}")
    if measure:
        _echo_statistics(schema, rows, measure, stats_wanted, span, per)
    if needs_rates:
        _notice_unconverted(data_dir, schema, rows)


def _resolve_stats_options_or_exit(schema, of, stat_names, per, sum_field, spread=False) -> tuple[str | None, list[str]]:
    """(field, statistics) from --of/--stat/--per/--sum, or a clean exit
    on a contradictory or incomplete combination."""
    if sum_field and of and sum_field != of:
        typer.echo(f"--sum {sum_field} and --of {of} name different fields; use --of with --stat instead.")
        raise typer.Exit(code=2)
    value_field = of or sum_field
    names = list(stat_names or []) + (["sum"] if sum_field else [])
    if not value_field:
        if names or per or spread is True:
            option = "stat" if names else "per" if per else "spread"
            typer.echo(f"--{option} needs a number field: add --of <field>.")
            raise typer.Exit(code=2)
        return None, []
    if spread is True and not schema.end_date_field():
        typer.echo(f"'{schema.name}' has no start_date/end_date range, so --spread has nothing to spread over.")
        raise typer.Exit(code=2)
    if per is not None:
        if per != "year":
            typer.echo(f"--per only accepts 'year' (got '{per}').")
            raise typer.Exit(code=2)
        if not schema.default_date_field():
            typer.echo(f"'{schema.name}' has no date field, so it has no years for --per year.")
            raise typer.Exit(code=2)
    try:
        stats_wanted = resolve_statistics(names or (["mean"] if per else ["sum"]))
    except UnknownStatistic as exc:
        typer.echo(f"Unknown statistic '{exc}'. Choose from: {', '.join(STATISTICS)}, all.")
        raise typer.Exit(code=2)
    return value_field, stats_wanted


def _bound_year(value: str | None) -> int | None:
    """The year of an --after/--before bound (validated earlier by
    `_resolve_date_range`)."""
    try:
        return parse_partial_date(value).year if value else None
    except InvalidDateError:
        return None


def _date_window(after: str | None, before: str | None) -> tuple:
    """--after/--before as full dates, widest reading: `--after 2015` from
    2015-01-01, `--before 2020` through 2020-12-31."""
    try:
        return (inferred_start(after) if after else None, inferred_end(before) if before else None)
    except InvalidDateError:
        return (None, None)


def _in_group(schema, row, by, value, measure) -> bool:
    if by == "year" and measure.spread:
        interval = row_interval(schema, row)
        return interval is not None and value in {
            str(year) for year in range(interval[0].year, interval[1].year + 1)
        }
    return group_key(schema, row, by) == value


def _check_numeric_or_exit(schema: CategorySchema, name: str, derived_fields: list[str]) -> None:
    field = schema.get_field(name)
    if field is not None and field.type in ("number", "int"):
        return
    if field is None and name in derived_fields and name.startswith("amount_"):
        return
    if field is None and name not in derived_fields:
        _exit_unknown_field(schema, name, extra=derived_fields)
    typer.echo(f"'{name}' is not a number field, so it has no statistics.")
    raise typer.Exit(code=2)


def _format_amount(value: float | None) -> str:
    return "—" if value is None else f"{value:,.2f}"


def _span_line(field: str, span: tuple[int, int]) -> str:
    first, last = span
    years = last - first + 1
    return (f"Per year, {first}–{last} ({years} year{'s' if years != 1 else ''}; "
            f"a year with no {field} counts as 0):")


def _statistic_values(schema, rows, measure, span, per, values) -> list[float]:
    """What the statistics run over: the values, or with --per year the
    zero-filled yearly totals across `span`."""
    if per:
        return yearly_totals(schema, rows, measure, span) if span else []
    return values


def _echo_statistics(schema, rows, measure, stats_wanted, span, per) -> None:
    field = measure.field
    values = [v for v in (measure.value(schema, row) for row in rows) if v is not None]
    if per:
        if span is None:
            typer.echo(f"No {field} to compute per-year statistics on.")
            return
        typer.echo(_span_line(field, span))
    results = summarize(_statistic_values(schema, rows, measure, span, per, values), stats_wanted)
    indent = "  " if per else ""
    for stat, result in results.items():
        typer.echo(f"{indent}{stat.capitalize()} of {field}{' per year' if per else ''}: {_format_amount(result)}")
    blank = sum(1 for row in rows if number(row.get(field)) is None)
    if blank:
        typer.echo(f"  ({blank} {'entry' if blank == 1 else 'entries'} with no {field}, not counted)")
    if measure.spread:
        unspread = sum(1 for row in rows if number(row.get(field)) is not None and not has_end_date(schema, row))
        if unspread:
            typer.echo(f"  ({unspread} {'entry' if unspread == 1 else 'entries'} with no usable end date, "
                       "counted whole in the start year)")


def _group_statistics(schema, group_rows, measure, stats_wanted, span, per, values, count) -> str:
    """`(amount_cad sum: 1,450.00, mean: 725.00)` for one --by group;
    `(no amount_cad)` when it has no values at all, so a missing amount
    never reads as a real zero."""
    field = measure.field
    if not values:
        return f"(no {field})"
    results = summarize(_statistic_values(schema, group_rows, measure, span, per, values), stats_wanted)
    parts = ", ".join(f"{stat}: {_format_amount(result)}" for stat, result in results.items())
    blank = count - len(values)
    missing = f"; {blank} without" if blank else ""
    return f"({field}{' per year' if per else ''} {parts}{missing})"


def _report_refresh(result: RefreshResult) -> None:
    """One-line notices on stderr, so `query --format csv/json` output stays clean."""
    if result.error:
        typer.echo(f"Note: {result.error}", err=True)
    elif result.added:
        committed = " and committed them" if result.committed else ""
        typer.echo(f"Fetched exchange rates for {len(result.months)} new month(s){committed}.", err=True)
        if result.left_uncommitted:
            typer.echo("  (reference/rates.csv already had uncommitted changes, so it was not committed)", err=True)


def _ensure_rates(data_dir: Path, schema: CategorySchema, rows: list[dict]) -> None:
    """Fetches exchange rates when rows need a complete month's rate that
    isn't in reference/rates.csv yet (see SPECS.md, "Currency conversion")."""
    if missing_rates(data_dir, schema, rows, load_rates(data_dir)):
        _report_refresh(refresh_and_commit(data_dir))


def _ensure_rates_for_all(data_dir: Path) -> None:
    try:
        schemas = _load_schemas_or_exit(data_dir)
    except Exception:
        return
    rates = load_rates(data_dir)
    for name, schema in schemas.items():
        if has_amount(schema) and missing_rates(data_dir, schema, load_category_rows(data_dir, name), rates):
            _report_refresh(refresh_and_commit(data_dir))
            return


def _notice_unconverted(data_dir: Path, schema: CategorySchema, rows: list[dict]) -> None:
    left = unconverted_rows(data_dir, schema, rows, load_rates(data_dir))
    if left:
        ids = ", ".join(row.get("id") or "?" for row in left)
        noun = "amount" if len(left) == 1 else "amounts"
        typer.echo(
            f"Note: {len(left)} {noun} could not be converted (no exchange rate yet): {ids}", err=True,
        )


def _field_requirement(field) -> str:
    if field.generated:
        return "generated"
    if field.required and field.required_unless:
        conditions = ", ".join(f"{k}={v}" for k, v in field.required_unless.items())
        return f"unless {conditions}"
    return "yes" if field.required else ""


def _field_values(field) -> str:
    if field.vocab:
        return f"{field.vocab}: {', '.join(str(v) for v in field.values)}"
    if field.glossary:
        return f"glossary: {field.glossary}"
    if field.derived:
        return ", ".join(field.values)
    if field.type == "bool":
        return "true, false"
    if field.precision:
        return f"precision: {field.precision} or finer"
    return ""


def _field_notes(field, date_field: str | None) -> str:
    if field.derived:
        return "derived (not in CSV); not settable with add/edit"
    if field.name == date_field:
        return "date field: --by year, --after/--before"
    return ""


@app.command()
def schema(
    category: str = typer.Argument(
        None, help="Category to describe (omit to list categories)", autocompletion=complete_category,
    ),
    fmt: str = typer.Option("table", "--format", help="Output format: table or json"),
):
    """Show the available categories, or a category's fields: types, required, allowed values and where each can be used."""
    data_dir = _find_repo_or_exit()

    if fmt not in ("table", "json"):
        typer.echo(f"Unknown format: '{fmt}' (expected table or json)")
        raise typer.Exit(code=2)

    if category is None:
        summaries = category_summaries(data_dir, _load_schemas_or_exit(data_dir))
        if fmt == "json":
            typer.echo(json.dumps([dataclasses.asdict(s) for s in summaries], indent=2))
            return
        rows = [
            {"category": s.name, "entries": s.entries, "date field": s.date_field or "-"}
            for s in summaries
        ]
        typer.echo(format_table(["category", "entries", "date field"], rows))
        typer.echo("")
        typer.echo("Run 'parco schema <category>' to see a category's fields.")
        return

    category_schema = _load_schema_or_exit(data_dir, category)
    try:
        vocab = load_vocab(data_dir / "vocab.yaml")
    except (VocabError, FileNotFoundError) as exc:
        typer.echo(f"Config error: {exc}")
        raise typer.Exit(code=2)
    derived = derived_values_for(data_dir, category_schema)
    info = describe_category(category_schema, vocab, list(derived), derived)

    if fmt == "json":
        typer.echo(json.dumps(dataclasses.asdict(info), indent=2))
        return

    entries = len(load_category_rows(data_dir, category))
    typer.echo(f"{info.name} — {entries} entr{'y' if entries == 1 else 'ies'} (handler: {info.handler})")
    typer.echo("")
    rows = [
        {
            "field": f.name,
            "type": "-" if f.derived else f.type,
            "required": _field_requirement(f),
            "values": _field_values(f),
            "notes": _field_notes(f, info.date_field),
        }
        for f in info.fields
    ]
    typer.echo(format_table(["field", "type", "required", "values", "notes"], rows))
    typer.echo("")
    helped = [f for f in info.fields if f.help]
    for f in helped:
        typer.echo(f"{f.name}: {f.help}")
    if helped:
        typer.echo("")
    if info.key is not None:
        keys = [info.key] if isinstance(info.key, str) else info.key
        typer.echo(f"Key: {', else '.join(map(str, keys))}{' (typed by hand)' if info.key == GIVEN else ''}")
    for group in info.require_one_of:
        typer.echo(f"At least one of: {', '.join(group)}")
    typer.echo(
        "Every field works with --filter field=value, list --order-by, stats --by, "
        "and (unless generated) add/edit --field value."
    )
    searched = "every field" + (f" except: {', '.join(info.unsearched)}" if info.unsearched else "")
    typer.echo(f"--search matches {searched}.")


@app.command(name="list", cls=CategoryHelpCommand)
def list_command(
    category: str = typer.Argument(
        None, help="Category to list (omit to see available categories)", autocompletion=complete_category,
    ),
    search: str = typer.Option(None, "--search", help="Only show entries matching this text"),
    order_by: str = typer.Option(None, "--order-by", help="Sort by this field", autocompletion=complete_field),
    desc: bool = typer.Option(False, "--desc", help="Sort descending (requires --order-by)"),
    filter_flags: list[str] = typer.Option(
        None, "--filter", help="field=value, repeatable", autocompletion=complete_filter,
    ),
    after: str = typer.Option(None, "--after", help="Inclusive lower bound on the category's date field"),
    before: str = typer.Option(None, "--before", help="Inclusive upper bound on the category's date field"),
    fmt: str = typer.Option(
        None, "--format",
        help="Output format: table, citation, text (readable lines via views.yaml) or markdown (text as bullets) "
             "[default: parco.yaml's list.format, else table]",
    ),
    fields_flag: str = typer.Option(
        None, "--fields",
        help="Table columns, comma-separated, or 'all' (default: the category's list_fields)",
    ),
    style: str = typer.Option(None, "--style", help="Citation style: apa, chicago-author-date, mla, or a path to a .csl file"),
    view_name: str = typer.Option(
        None, "--view", help="views.yaml view for text/markdown (default: the one named after the category); applies its filter",
    ),
    language: str = typer.Option(
        None, "--lang", help="Language for table/text/markdown (default: parco.yaml's language, else en)",
    ),
):
    """List entries in a category, optionally filtered/sorted, as summaries, citations or readable text."""
    data_dir = _find_repo_or_exit()

    if category is None:
        _print_available_categories(data_dir)
        raise typer.Exit(code=0)

    schema = _load_schema_or_exit(data_dir, category)
    repo_config = load_repo_config(data_dir)
    list_config = repo_config.get("list") or {}
    if not isinstance(list_config, dict):
        typer.echo("parco.yaml: 'list' must be a mapping, e.g. list: {format: text}")
        raise typer.Exit(code=2)
    # Naming columns asks for a table, whatever parco.yaml's default.
    fmt = fmt or ("table" if fields_flag else list_config.get("format")) or "table"

    if fmt not in ("table", "citation", "text", "markdown"):
        typer.echo(f"Unknown format: '{fmt}' (expected table, citation, text or markdown)")
        raise typer.Exit(code=2)
    readable = fmt in ("text", "markdown")
    if view_name and not readable:
        typer.echo("--view needs --format text or markdown")
        raise typer.Exit(code=2)
    if language and fmt == "citation":
        typer.echo("--lang needs --format table, text or markdown")
        raise typer.Exit(code=2)
    if fields_flag and fmt != "table":
        typer.echo("--fields needs --format table")
        raise typer.Exit(code=2)
    requested = [name.strip() for name in fields_flag.split(",") if name.strip()] if fields_flag else None
    view = _resolve_list_view(data_dir, category, view_name) if readable else None

    handler = None
    if fmt == "citation":
        handler = load_handler(schema, HandlerContext(data_dir=data_dir))
        if not isinstance(handler, PublicationsHandler):
            capable = _citation_capable_categories(data_dir)
            typer.echo(
                f"'{category}' doesn't support --format citation. "
                f"Categories that do: {', '.join(capable) or '(none configured)'}"
            )
            raise typer.Exit(code=2)

    if desc and not order_by:
        typer.echo("--desc requires --order-by")
        raise typer.Exit(code=2)

    filter_flags = filter_flags or []
    view_filter = view.filter if view_name else {}
    # Table columns may name derived fields too; bilingual base names
    # (`title`) and `all` aren't schema fields but need no handler.
    # A table prints for `table`, and for text/markdown with no view to render through.
    shows_table = fmt != "citation" and view is None
    column_names = (requested or schema.list_fields) if shows_table else []
    column_names = [n for n in column_names if n != ALL_FIELDS and n not in schema.bilingual_bases()]
    derived_handler, derived_fields = _derived_handler(
        data_dir, schema,
        [*_filter_field_names(filter_flags), *view_filter, *([order_by] if order_by else []), *column_names],
    )
    if order_by and schema.get_field(order_by) is None and order_by not in derived_fields:
        _exit_unknown_field(schema, order_by, extra=derived_fields)

    filters = _parse_filter_flags(schema, filter_flags, derived=derived_fields)
    if view_name:
        # A view picked by name selects its rows too (`showcases` → format: showcase).
        filters = {**view_filter, **filters}
    stored_filters, derived_filters = _split_derived_filters(schema, filters)
    date_range = _resolve_date_range(schema, after, before)

    # Derived fields aren't in the default columns; show the ones asked about.
    extra_fields = [*([order_by] if order_by else []), *derived_filters]
    columns = []
    if shows_table:
        try:
            columns = list_columns(schema, requested=requested, extra=extra_fields, derived=derived_fields)
        except UnknownListField as exc:
            _exit_unknown_field(schema, exc.names[0], extra=derived_fields)

    rows = query_category_rows(data_dir, category, filters=stored_filters or None, date_range=date_range)
    if search:
        rows = search_rows(rows, search)
    if derived_handler is not None and (
        derived_filters or order_by in derived_fields or any(c in derived_fields for c in columns)
    ):
        rows = _add_derived_values(derived_handler, rows, derived_filters)
    if order_by:
        rows = order_rows(schema, rows, order_by, descending=desc)

    if not rows:
        typer.echo("No entries found.")
        raise typer.Exit(code=0)

    if fmt == "citation":
        _print_citations(data_dir, rows, handler, style)
        return

    lang = language or repo_config.get("language", "en")
    if view is not None:
        markdown = fmt == "markdown"
        citation_style = style or repo_config.get("citation_style", "apa")
        try:
            lines = entry_lines(data_dir, schema, view, rows, lang, citation_style=citation_style, markup=markdown)
        except UnknownCitationStyle as exc:
            typer.echo(str(exc))
            raise typer.Exit(code=2)
        bullet = "- " if markdown else ""
        for line in lines:
            typer.echo(f"{bullet}{line}")
        return

    cells = [list_cells(row, columns, lang) for row in rows]
    typer.echo(render_table(columns, cells, terminal_width()))


def _resolve_list_view(data_dir: Path, category: str, view_name: str | None):
    """The view `list --format text` renders through: the named one (which
    must read this category), else the category's default view. None, with
    a notice, when no view reads the category, so `list` falls back to its
    summary lines."""
    views_path = data_dir / "views.yaml"
    views = load_views(views_path) if views_path.is_file() else {}
    if view_name is None:
        view = default_view_for(views, category)
        if view is None:
            typer.echo(f"No view in views.yaml reads '{category}'; showing summary lines.", err=True)
        return view
    view = views.get(view_name)
    if view is None or view.source != category:
        candidates = [name for name, v in views.items() if v.source == category]
        typer.echo(
            f"'{view_name}' isn't a view of '{category}'. "
            f"Views that read it: {', '.join(candidates) or '(none)'}"
        )
        raise typer.Exit(code=2)
    return view


def _citation_capable_categories(data_dir: Path) -> list[str]:
    capable = []
    for name, category_schema in sorted(_load_schemas_or_exit(data_dir).items()):
        category_handler = load_handler(category_schema, HandlerContext(data_dir=data_dir))
        if isinstance(category_handler, PublicationsHandler):
            capable.append(name)
    return capable


def _print_citations(
    data_dir: Path, rows: list[dict], handler: PublicationsHandler, style: str | None
) -> None:
    style_name = style or load_repo_config(data_dir).get("citation_style", "apa")
    try:
        style_path = resolve_style(style_name)
    except UnknownCitationStyle as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2)

    # citeproc-py's own bibliography.register() dedupes by citekey
    # internally, so two rows sharing one citekey would otherwise
    # desynchronize a positional zip against render_citations()'s
    # output — verified live: it silently mis-attributes an earlier
    # row's citation to a later one, then crashes with StopIteration.
    # Deduping here and keying the rendered output by id avoids this.
    resolved_by_key: dict[str, dict] = {}
    row_keys: list[str | None] = []
    for row in rows:
        citekey = row.get("id") or ""
        record = handler.resolve(citekey) if citekey else None
        if record is not None:
            resolved_by_key.setdefault(record["id"], record)
            row_keys.append(record["id"])
        else:
            row_keys.append(None)

    citations_by_key = dict(zip(
        resolved_by_key.keys(), render_citations(list(resolved_by_key.values()), style_path)
    ))
    for row, key in zip(rows, row_keys):
        if key is not None:
            typer.echo(citations_by_key[key])
        else:
            typer.echo(f"[citekey '{row.get('id') or ''}' not found in citation export]")


def _available_categories(data_dir: Path) -> list[str]:
    return sorted(_load_schemas_or_exit(data_dir).keys())


def _print_available_categories(data_dir: Path) -> None:
    for name in _available_categories(data_dir):
        typer.echo(f"  {name}")


def _load_schemas_or_exit(data_dir: Path) -> dict[str, CategorySchema]:
    """Every category schema, or a clean config error (e.g. a field
    colliding with a bilingual pair) instead of a traceback."""
    try:
        return load_all_schemas(data_dir / "categories")
    except SchemaError as exc:
        typer.echo(f"Config error: {exc}")
        raise typer.Exit(code=2)


def _key_settings_or_exit(data_dir: Path, *schemas: CategorySchema) -> KeySettings:
    """`parco.yaml`'s key settings, once they and the given categories'
    key templates are known to work."""
    try:
        settings = key_settings(data_dir)
    except KeyConfigError as exc:
        typer.echo(f"Config error: {exc}")
        raise typer.Exit(code=2)
    errors = [error for schema in schemas for error in key_config_errors(schema, settings)]
    if errors:
        for error in errors:
            typer.echo(f"Config error: {error}")
        raise typer.Exit(code=2)
    return settings


def _check_exists_once_or_exit(schema: CategorySchema, rows: list[dict], row_id: str) -> None:
    try:
        check_exists_once(schema, rows, row_id)
    except (AmbiguousKey, EntryNotFound) as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)


def _warn_references(data_dir: Path, category: str, renames: dict[str, str]) -> None:
    """Other entries link by text, so renaming an entry leaves them behind."""
    schemas = _load_schemas_or_exit(data_dir)
    for old, new in renames.items():
        if old.casefold() == new.casefold():
            continue  # links ignore case
        for name, count in references(data_dir, schemas, category, old).items():
            typer.echo(
                f"{count} {name} {'entry still refers' if count == 1 else 'entries still refer'} to '{old}'."
            )


def _load_schema_or_exit(data_dir: Path, category: str) -> CategorySchema:
    schemas = _load_schemas_or_exit(data_dir)
    if category not in schemas:
        typer.echo(f"Unknown category: '{category}'.")
        suggestions = close_matches(category, list(schemas))
        if suggestions:
            typer.echo(f"Did you mean: {', '.join(suggestions)}?")
        typer.echo("Available categories:")
        _print_available_categories(data_dir)
        raise typer.Exit(code=2)
    return schemas[category]


def _require_category_or_exit(data_dir: Path, category: str | None) -> CategorySchema:
    """For commands where a category is mandatory (add/edit/delete) —
    omitting it is a real error, not a request to see what's available
    (that's `list`'s job)."""
    if category is None:
        typer.echo("A category is required for this command.")
        typer.echo("Available categories:")
        _print_available_categories(data_dir)
        raise typer.Exit(code=2)
    return _load_schema_or_exit(data_dir, category)


def _exit_unknown_field(schema: CategorySchema, name: str, extra: list[str] = ()) -> None:
    """Unknown-field error with a "did you mean" hint and the valid
    choices, so a typo never sends the user off to read the schema."""
    choices = [*schema.field_names(), *[e for e in extra if schema.get_field(e) is None]]
    typer.echo(f"Unknown field: '{name}' for category '{schema.name}'.")
    suggestions = close_matches(name, choices)
    if suggestions:
        typer.echo(f"Did you mean: {', '.join(suggestions)}?")
    typer.echo(f"Valid fields: {', '.join(choices)}")
    typer.echo(f"Run 'parco schema {schema.name}' for types and allowed values.")
    raise typer.Exit(code=2)


def _parse_filter_flags(
    schema: CategorySchema, filter_flags: list[str], derived: list[str] = (),
) -> dict[str, list[str]]:
    filters: dict[str, list[str]] = {}
    for flag in filter_flags:
        if "=" not in flag:
            typer.echo(f"Invalid --filter '{flag}' (expected field=value)")
            raise typer.Exit(code=2)
        field_name, value = flag.split("=", 1)
        if schema.get_field(field_name) is None and field_name not in derived:
            _exit_unknown_field(schema, field_name, extra=list(derived))
        filters.setdefault(field_name, []).append(value)
    return filters


def _filter_field_names(filter_flags: list[str]) -> list[str]:
    return [flag.split("=", 1)[0] for flag in filter_flags if "=" in flag]


def _derived_handler(
    data_dir: Path, schema: CategorySchema, field_names: list[str],
) -> tuple[CategoryHandler | None, list[str]]:
    """The category's handler and its derived field names (e.g. a
    publication's `type`, from the citation export via `type_map`) —
    loaded only when one of `field_names` isn't a schema field, since
    loading can mean reading a large citation export."""
    if all(schema.get_field(name) is not None for name in field_names):
        return None, []
    handler = load_handler(schema, HandlerContext(data_dir=data_dir))
    return handler, [name for name in handler.derived_fields() if schema.get_field(name) is None]


def _split_derived_filters(
    schema: CategorySchema, filters: dict[str, list[str]],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Stored-field filters (run in SQL) vs. derived-field ones (applied
    once rows carry their derived values)."""
    stored = {name: values for name, values in filters.items() if schema.get_field(name) is not None}
    derived = {name: values for name, values in filters.items() if schema.get_field(name) is None}
    return stored, derived


def _add_derived_values(
    handler: CategoryHandler, rows: list[dict], derived_filters: dict[str, list[str]],
) -> list[dict]:
    rows = [{**row, **handler.derive(row)} for row in rows]
    return filter_rows(rows, derived_filters)


def _resolve_date_range(
    schema: CategorySchema, after: str | None, before: str | None
) -> tuple[str, str | None, str | None] | None:
    if after is None and before is None:
        return None
    date_field = schema.default_date_field()
    if date_field is None:
        typer.echo(f"'{schema.name}' has no date field to filter on with --after/--before.")
        raise typer.Exit(code=2)
    return (date_field, after, before)


def _load_vocab_and_handler_or_exit(
    data_dir: Path, schema: CategorySchema
) -> tuple[dict, CategoryHandler]:
    try:
        vocab = load_vocab(data_dir / "vocab.yaml")
        handler = load_handler(schema, HandlerContext(data_dir=data_dir))
    except (VocabError, FileNotFoundError, KeyError) as exc:
        typer.echo(f"Config error: {exc}")
        raise typer.Exit(code=2)
    return vocab, handler


def _parse_prefill_flags(args: list[str]) -> dict[str, str]:
    prefill: dict[str, str] = {}
    i = 0
    while i < len(args):
        token = args[i]
        if not token.startswith("--"):
            raise typer.BadParameter(f"Expected a --field flag, got '{token}'")
        name = token[2:]
        if i + 1 >= len(args):
            raise typer.BadParameter(f"Missing value for --{name}")
        prefill[name] = args[i + 1]
        i += 2
    return prefill


def _reject_unknown_fields(schema: CategorySchema, prefill: dict[str, str]) -> None:
    writable = [f.name for f in schema.fields if not f.generated]
    if schema.key is not None:
        writable.insert(0, "id")
    unknown = [name for name in prefill if name not in writable]
    if not unknown:
        return
    typer.echo(f"Unknown or non-writable field(s): {', '.join(unknown)}")
    for name in unknown:
        suggestions = close_matches(name, writable)
        if suggestions:
            typer.echo(f"  --{name}: did you mean {', '.join('--' + s for s in suggestions)}?")
    typer.echo(f"Writable fields: {', '.join(writable)}")
    typer.echo(f"Run 'parco schema {schema.name}' for types and allowed values.")
    raise typer.Exit(code=2)


def _can_ask() -> bool:
    """True if there is someone to answer questions."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _on_a_terminal() -> bool:
    """True if the full-screen form can be shown and used."""
    return _can_ask() and os.environ.get("TERM") != "dumb"


class _EntryChanged(Exception):
    """The edited row is no longer what the form was opened with."""


def _check_unchanged(data_dir: Path, schema: CategorySchema, row: dict) -> None:
    now = [other for other in load_category_rows(data_dir, schema.name) if other.get("id") == row["id"]]
    if len(now) == 1 and now[0] != row:
        raise _EntryChanged(
            "This entry was changed by another program since you opened it. Leave without saving, then edit it again."
        )


def _fill_form_or_exit(
    data_dir: Path, schema: CategorySchema, vocab: dict, handler: CategoryHandler, settings: KeySettings,
    rows: list[dict], flags: dict[str, str], original: dict | None, write: Callable,
) -> tuple[dict, list[str], list[Addition]]:
    """Opens the form; `write(result)` saves the entry while it is still
    open, so that what was typed survives a refusal. Returns the row
    written, the files that had other pending changes, and the new names."""
    from .form import EntryForm, FormContext   # Textual is slow to load: only when a form opens

    undefined = [spec for spec in schema.fields if spec.vocab and not vocab.get(spec.vocab)]
    for spec in undefined:
        typer.echo(f"Config error: list '{spec.vocab}' of field '{spec.name}' is empty or undefined in vocab.yaml")
    if undefined:
        raise typer.Exit(code=2)

    done = {}

    def save(result) -> str | None:
        try:
            done["dirty"] = dirty_files(data_dir, schema, result.values, result.additions)
            done["row"] = write(result)
        except CommitFailed as exc:
            done["commit_failed"] = exc
        except (EntryNotFound, AmbiguousKey, _EntryChanged, OSError, subprocess.CalledProcessError) as exc:
            return str(exc)
        return None

    schemas = _load_schemas_or_exit(data_dir)
    glossaries = load_glossaries(data_dir, schemas, required=False)
    context = FormContext(data_dir, schema, schemas, vocab, handler, settings, rows, glossaries)
    form = EntryForm(context, {**(original or {}), **flags}, original, save)
    result = form.run()
    if form.return_code:   # it crashed, and said so
        raise typer.Exit(code=form.return_code)
    if "commit_failed" in done:
        typer.echo(f"Row written, but the commit failed: {done['commit_failed']}")
        raise typer.Exit(code=1)
    if result is None:
        typer.echo("Cancelled, nothing written.")
        raise typer.Exit(code=0)
    return done["row"], done["dirty"], result.additions


def _ask_additions(
    data_dir: Path, schema: CategorySchema, vocab: dict, values: dict, original: dict | None = None,
) -> list[Addition]:
    schemas = _load_schemas_or_exit(data_dir)
    glossaries = load_glossaries(data_dir, schemas, required=False)
    return ask_additions(schema, schemas, vocab, glossaries, KnownValues(data_dir, schemas), values, original)


def _write_or_exit(
    data_dir: Path, schema: CategorySchema, values: dict, additions: list[Addition], write: Callable,
) -> tuple[dict, list[str], list[Addition]]:
    """Saves the answers to plain questions. A name that got its row since
    it was asked about is used as it is."""
    while True:
        dirty = dirty_files(data_dir, schema, values, additions)
        try:
            return write(additions), dirty, additions
        except NameRefused as exc:
            typer.echo(f"{exc} Using it as it is.")
            glossaries = load_glossaries(data_dir, _load_schemas_or_exit(data_dir), required=False)
            left = [a for a in additions if not glossaries.is_known(a.name.glossary, a.name.value)]
            additions = left if len(left) < len(additions) else []
        except InvalidKey as exc:
            typer.echo(f"Nothing written: {exc}")
            raise typer.Exit(code=1)
        except CommitFailed as exc:
            typer.echo(f"Row written, but the commit failed: {exc}")
            raise typer.Exit(code=1)


def _echo_written(verb: str, category: str, row_id: str, dirty: list[str], additions: list[Addition]) -> None:
    done = f"{verb} {category} entry {row_id}"
    if additions:
        done += ", with " + " and ".join(f"{added.name.glossary} {added.name.value}" for added in additions)
    typer.echo(f"{done}{_not_committed(dirty)}.")


@app.command(cls=CategoryHelpCommand, no_args_is_help=True, context_settings={"ignore_unknown_options": True, "allow_extra_args": True})
def add(
    ctx: typer.Context,
    category: str = typer.Argument(None, help="Category to add an entry to", autocompletion=complete_category),
    plain: bool = typer.Option(False, "--plain", help="Ask one question at a time instead of opening the form"),
):
    """Add a new entry to a category, in a form. Extra --field value flags fill it in advance."""
    data_dir = _find_repo_or_exit()
    schema = _require_category_or_exit(data_dir, category)
    prefill = _parse_prefill_flags(ctx.args)
    _reject_unknown_fields(schema, prefill)

    vocab, handler = _load_vocab_and_handler_or_exit(data_dir, schema)
    settings = _key_settings_or_exit(data_dir, schema)
    existing_rows = load_category_rows(data_dir, category)

    if not plain and _on_a_terminal():
        row, dirty, additions = _fill_form_or_exit(
            data_dir, schema, vocab, handler, settings, existing_rows, prefill, None,
            lambda result: add_entry(
                data_dir, schema, result.values, key=result.key, additions=result.additions,
            ),
        )
        _echo_written("Added", category, row["id"], dirty, additions)
        return

    taken = [row.get("id") for row in existing_rows]
    typed_key = prefill.pop("id", None)
    key = ask_new_key(schema, settings, {}, taken, typed_key) if schema.key == GIVEN else None
    values = collect_field_values(schema, vocab, prefill=prefill)
    if key is None and schema.key is not None:
        key = ask_new_key(schema, settings, values, taken, typed_key)
    additions = _ask_additions(data_dir, schema, vocab, values)
    if not confirm_and_check_duplicates(handler, values, existing_rows, key=key):
        typer.echo("Aborted, nothing written.")
        raise typer.Exit(code=0)

    row, dirty, additions = _write_or_exit(
        data_dir, schema, values, additions, lambda new: add_entry(data_dir, schema, values, key=key, additions=new),
    )
    _echo_written("Added", category, row["id"], dirty, additions)


@app.command(cls=CategoryHelpCommand, no_args_is_help=True, context_settings={"ignore_unknown_options": True, "allow_extra_args": True})
def edit(
    ctx: typer.Context,
    category: str = typer.Argument(None, help="Category to edit an entry in", autocompletion=complete_category),
    search: str = typer.Option(..., "--search", help="Text to search for"),
    plain: bool = typer.Option(False, "--plain", help="Ask one question at a time instead of opening the form"),
):
    """Search for an entry and edit it in a form."""
    data_dir = _find_repo_or_exit()
    schema = _require_category_or_exit(data_dir, category)
    prefill_flags = _parse_prefill_flags(ctx.args)
    _reject_unknown_fields(schema, prefill_flags)

    existing_rows = load_category_rows(data_dir, category)
    matches = search_rows(existing_rows, search)
    if not matches:
        typer.echo("No matching entries found.")
        raise typer.Exit(code=0)
    row = pick_row(schema, matches, load_repo_config(data_dir).get("language", "en"))
    if row is None:
        typer.echo("Nothing selected.")
        raise typer.Exit(code=0)

    _check_exists_once_or_exit(schema, existing_rows, row["id"])

    vocab, handler = _load_vocab_and_handler_or_exit(data_dir, schema)
    settings = _key_settings_or_exit(data_dir, schema)

    if not plain and _on_a_terminal():
        def write(result):
            _check_unchanged(data_dir, schema, row)
            return edit_entry(
                data_dir, schema, row["id"], result.values, new_id=result.key, additions=result.additions,
            )

        updated, dirty, additions = _fill_form_or_exit(
            data_dir, schema, vocab, handler, settings, existing_rows, prefill_flags, row, write,
        )
        _echo_written("Edited", category, updated["id"], dirty, additions)
        if row["id"] and updated["id"] != row["id"]:
            _warn_references(data_dir, category, {row["id"]: updated["id"]})
        return

    taken = [other.get("id") for other in existing_rows if other is not row]
    typed_key = prefill_flags.pop("id", None)
    key = ask_key_after_edit(schema, settings, row, {}, taken, typed_key) if schema.key == GIVEN else None
    values = collect_field_values(schema, vocab, prefill={**row, **prefill_flags})
    if key is None and schema.key is not None:
        key = ask_key_after_edit(schema, settings, row, values, taken, typed_key)
    additions = _ask_additions(data_dir, schema, vocab, values, original=row)
    if not confirm_and_check_duplicates(handler, values, existing_rows, self_id=row["id"], key=key):
        typer.echo("Aborted, nothing written.")
        raise typer.Exit(code=0)

    updated, dirty, additions = _write_or_exit(
        data_dir, schema, values, additions,
        lambda new: edit_entry(data_dir, schema, row["id"], values, new_id=key, additions=new),
    )
    _echo_written("Edited", category, updated["id"], dirty, additions)
    if row["id"] and updated["id"] != row["id"]:
        _warn_references(data_dir, category, {row["id"]: updated["id"]})


def _rename_or_exit(data_dir: Path, schema: CategorySchema, renames: dict[str, str]) -> None:
    filename = category_csv_path(data_dir, schema.name).relative_to(data_dir).as_posix()
    was_dirty_before = is_file_dirty(data_dir, filename)
    try:
        rename_entries(data_dir, schema, renames)
    except EntryNotFound as exc:
        typer.echo(str(exc))
        [old] = renames
        suggestions = close_matches(old, [row["id"] for row in load_category_rows(data_dir, schema.name) if row["id"]])
        if suggestions:
            typer.echo(f"Did you mean: {', '.join(suggestions)}?")
        raise typer.Exit(code=1)
    except (AmbiguousKey, FileOpenElsewhere, InvalidKey) as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)
    except CommitFailed as exc:
        typer.echo(f"Keys written, but the commit failed: {exc}")
        raise typer.Exit(code=1)

    if len(renames) == 1:
        [(old, new)] = renames.items()
        done = f"Renamed {schema.name} entry {old} to {new}"
    else:
        done = f"Renamed {len(renames)} {schema.name} entries"
    if was_dirty_before:
        done += f" (not committed — {filename} has other pending changes; run 'parco commit' when ready)"
    typer.echo(f"{done}.")
    _warn_references(data_dir, schema.name, renames)


def _renamed_everywhere(data_dir: Path, schema: CategorySchema, old: str, new: str) -> bool:
    """Renames an entry whose name others show, in those too, after asking.
    False when it is an ordinary rename."""
    rows = load_category_rows(data_dir, schema.name)
    if old == new or key_problem(new, []) or sum(row.get("id") == old for row in rows) != 1:
        return False   # left to the ordinary rename, which says why
    schemas = _load_schemas_or_exit(data_dir)
    used = [f"{count} {name} {'entry' if count == 1 else 'entries'}" for name, count in references(data_dir, schemas, schema.name, old).items()]
    use = f"{' and '.join(used)} {'use' if len(used) > 1 or not used[0].startswith('1 ') else 'uses'} '{old}'." if used else ""
    same = next((row["id"] for row in rows if row.get("id") != old and (row.get("id") or "").casefold() == new.casefold()), None)
    if same:
        typer.echo(f"'{same}' already has its own row. {use}".rstrip())
        if not typer.confirm(f"Merge '{old}' into '{same}'{' everywhere' if used else ''}?", default=False):
            typer.echo("Nothing written.")
            raise typer.Exit(code=1)
        done, new = f"Merged {schema.name} entry {old} into {same}", same
    elif used:
        typer.echo(use)
        if not typer.confirm("Change it there too?", default=True):
            return False
        done = f"Renamed {schema.name} entry {old} to {new}"
    else:
        return False
    glossary = schema.provides.glossary
    uses = spelling_uses(data_dir, schemas, load_glossaries(data_dir, schemas, required=False))
    spellings = [name for name in uses.get(glossary.casefold(), {}) if name.casefold() == old.casefold()]
    result = _unify_or_exit(data_dir, schemas, glossary, [old, *spellings], new, done)
    typer.echo(f"{done}{_not_committed(result.dirty)}.")
    return True


def _choose_renames(category: str, renames: dict[str, str]) -> tuple[dict[str, str], bool]:
    """Asks about each key; also says whether the user stopped there."""
    accepted: dict[str, str] = {}
    quit_requested = False
    for old, new in renames.items():
        choice = ""
        while choice not in ("y", "n", "q"):
            choice = typer.prompt(
                f"{category}: {old} → {new}  [y]es / [n]o / [q]uit", default="y"
            ).strip().lower()[:1]
        if choice == "q":
            quit_requested = True
            break
        if choice == "y":
            accepted[old] = new

    # A new key may count on another entry giving it up.
    while True:
        kept = {old.casefold() for old in renames if old not in accepted}
        blocked = {old: new for old, new in accepted.items() if new.casefold() in kept}
        if not blocked:
            return accepted, quit_requested
        for old, new in blocked.items():
            typer.echo(f"Kept {old}: '{new}' is still used.")
            del accepted[old]


def _rename_outdated(data_dir: Path, schemas: list[CategorySchema]) -> None:
    _key_settings_or_exit(data_dir, *schemas)
    outdated = [(schema, outdated_keys(data_dir, schema)) for schema in schemas]
    outdated = [(schema, renames) for schema, renames in outdated if renames]
    if not outdated:
        typer.echo("All keys match their templates.")
        return

    for schema, renames in outdated:
        typer.echo(f"{schema.name}:")
        for old, new in renames.items():
            typer.echo(f"  {old} → {new}")
    choice = ""
    while choice not in ("a", "o", "q"):
        choice = typer.prompt("Rename [a]ll / [o]ne by one / [q]uit").strip().lower()[:1]
    if choice == "q":
        typer.echo("Nothing renamed.")
        return
    for schema, renames in outdated:
        stop = False
        if choice == "o":
            renames, stop = _choose_renames(schema.name, renames)
        if renames:
            _rename_or_exit(data_dir, schema, renames)
        if stop:
            break


@app.command(cls=CategoryHelpCommand, no_args_is_help=True)
def rename(
    category: str = typer.Argument(None, help="Category of the entry to rename", autocompletion=complete_category),
    old: str = typer.Argument(None, help="Its current key"),
    new: str = typer.Argument(None, help="Its new key"),
    auto: bool = typer.Option(
        False, "--auto", help="List every key its templates no longer give, hand-chosen ones included, and offer to fix them"
    ),
    all_categories: bool = typer.Option(False, "--all", help="With --auto: every category"),
):
    """Change an entry's key, or bring outdated keys in line with their templates."""
    if auto:
        problem = (
            "--auto takes no key: name a category, or use --all" if old is not None
            else "Name a category or use --all, one of the two" if (category is None) != all_categories
            else None
        )
    elif all_categories:
        problem = "--all needs --auto"
    else:
        problem = "Give a category, the current key and the new one (or --auto)" if new is None else None
    if problem:
        typer.echo(problem)
        raise typer.Exit(code=2)

    data_dir = _find_repo_or_exit()
    if all_categories:
        _rename_outdated(data_dir, list(_load_schemas_or_exit(data_dir).values()))
        return
    schema = _load_schema_or_exit(data_dir, category)
    if auto:
        _rename_outdated(data_dir, [schema])
    elif not (schema.provides and _can_ask() and _renamed_everywhere(data_dir, schema, old, new.strip())):
        _rename_or_exit(data_dir, schema, {old: new})


@app.command(cls=CategoryHelpCommand, no_args_is_help=True)
def delete(
    category: str = typer.Argument(None, help="Category to delete an entry from", autocompletion=complete_category),
    search: str = typer.Option(..., "--search", help="Text to search for"),
):
    """Search for an entry and delete it after one confirmation."""
    data_dir = _find_repo_or_exit()
    schema = _require_category_or_exit(data_dir, category)
    existing_rows = load_category_rows(data_dir, category)
    matches = search_rows(existing_rows, search)
    if not matches:
        typer.echo("No matching entries found.")
        raise typer.Exit(code=0)
    row = pick_row(schema, matches, load_repo_config(data_dir).get("language", "en"))
    if row is None:
        typer.echo("Nothing selected.")
        raise typer.Exit(code=0)

    _check_exists_once_or_exit(schema, existing_rows, row["id"])
    if not typer.confirm(
        f"Delete {category} entry {row['id']}? This cannot be undone via the CLI (git history keeps it)."
    ):
        typer.echo("Aborted, nothing deleted.")
        raise typer.Exit(code=0)

    filename = category_csv_path(data_dir, category).relative_to(data_dir).as_posix()
    was_dirty_before = is_file_dirty(data_dir, filename)
    try:
        delete_entry(data_dir, schema, row["id"])
    except CommitFailed as exc:
        typer.echo(f"Row written, but the commit failed: {exc}")
        raise typer.Exit(code=1)
    if was_dirty_before:
        typer.echo(
            f"Deleted {category} entry {row['id']} (not committed — {filename} has other "
            "pending changes; run 'parco commit' when ready)."
        )
    else:
        typer.echo(f"Deleted {category} entry {row['id']}.")


refresh_app = typer.Typer(no_args_is_help=True, help="Catch up with an external source that updates on its own (see SPECS.md, \"Refresh\").")
app.add_typer(refresh_app, name="refresh")


@refresh_app.command(name="rates")
def refresh_rates_command():
    """Fetch new monthly exchange rates from the ECB into reference/rates.csv."""
    data_dir = _find_repo_or_exit()
    result = refresh_and_commit(data_dir)
    if result.error:
        typer.echo(f"Could not refresh: {result.error}")
        raise typer.Exit(code=1)
    if not result.added:
        typer.echo("Exchange rates already up to date.")
        return
    months = result.months[0] if len(result.months) == 1 else f"{result.months[0]} to {result.months[-1]}"
    typer.echo(f"Added {result.added} exchange rate(s) for {months}.")
    if result.committed:
        typer.echo("Committed: Updated exchange rates")
    elif result.left_uncommitted:
        typer.echo("reference/rates.csv already had uncommitted changes, so it was not committed.")


import_app = typer.Typer(no_args_is_help=True, help="Bulk-seed data from a one-time export file (see SPECS.md, \"Import\").")
app.add_typer(import_app, name="import")


def _print_import_report(report: ImportReport) -> None:
    by_category: dict[str, int] = {}
    for mapped in report.to_write:
        by_category[mapped.category] = by_category.get(mapped.category, 0) + 1

    if report.warnings:
        for warning in report.warnings:
            typer.echo(f"Warning: {warning}")
        typer.echo()

    typer.echo("Import plan:")
    for category, count in sorted(by_category.items()):
        typer.echo(f"  {category}: {count} entr{'y' if count == 1 else 'ies'}")

    if report.dedup_matches:
        typer.echo(f"\n{len(report.dedup_matches)} possible duplicate(s) found (will still be written):")
        for row_index, matches in report.dedup_matches.items():
            mapped = report.to_write[row_index]
            for match in matches:
                typer.echo(f"  {mapped.category} ({mapped.ccv_label}): {match.reason}")

    if report.notes:
        typer.echo(f"\n{len(report.notes)} imported row(s) need a manual fix:")
        for note in report.notes:
            typer.echo(f"  {note.ccv_label}: {note.reason}")

    if report.flagged:
        typer.echo(f"\n{len(report.flagged)} record(s) flagged for manual review (not imported):")
        for flagged in report.flagged:
            typer.echo(f"  {flagged.ccv_label}: {flagged.reason}")

    if report.skipped_labels:
        total_skipped = sum(report.skipped_labels.values())
        typer.echo(f"\n{total_skipped} record(s) skipped (no category mapping):")
        for label, count in sorted(report.skipped_labels.items()):
            typer.echo(f"  {label}: {count}")


@import_app.command(name="ccv", no_args_is_help=True)
def import_ccv(
    file: Path = typer.Option(
        ..., "--file", exists=True, dir_okay=False, readable=True,
        help="Path to the CCV XML export",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report what would be imported without writing anything"),
):
    """Bulk-import from a Canadian Common CV XML export."""
    data_dir = _find_repo_or_exit()

    try:
        report = plan_import(data_dir, file)
    except CcvParseError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)
    _print_import_report(report)

    if not report.to_write:
        typer.echo("\nNothing to import.")
        return

    if dry_run:
        return

    schemas = _load_schemas_or_exit(data_dir)
    _key_settings_or_exit(data_dir, *(schemas[name] for name in {mapped.category for mapped in report.to_write}))
    total = len(report.to_write)
    categories = len({mapped.category for mapped in report.to_write})
    if not typer.confirm(f"\nWrite {total} entries across {categories} categories to your working tree?"):
        return

    touched = write_import(data_dir, report)
    typer.echo(f"\nWrote {total} entries to: {', '.join(touched)} (not committed).")
    typer.echo("Review with `git diff`, `parco lint`, and `parco edit <category> --search ...`.")
    typer.echo("When you're happy with it: parco commit")
    typer.echo("To discard the import entirely: git checkout -- .")


translation_app = typer.Typer(
    no_args_is_help=True,
    help="Manage translations.csv: section titles, labels, and words such as roles and programs."
)
app.add_typer(translation_app, name="translation")

_CATEGORY_HELP = (
    "The translations.csv category this belongs to (e.g. 'section' or 'role') "
    "— not a data category like 'publications'."
)


@translation_app.command(name="add", no_args_is_help=True)
def translation_add(
    category: str = typer.Argument(..., help=_CATEGORY_HELP),
    entry_id: str = typer.Argument(..., metavar="ID", help="The glossary key / label id"),
    en: str = typer.Option(None, "--en", help="English text"),
    fr: str = typer.Option(None, "--fr", help="French text"),
):
    """Add a new translation entry to translations.csv."""
    data_dir = _find_repo_or_exit()
    for schema in _load_schemas_or_exit(data_dir).values():
        if schema.provides and schema.provides.glossary.casefold() == category.casefold():
            typer.echo(f"'{category}' names are kept in {schema.name}: run `parco add {schema.name}`.")
            raise typer.Exit(code=2)

    if en is None:
        en = typer.prompt("en ([Enter] to skip)", default="", show_default=False)
    if fr is None:
        fr = typer.prompt("fr ([Enter] to skip)", default="", show_default=False)

    filename = "entries/translations.csv"
    was_dirty_before = is_file_dirty(data_dir, filename)
    try:
        entry = add_translation(data_dir, category, entry_id, en, fr)
    except TranslationExists as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2)
    except CommitFailed as exc:
        typer.echo(f"Row written, but the commit failed: {exc}")
        raise typer.Exit(code=1)
    if was_dirty_before:
        typer.echo(
            f"Added translation {entry.category}:{entry.id} (not committed — {filename} has other "
            "pending changes; run 'parco commit' when ready)."
        )
    else:
        typer.echo(f"Added translation {entry.category}:{entry.id}.")


@translation_app.command(name="edit", no_args_is_help=True)
def translation_edit(
    category: str = typer.Argument(..., help=_CATEGORY_HELP),
    entry_id: str = typer.Argument(..., metavar="ID", help="The glossary key / label id"),
    en: str = typer.Option(None, "--en", help="English text"),
    fr: str = typer.Option(None, "--fr", help="French text"),
):
    """Edit an existing translation entry in translations.csv."""
    data_dir = _find_repo_or_exit()

    translations_path = translations_csv_path(data_dir)
    current = load_translations(translations_path).get(category, entry_id) if translations_path.is_file() else None
    if current is None:
        typer.echo(f"No translation for category '{category}' id '{entry_id}'")
        raise typer.Exit(code=2)

    if en is None:
        en = typer.prompt("en", default=current.en, show_default=bool(current.en))
    if fr is None:
        fr = typer.prompt("fr", default=current.fr, show_default=bool(current.fr))

    filename = "entries/translations.csv"
    was_dirty_before = is_file_dirty(data_dir, filename)
    try:
        entry = edit_translation(data_dir, category, entry_id, en, fr)
    except TranslationNotFound as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2)
    except CommitFailed as exc:
        typer.echo(f"Row written, but the commit failed: {exc}")
        raise typer.Exit(code=1)
    if was_dirty_before:
        typer.echo(
            f"Edited translation {entry.category}:{entry.id} (not committed — {filename} has other "
            "pending changes; run 'parco commit' when ready)."
        )
    else:
        typer.echo(f"Edited translation {entry.category}:{entry.id}.")


@translation_app.command(name="delete", no_args_is_help=True)
def translation_delete(
    category: str = typer.Argument(..., help=_CATEGORY_HELP),
    entry_id: str = typer.Argument(..., metavar="ID", help="The glossary key / label id"),
):
    """Delete a translation entry from translations.csv after one confirmation."""
    data_dir = _find_repo_or_exit()

    translations_path = translations_csv_path(data_dir)
    exists = translations_path.is_file() and load_translations(translations_path).exists(category, entry_id)
    if not exists:
        typer.echo(f"No translation for category '{category}' id '{entry_id}'")
        raise typer.Exit(code=2)

    if not typer.confirm(
        f"Delete translation {category}:{entry_id}? "
        "This cannot be undone via the CLI (git history keeps it)."
    ):
        typer.echo("Aborted, nothing deleted.")
        raise typer.Exit(code=0)

    filename = "entries/translations.csv"
    was_dirty_before = is_file_dirty(data_dir, filename)
    try:
        delete_translation(data_dir, category, entry_id)
    except TranslationNotFound as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=2)
    except CommitFailed as exc:
        typer.echo(f"Row written, but the commit failed: {exc}")
        raise typer.Exit(code=1)
    if was_dirty_before:
        typer.echo(
            f"Deleted translation {category}:{entry_id} (not committed — {filename} has other "
            "pending changes; run 'parco commit' when ready)."
        )
    else:
        typer.echo(f"Deleted translation {category}:{entry_id}.")


@translation_app.command(name="list")
def translation_list(
    category: str = typer.Option(None, "--category", help="Only show this translations.csv category"),
    search: str = typer.Option(None, "--search", help="Only show entries matching this text"),
):
    """List translation entries, optionally filtered by --category and/or --search."""
    data_dir = _find_repo_or_exit()

    translations_path = translations_csv_path(data_dir)
    entries = load_translations(translations_path).all() if translations_path.is_file() else []

    if category:
        entries = [e for e in entries if e.category == category]
    if search:
        needle = fold(search)
        entries = [
            e for e in entries
            if any(needle in fold(text) for text in (e.id, e.en, e.fr))
        ]

    if not entries:
        typer.echo("No translations found.")
        raise typer.Exit(code=0)

    for e in entries:
        typer.echo(f"category={e.category}, id={e.id}, en={e.en or '(blank)'}, fr={e.fr or '(blank)'}")


@app.command(no_args_is_help=True)
def build(
    profile: str = typer.Option(..., "--profile", help="Profile name (profiles/<name>.yaml, no extension)"),
    fmt: str = typer.Option(None, "--format", help="Output format: pdf, typst, html, or markdown (defaults to the profile's own meta.format)"),
    force: bool = typer.Option(False, "--force", help="Build even if parco lint reports errors"),
    output_dir: Path = typer.Option(None, "--output-dir", help="Where to write the rendered file (defaults to <data repo>/build)"),
):
    """Build a CV from a profile: via RenderCV, or as one Markdown file."""
    data_dir = _find_repo_or_exit()

    try:
        loaded_profile = load_profile(data_dir / "profiles", profile)
    except FileNotFoundError:
        typer.echo(f"Unknown profile: '{profile}'")
        raise typer.Exit(code=2)

    resolved_format = fmt or loaded_profile.meta.get("format", "pdf")
    resolved_output_dir = output_dir or (data_dir / "build")

    try:
        output_path = run_build(data_dir, loaded_profile, resolved_format, resolved_output_dir, force=force)
    except BuildError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)

    typer.echo(f"Built {output_path}")


def _prompt_required(label: str) -> str:
    while True:
        value = typer.prompt(label).strip()
        if value:
            return value
        typer.echo(f"'{label}' is required.")


def _prompt_variant_name() -> str:
    while True:
        value = typer.prompt("Identity variant name", default="academic").strip()
        if not value:
            typer.echo("Identity variant name is required.")
            continue
        if "/" in value or "\\" in value:
            typer.echo("Identity variant name can't contain '/' or '\\'.")
            continue
        return value


@app.command()
def init(
    path: Path = typer.Argument(None, help="Where to scaffold the new data repo (defaults to the current directory)"),
):
    """Interactively scaffold a brand-new parco data repo."""
    target = (path or Path.cwd()).expanduser().resolve()

    if (target / "parco.yaml").is_file():
        typer.echo(f"A parco data repo already exists at {target}.")
        raise typer.Exit(code=1)

    try:
        check_not_inside_source_repo(target)
    except ScaffoldInsideSourceRepo as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)

    try:
        check_git_identity_configured()
    except GitIdentityMissing as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)

    first_name = _prompt_required("First name")
    last_name = _prompt_required("Last name")
    variant_name = _prompt_variant_name()

    typer.echo("Which language(s) do you want profiles for?")
    typer.echo("  1. English")
    typer.echo("  2. French")
    typer.echo("  3. Both")
    while True:
        choice = typer.prompt("Choice", default="1")
        if choice == "1":
            languages = ["en"]
            break
        if choice == "2":
            languages = ["fr"]
            break
        if choice == "3":
            languages = ["en", "fr"]
            break
        typer.echo("Not a valid choice.")

    title_en = _prompt_required("Headline/title (English)") if "en" in languages else ""
    title_fr = _prompt_required("Headline/title (French)") if "fr" in languages else ""
    email = _prompt_required("Email")
    phone = typer.prompt(
        "Phone, international format e.g. +1 514 987 3000 ([Enter] to skip)",
        default="", show_default=False,
    )
    homepage = typer.prompt("Homepage ([Enter] to skip)", default="", show_default=False)
    currency = _prompt_required("Currency (e.g. CAD)")
    citation_export_path = typer.prompt(
        "Path to an existing citation export (CSL-JSON), if you have one already "
        "([Enter] to skip and use the default)",
        default="", show_default=False,
    )
    remote_url = typer.prompt(
        "Git remote to back up to with `parco sync`, e.g. git@github.com:<you>/parcours-data.git — "
        "it must be private ([Enter] to skip)",
        default="", show_default=False,
    ).strip()
    remote_url = _remote_location(remote_url) if remote_url else ""

    typer.echo("\nReview:")
    typer.echo(f"  Name: {first_name} {last_name}")
    typer.echo(f"  Identity variant: {variant_name}")
    typer.echo(f"  Language(s): {', '.join(languages)}")
    if title_en:
        typer.echo(f"  Title (EN): {title_en}")
    if title_fr:
        typer.echo(f"  Title (FR): {title_fr}")
    typer.echo(f"  Email: {email}")
    typer.echo(f"  Phone: {phone or '(skip)'}")
    typer.echo(f"  Homepage: {homepage or '(skip)'}")
    typer.echo(f"  Currency: {currency}")
    typer.echo(f"  Citation export: {citation_export_path or '(default: reference/library.json)'}")
    typer.echo(f"  Git remote: {remote_url or '(skip)'}")

    if not typer.confirm("Scaffold this repo?"):
        typer.echo("Aborted, nothing written.")
        raise typer.Exit(code=0)

    answers = InitAnswers(
        first_name=first_name,
        last_name=last_name,
        variant_name=variant_name,
        languages=languages,
        currency=currency,
        title_en=title_en,
        title_fr=title_fr,
        email=email,
        phone=phone,
        homepage=homepage,
        citation_export_path=citation_export_path,
        remote_url=remote_url,
    )

    try:
        scaffold_repo(target, answers)
    except RepoAlreadyExists as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)
    except ScaffoldInsideSourceRepo as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)
    except GitIdentityMissing as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)
    except GitInitFailed as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1)

    typer.echo(f"\nInitialized a new parco data repo at {target}.")
    _offer_shell_completion()
    typer.echo("Next: `parco add <category>` to start entering data, "
               "`parco build --profile <name>` once you have some.")
    if remote_url:
        typer.echo("Then `parco sync` to back it up (create the empty private repository first).")
    else:
        typer.echo("To back it up, `parco sync --add <url>` with a private git remote.")


def _offer_shell_completion() -> None:
    """Tab completion needs a script registered in the user's shell config,
    which installing the package can't do — so offer it here, once, rather
    than leaving users to discover `--install-completion`."""
    shell = detect_shell()
    if shell not in SUPPORTED_SHELLS or completion_installed(shell):
        return
    if not typer.confirm(
        f"Enable tab completion for parco in {shell}? (adds one line to your shell's startup file)",
        default=True,
    ):
        typer.echo("Skipped. Run `parco --install-completion` any time to enable it.")
        return
    try:
        path = install_completion(shell)
    except Exception as exc:
        typer.echo(f"Couldn't install tab completion ({exc}). Run `parco --install-completion` to try again.")
        return
    typer.echo(f"Tab completion installed in {path} — open a new terminal for it to take effect.")


if __name__ == "__main__":
    app()
