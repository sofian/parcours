"""Writing an entry along with the names it brings, in a real git repo."""

import pytest

from parcours.core.additions import Addition, NewName, new_name, used_additions
from parcours.core.entries import InvalidKey, add_entry, dirty_files, edit_entry
from parcours.core.glossaries import load_glossaries
from parcours.core.schema import load_all_schemas

from key_fixtures import git

ORGANIZATION = Addition(NewName("organization", "EXL", "labs"), {"name_en": "Example Lab", "name_fr": "Labo Exemple"})
ROLE = Addition(NewName("role", "Juror", None), {"en": "Juror", "fr": "Membre du jury"})
ENTRY = {"venue": "EXL", "partner": "", "role": "Juror", "city": "", "country": ""}
FILES = ("shows", "labs", "translations")


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    (tmp_path / "categories" / "shows.yaml").write_text("""
name: shows
fields:
  - {name: id, generated: true}
  - {name: venue, glossary: organization}
  - {name: partner, glossary: organization}
  - {name: role, glossary: role}
  - {name: city, glossary: city}
  - {name: country, glossary: country}
""", encoding="utf-8")
    (tmp_path / "categories" / "labs.yaml").write_text("""
name: labs
key: given
provides: {glossary: organization, name: name}
fields:
  - {name: id, generated: true}
  - {name: name_en}
  - {name: name_fr}
  - {name: parent, glossary: organization}
""", encoding="utf-8")
    (tmp_path / "entries" / "shows.csv").write_text("id,venue,partner,role,city,country\ns1,OLD,,Curator,,\n", encoding="utf-8")
    (tmp_path / "entries" / "labs.csv").write_text("id,name_en,name_fr,parent\nOLD,Old Lab,Vieux labo,\n", encoding="utf-8")
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\nCurator,role,Curator,Commissaire\n", encoding="utf-8")
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "ada@example.com")
    git(tmp_path, "config", "user.name", "Ada Exemple")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "Start")
    return tmp_path


def _schema(repo, name="shows"):
    return load_all_schemas(repo / "categories")[name]


def _contents(repo):
    return {name: (repo / "entries" / f"{name}.csv").read_bytes() for name in FILES}


def _lines(repo, name):
    return (repo / "entries" / f"{name}.csv").read_text(encoding="utf-8").splitlines()


def test_an_entry_and_its_names_go_in_one_commit(repo):
    add_entry(repo, _schema(repo), ENTRY, key="s2", additions=[ORGANIZATION, ROLE])
    assert _lines(repo, "shows")[-1] == "s2,EXL,,Juror,,"
    assert _lines(repo, "labs")[-1] == "EXL,Example Lab,Labo Exemple,"
    assert _lines(repo, "translations")[-1] == "Juror,role,Juror,Membre du jury"
    assert git(repo, "log", "--format=%s").splitlines() == ["Added shows entry s2", "Start"]
    assert sorted(git(repo, "show", "--name-only", "--format=").split()) == [f"entries/{name}.csv" for name in sorted(FILES)]
    assert git(repo, "status", "--porcelain") == ""


def test_an_edit_can_bring_names_too(repo):
    edit_entry(repo, _schema(repo), "s1", ENTRY, additions=[ORGANIZATION])
    assert _lines(repo, "shows")[-1] == "s1,EXL,,Juror,,"
    assert _lines(repo, "labs")[-1].startswith("EXL,")
    assert git(repo, "log", "--format=%s").splitlines() == ["Edited shows entry s1", "Start"]


