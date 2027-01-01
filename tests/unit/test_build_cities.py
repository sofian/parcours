"""The builder of the shipped city table, on invented lines: never the
network, never the real sources."""

import importlib.util
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parents[2] / "tools" / "build_cities.py"
_spec = importlib.util.spec_from_file_location("build_cities", _SCRIPT)
builder = importlib.util.module_from_spec(_spec)
sys.modules["build_cities"] = builder
_spec.loader.exec_module(builder)

AltName = builder.AltName


def _city_line(id_, name, code="PPL", country="FR", population=10):
    cells = [str(id_), name, name, "", "0", "0", "P", code, country] + [""] * 5 + [str(population)] + [""] * 4
    return "\t".join(cells) + "\n"


def _name_line(id_, city, language, text, preferred="", colloquial="", historic="", until=""):
    return "\t".join([str(id_), str(city), language, text, preferred, "", colloquial, historic, "", until]) + "\n"


def test_districts_and_former_places_are_not_cities():
    lines = [_city_line(i, "X", code) for i, code in enumerate(["PPL", "PPLC", "PPLX", "PPLH", "PPLQ", "PPLW", "PPLCH"])]
    assert set(builder.read_cities(lines)) == {"0", "1"}


def test_names_read_are_current_english_and_french_ones_of_known_cities():
    lines = [
        _name_line(1, 7, "fr", "Villeneuve"),
        _name_line(2, 7, "de", "Neustadt"),
        _name_line(3, 7, "fr", "Villette", colloquial="1"),
        _name_line(4, 7, "fr", "Vieille", historic="1"),
        _name_line(5, 7, "fr", "Ancienne", until="1950"),
        _name_line(6, 8, "fr", "Ailleurs"),
        _name_line(9, 7, "en", "Newtown", preferred="1"),
    ]
    assert builder.read_names(lines, {"7"}) == {
        "7": [AltName(1, "fr", "Villeneuve", False), AltName(9, "en", "Newtown", True)],
    }


@pytest.mark.parametrize("main, names, chosen", [
    # No French name, or the same one: no row.
    ("Newtown", [], None),
    ("Newtown", [AltName(1, "en", "New Town", False)], None),
    ("Newtown", [AltName(1, "fr", "Newtown", False)], None),
    # The main name stands for a missing English one.
    ("Newtown", [AltName(1, "fr", "Villeneuve", False)], ("Newtown", "Villeneuve")),
    # A preferred name wins, then the lowest id.
    ("X", [AltName(1, "fr", "Ancien", False), AltName(2, "fr", "Courant", True), AltName(3, "en", "Current", False)],
     ("Current", "Courant")),
    ("X", [AltName(5, "fr", "Second", False), AltName(2, "fr", "First", False)], ("X", "First")),
    # French may also accept the English name.
    ("Beijing", [AltName(1, "fr", "Pékin", False), AltName(2, "fr", "Beijing", False)], ("Beijing", "Pékin")),
    # The same first name in both: other English ones are variants.
    ("Sydney", [AltName(1, "en", "Sydney", False), AltName(2, "en", "Sydney City", False), AltName(3, "fr", "Sydney", False)],
     None),
])
def test_choose_names(main, names, chosen):
    assert builder.choose_names(main, names) == chosen


def test_only_active_organizations_count():
    def record(status, *places):
        return {"status": status, "locations": [{"geonames_id": place} for place in places]}

    assert builder.count_organizations([record("active", 1, 2), record("active", 1), record("withdrawn", 1)]) == {"1": 2, "2": 1}


def test_capitals_largest_cities_and_cities_with_organizations_are_kept():
    cities = builder.read_cities([
        _city_line(1, "Capital", "PPLC"), _city_line(2, "Largest", population=900),
        _city_line(3, "Academic"), _city_line(4, "Ordinary"), _city_line(5, "Alone", country="BE"),
    ])
    assert builder.select(cities, {"3": 3, "4": 2}, minimum=3) == {"1", "2", "3", "5"}


def test_a_country_is_named_as_in_the_country_table():
    lines = ["# comment\n", "NL\tNLD\t528\tNL\tThe Netherlands\t\n", "FR\tFRA\t250\tFR\tFrance\t\n"]
    assert builder.read_countries(lines, {"Netherlands", "France"}) == {"NL": "Netherlands", "FR": "France"}


def _row(english, french, country="France"):
    return {"city_en": english, "city_fr": french, "country": country}


def test_rows_are_sorted_and_keep_the_largest_of_two_namesakes():
    cities = builder.read_cities([
        _city_line(1, "Zed"), _city_line(2, "Ay", population=5), _city_line(3, "Ay", population=50),
        _city_line(4, "Bee", country="BE"),
    ])
    names = {id_: [AltName(1, "fr", f"Fr{id_}", False)] for id_ in "1234"}
    rows = builder.build_rows(cities, names, set("1234"), {"FR": "France", "BE": "Belgium"})
    assert rows == [_row("Bee", "Fr4", "Belgium"), _row("Ay", "Fr3"), _row("Zed", "Fr1")]


def test_a_city_whose_country_is_not_in_the_table_is_left_out():
    cities = builder.read_cities([_city_line(1, "Town", country="ZZ")])
    assert builder.build_rows(cities, {"1": [AltName(1, "fr", "Ville", False)]}, {"1"}, {"FR": "France"}) == []


def test_corrections_replace_add_and_remove_and_survive_a_rebuild():
    rows = [_row("Ay", "Mauvais"), _row("Bee", "Abeille"), _row("Bee", "Abeille", "Belgium")]
    corrections = [_row("Ay", "Bon"), _row("bee", ""), _row("Cee", "Mer")]
    corrected = [_row("Bee", "Abeille", "Belgium"), _row("Ay", "Bon"), _row("Cee", "Mer")]
    assert builder.apply_corrections(rows, corrections) == corrected
    assert builder.apply_corrections(rows, corrections) == corrected
    assert builder.apply_corrections(corrected, corrections) == corrected
