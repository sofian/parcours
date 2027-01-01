"""`parco unify`, and looking things up whatever the capitals and accents."""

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


def test_unify_asks_about_each_name_and_commits_each_answer(repo):
    result = run("unify", input="1\n\n1\n")
    assert "Perte Exemple" in result.stdout and "Nothing left" not in result.stdout
    assert "perte exemple" not in text(repo, "shows") and "t,Perte Exemple" in text(repo, "trips")
    assert git(repo, "status", "--porcelain") == ""
    log = git(repo, "log", "--format=%s").splitlines()
    assert "Unified organization names as Perte Exemple" in log and len(log) == 3


def test_unify_can_stop_and_changes_nothing_by_default(repo):
    assert "Perte Exemple" in run("unify", input="q\n").stdout
    run("unify", input="\n\n\n\n")
    assert git(repo, "log", "--format=%s").splitlines() == ["Start"] and git(repo, "status", "--porcelain") == ""


def test_unify_two_given_names_merges_their_rows(repo):
    (repo / "entries" / "shows.csv").write_text("id,venue,role,city,amount\na,PE,,,\n", encoding="utf-8")
    git(repo, "commit", "-qam", "x")
    result = run("unify", "organization", "PE", "Perte Exemple")
    assert result.exit_code == 0 and "1 entry" in result.stdout
    assert "a,Perte Exemple" in text(repo, "shows")
    assert text(repo, "labs") == "id,name_en,name_fr\nPerte Exemple,Example Loss,Centre Perte Exemple\n"


def test_unify_as_a_name_without_a_row_renames_the_row(repo):
    run("unify", "organization", "Perte Exemple", "Perte d'Exemple")
    assert "Perte d'Exemple,Example Loss,Centre Perte Exemple" in text(repo, "labs")
    run("unify", "role", "juror", "Jury member")
    assert "Jury member,role,Juror,Membre du jury" in text(repo, "translations")
    assert "t,PERTE EXEMPLE,juror" in text(repo, "trips")   # a value of vocab.yaml stays


@pytest.mark.parametrize("args, message", [
    (["unify", "venues", "a", "b"], "No glossary 'venues'"),
    (["unify", "organization", "Pert Exemple", "x"], "Perte Exemple"),
    (["unify", "organization", "PE", "a; b"], "can't be a key"),
    (["unify", "organization", "PE"], "both"),
])
def test_unify_refuses(repo, args, message):
    result = run(*args)
    assert result.exit_code == 2 and message in result.stdout
    assert git(repo, "status", "--porcelain") == ""


def test_unify_leaves_hand_edits_uncommitted_and_open_files_alone(repo):
    lock = repo / "entries" / ".~lock.labs.csv#"
    lock.write_text("", encoding="utf-8")
    assert "open in another program" in run("unify", "organization", "PE", "P.E.").stdout
    assert "PE,Loss" in text(repo, "labs")
    lock.unlink()
    with open(repo / "entries" / "labs.csv", "a", encoding="utf-8") as fh:
        fh.write("HAND,,\n")
    assert "not committed" in run("unify", "organization", "PE", "P.E.").stdout
    assert "P.E.,Loss" in text(repo, "labs") and git(repo, "log", "--format=%s").splitlines() == ["Start"]


def test_unify_with_nothing_to_do(repo):
    (repo / "entries" / "shows.csv").write_text("id,venue,role,city,amount\n", encoding="utf-8")
    (repo / "entries" / "trips.csv").write_text("id,host,size\n", encoding="utf-8")
    assert "one spelling" in run("unify").stdout
