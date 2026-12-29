"""Pushes the data repo to the git remotes declared in `sync.yaml` (see
SPECS.md, "Sync / remotes"). Core layer: no prompting/printing — the CLI
asks before a remote's URL is changed. Never forces a push, and never
removes a remote."""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

SYNC_FILENAME = "sync.yaml"

STARTER_SYNC_YAML = """\
# Where `parco sync` pushes this repo: one entry per git remote, e.g.
#
# remotes:
#   - {name: origin, url: git@github.com:<you>/parcours-data.git}
#   - {name: drive,  url: /media/<drive>/parcours-data.git}
#
# This repo holds personal data: only use private remotes.
remotes: []
"""

_REMOTE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class SyncConfigError(Exception):
    """Raised when `sync.yaml` is invalid, or names no usable remote."""


class SyncError(Exception):
    """Raised when git can't do what sync needs, before any push."""


@dataclass
class Remote:
    name: str
    url: str


@dataclass
class PushResult:
    remote: str
    ok: bool
    up_to_date: bool = False
    rejected: bool = False  # the remote has commits we don't
    message: str = ""


def load_remotes(data_dir: Path) -> list[Remote]:
    """The remotes in `sync.yaml`; [] if the file is missing. Unknown keys
    are ignored, leaving room for later options."""
    path = data_dir / SYNC_FILENAME
    if not path.is_file():
        return []
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SyncConfigError(f"{SYNC_FILENAME}: {exc}") from exc
    entries = config.get("remotes") if isinstance(config, dict) else config
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise SyncConfigError(f"{SYNC_FILENAME}: 'remotes' must be a list of {{name, url}} entries")

    remotes: list[Remote] = []
    for entry in entries:
        name = entry.get("name") if isinstance(entry, dict) else None
        url = entry.get("url") if isinstance(entry, dict) else None
        if not isinstance(name, str) or not isinstance(url, str) or not url.strip():
            raise SyncConfigError(f"{SYNC_FILENAME}: each remote needs a 'name' and a 'url' (got {entry!r})")
        if not _REMOTE_NAME.fullmatch(name):
            raise SyncConfigError(f"{SYNC_FILENAME}: invalid remote name '{name}'")
        if any(remote.name == name for remote in remotes):
            raise SyncConfigError(f"{SYNC_FILENAME}: remote '{name}' is listed twice")
        url = url.strip()
        # git itself doesn't expand `~` in a remote's path.
        remotes.append(Remote(name, str(Path(url).expanduser()) if url.startswith("~") else url))
    return remotes


def add_remote_to_config(data_dir: Path, remote: Remote) -> None:
    """Adds a remote to `sync.yaml` (created if missing). Edits the text in
    place, since re-dumping the YAML would drop the user's comments."""
    path = data_dir / SYNC_FILENAME
    existing = load_remotes(data_dir)
    for other in existing:
        if other.name == remote.name:
            raise SyncConfigError(f"{SYNC_FILENAME} already has a remote named '{remote.name}' ({other.url}).")
    if not _REMOTE_NAME.fullmatch(remote.name):
        raise SyncConfigError(f"Invalid remote name '{remote.name}'")
    if not remote.url.strip():
        raise SyncConfigError("The remote's URL is empty")

    original = path.read_text(encoding="utf-8") if path.is_file() else STARTER_SYNC_YAML
    text = _insert_remote(original, remote)
    path.write_text(text, encoding="utf-8")
    try:
        written = load_remotes(data_dir)
    except SyncConfigError:
        written = []
    if [r.name for r in written] != [r.name for r in existing] + [remote.name]:
        path.write_text(original, encoding="utf-8")
        raise SyncConfigError(f"Couldn't add '{remote.name}' to {SYNC_FILENAME}: add it by hand.")


