import subprocess

import pytest

from parcours.core import sync
from parcours.core.sync import Remote, SyncConfigError, add_remote_to_config, load_remotes, push, select_remotes


def _write(tmp_path, text):
    (tmp_path / "sync.yaml").write_text(text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("text", [None, "", "remotes:\n", sync.STARTER_SYNC_YAML])
def test_no_remotes_configured(tmp_path, text):
    if text is not None:
        _write(tmp_path, text)
    assert load_remotes(tmp_path) == []


def test_load_remotes_ignores_unknown_keys(tmp_path):
    _write(tmp_path, "future: 1\nremotes:\n  - {name: origin, url: 'git@host:me/cv.git', pull: true}\n")
    assert load_remotes(tmp_path) == [Remote("origin", "git@host:me/cv.git")]


def test_load_remotes_expands_home(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.expanduser", lambda self: type(self)("/home/me/cv.git"))
    _write(tmp_path, "remotes:\n  - {name: drive, url: ~/cv.git}\n")
    assert load_remotes(tmp_path)[0].url.replace("\\", "/") == "/home/me/cv.git"


@pytest.mark.parametrize("text", [
    "remotes: origin", "remotes: [origin]", "remotes: [{name: origin}]", "remotes: [{url: x}]",
    "remotes: [{name: --force, url: x}]", "remotes: [{name: a, url: x}, {name: a, url: y}]", "remotes: [",
])
def test_invalid_config_is_a_clear_error(tmp_path, text):
    with pytest.raises(SyncConfigError, match="sync.yaml"):
        load_remotes(_write(tmp_path, text))


def test_select_remotes():
    a, b = Remote("a", "x"), Remote("b", "y")
    assert select_remotes([a, b], None) == [a, b]
    assert select_remotes([a, b], "b") == [b]
    with pytest.raises(SyncConfigError, match="configured: a, b"):
        select_remotes([a, b], "c")
    with pytest.raises(SyncConfigError, match="No remotes"):
        select_remotes([], None)


def _mock_git(monkeypatch, returncode=0, stdout="", stderr=""):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["env"]))
        if command[1] == "push":
            return subprocess.CompletedProcess(command, returncode, stdout, stderr)
        return subprocess.CompletedProcess(command, 1, "", "")

    monkeypatch.setattr(sync.subprocess, "run", run)
    return calls


def test_push_never_forces_and_can_run_unattended(tmp_path, monkeypatch):
    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    calls = _mock_git(monkeypatch, stdout="=\trefs/heads/main:refs/heads/main\t[up to date]\nDone\n")

    result = push(tmp_path, "origin", "main", unattended=True)

    assert result.ok and result.up_to_date
    command, env = calls[-1]
    assert command == [
        "git", "push", "--porcelain", "--set-upstream", "origin", "refs/heads/main:refs/heads/main",
    ]
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert "BatchMode=yes" in env["GIT_SSH_COMMAND"]


def test_push_failure_is_returned_with_gits_message(tmp_path, monkeypatch):
    _mock_git(monkeypatch, returncode=128, stderr="fatal: unreachable\n")
    result = push(tmp_path, "origin", "main")
    assert (result.ok, result.rejected, result.message) == (False, False, "fatal: unreachable")


@pytest.mark.parametrize("text, before", [
    (None, []),
    ("", []),
    ("# only a comment\n", []),
    (sync.STARTER_SYNC_YAML, []),
    ("remotes:  # mine\n", []),
    ("remotes:\nother: 1\n", []),
    ("other: 1\n", []),
    ("remotes:\n  - {name: a, url: x}  # keep\n\n# end\nother: 1\n", ["a"]),
    ("remotes:\n- name: a\n  url: x\n# end\n", ["a"]),
    ("remotes:\n  - {name: a, url: x}", ["a"]),
    ("remotes: [{name: a, url: x}]  # keep\n", ["a"]),
])
def test_add_remote_to_config_keeps_the_rest_of_the_file(tmp_path, text, before):
    if text is not None:
        _write(tmp_path, text)

    add_remote_to_config(tmp_path, Remote("new", "git@host:me/cv.git"))

    remotes = load_remotes(tmp_path)
    assert [r.name for r in remotes] == [*before, "new"]
    assert remotes[-1].url == "git@host:me/cv.git"
    written = (tmp_path / "sync.yaml").read_text(encoding="utf-8")
    for kept in ("# only a comment", "# mine", "# keep", "# end", "other: 1"):
        assert (kept in written) == (kept in (text or ""))


def test_add_remote_to_config_refuses_a_taken_or_invalid_name(tmp_path):
    text = "remotes:\n  - {name: origin, url: x}\n"
    _write(tmp_path, text)
    for remote in (Remote("origin", "y"), Remote("--force", "y"), Remote("b", " ")):
        with pytest.raises(SyncConfigError):
            add_remote_to_config(tmp_path, remote)
    assert (tmp_path / "sync.yaml").read_text(encoding="utf-8") == text
