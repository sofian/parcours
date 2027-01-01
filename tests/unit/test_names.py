import pytest
from parcours.core.names import InvalidPersonListError, PersonName, name_options, parse_person_list


def test_parses_a_single_person():
    people = parse_person_list("Audry, Sofian")
    assert people == [PersonName(last="Audry", first="Sofian")]


def test_parses_multiple_people_separated_by_semicolons():
    people = parse_person_list("Gagné, Rosalie D.; Montenegro, Etienne")
    assert people == [
        PersonName(last="Gagné", first="Rosalie D."),
        PersonName(last="Montenegro", first="Etienne"),
    ]


def test_strips_whitespace_around_names_and_semicolons():
    people = parse_person_list("  Audry ,  Sofian  ;  Gagné , Rosalie D. ")
    assert people == [
        PersonName(last="Audry", first="Sofian"),
        PersonName(last="Gagné", first="Rosalie D."),
    ]


def test_an_entry_with_no_comma_is_a_one_name_person():
    # Artists who go by a single name (a stage name, a mononym).
    people = parse_person_list("Doe, Jane; MC Example")
    assert people == [PersonName(last="Doe", first="Jane"), PersonName(last="MC Example", first="")]
    assert [p.display for p in people] == ["Jane Doe", "MC Example"]


def test_strict_parsing_still_rejects_an_entry_with_no_comma():
    # The CCV importer can't tell "Jane Smith" from a one-name artist.
    with pytest.raises(InvalidPersonListError):
        parse_person_list("Jane Smith", single_names=False)


def test_rejects_an_empty_entry_between_semicolons():
    with pytest.raises(InvalidPersonListError):
        parse_person_list("Audry, Sofian; ; Gagné, Rosalie")


def test_rejects_a_blank_last_or_first_name():
    with pytest.raises(InvalidPersonListError):
        parse_person_list(", Sofian")
    with pytest.raises(InvalidPersonListError):
        parse_person_list("Audry, ")


@pytest.mark.parametrize("text, values", [
    ("Rosa Sample", ["Sample, Rosa", "Rosa Sample"]),
    ("Bruno Vert Modèle", ["Modèle, Bruno Vert", "Vert Modèle, Bruno", "Bruno Vert Modèle"]),
    ("Sample,  Rosa", ["Sample, Rosa"]),
    ("Sample,Rosa", ["Sample, Rosa"]),
    ("Björk", ["Björk"]),
    ("  ", []),
])
def test_ways_to_read_a_typed_name(text, values):
    assert [option.value for option in name_options(text)] == values


def test_name_options_tell_the_family_name():
    options = name_options("Rosa  Sample")
    assert [option.family for option in options] == ["Sample", None]   # None: exactly as written


@pytest.mark.parametrize("text", ["Sample; Rosa", "Sample, Rosa, Jr", "Sample,", ", Rosa"])
def test_a_name_that_cannot_be_read(text):
    with pytest.raises(InvalidPersonListError):
        name_options(text)
