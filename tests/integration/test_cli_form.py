"""`parco add` and `parco edit` with the entry form: when it opens, and
what they do with its result. The form itself is in `test_form.py`."""

import subprocess
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from parcours.cli import form, main
from parcours.cli.main import app
from key_fixtures import git, ids_of, key_repo, last_message, rows_of, write_rows

runner = CliRunner()
HEADER = "id,title_en,title_fr,language,venue,date"
VOID = "void-2009,Void,,,Oboro,2009\n"


@pytest.fixture
def terminal(monkeypatch):
    """Both ends are a terminal, though the runner replaces them."""
    monkeypatch.setattr(main, "_on_a_terminal", lambda: True)


def fill_form(monkeypatch, scenario):
    """Replaces the user: `scenario(form)` plays the open form, and its
    return value is what the form gives back."""
    opened = []

    def run(self, *args, **kwargs):
        opened.append(self)
        return scenario(self)
    monkeypatch.setattr(form.EntryForm, "run", run)
    return opened


def saves(key, values):
    def scenario(opened):
        result = form.FormResult(key, {**opened._start, **values})
        assert opened._save(result) is None
        return result
    return scenario


def test_add_opens_the_form(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch)
    opened = fill_form(monkeypatch, saves("vide-2009", {"venue": "Oboro", "date": "2009"}))
    result = runner.invoke(app, ["add", "shows", "--title_fr", "Vide"])
    assert result.exit_code == 0, result.stdout
    assert opened[0]._start["title_fr"] == "Vide"
    assert rows_of(repo, "shows") == ["vide-2009,,Vide,,Oboro,2009"]
    assert last_message(repo) == "Added shows entry vide-2009"
    assert result.stdout.strip() == "Added shows entry vide-2009."


def test_edit_opens_the_form(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch, shows=VOID)
    opened = fill_form(monkeypatch, saves("absences-2009", {"title_en": "Absences"}))
    result = runner.invoke(app, ["edit", "shows", "--search", "void", "--venue", "Elsewhere"], input="1\n")
    assert result.exit_code == 0, result.stdout
    assert (opened[0]._original["id"], opened[0]._start["venue"]) == ("void-2009", "Elsewhere")
    assert rows_of(repo, "shows") == ["absences-2009,Absences,,,Elsewhere,2009"]
    assert "Edited shows entry absences-2009." in result.stdout


def test_a_cancelled_form_writes_nothing(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch, shows=VOID)
    fill_form(monkeypatch, lambda opened: None)
    for args in (["add", "shows"], ["edit", "shows", "--search", "void"]):
        result = runner.invoke(app, args, input="1\n")
        assert result.exit_code == 0
        assert "nothing written" in result.stdout
    assert rows_of(repo, "shows") == [VOID.strip()]


