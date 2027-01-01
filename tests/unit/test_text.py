import pytest

from parcours.core.data import filter_rows, query_category_rows
from parcours.core.text import fold


@pytest.mark.parametrize("one, other", [
    ("Perte de Signal", "perte de signal"), ("Québec", "QUEBEC"), ("œuvre", "Oeuvre"),
    ("l’école", "L'Ecole"), (" Straße ", "strasse"), ("Que\u0301bec", "Québec"), ("Øre", "ore"),
])
def test_fold_ignores_case_and_accents(one, other):
    assert fold(one) == fold(other)


def test_fold_keeps_the_rest():
    assert fold("a-b") != fold("ab") and fold("2019") != fold("2020") and fold(None) == "" and fold("日本") == "日本"


ROWS = "id,city,status\na,Québec,done\nb,quebec,\nc,Lyon,done\nd,,draft\n"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "trips.csv").write_text(ROWS, encoding="utf-8")
    return tmp_path


def _ids(rows):
    return [row["id"] for row in rows]


def test_filters_ignore_case_and_accents(repo):
    assert _ids(query_category_rows(repo, "trips", filters={"city": ["QUEBEC"]})) == ["a", "b"]
    assert _ids(query_category_rows(repo, "trips", filters={"city": ["nowhere"]})) == []
    assert _ids(query_category_rows(repo, "trips", filters={"status": "Done"}, defaults={"status": "done"})) == ["a", "b", "c"]
    assert _ids(filter_rows([{"id": "a", "type": "Thèse"}, {"id": "b"}], {"type": ["these"]})) == ["a"]
