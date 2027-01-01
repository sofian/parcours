"""Names written in several ways: looking them up, giving them one spelling
(`parco lint --fix`), and replacing one (`parco rename`)."""

import pytest
from typer.testing import CliRunner

from parcours.cli.main import app

from key_fixtures import git

runner = CliRunner()

SHOWS = """a,Perte Exemple,Juror,Québec,10
b,perte exemple,juror,Quebec,20
c,perte exemple,juror,Lyon,5
d,Autre Lieu,Curator,Lyon,1
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    for path, text in {
        "parco.yaml": "{}\n", "vocab.yaml": "size: [Big, big]\n",
        "categories/shows.yaml": "name: shows\nkey: given\nfields: [{name: id, generated: true}, {name: venue, glossary: organization}, "
                                 "{name: role, glossary: role}, {name: city, glossary: city}, {name: amount, type: number}]\n",
        "categories/labs.yaml": "name: labs\nkey: given\nprovides: {glossary: organization, name: name}\n"
                                "fields: [{name: id, generated: true}, {name: name_en}, {name: name_fr}]\n",
        "categories/trips.yaml": "name: trips\nkey: given\nfields: [{name: id, generated: true}, {name: host, glossary: organization}, "
                                 "{name: size, vocab: size, glossary: role}]\n",
        "entries/shows.csv": "id,venue,role,city,amount\n" + SHOWS,
        "entries/labs.csv": "id,name_en,name_fr\nPerte Exemple,Example Loss,Centre Perte Exemple\nPE,Loss,\n",
        "entries/trips.csv": "id,host,size\nt,PERTE EXEMPLE,juror\n",
        "entries/translations.csv": "id,category,en,fr\njuror,role,Juror,Membre du jury\nCurator,role,Curator,Commissaire\n",
    }.items():
        (tmp_path / path).write_text(text, encoding="utf-8")
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "ada@example.com")
    git(tmp_path, "config", "user.name", "Ada Exemple")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "Start")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(*args, **kwargs):
    result = runner.invoke(app, list(args), **kwargs)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    return result


def text(repo, name):
    return (repo / "entries" / f"{name}.csv").read_text(encoding="utf-8")


def test_list_and_search_ignore_case_and_accents(repo):
    for args in (["--filter", "venue=PERTE exemple"], ["--search", "perté"]):
        out = run("list", "shows", *args).stdout
        assert all(f"\n{i} " in out for i in "abc") and "\nd " not in out
    assert "Membre du jury" in run("translation", "list", "--search", "JÙROR").stdout


def test_stats_count_every_spelling_together(repo):
    out = run("stats", "shows", "--by", "venue", "--sum", "amount").stdout
    assert "Perte Exemple: 3" in out and "35" in out and "perte exemple" not in out   # its row's spelling
    assert "juror: 3" in run("stats", "shows", "--by", "role").stdout


@pytest.fixture
def terminal(monkeypatch):
    monkeypatch.setattr("parcours.cli.main._can_ask", lambda: True)


def log(repo):
    return git(repo, "log", "--format=%s").splitlines()


def test_fix_asks_once_per_name_and_commits_each_answer(repo, terminal):
    result = run("lint", "--fix", input="1\n\n1\n")
    assert result.stdout.count("Keep which one") == 3
    assert "perte exemple" not in text(repo, "shows") and "t,Perte Exemple" in text(repo, "trips")
    assert git(repo, "status", "--porcelain") == ""
    assert "Unified organization names as Perte Exemple" in log(repo) and len(log(repo)) == 3


def test_fix_can_stop_and_changes_nothing_by_default(repo, terminal):
    assert run("lint", "--fix", input="q\n").stdout.count("Keep which one") == 1
    assert run("lint", "--fix", input="x\n9\n\n\n\n").stdout.count("Type a number") == 2
    assert log(repo) == ["Start"] and git(repo, "status", "--porcelain") == ""


def test_fix_of_one_category_asks_about_its_own_names(repo, terminal):
    result = run("lint", "trips", "--fix", input="\n")
    assert result.stdout.count("Keep which one") == 1 and "organization" in result.stdout


def test_lint_points_to_fix(repo):
    assert "`parco lint --fix`" in run("lint").stdout


def test_unify_is_gone(repo):
    assert runner.invoke(app, ["unify"]).exit_code == 2


def test_rename_offers_to_update_what_uses_the_name(repo, terminal):
    result = run("rename", "labs", "Perte Exemple", "Perte d'Exemple", input="y\n")
    assert result.exit_code == 0 and "3 shows entries and 1 trips entry use 'Perte Exemple'" in result.stdout
    assert text(repo, "shows").count("Perte d'Exemple") == 3 and "t,Perte d'Exemple" in text(repo, "trips")
    assert "Perte d'Exemple,Example Loss,Centre Perte Exemple" in text(repo, "labs")
    assert log(repo) == ["Renamed labs entry Perte Exemple to Perte d'Exemple", "Start"]


def test_rename_can_leave_the_entries(repo, terminal):
    result = run("rename", "labs", "Perte Exemple", "Loss", input="n\n")
    assert "Loss,Example Loss" in text(repo, "labs") and "Loss" not in text(repo, "shows")
    assert "3 shows entries still refer to 'Perte Exemple'" in result.stdout


def test_rename_outside_a_terminal_only_warns(repo):
    result = run("rename", "labs", "Perte Exemple", "Loss")
    assert result.exit_code == 0 and "still refer" in result.stdout and "Loss" not in text(repo, "shows")


def test_rename_to_an_existing_name_offers_to_merge(repo, terminal):
    (repo / "entries" / "shows.csv").write_text("id,venue,role,city,amount\na,PE,,,\n", encoding="utf-8")
    git(repo, "commit", "-qam", "x")
    result = run("rename", "labs", "PE", "perte exemple", input="y\n")
    assert result.exit_code == 0 and "'Perte Exemple' already has its own row" in result.stdout
    assert "a,Perte Exemple" in text(repo, "shows")
    assert text(repo, "labs") == "id,name_en,name_fr\nPerte Exemple,Example Loss,Centre Perte Exemple\n"
    assert log(repo)[0] == "Merged labs entry PE into Perte Exemple"


def test_rename_refuses_to_merge_without_a_yes(repo, terminal):
    assert run("rename", "labs", "PE", "Perte Exemple", input="n\n").exit_code == 1
    assert git(repo, "status", "--porcelain") == ""


def test_rename_to_an_existing_name_is_refused_outside_a_terminal(repo):
    result = run("rename", "labs", "PE", "Perte Exemple")
    assert result.exit_code == 1 and "already used" in result.stdout


@pytest.mark.parametrize("old, new, message", [
    ("Pert Exemple", "x", "Perte Exemple"), ("Perte Exemple", "a; b", "can't be a key"),
])
def test_rename_still_refuses_bad_keys(repo, terminal, old, new, message):
    result = run("rename", "labs", old, new, input="y\n")
    assert result.exit_code == 1 and message in result.stdout
    assert git(repo, "status", "--porcelain") == ""


def test_rename_leaves_hand_edits_uncommitted_and_open_files_alone(repo, terminal):
    lock = repo / "entries" / ".~lock.shows.csv#"
    lock.write_text("", encoding="utf-8")
    assert "open in another program" in run("rename", "labs", "Perte Exemple", "Loss", input="y\n").stdout
    assert "Perte Exemple,Example" in text(repo, "labs")
    lock.unlink()
    with open(repo / "entries" / "shows.csv", "a", encoding="utf-8") as fh:
        fh.write("hand,,,,\n")
    result = run("rename", "labs", "Perte Exemple", "Loss", input="y\n")
    assert "not committed — entries/shows.csv has other pending changes" in result.stdout
    assert "Loss,Example" in text(repo, "labs") and log(repo) == ["Start"]
