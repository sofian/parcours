"""Scaffolds a brand-new parco data repo (see SPECS.md, "CLI" -> "Init").
Core layer: no prompting here — the CLI `init` command owns all wizard
interaction and calls scaffold_repo with the answers it collected. The
one sanctioned exception to "core never shells out interactively" is the
`git init`/`git add`/`git commit` sequence at the end, matching the same
precedent as core/build.py's `rendercv` invocation."""

import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from .data import category_csv_path
from .keys import KeySettings
from .schema import CategorySchema, load_all_schemas, load_category_schema
from .sync import STARTER_SYNC_YAML, SYNC_FILENAME, Remote, add_remote_to_config
from .translations import translations_csv_path
from .views import load_views


class RepoAlreadyExists(Exception):
    """Raised by scaffold_repo when `path/parco.yaml` already exists —
    init is fresh-repo-only in this first cut, never "add missing
    pieces" to an existing one."""


class ScaffoldInsideSourceRepo(Exception):
    """Raised when the target path sits inside the parcours source
    checkout itself. This is the one thing CLAUDE.md's "Repo split"
    absolutely forbids (code is public, real CV data must live in a
    separate private repo) — and the most likely way a new user hits it
    by accident is running `parco init .` right after cloning the code
    repo, before `_git_init_and_commit`'s `git init` would silently
    reuse the code repo's own `.git` instead of creating an isolated
    one."""


