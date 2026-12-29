"""Discoverability helpers for the CLI: shell completion for category and
field names, and a `--help` that lists the fields of the category named
on the command line (see SPECS.md, "CLI" -> "Schema"). Everything here
must fail quietly — a broken repo or a missing file should give no
completions or a plain help page, never a traceback."""

import contextlib
import sys
from pathlib import Path

import typer
from typer.core import TyperCommand, TyperGroup

from ..core.handlers import load_handler
from ..core.handlers.base import HandlerContext
from ..core.repo import find_data_repo
from ..core.schema import CategorySchema, load_all_schemas
from ..core.vocab import load_vocab


def _data_dir() -> Path | None:
    try:
        return find_data_repo()
    except Exception:
        return None


def _schemas(data_dir: Path | None) -> dict[str, CategorySchema]:
    if data_dir is None:
        return {}
    try:
        return load_all_schemas(data_dir / "categories")
    except Exception:
        return {}


def derived_fields_for(data_dir: Path, schema: CategorySchema) -> list[str]:
    return list(derived_values_for(data_dir, schema))


def derived_values_for(data_dir: Path, schema: CategorySchema) -> dict[str, list[str]]:
    """Each handler-derived field (one not already a schema field), mapped
    to its expected values."""
    try:
        handler = load_handler(schema, HandlerContext(data_dir=data_dir))
        return {
            name: handler.derived_values(name)
            for name in handler.derived_fields() if schema.get_field(name) is None
        }
    except Exception:
        return {}


def _vocab(data_dir: Path) -> dict[str, list[str]]:
    try:
        return load_vocab(data_dir / "vocab.yaml")
    except Exception:
        return {}


def _schema_from_ctx(ctx) -> tuple[Path | None, CategorySchema | None]:
    data_dir = _data_dir()
    category = (getattr(ctx, "params", None) or {}).get("category")
    return data_dir, _schemas(data_dir).get(category) if category else None


def complete_category(incomplete: str) -> list[str]:
    return [name for name in sorted(_schemas(_data_dir())) if name.startswith(incomplete)]


def complete_field(ctx, incomplete: str) -> list[str]:
    data_dir, schema = _schema_from_ctx(ctx)
    if schema is None:
        return []
    choices = schema.field_names() + derived_fields_for(data_dir, schema)
    return [name for name in choices if name.startswith(incomplete)]


def complete_by(ctx, incomplete: str) -> list[str]:
    data_dir, schema = _schema_from_ctx(ctx)
    if schema is None:
        return []
    choices = schema.field_names()
    if schema.default_date_field():
        choices.append("year")
    choices += [name for name in derived_fields_for(data_dir, schema) if name not in choices]
    return [name for name in choices if name.startswith(incomplete)]


def complete_stat(incomplete: str) -> list[str]:
    from ..core.stats import STATISTICS
    return [name for name in (*STATISTICS, "all") if name.startswith(incomplete)]


def complete_filter(ctx, incomplete: str) -> list[str]:
    """`field=` while the field name is being typed; then that field's
    vocab values (or true/false for a bool) after the `=`."""
    data_dir, schema = _schema_from_ctx(ctx)
    if schema is None:
        return []
    derived = derived_values_for(data_dir, schema)
    if "=" not in incomplete:
        choices = schema.field_names() + list(derived)
        return [f"{name}=" for name in choices if name.startswith(incomplete)]

    name, partial = incomplete.split("=", 1)
    spec = schema.get_field(name)
    if spec is None:
        values = derived.get(name, [])
    elif spec.vocab:
        values = _vocab(data_dir).get(spec.vocab, [])
    elif spec.type == "bool":
        values = ["true", "false"]
    else:
        values = []
    return [f"{name}={value}" for value in values if str(value).startswith(partial)]


