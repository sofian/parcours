"""`parco sync` end to end, against local bare repositories."""

import subprocess

import pytest
from typer.testing import CliRunner

import parcours.cli.main as cli

runner = CliRunner()


def _git(path, *args):
    return subprocess.run(["git", *args], cwd=path, check=True, capture_output=True, text=True).stdout.strip()


def _bare(path):
    path.mkdir()
    _git(path, "init", "--bare")
    return path


def _configure(repo, **remotes):
    lines = [f"  - {{name: {name}, url: '{url.as_posix()}'}}" for name, url in remotes.items()]
    (repo / "sync.yaml").write_text("remotes:\n" + "\n".join(lines) + "\n", encoding="utf-8")


def _break_lint(repo):
    (repo / "entries" / "widgets.csv").write_text("id,title_en\nabc123,\n", encoding="utf-8")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "data"
    (repo / "categories").mkdir(parents=True)
    (repo / "entries").mkdir()
    (repo / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (repo / "categories" / "widgets.yaml").write_text(
        "name: widgets\nhandler: generic\nfields:\n"
        "  - {name: id, generated: true}\n  - {name: title_en, required: true}\n", encoding="utf-8"
    )
    (repo / "vocab.yaml").write_text("widget_status: [draft]\n", encoding="utf-8")
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text("id,title_en\nabc123,First\n", encoding="utf-8")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "Initial")
    monkeypatch.chdir(repo)
    return repo


def test_sync_commits_adds_remotes_and_pushes_to_all(repo, tmp_path):
    one, two = _bare(tmp_path / "one.git"), _bare(tmp_path / "two.git")
    _configure(repo, one=one, two=two)

    result = runner.invoke(cli.app, ["sync"])

    assert result.exit_code == 0, result.output
    head = _git(repo, "rev-parse", "HEAD")
    assert _git(one, "rev-parse", "main") == _git(two, "rev-parse", "main") == head
    assert _git(repo, "status", "--porcelain") == ""
    assert _git(repo, "config", "branch.main.remote") == "one"

    again = runner.invoke(cli.app, ["sync"])
    assert again.exit_code == 0
    assert "one: already up to date" in again.stdout


def test_sync_one_remote(repo, tmp_path):
    one, two = _bare(tmp_path / "one.git"), _bare(tmp_path / "two.git")
    _configure(repo, one=one, two=two)

    assert runner.invoke(cli.app, ["sync", "--remote", "two"]).exit_code == 0
    assert _git(two, "branch", "--list", "main")
    assert not _git(one, "branch", "--list", "main")


def test_sync_without_remotes_says_how_to_add_one(repo):
    result = runner.invoke(cli.app, ["sync"])
    assert result.exit_code == 2
    assert "No remotes configured" in result.stderr
    assert "parco sync --add" in result.stderr


def test_lint_errors_ask_first_and_no_leaves_everything_alone(repo, tmp_path):
    one = _bare(tmp_path / "one.git")
    _configure(repo, one=one)
    _break_lint(repo)
    head = _git(repo, "rev-parse", "HEAD")

    result = runner.invoke(cli.app, ["sync"], input="n\n")

    assert result.exit_code == 1
    assert "Sync anyway?" in result.output
    assert _git(repo, "rev-parse", "HEAD") == head
    assert not _git(one, "branch", "--list")
    assert runner.invoke(cli.app, ["sync"], input="y\n").exit_code == 0
    assert _git(one, "branch", "--list", "main")


def test_non_interactive_syncs_past_lint_errors_and_logs_them(repo, tmp_path):
    one = _bare(tmp_path / "one.git")
    _configure(repo, one=one)
    _break_lint(repo)

    result = runner.invoke(cli.app, ["sync", "--non-interactive"])

    assert result.exit_code == 0, result.output
    assert "widgets[abc123].title_en" in result.stderr
    assert "widgets[abc123].title_en" in cli._sync_log_path().read_text(encoding="utf-8")
    assert _git(one, "branch", "--list", "main")


def test_url_mismatch_is_confirmed_or_skipped(repo, tmp_path):
    old, new = _bare(tmp_path / "old.git"), _bare(tmp_path / "new.git")
    _git(repo, "remote", "add", "origin", old.as_posix())
    _configure(repo, origin=new)

    for args, answer in ((["sync", "--non-interactive"], None), (["sync"], "n\n")):
        result = runner.invoke(cli.app, args, input=answer)
        assert result.exit_code == 1
        assert _git(repo, "config", "remote.origin.url") == old.as_posix()

    assert runner.invoke(cli.app, ["sync"], input="y\n").exit_code == 0
    assert _git(new, "branch", "--list", "main")
    assert not _git(old, "branch", "--list")


def test_rejected_and_unreachable_remotes_dont_stop_the_others(repo, tmp_path):
    ahead, good = _bare(tmp_path / "ahead.git"), _bare(tmp_path / "good.git")
    _configure(repo, ahead=ahead, missing=tmp_path / "missing.git", good=good)
    _git(repo, "push", ahead.as_posix(), "main")
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "-b", "main", ahead.as_posix(), clone.as_posix())
    _git(clone, "-c", "user.email=a@example.com", "-c", "user.name=A", "commit", "--allow-empty", "-m", "Elsewhere")
    _git(clone, "push", "origin", "main")
    elsewhere = _git(ahead, "rev-parse", "main")

    result = runner.invoke(cli.app, ["sync"])

    assert result.exit_code == 1
    assert "ahead has commits this repo doesn't" in result.stderr
    assert "missing: push failed" in result.stderr
    assert "good: pushed main" in result.stdout
    assert _git(ahead, "rev-parse", "main") == elsewhere


def test_extra_git_remotes_are_left_alone(repo, tmp_path):
    one, extra = _bare(tmp_path / "one.git"), _bare(tmp_path / "extra.git")
    _git(repo, "remote", "add", "extra", extra.as_posix())
    _configure(repo, one=one)

    assert runner.invoke(cli.app, ["sync"]).exit_code == 0
    assert _git(repo, "remote").split() == ["extra", "one"]
    assert not _git(extra, "branch", "--list")


def test_add_writes_the_remote_then_syncs(repo, tmp_path):
    one, two = _bare(tmp_path / "one.git"), _bare(tmp_path / "two.git")

    # A relative path is relative to the current directory.
    first = runner.invoke(cli.app, ["sync", "--add", "../one.git"])
    second = runner.invoke(cli.app, ["sync", "--add", str(two), "--name", "drive"])

    assert (first.exit_code, second.exit_code) == (0, 0), first.output + second.output
    assert _git(repo, "remote").split() == ["drive", "origin"]
    head = _git(repo, "rev-parse", "HEAD")
    assert _git(one, "rev-parse", "main") == _git(two, "rev-parse", "main") == head
    assert "sync.yaml" in _git(repo, "ls-files")


def test_add_refuses_a_name_already_used(repo, tmp_path):
    one, two = _bare(tmp_path / "one.git"), _bare(tmp_path / "two.git")
    _configure(repo, origin=one)
    before = (repo / "sync.yaml").read_text(encoding="utf-8")

    result = runner.invoke(cli.app, ["sync", "--add", str(two)])

    assert result.exit_code == 2
    assert "--name" in result.stderr
    assert (repo / "sync.yaml").read_text(encoding="utf-8") == before
    assert not _git(one, "branch", "--list")


def test_name_without_add_is_refused(repo):
    result = runner.invoke(cli.app, ["sync", "--name", "drive"])
    assert result.exit_code == 2
    assert "--name needs --add" in result.stderr
