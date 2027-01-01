import pytest

from parcours.core.schema import load_all_schemas
from parcours.core.suggest import KnownValues, alike, filled_value, matching, similar

TALKS = """
name: talks
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: event_en, suggest: true}
  - {name: event_fr, suggest: true}
  - {name: series, suggest: true, fill_from: event}
  - {name: city, glossary: city}
  - {name: country, fill_from: city}
  - {name: format, vocab: format, glossary: format}
  - {name: speakers, type: person_list}
  - {name: works, titles_in: works}
  - {name: note}
"""
WORKS = """
name: works
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: place, glossary: city}
  - {name: authors, type: person_list}
"""
GRANTS = """
name: grants
fields:
  - {name: id, generated: true}
  - {name: funder, glossary: organization}
lookups:
  - {name: funder_type, table: funders, match: funder, field: type}
"""
FUNDERS = """
name: funders
key: given
provides: {glossary: organization, name: name}
fields:
  - {name: id, generated: true}
  - {name: name_en}
  - {name: name_fr}
  - {name: type}
"""


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    for name, text in {"talks": TALKS, "works": WORKS, "grants": GRANTS, "funders": FUNDERS}.items():
        (tmp_path / "categories" / f"{name}.yaml").write_text(text, encoding="utf-8")
    _csv(tmp_path, "translations", "id,category,en,fr\nOslo,city,Oslo,Oslo\nLyon,city,Lyon,Lyon\nExempleville,city,E,E\n"
                                   "ZZ Council,organization,Z,Z\n")
    return tmp_path


def _csv(repo, name, text):
    (repo / "entries" / f"{name}.csv").write_text(text, encoding="utf-8")


def _known(repo):
    schemas = load_all_schemas(repo / "categories")
    return KnownValues(repo, schemas), schemas


def test_a_glossary_is_shared_by_every_category(repo):
    _csv(repo, "talks", "id,city\na,Lyon\nb,Exempleville\n")
    _csv(repo, "works", "id,place\na,Lyon\n")
    known, schemas = _known(repo)
    assert known.values(schemas["talks"], "city") == ["Lyon", "Exempleville", "Oslo"]   # Oslo: never used yet


def test_provided_names_are_known_values(repo):
    _csv(repo, "grants", "id,funder\na,Fund B\n")
    _csv(repo, "funders", "id,type\nFund A,x\nFund B,x\n")
    known, schemas = _known(repo)
    assert known.values(schemas["grants"], "funder") == ["Fund B", "Fund A"]


def test_countries_come_from_the_shipped_table(repo):
    (repo / "categories" / "trips.yaml").write_text(
        "name: trips\nfields: [{name: id}, {name: country, glossary: country}]\n", encoding="utf-8")
    _csv(repo, "trips", "id,country\na,Norway\n")
    known, schemas = _known(repo)
    countries = known.values(schemas["trips"], "country")
    assert countries[0] == "Norway" and "Germany" in countries and countries.count("Norway") == 1


@pytest.mark.parametrize("first, second, paired", [
    ("Exemple Media Center", "Exemple Media Centre", True),
    ("Perte Exemple", "perte exemple", True),
    ("École Exemple", "Ecole Exemple", True),
    ("Arts, Exemple", "Arts Exemple", True),
    ("ISEA 2020", "ISEA 2021", False),
    ("ISEA2020 Exemple", "ISEA 2021 Exemple", False),
    ("TENT Gallery", "TTC Gallery", False),
    ("Orono", "Toronto", False),
])
def test_alike(first, second, paired):
    assert alike([first, "Something else entirely", second]) == ([(first, second)] if paired else [])


def test_people_come_from_every_category(repo):
    _csv(repo, "talks", 'id,speakers\na,"Sample, Rosa; Modèle, Bruno"\n')
    _csv(repo, "works", 'id,authors\na,"Modèle, Bruno"\n')
    known, schemas = _known(repo)
    assert known.values(schemas["talks"], "speakers") == ["Modèle, Bruno", "Sample, Rosa"]


def test_titles_of_another_category(repo):
    _csv(repo, "works", "id,title_en,title_fr\na,Void,Vide\nb,Absences,\n")
    _csv(repo, "talks", "id,works\na,Absences\n")
    known, schemas = _known(repo)
    assert known.values(schemas["talks"], "works") == ["Absences", "Void", "Vide"]


def test_a_bilingual_pair_shares_its_values(repo):
    _csv(repo, "talks", "id,event_en,event_fr\na,Forum 2026,\nb,Forum 2026,Colloque 2026\n")
    known, schemas = _known(repo)
    assert known.values(schemas["talks"], "event_fr") == ["Forum 2026", "Colloque 2026"]


def test_which_fields_suggest(repo):
    known, schemas = _known(repo)
    talks = schemas["talks"]
    suggesting = [name for name in talks.field_names() if known.suggests(talks, name)]
    assert suggesting == ["event_en", "event_fr", "series", "city", "speakers", "works"]
    assert known.values(talks, "note") == []


def test_missing_files_and_unknown_columns_are_ignored(repo):
    (repo / "entries" / "translations.csv").unlink()
    _csv(repo, "talks", "id,extra\na,x\n")
    known, schemas = _known(repo)
    assert known.values(schemas["talks"], "city") == []
    assert known.values(schemas["talks"], "speakers") == []


@pytest.mark.parametrize("text, values, found", [
    ("ro sam", ["Sample, Rosa"], ["Sample, Rosa"]),
    ("montre", ["Montréal"], ["Montréal"]),
    ("eal", ["Montréal"], []),
    ("  ", ["Montréal"], []),
    ("a", ["A1", "B", "A2", "A3"], ["A1", "A2"]),
])
def test_matching(text, values, found):
    assert matching(text, values, limit=2) == found


@pytest.mark.parametrize("text, known, found", [
    ("Gallery Exemple", ["Autre", "Galerie Exemple"], ["Galerie Exemple"]),
    ("Colloque 2027", ["Colloque 2026"], []),
    ("montreal", ["Montreal"], []),
    ("Montreal", ["Montréal"], ["Montréal"]),
    ("Rosa Sampl", ["Sample, Rosa"], ["Sample, Rosa"]),
    ("Rosa Sample", ["Sample, Rosa"], ["Sample, Rosa"]),
    ("", ["Montréal"], []),
])
def test_similar(text, known, found):
    assert similar(text, known) == found


ROWS = [
    {"id": "a", "city": "Lyon", "country": "France", "event_en": "", "event_fr": "Colloque 2026", "series": "Colloque"},
    {"id": "b", "city": "Lyon", "country": None, "event_en": "Forum", "event_fr": None, "series": ""},
    {"id": "c", "city": "London", "country": "Canada"},
    {"id": "d", "city": "London", "country": "United Kingdom"},
]


@pytest.mark.parametrize("name, entry, value", [
    ("country", {"city": "lyon"}, "France"),
    ("country", {"city": "London"}, None),      # past entries disagree
    ("country", {"city": "Nowhere"}, None),
    ("country", {"city": ""}, None),
    ("country", {"id": "a", "city": "Lyon"}, None),   # only its own row
    ("series", {"event_en": "Colloque 2027"}, "Colloque"),
    ("series", {"event_en": "2027"}, None),
    ("city", {"country": "France"}, None),      # filled from nothing
])
def test_filled_value(repo, name, entry, value):
    schema = load_all_schemas(repo / "categories")["talks"]
    assert filled_value(schema, ROWS, name, entry) == value