@pytest.mark.parametrize("args, on_a_terminal", [(["--plain"], True), ([], False)])
def test_plain_questions(tmp_path, monkeypatch, args, on_a_terminal):
    repo = key_repo(tmp_path, monkeypatch, shows=VOID)
    monkeypatch.setattr(main, "_on_a_terminal", lambda: on_a_terminal)
    fill_form(monkeypatch, lambda opened: pytest.fail("the form opened"))
    result = runner.invoke(app, ["add", "tools", *args], input="Drill\ny\n")
    assert result.exit_code == 0, result.stdout
    assert len(rows_of(repo, "tools")) == 1
    result = runner.invoke(app, ["edit", "shows", "--search", "void", *args], input="1\n\n\nOboro\n2010\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert rows_of(repo, "shows") == ["void-2010,Void,,,Oboro,2010"]


@pytest.mark.parametrize("stdin, stdout, term, expected", [
    (True, True, "xterm", True), (False, True, "xterm", False), (True, False, "xterm", False),
    (True, True, "dumb", False), (True, True, None, True),
])
def test_what_counts_as_a_terminal(monkeypatch, stdin, stdout, term, expected):
    monkeypatch.setattr(main.sys, "stdin", SimpleNamespace(isatty=lambda: stdin))
    monkeypatch.setattr(main.sys, "stdout", SimpleNamespace(isatty=lambda: stdout))
    monkeypatch.delenv("TERM", raising=False) if term is None else monkeypatch.setenv("TERM", term)
    assert main._on_a_terminal() is expected


# --- The CSV changes while the form is open ---------------------------------

def test_a_row_added_meanwhile_is_kept(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch)

    def scenario(opened):
        write_rows(repo, "shows", HEADER, VOID)
        return saves("vide-2009", {"title_fr": "Vide", "venue": "Oboro", "date": "2009"})(opened)
    fill_form(monkeypatch, scenario)
    assert runner.invoke(app, ["add", "shows"]).exit_code == 0
    assert ids_of(repo, "shows") == ["void-2009", "vide-2009"]


def test_a_key_taken_meanwhile_is_refused(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch)

    def scenario(opened):
        write_rows(repo, "shows", HEADER, VOID)
        with pytest.raises(form.InvalidKey, match="already used"):
            opened._save(form.FormResult("void-2009", dict(opened._start)))
    fill_form(monkeypatch, scenario)
    runner.invoke(app, ["add", "shows"])
    assert rows_of(repo, "shows") == [VOID.strip()]


@pytest.mark.parametrize("rows, message", [
    (VOID.replace("Oboro", "Elsewhere"), "changed"), ("", "No shows entry"),
])
def test_an_entry_changed_or_deleted_meanwhile(tmp_path, monkeypatch, terminal, rows, message):
    repo = key_repo(tmp_path, monkeypatch, shows=VOID)

    def scenario(opened):
        write_rows(repo, "shows", HEADER, rows)
        assert message in opened._save(form.FormResult("void-2009", {**opened._start, "venue": "Mine"}))
    fill_form(monkeypatch, scenario)
    result = runner.invoke(app, ["edit", "shows", "--search", "void"], input="1\n")
    assert "nothing written" in result.stdout, result.stdout
    assert rows_of(repo, "shows") == ([rows.strip()] if rows else [])


def test_a_file_that_cannot_be_written(tmp_path, monkeypatch, terminal):
    key_repo(tmp_path, monkeypatch)

    def refuse(*args, **kwargs):
        raise PermissionError("shows.csv is read-only")
    monkeypatch.setattr(main, "add_entry", refuse)
    fill_form(monkeypatch, lambda opened: "read-only" in opened._save(form.FormResult("a", dict(opened._start))) and None)
    result = runner.invoke(app, ["add", "shows"])
    assert result.exit_code == 0 and "nothing written" in result.stdout


# --- Commits ----------------------------------------------------------------

def test_a_failed_commit_still_says_the_row_is_written(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch)
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    fill_form(monkeypatch, saves("a", {"venue": "Oboro", "date": "2009"}))
    result = runner.invoke(app, ["add", "shows"])
    assert result.exit_code == 1
    assert "Row written, but the commit failed" in result.stdout
    assert ids_of(repo, "shows") == ["a"]


@pytest.mark.parametrize("args, shows", [
    (["add", "shows"], ""), (["edit", "shows", "--search", "void"], VOID),
])
def test_git_busy_elsewhere_still_says_the_row_is_written(tmp_path, monkeypatch, terminal, args, shows):
    repo = key_repo(tmp_path, monkeypatch, shows=shows)
    (repo / ".git" / "index.lock").touch()   # what any git command running meanwhile leaves
    fill_form(monkeypatch, saves("a", {"venue": "Oboro", "date": "2010"}))
    result = runner.invoke(app, args, input="1\n")
    assert result.exit_code == 1
    assert "Row written, but the commit failed" in result.stdout and "index.lock" in result.stdout
    assert ids_of(repo, "shows") == ["a"]


def test_columns_the_schema_does_not_know_are_kept(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch)
    write_rows(repo, "tools", "id,name,shelf", "t1,Drill,A3\nt2,Saw,B1\n")
    git(repo, "commit", "-am", "Shelves")
    fill_form(monkeypatch, saves("t1", {"name": "Big drill"}))
    assert runner.invoke(app, ["edit", "tools", "--search", "drill"], input="1\n").exit_code == 0
    fill_form(monkeypatch, saves("t3", {"name": "Lathe"}))
    assert runner.invoke(app, ["add", "tools"]).exit_code == 0
    assert (repo / "entries" / "tools.csv").read_text(encoding="utf-8") == (
        "id,name,shelf\nt1,Big drill,A3\nt2,Saw,B1\nt3,Lathe,\n"
    )


def test_other_pending_changes_are_not_committed(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch, shows=VOID)
    write_rows(repo, "shows", HEADER, VOID.replace("Oboro", "Elsewhere"))
    fill_form(monkeypatch, saves("a", {"venue": "Oboro", "date": "2010"}))
    result = runner.invoke(app, ["add", "shows"])
    assert "not committed" in result.stdout
    assert last_message(repo) == "Initial"


# --- Setup ------------------------------------------------------------------

def test_the_first_entry_of_a_category(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch)
    (repo / "entries" / "tools.csv").unlink()
    git(repo, "commit", "-am", "Emptied")
    fill_form(monkeypatch, saves(None, {"name": "Drill"}))
    result = runner.invoke(app, ["add", "tools"])
    assert result.exit_code == 0, result.stdout
    [row] = rows_of(repo, "tools")
    assert row.endswith(",Drill")


def test_an_undefined_list_is_reported_before_the_form_opens(tmp_path, monkeypatch, terminal):
    repo = key_repo(tmp_path, monkeypatch)
    (repo / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    fill_form(monkeypatch, lambda opened: pytest.fail("the form opened"))
    result = runner.invoke(app, ["add", "shows"])
    assert result.exit_code == 2
    assert "Config error" in result.stdout and "'language'" in result.stdout


def test_other_commands_do_not_load_the_form(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=VOID)
    code = (
        "import sys; from parcours.cli.main import app\n"
        "try: app(['list', 'shows'])\n"
        "except SystemExit: pass\n"
        "sys.exit('textual' in sys.modules)"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert "void-2009" in done.stdout