def _insert_remote(text: str, remote: Remote) -> str:
    entry = yaml.safe_dump(
        {"name": remote.name, "url": remote.url.strip()},
        default_flow_style=True, sort_keys=False, allow_unicode=True, width=float("inf"),
    ).strip()

    root = yaml.compose(text, Loader=yaml.SafeLoader)
    pairs = root.value if isinstance(root, yaml.MappingNode) else []
    node = next((value for key, value in pairs if key.value == "remotes"), None)
    if node is None:
        return f"{text.rstrip()}\nremotes:\n  - {entry}\n".lstrip()
    if not isinstance(node, yaml.SequenceNode) or not node.value:
        # `remotes: []` or a bare `remotes:`
        return f"{text[:node.start_mark.index].rstrip()}\n  - {entry}{text[node.end_mark.index:] or chr(10)}"

    # A block-style node's own end includes the blank lines and comments
    # that follow it, so look for the end of its last value instead.
    last = node.value[-1]
    while isinstance(last, yaml.MappingNode) and not last.flow_style:
        last = last.value[-1][1]
    end = last.end_mark.index
    if node.flow_style:
        return f"{text[:end]}, {entry}{text[end:]}"
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    indent = " " * node.start_mark.column
    return f"{text[:line_end]}\n{indent}- {entry}{text[line_end:] or chr(10)}"


def select_remotes(remotes: list[Remote], name: str | None) -> list[Remote]:
    """All remotes, or just the one called `name`."""
    if not remotes:
        raise SyncConfigError(f"No remotes configured in {SYNC_FILENAME}.")
    if name is None:
        return remotes
    selected = [remote for remote in remotes if remote.name == name]
    if not selected:
        raise SyncConfigError(
            f"No remote named '{name}' in {SYNC_FILENAME} (configured: {', '.join(r.name for r in remotes)})."
        )
    return selected


def _git(data_dir: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    # LC_ALL=C keeps git's messages in English, so they can be recognized.
    return subprocess.run(
        ["git", *args], cwd=data_dir, capture_output=True, encoding="utf-8", errors="replace",
        env={**os.environ, "LC_ALL": "C", **(env or {})},
    )


def _git_or_raise(data_dir: Path, *args: str) -> None:
    result = _git(data_dir, *args)
    if result.returncode != 0:
        raise SyncError(f"git {args[0]} failed: {result.stderr.strip()}")


def current_branch(data_dir: Path) -> str:
    if _git(data_dir, "rev-parse", "--git-dir").returncode != 0:
        raise SyncError(f"{data_dir} is not a git repository.")
    result = _git(data_dir, "symbolic-ref", "--quiet", "--short", "HEAD")
    if result.returncode != 0:
        raise SyncError("The data repo isn't on a branch (detached HEAD): check one out before syncing.")
    return result.stdout.strip()


def git_remote_url(data_dir: Path, name: str) -> str | None:
    """The URL git has for this remote, None if git doesn't know it."""
    result = _git(data_dir, "config", "--get", f"remote.{name}.url")
    return result.stdout.strip() if result.returncode == 0 else None


def add_remote(data_dir: Path, remote: Remote) -> None:
    _git_or_raise(data_dir, "remote", "add", "--", remote.name, remote.url)


def set_remote_url(data_dir: Path, remote: Remote) -> None:
    _git_or_raise(data_dir, "remote", "set-url", "--", remote.name, remote.url)


def _unattended_env(data_dir: Path) -> dict[str, str]:
    """Makes git and ssh fail instead of asking for a password."""
    env = {"GIT_TERMINAL_PROMPT": "0"}
    has_own_ssh = "GIT_SSH_COMMAND" in os.environ or _git(data_dir, "config", "--get", "core.sshCommand").stdout
    if not has_own_ssh:
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes"
    return env


def push(data_dir: Path, name: str, branch: str, unattended: bool = False) -> PushResult:
    """Pushes `branch` to one remote. Failures are returned, not raised, so
    one unreachable remote doesn't stop the others."""
    # The first remote pushed to becomes the upstream; later ones, and
    # later syncs, leave that choice alone.
    has_upstream = _git(data_dir, "config", "--get", f"branch.{branch}.remote").returncode == 0
    options = [] if has_upstream else ["--set-upstream"]
    ref = f"refs/heads/{branch}"
    result = _git(
        data_dir, "push", "--porcelain", *options, name, f"{ref}:{ref}",
        env=_unattended_env(data_dir) if unattended else None,
    )
    if result.returncode == 0:
        up_to_date = any(line.startswith("=") for line in result.stdout.splitlines())
        return PushResult(name, ok=True, up_to_date=up_to_date)
    rejected = "(fetch first)" in result.stdout or "(non-fast-forward)" in result.stdout
    return PushResult(name, ok=False, rejected=rejected, message=(result.stderr or result.stdout).strip())
