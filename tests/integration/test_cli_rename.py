from typer.testing import CliRunner

from parcours.cli.main import app

from key_fixtures import git, ids_of, key_repo, last_message
from lookup_fixtures import lookup_repo

runner = CliRunner()

_SHOWS = "x1,Absences,,,Oboro,2009\nvide-2010,Vide,,,Oboro,2010\nx2,Plein,,,Oboro,2011\n"


def _rename(*args, answers=None):
    return runner.invoke(app, ["rename", *args], input=answers)


def test_rename_changes_one_key(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    result = _rename("shows", "x1", "Mon expo")
    assert result.exit_code == 0, result.stdout
    assert "Renamed shows entry x1 to Mon expo." in result.stdout
    assert ids_of(repo, "shows") == ["Mon expo", "vide-2010", "x2"]
    assert last_message(repo) == "Renamed shows entry x1 to Mon expo"


def test_rename_says_when_it_did_not_commit(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    with open(repo / "entries" / "shows.csv", "a", encoding="utf-8", newline="\n") as fh:
        fh.write("pending,En cours,,,Oboro,2012\n")
    result = _rename("shows", "x1", "y")
    assert result.exit_code == 0 and "not committed" in result.stdout
    assert last_message(repo) == "Initial"


def test_rename_refuses_unknown_and_taken_keys(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    unknown = _rename("shows", "vide-201", "y")
    assert unknown.exit_code == 1 and "vide-2010" in unknown.stdout
    taken = _rename("shows", "x1", "X2")
    assert taken.exit_code == 1 and "already used" in taken.stdout
    assert ids_of(repo, "shows") == ["x1", "vide-2010", "x2"]


def test_rename_auto_lists_then_applies_all(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    result = _rename("shows", "--auto", answers="a\n")
    assert result.exit_code == 0, result.stdout
    assert "x1 → absences-2009" in result.stdout and "x2 → plein-2011" in result.stdout
    assert ids_of(repo, "shows") == ["absences-2009", "vide-2010", "plein-2011"]
    assert last_message(repo) == "Renamed 2 shows entries"


def test_rename_auto_one_by_one(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    assert _rename("shows", "--auto", answers="o\nn\ny\n").exit_code == 0
    assert ids_of(repo, "shows") == ["x1", "vide-2010", "plein-2011"]


def test_rename_one_by_one_keeps_a_key_whose_new_one_was_not_freed(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows="Vide-2010,Absences,,,Oboro,2009\nx,Vide,,,Oboro,2010\n")
    result = _rename("shows", "--auto", answers="o\nn\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "Kept x" in result.stdout
    assert ids_of(repo, "shows") == ["Vide-2010", "x"]


def test_rename_auto_quit_changes_nothing(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    assert _rename("shows", "--auto", answers="q\n").exit_code == 0
    assert last_message(repo) == "Initial" and git(repo, "status", "--porcelain") == ""


def test_rename_all_auto_covers_every_category_with_templates(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS, press="Exemple,A\n", tools="abc123,Drill\n")
    assert _rename("--all", "--auto", answers="a\n").exit_code == 0
    assert ids_of(repo, "shows") == ["absences-2009", "vide-2010", "plein-2011"]
    assert ids_of(repo, "press") == ["Exemple"] and ids_of(repo, "tools") == ["abc123"]


def test_rename_auto_with_nothing_to_do(tmp_path, monkeypatch):
    key_repo(tmp_path, monkeypatch, shows="vide-2010,Vide,,,Oboro,2010\n")
    result = _rename("--all", "--auto")
    assert result.exit_code == 0 and "All keys match their templates." in result.stdout


def test_rename_rejects_missing_or_conflicting_arguments(tmp_path, monkeypatch):
    key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    for args in (
        ("shows",), ("shows", "x1"), ("--auto",), ("--all",), ("shows", "--all", "--auto"),
        ("shows", "x1", "y", "--auto"), ("shows", "x1", "y", "--all"), ("nope", "--auto"),
    ):
        assert _rename(*args).exit_code == 2, args


def test_renaming_a_looked_up_entry_warns_about_what_still_refers_to_it(tmp_path, monkeypatch):
    repo = lookup_repo(tmp_path, grants_rows="g1,FRQSC\ng2,FRQSC\n")
    git(repo, "init")
    git(repo, "config", "user.email", "ada@example.com")
    git(repo, "config", "user.name", "Ada Exemple")
    monkeypatch.chdir(repo)
    result = _rename("organizations", "FRQSC", "FRQ")
    assert result.exit_code == 0, result.stdout
    assert "2 grants entries still refer to 'FRQSC'" in result.stdout


def test_renaming_a_looked_up_entry_to_another_case_breaks_nothing(tmp_path, monkeypatch):
    repo = lookup_repo(tmp_path, grants_rows="g1,FRQSC\n")
    git(repo, "init")
    git(repo, "config", "user.email", "ada@example.com")
    git(repo, "config", "user.name", "Ada Exemple")
    monkeypatch.chdir(repo)
    result = _rename("organizations", "FRQSC", "Frqsc")
    assert result.exit_code == 0, result.stdout
    assert "still refer" not in result.stdout


def test_rename_says_when_the_file_is_open_elsewhere(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_SHOWS)
    (repo / "entries" / ".~lock.shows.csv#").write_text("", encoding="utf-8")
    result = _rename("shows", "--auto", answers="a\n")
    assert result.exit_code == 1
    assert "entries/shows.csv is open in another program" in result.stdout
    assert ids_of(repo, "shows") == ["x1", "vide-2010", "x2"]