def _find_git_root(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def check_not_inside_source_repo(path: Path) -> None:
    """Raises ScaffoldInsideSourceRepo if `path` is the parcours source
    checkout itself, or nested inside it. Only fires for an editable/dev
    install (where `parcours/`'s own files sit inside a real git
    checkout) — a normal packaged install has no such checkout to
    collide with, so this is a no-op there."""
    source_root = _find_git_root(Path(__file__).resolve().parent.parent.parent)
    if source_root is None:
        return
    resolved = Path(path).expanduser().resolve()
    if resolved == source_root or source_root in resolved.parents:
        raise ScaffoldInsideSourceRepo(
            f"{path} is inside the parcours source repo itself ({source_root}) — "
            "your data must live in a separate, private repository (see CLAUDE.md's "
            "\"Repo split\"). Choose a different directory, e.g. `parco init ~/my-cv`."
        )


class GitInitFailed(Exception):
    """Raised when `git init`/`git add`/`git commit` fails while
    scaffolding a new repo."""


class GitIdentityMissing(Exception):
    """Raised when git can't resolve an author identity (no
    user.name/user.email configured, and auto-detection fails).
    Checked before any file is written, so a doomed `git commit` at the
    very end never leaves a half-scaffolded, uncommitted repo behind."""


def check_git_identity_configured() -> None:
    """Raises GitIdentityMissing if `git commit` would fail for lack of
    an author identity — the same resolution `git commit` itself uses
    (env vars, then local/global/system config, then auto-detection),
    checked via `git var` so this never diverges from what a real
    commit would actually do."""
    try:
        subprocess.run(["git", "var", "GIT_AUTHOR_IDENT"], check=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        raise GitIdentityMissing(
            "Git author identity isn't configured, so the final commit would fail. Run:\n"
            '  git config --global user.email "you@example.com"\n'
            '  git config --global user.name "Your Name"\n'
            f"then try again.\n\n{stderr}"
        ) from exc


@dataclass
class InitAnswers:
    first_name: str
    last_name: str
    variant_name: str
    languages: list[str]
    currency: str
    title_en: str = ""
    title_fr: str = ""
    email: str = ""
    phone: str = ""
    homepage: str = ""
    citation_export_path: str = ""
    remote_url: str = ""


def _starter_config_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "starter_config"


def _write_yaml(path: Path, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(data, fh, allow_unicode=True, sort_keys=False)


def _write_parco_yaml(path: Path, answers: InitAnswers) -> None:
    _write_yaml(path / "parco.yaml", {
        "currency": {"default": answers.currency, "report": answers.currency},
        "keys": asdict(KeySettings()),
    })


def _copy_categories_and_csvs(path: Path, starter_dir: Path) -> None:
    categories_dir = path / "categories"
    categories_dir.mkdir(parents=True, exist_ok=True)
    (path / "entries").mkdir(parents=True, exist_ok=True)
    for schema_path in sorted((starter_dir / "categories").glob("*.yaml")):
        dest = categories_dir / schema_path.name
        shutil.copy2(schema_path, dest)
        schema = load_category_schema(dest)
        csv_path = category_csv_path(path, schema.name)
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(",".join(schema.field_names()) + "\n")


_CITATION_EXPORT_CATEGORIES = ("publications", "catalog", "review", "press")


def _set_citation_export_path(path: Path, export_path: str) -> None:
    """Overwrites the `json:` option line in publications.yaml/catalog.yaml/
    review.yaml/press.yaml with the user's real citation export path, as a targeted
    text replace rather than a full YAML round-trip — re-dumping the whole
    file would silently drop its hand-written comments. A blank
    `export_path` leaves the starter default (`reference/library.json`)
    untouched."""
    if not export_path:
        return
    for name in _CITATION_EXPORT_CATEGORIES:
        schema_path = path / "categories" / f"{name}.yaml"
        content = schema_path.read_text(encoding="utf-8")
        content = re.sub(r"(?m)^(\s*)json:.*$", rf"\1json: {export_path}", content, count=1)
        schema_path.write_text(content, encoding="utf-8")


def _write_identity_yaml(path: Path, answers: InitAnswers) -> None:
    variant: dict[str, str] = {}
    for key, value in [
        ("title_en", answers.title_en),
        ("title_fr", answers.title_fr),
        ("email", answers.email),
        ("phone", answers.phone),
        ("homepage", answers.homepage),
    ]:
        if value:
            variant[key] = value

    _write_yaml(path / "identity.yaml", {
        "name": {"first": answers.first_name, "last": answers.last_name},
        "variants": {answers.variant_name: variant},
    })


def _section_order_by(schema: CategorySchema) -> str | None:
    date_field = schema.default_date_field()
    if date_field:
        return f"{date_field} desc"
    # These categories keep their dates in the citation export, not a column.
    return "zotero_date desc" if schema.handler == "publications" else None


def _build_sections(path: Path) -> list[dict]:
    views = load_views(path / "views.yaml")
    schemas = load_all_schemas(path / "categories")

    sections = []
    for view_name, view in views.items():
        section: dict = {"id": view_name, "source": view_name}
        schema = schemas.get(view.source)
        if schema is not None:
            order_by = _section_order_by(schema)
            if order_by:
                section["order_by"] = order_by
        sections.append(section)
    return sections


def _write_profiles(path: Path, answers: InitAnswers) -> None:
    profiles_dir = path / "profiles"
    profiles_dir.mkdir(parents=True, exist_ok=True)
    sections = _build_sections(path)

    if len(answers.languages) == 1:
        language = answers.languages[0]
        profile = {
            "meta": {
                "name": answers.variant_name,
                "language": language,
                "format": "pdf",
                "theme": "sb2nov",
                "identity_variant": answers.variant_name,
            },
            "sections": sections,
        }
        _write_yaml(profiles_dir / f"{answers.variant_name}-{language}.yaml", profile)
        return

    base_name = f"_{answers.variant_name}"
    base = {
        "meta": {
            "name": answers.variant_name,
            "format": "pdf",
            "theme": "sb2nov",
            "identity_variant": answers.variant_name,
        },
        "sections": sections,
    }
    _write_yaml(profiles_dir / f"{base_name}.yaml", base)
    for language in answers.languages:
        child = {"extends": base_name, "meta": {"language": language}}
        _write_yaml(profiles_dir / f"{answers.variant_name}-{language}.yaml", child)


GITIGNORE = """\
# Build output
build/

# Editor/office lock, backup and OS files
.~lock.*#
~$*
*~
.*.swp
.DS_Store
Thumbs.db
"""


def _write_gitignore(path: Path) -> None:
    (path / ".gitignore").write_text(GITIGNORE, encoding="utf-8")


def _git_init_and_commit(path: Path) -> None:
    try:
        subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
        subprocess.run(["git", "add", "-A"], cwd=path, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-m", "Initialized parco data repo"],
            cwd=path, check=True, capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        raise GitInitFailed(f"git init failed: {stderr}") from exc


def scaffold_repo(path: Path, answers: InitAnswers) -> None:
    """Scaffolds a brand-new parco data repo at `path` and commits it.
    Raises RepoAlreadyExists (writing nothing) if `path/parco.yaml`
    already exists, ScaffoldInsideSourceRepo (writing nothing) if `path`
    is inside the parcours source checkout itself, GitIdentityMissing
    (writing nothing) if git can't resolve an author identity, or
    GitInitFailed if the final git init/commit fails for some other
    reason."""
    path = Path(path)
    if (path / "parco.yaml").is_file():
        raise RepoAlreadyExists(f"A parco data repo already exists at {path}")

    check_not_inside_source_repo(path)
    check_git_identity_configured()

    path.mkdir(parents=True, exist_ok=True)
    starter_dir = _starter_config_dir()

    _write_parco_yaml(path, answers)
    _copy_categories_and_csvs(path, starter_dir)
    _set_citation_export_path(path, answers.citation_export_path)
    shutil.copy2(starter_dir / "vocab.yaml", path / "vocab.yaml")
    shutil.copy2(starter_dir / "translations.csv", translations_csv_path(path))
    shutil.copy2(starter_dir / "views.yaml", path / "views.yaml")
    _write_identity_yaml(path, answers)
    _write_profiles(path, answers)
    _write_gitignore(path)
    (path / SYNC_FILENAME).write_text(STARTER_SYNC_YAML, encoding="utf-8")
    if answers.remote_url:
        add_remote_to_config(path, Remote("origin", answers.remote_url))
    _git_init_and_commit(path)
