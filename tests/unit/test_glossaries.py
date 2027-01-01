import pytest

from parcours.core.glossaries import load_glossaries
from parcours.core.schema import load_all_schemas

SHOWS = """
name: shows
fields:
  - {name: id, generated: true}
  - {name: venue, glossary: organization}
  - {name: role, glossary: role}
  - {name: city, glossary: city}
  - {name: country, glossary: country}
"""
LABS = """
name: labs
key: given
fields:
  - {name: id, generated: true}
  - {name: name_en}
  - {name: name_fr}
"""
PROVIDES = "provides: {glossary: organization, name: name}\n"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    (tmp_path / "categories" / "shows.yaml").write_text(SHOWS, encoding="utf-8")
    (tmp_path / "categories" / "labs.yaml").write_text(LABS + PROVIDES, encoding="utf-8")
    (tmp_path / "entries" / "labs.csv").write_text(
        "id,name_en,name_fr\n"
        "BOTH,Example Lab,Labo Exemple\n"
        "ONE,,Labo Un\n"
        "NONE,,\n", encoding="utf-8")
    (tmp_path / "entries" / "translations.csv").write_text(
        "id,category,en,fr\n"
        "Juror,role,Juror,Membre du jury\n"
        "Online,city,Online,En ligne\n"
        "Geneva,city,Geneva,Genf\n"
        "Atlantis,country,Atlantis,Atlantide\n"
        "BOTH,organization,Stale,Périmé\n"
        "Half,role,Half,\n", encoding="utf-8")
    return tmp_path


def _load(repo):
    return load_glossaries(repo, load_all_schemas(repo / "categories"))


@pytest.mark.parametrize("glossary, value, country, english, french", [
    ("role", "juror", "", "Juror", "Membre du jury"),
    ("role", "Unheard of", "", "Unheard of", "Unheard of"),
    ("role", "Half", "", "Half", "Half"),
    # A provided glossary: its category's rows, and nothing else.
    ("organization", "BOTH", "", "Example Lab", "Labo Exemple"),
    ("organization", " both ", "", "Example Lab", "Labo Exemple"),
    ("organization", "ONE", "", "Labo Un", "Labo Un"),
    ("organization", "none", "", "NONE", "NONE"),
    ("organization", "Galerie X", "", "Galerie X", "Galerie X"),
    # Cities: exceptions first, then the table, by either name, with its country.
    ("city", "Online", "", "Online", "En ligne"),
    ("city", "Geneva", "Switzerland", "Geneva", "Genf"),
    ("city", "london", "United Kingdom", "London", "Londres"),
    ("city", "Londres", "United Kingdom", "London", "Londres"),
    ("city", "London", "Royaume-Uni", "London", "Londres"),
    ("city", "London", "UK", "London", "Londres"),
    ("city", "London", "Canada", "London", "London"),
    ("city", "London", "", "London", "London"),
    ("country", "Germany", "", "Germany", "Allemagne"),
    ("country", "allemagne", "", "Germany", "Allemagne"),
    ("country", "USA", "", "United States", "États-Unis"),
    ("country", "Atlantis", "", "Atlantis", "Atlantide"),
    ("country", "Narnia", "", "Narnia", "Narnia"),
])
def test_text(repo, glossary, value, country, english, french):
    glossaries = _load(repo)
    assert glossaries.text(glossary, value, "en", country) == english
    assert glossaries.text(glossary, value, "fr", country) == french


@pytest.mark.parametrize("glossary, value, country, known", [
    ("role", "JUROR", "", True), ("role", "Curator", "", False),
    ("organization", "both", "", True), ("organization", "Galerie X", "", False),
    ("city", "Online", "", True), ("city", "London", "United Kingdom", True), ("city", "London", "Canada", False),
    ("country", "usa", "", True), ("country", "Atlantis", "", True), ("country", "Narnia", "", False),
])
def test_is_known(repo, glossary, value, country, known):
    assert _load(repo).is_known(glossary, value, country) is known


def test_which_glossaries_hold_names(repo):
    glossaries = _load(repo)
    assert [glossaries.holds_names(name) for name in ("organization", "Organization", "city", "country")] == [True] * 4
    assert not glossaries.holds_names("role")
    assert glossaries.provider("organization") == "labs"
    assert glossaries.provider("city") is None


def test_an_older_schema_provides_no_names(repo):
    """Before its schema is updated, a data repo still builds."""
    (repo / "categories" / "labs.yaml").write_text(LABS, encoding="utf-8")
    glossaries = _load(repo)
    assert not glossaries.holds_names("organization")
    assert glossaries.text("organization", "BOTH", "fr") == "Périmé"
    assert glossaries.text("organization", "ONE", "fr") == "ONE"


def test_known_values(repo):
    glossaries = _load(repo)
    assert glossaries.known_values("organization") == ["BOTH", "ONE", "NONE"]
    assert glossaries.known_values("role") == ["Juror", "Half"]
    countries = glossaries.known_values("country")
    assert countries[0] == "Atlantis" and "Germany" in countries and "Allemagne" not in countries
    assert glossaries.known_values("city") == ["Online", "Geneva"]


def test_resolve_row_reads_the_country_before_translating_it(repo):
    schemas = load_all_schemas(repo / "categories")
    row = {"id": "a", "venue": "BOTH", "role": "", "city": "London", "country": "United Kingdom"}
    resolved = load_glossaries(repo, schemas).resolve_row(schemas["shows"], row, "fr")
    assert resolved == {"id": "a", "venue": "Labo Exemple", "role": "", "city": "Londres", "country": "Royaume-Uni"}
    assert row["city"] == "London"


def test_translations_are_required(repo):
    (repo / "entries" / "translations.csv").unlink()
    with pytest.raises(FileNotFoundError):
        _load(repo)


def test_a_provider_without_a_file_has_no_names(repo):
    (repo / "entries" / "labs.csv").unlink()
    assert _load(repo).text("organization", "BOTH", "fr") == "BOTH"
