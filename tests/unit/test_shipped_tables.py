"""The country and city tables that come with the tool."""

import csv
from collections import Counter
from importlib.resources import files

import pytest


def _table(name):
    with files("parcours").joinpath("data", name).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


CITIES, COUNTRIES = _table("cities.csv"), _table("countries.csv")


def test_columns():
    assert list(CITIES[0]) == ["city_en", "city_fr", "country"]
    assert list(COUNTRIES[0]) == ["en", "fr", "also"]


def test_no_name_is_blank_or_padded():
    for row in CITIES:
        assert all(value and value == value.strip() for value in row.values()), row
    for row in COUNTRIES:
        assert all(row[name] and row[name] == row[name].strip() for name in ("en", "fr")), row


def test_a_city_is_listed_once_and_only_when_its_names_differ():
    counts = Counter((row["city_en"].casefold(), row["country"]) for row in CITIES)
    assert [pair for pair, count in counts.items() if count > 1] == []
    assert [row for row in CITIES if row["city_en"] == row["city_fr"]] == []


def test_every_city_is_in_a_listed_country():
    assert {row["country"] for row in CITIES} <= {row["en"] for row in COUNTRIES}


def test_a_country_spelling_means_one_country():
    spellings = Counter()
    for row in COUNTRIES:
        names = [row["en"], row["fr"], *filter(None, row["also"].split(";"))]
        spellings.update({name.casefold() for name in names})
    assert [name for name, count in spellings.items() if count > 1] == []


@pytest.mark.parametrize("english, french, country", [
    ("Montreal", "Montréal", "Canada"), ("Quebec City", "Québec", "Canada"), ("London", "Londres", "United Kingdom"),
    ("The Hague", "La Haye", "Netherlands"), ("Warsaw", "Varsovie", "Poland"), ("Siena", "Sienne", "Italy"),
    ("Mantua", "Mantoue", "Italy"), ("Trier", "Trèves", "Germany"), ("Dover", "Douvres", "United Kingdom"),
])
def test_expected_cities(english, french, country):
    assert [row["city_fr"] for row in CITIES if row["city_en"] == english] == [french]
    assert {"city_en": english, "city_fr": french, "country": country} in CITIES


@pytest.mark.parametrize("city", ["Regina", "San Jose", "Weil am Rhein", "New York City", "Sydney", "Oświęcim"])
def test_cities_with_one_name_are_not_listed(city):
    assert not [row for row in CITIES if city in (row["city_en"], row["city_fr"])]


@pytest.mark.parametrize("spelling, country", [
    # Official long forms some sources use (e.g. CCV), then usual acronyms.
    ("United States of America", "United States"), ("South Africa, Republic of", "South Africa"),
    ("USA", "United States"), ("UK", "United Kingdom"), ("UAE", "United Arab Emirates"),
])
def test_other_spellings_of_a_country(spelling, country):
    assert [row["en"] for row in COUNTRIES if spelling in row["also"].split(";")] == [country]