def _fields_epilog(raw_args: list[str], has_by: bool) -> str:
    general = (
        "Run `parco schema` to list categories, or `parco schema <category>` "
        "to see a category's fields, types and allowed values."
    )
    data_dir = _data_dir()
    schemas = _schemas(data_dir)
    category = next((arg for arg in raw_args if arg in schemas), None)
    if category is None:
        return f"Categories: {', '.join(sorted(schemas))}\n\n{general}" if schemas else general

    schema = schemas[category]
    lines = [f"Fields in '{category}': {', '.join(schema.field_names())}"]
    extra_by = (["year"] if schema.default_date_field() else []) + [
        name for name in derived_fields_for(data_dir, schema) if schema.get_field(name) is None
    ]
    if extra_by and has_by:
        lines.append(f"`stats --by` also accepts: {', '.join(extra_by)}")
    lines.append(f"Run `parco schema {category}` for types and allowed values.")
    return "\n\n".join(lines)


class CategoryHelpCommand(TyperCommand):
    """A command whose `--help` ends with the fields of the category given
    on the same command line (`parco stats grants --help`), or a pointer
    to `parco schema` when none is given."""

    def parse_args(self, ctx, args):
        # `--help` is eager: it fires mid-parse, before the category
        # argument is stored, so keep the raw tokens for format_help.
        ctx.meta["parco_raw_args"] = list(args)
        return super().parse_args(ctx, args)

    def format_help(self, ctx, formatter):
        original = self.epilog
        # Only `stats` takes `--by`; the hint would mislead anywhere else.
        has_by = any("--by" in param.opts for param in self.params)
        self.epilog = _fields_epilog(ctx.meta.get("parco_raw_args", []), has_by)
        try:
            return super().format_help(ctx, formatter)
        finally:
            self.epilog = original


# Click's UsageError, reached through typer's public API: recent typer
# versions bundle their own copy of click, older ones import the real one.
_UsageError = typer.BadParameter.__base__


@contextlib.contextmanager
def _help_on_usage_error():
    """Print the full help of the command that failed to parse before the
    error itself, on stderr so redirected output stays clean."""
    try:
        yield
    except _UsageError as exc:
        # A bare command (`no_args_is_help`) has already printed its help.
        if exc.ctx is None or type(exc).__name__ == "NoArgsIsHelpError":
            raise
        message = exc.format_message()
        with contextlib.redirect_stdout(sys.stderr):
            typer.echo(exc.ctx.get_help())
        # Without a context, the error doesn't repeat the usage line.
        raise _UsageError(message) from exc


def _use_utf8_when_redirected() -> None:
    """Python writes redirected output in the system's own encoding, which
    on Windows can't hold every character (`parco list > file` crashed on
    a Polish title). A terminal is left alone: it handles Unicode itself."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors=stream.errors)


class HelpfulGroup(TyperGroup):
    """The root command: any usage error, in it or in a subcommand, comes
    with the help of the command concerned."""

    def main(self, *args, **kwargs):
        _use_utf8_when_redirected()
        return super().main(*args, **kwargs)

    def make_context(self, *args, **kwargs):
        with _help_on_usage_error():
            return super().make_context(*args, **kwargs)

    def invoke(self, ctx):
        with _help_on_usage_error():
            return super().invoke(ctx)

    def resolve_command(self, ctx, args):
        try:
            return super().resolve_command(ctx, args)
        except _UsageError as exc:
            # `parco grants`: not a command, but say which ones take it.
            name = args[0]
            if name in _schemas(_data_dir()):
                exc.message += f" '{name}' is a category: try 'parco list {name}' or 'parco schema {name}'."
            raise


# Where Typer's installer writes each shell's completion script — used to
# skip `parco init`'s offer when completion is already set up. PowerShell's
# profile path has to be asked of PowerShell itself, so it's always offered.
_COMPLETION_SCRIPTS = {
    "bash": ".bash_completions/parco.sh",
    "zsh": ".zfunc/_parco",
    "fish": ".config/fish/completions/parco.fish",
}
SUPPORTED_SHELLS = ("bash", "zsh", "fish", "powershell", "pwsh")


def detect_shell() -> str | None:
    try:
        from typer._completion_shared import _get_shell_name

        return _get_shell_name()
    except Exception:
        return None


def completion_installed(shell: str, home: Path | None = None) -> bool:
    relative = _COMPLETION_SCRIPTS.get(shell)
    return relative is not None and ((home or Path.home()) / relative).is_file()


def install_completion(shell: str) -> Path:
    """Same as `parco --install-completion`: writes the completion script
    and adds a line to the shell's startup file."""
    from typer._completion_shared import install

    return install(shell=shell, prog_name="parco")[1]