@pytest.mark.parametrize("key, additions", [
    ("S1", [ORGANIZATION, ROLE]),                                                     # the entry's own key is taken
    ("s2", [ROLE, Addition(NewName("organization", "old", "labs"), {"name_en": "x"})]),   # a name's row exists
    ("s2", [ORGANIZATION, Addition(NewName("role", "curator", None), {"en": "x", "fr": "y"})]),
])
def test_a_refusal_writes_nothing_anywhere(repo, key, additions):
    before = _contents(repo)
    values = {**ENTRY, "partner": "old" if additions[0] is ROLE else "", "role": "curator" if additions[1] is not ROLE else "Juror"}
    with pytest.raises(InvalidKey):
        add_entry(repo, _schema(repo), values, key=key, additions=additions)
    assert _contents(repo) == before
    assert git(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("name", FILES)
def test_pending_hand_edits_are_never_committed_along(repo, name):
    path = repo / "entries" / f"{name}.csv"
    path.write_text(path.read_text(encoding="utf-8").replace("Old", "By hand").replace("Comm", "By hand").replace("OLD", "By hand"), encoding="utf-8")
    assert dirty_files(repo, _schema(repo), ENTRY, [ORGANIZATION, ROLE]) == [f"entries/{name}.csv"]

    add_entry(repo, _schema(repo), ENTRY, key="s2", additions=[ORGANIZATION, ROLE])

    assert any("By hand" in line for line in _lines(repo, name))
    assert _lines(repo, "shows")[-1].startswith("s2,") and _lines(repo, "labs")[-1].startswith("EXL,")
    assert git(repo, "log", "--format=%s").splitlines() == ["Start"]
    assert git(repo, "diff", "--cached", "--name-only") == ""   # nor left ready for the next commit


def test_a_commit_leaves_out_what_was_staged_for_another(repo):
    (repo / "notes.txt").write_text("mine", encoding="utf-8")
    git(repo, "add", "notes.txt")
    add_entry(repo, _schema(repo), ENTRY, key="s2")
    assert git(repo, "show", "--name-only", "--format=").split() == ["entries/shows.csv"]


def test_a_name_no_longer_used_is_dropped(repo):
    values = {**ENTRY, "venue": "Elsewhere", "role": "JUROR"}
    assert used_additions(_schema(repo), values, [ORGANIZATION, ROLE]) == [ROLE]
    add_entry(repo, _schema(repo), values, key="s2", additions=[ORGANIZATION, ROLE])
    assert len(_lines(repo, "labs")) == 2 and len(_lines(repo, "translations")) == 3


def test_one_name_in_two_spellings_gets_one_row(repo):
    other = Addition(NewName("organization", "exl", "labs"), {"name_en": "Example", "name_fr": ""})
    add_entry(repo, _schema(repo), {**ENTRY, "partner": "exl"}, key="s2", additions=[ORGANIZATION, other])
    assert _lines(repo, "labs")[2:] == ["exl,Example,,"]


def test_a_row_can_name_another_row_of_its_own_category(repo):
    add_entry(repo, _schema(repo, "labs"), {"name_en": "Sub", "name_fr": "", "parent": "EXL"}, key="SUB", additions=[ORGANIZATION])
    assert [line.split(",")[0] for line in _lines(repo, "labs")] == ["id", "OLD", "SUB", "EXL"]


def test_translations_can_start_from_no_file(repo):
    git(repo, "rm", "-q", "entries/translations.csv")
    git(repo, "commit", "-m", "No translations")
    add_entry(repo, _schema(repo), ENTRY, key="s2", additions=[ROLE])
    assert _lines(repo, "translations") == ["id,category,en,fr", "Juror,role,Juror,Membre du jury"]
    assert git(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("field, value, expected", [
    ("venue", "EXL", NewName("organization", "EXL", "labs")),
    ("venue", " EXL ", NewName("organization", "EXL", "labs")),
    ("role", "Juror", NewName("role", "Juror", None)),
    ("venue", "old", None), ("role", "curator", None), ("venue", "", None),
    ("venue", "a; b", None),          # can't be a key
    ("city", "Exempleville", None), ("country", "Narnia", None),
    ("id", "x", None),
])
def test_new_name(repo, field, value, expected):
    schemas = load_all_schemas(repo / "categories")
    assert new_name(load_glossaries(repo, schemas), schemas["shows"], field, value) == expected
