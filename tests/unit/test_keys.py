from pathlib import Path
import pytest

from parcours.core.keys import (
    KeyConfigError, KeySettings, is_automatic, key_after_edit, key_config_errors, key_problem, key_templates,
    load_key_settings, propose_key, render_key, renames_automatically, row_language,
)
from parcours.core.schema import CategorySchema, FieldSpec

FIELDS = [
    "title_en", "title_fr", "event", "venue", "organization", "detail_en", "detail_fr", "name",
    "course_label", "start_date", "date",
]


def _schema(key="titled", **kwargs):
    fields = [FieldSpec("id", generated=True), *(FieldSpec(name) for name in FIELDS)]
    fields.append(FieldSpec("language", vocab="language", language_of="title"))
    return CategorySchema(name="shows", key=key, fields=fields, **kwargs)


@pytest.mark.parametrize("template, row, language, expected", [
    ("{title:2}-{start_date:year}", {"title_fr": "Table ronde conclusive", "start_date": "2026-03-27"}, "fr",
     "table-ronde-2026"),
    ("{title:2}", {"title_en": "Super-Objects: A More-Than-Human Approach"}, "en", "super-objects"),
    ("{title:2}", {"title_fr": "Points de fusion – recherche"}, "fr", "points-fusion"),
    ("{title:2}", {"title_fr": "Fusion : une recherche"}, "fr", "fusion"),
    ("{title:2}", {"title_fr": "L'été à l'œuvre"}, "fr", "ete-oeuvre"),
    ("{title:2}", {"title_fr": "Au-delà de l’humain"}, "fr", "humain"),
    ("{title:2}", {"title_en": "Trace L"}, "en", "trace-l"),
    ("{title:2}", {"title_en": "Machines That Listen"}, "en", "machines-listen"),
    ("{title:2}", {"title_en": "The Of"}, "en", "the-of"),
    ("{title:2}", {"title_en": "AGENCY·IES meetings"}, "en", "agency-ies"),
    ("{title|event|venue:2}-{event|venue:2}", {"event": "Nuit Blanche", "venue": "Galerie Modèle"}, "en",
     "nuit-blanche-galerie-modele"),
    ("{organization:2}-{detail:2}", {"organization": "Hexagram", "detail_en": "Executive committee, Hexagram"}, "en",
     "hexagram-executive-committee"),
    ("{organization:2}-{detail:3}", {"organization": "Hexagram", "detail_en": "Hexagram committee chair"}, "en",
     "hexagram-committee-chair"),
    ("{name:last}", {"name": "Exemple, Ada"}, "en", "exemple"),
    ("{name:last}", {"name": "Ada Exemple"}, "en", "exemple"),
    ("{course_label}-{start_date:month}", {"course_label": "EDM1000", "start_date": "2024-09-03"}, "en",
     "edm1000-2024-09"),
    ("{start_date:month}", {"start_date": "2024"}, "en", "2024"),
    ("{title:2}-{date:year}", {"title_en": "Absences", "date": ""}, "en", "absences"),
    ("{title:2}-{date:year}", {"title_en": "Absences", "date": None}, "en", "absences"),
    ("{title:2}", {"title_en": "Đà Nẵng"}, "en", "da-nang"),
    ("{title:2}", {"title_en": "Þórður Işık"}, "en", "thordur-isik"),
    ("{title:2}", {"title_en": "Светлый"}, "en", "shows"),
    ("{title:2}-{date:year}", {"title_en": "展", "date": "2024"}, "en", "2024"),
    ("{title|event:2}", {"title_en": "展", "event": "Nuit Blanche"}, "en", "nuit-blanche"),
    ("{title:2}", {"title_en": "Absences", "title_fr": "Vides"}, "fr", "vides"),
])
def test_render_key(template, row, language, expected):
    assert render_key(template, row, _schema(), language) == expected


def test_language_comes_from_the_row_then_settings():
    schema, settings = _schema("{title:2}"), KeySettings(language="en")
    both = {"title_en": "Absences", "title_fr": "Vides"}
    assert row_language(schema, settings, {**both, "language": "fr"}) == "fr"
    assert row_language(schema, settings, {**both, "language": ""}) == "en"
    assert row_language(schema, KeySettings(language="fr"), both) == "fr"
    assert render_key("{title:2}", {"title_fr": "Vides"}, schema, "en") == "vides"


def test_missing_keys_section_uses_defaults():
    for config in ({}, {"keys": None}):
        settings = load_key_settings(config)
        assert (settings.language, settings.rename) == ("en", "auto")
        assert len(settings.templates["titled"]) == 2


def test_own_templates_add_to_the_shipped_ones():
    settings = load_key_settings({"keys": {"templates": {"short": "{title:1}"}}})
    assert settings.templates["short"] == ["{title:1}"]
    assert "titled" in settings.templates


@pytest.mark.parametrize("keys, problem", [
    (3, "keys"),
    ({"rename": "maybe"}, "maybe"),
    ({"language": "de"}, "de"),
    ({"language": ["en"]}, "language"),
    ({"templates": {"titled": 3}}, "titled"),
    ({"templates": {"titled": ["{title}", 3]}}, "titled"),
    ({"templates": {"titled": []}}, "titled"),
    ({"templates": "titled"}, "templates"),
    ({"langage": "fr"}, "langage"),
])
def test_malformed_keys_section_is_a_config_error(keys, problem):
    with pytest.raises(KeyConfigError, match=problem):
        load_key_settings({"keys": keys})


def test_key_templates_mixes_shared_names_and_templates():
    settings = KeySettings(templates={"titled": ["{title:2}", "{title:3}"]})
    assert key_templates(_schema("titled"), settings) == ["{title:2}", "{title:3}"]
    assert key_templates(_schema(["titled", "{event}"]), settings) == ["{title:2}", "{title:3}", "{event}"]
    assert key_templates(_schema("given"), settings) == []
    assert key_templates(_schema(None), settings) == []


@pytest.mark.parametrize("key, rename, problem", [
    ("nope", None, "nope"),
    ("{nope}", None, "nope"),
    ("{title:foo}", None, "foo"),
    ("{title:0}", None, "0"),
    ("{title", None, "{title"),
    (3, None, "3"),
    ([], None, "key"),
    ("titled", "x", "key_rename"),
])
def test_key_config_errors_name_the_problem(key, rename, problem):
    schema = _schema(key, key_rename=rename)
    errors = key_config_errors(schema, KeySettings())
    assert len(errors) == 1 and problem in errors[0]
    if rename is None:
        with pytest.raises(KeyConfigError, match="shows"):
            key_templates(schema, KeySettings())


@pytest.mark.parametrize("key", ["titled", "given", None, "{title:2}-{start_date:year}"])
def test_valid_keys_have_no_config_error(key):
    assert key_config_errors(_schema(key, key_rename="manual"), KeySettings()) == []


ABSENCES = {"title_en": "Absences", "venue": "Avatar", "start_date": "2009"}


def test_propose_tries_each_template_then_letters():
    schema, settings = _schema(), KeySettings()
    taken = set()
    for expected in ("absences-2009", "absences-avatar-2009", "absences-avatar-2009-b", "absences-avatar-2009-c"):
        assert propose_key(schema, settings, ABSENCES, taken) == expected
        taken.add(expected)


def test_taken_ignores_case():
    assert propose_key(_schema(), KeySettings(), ABSENCES, ["Absences-2009", None]) == "absences-avatar-2009"


def test_letters_continue_after_z():
    base = "absences-avatar-2009"
    taken = {"absences-2009", base, *(f"{base}-{letter}" for letter in "bcdefghijklmnopqrstuvwxyz")}
    assert propose_key(_schema(), KeySettings(), ABSENCES, taken) == f"{base}-aa"


def test_automatic_key_follows_a_corrected_title():
    new = {**ABSENCES, "title_en": "Presences"}
    assert is_automatic(_schema(), KeySettings(), ABSENCES, "absences-2009")
    assert key_after_edit(_schema(), KeySettings(), {**ABSENCES, "id": "absences-2009"}, new, []) == "presences-2009"


def test_chosen_key_is_left_alone():
    new = {**ABSENCES, "title_en": "Presences"}
    assert not is_automatic(_schema(), KeySettings(), ABSENCES, "my-show")
    assert key_after_edit(_schema(), KeySettings(), {**ABSENCES, "id": "my-show"}, new, []) == "my-show"


@pytest.mark.parametrize("key", ["absences-avatar-2009", "absences-avatar-2009-b", "absences-avatar-2009-ab"])
def test_suffixed_or_longer_key_survives_an_unrelated_edit(key):
    new = {**ABSENCES, "event": ""}
    assert is_automatic(_schema(), KeySettings(), ABSENCES, key)
    assert key_after_edit(_schema(), KeySettings(), {**ABSENCES, "id": key}, new, []) == key


def test_suffixed_key_follows_a_corrected_title():
    old = {**ABSENCES, "id": "absences-avatar-2009-b"}
    assert key_after_edit(_schema(), KeySettings(), old, {**ABSENCES, "title_en": "Vide"}, []) == "vide-2009"


def test_a_word_is_not_a_letter_suffix():
    """A letter suffix is only ever added to the last template."""
    assert not is_automatic(_schema(), KeySettings(), ABSENCES, "absences-2009-b")
    assert not is_automatic(_schema(), KeySettings(), ABSENCES, "absences-avatar-2009-tour")


def test_manual_and_given_never_follow():
    new = {**ABSENCES, "title_en": "Presences"}
    old = {**ABSENCES, "id": "absences-2009"}
    for schema, settings in (
        (_schema(), KeySettings(rename="manual")),
        (_schema(key_rename="manual"), KeySettings()),
        (_schema("given", key_rename="auto"), KeySettings()),
        (_schema(None), KeySettings()),
    ):
        assert not renames_automatically(schema, settings)
        assert key_after_edit(schema, settings, old, new, []) == "absences-2009"


def test_category_can_turn_renaming_back_on():
    assert renames_automatically(_schema(key_rename="auto"), KeySettings(rename="manual"))


def test_key_problem():
    for key in ("", "  ", "a;b", " a", "a ", "a\nb", "a\rb"):
        assert key_problem(key, []), repr(key)
    assert "Absences" in key_problem("absences", ["Absences"])
    assert key_problem("Pôle IA", ["other", None]) is None


def test_language_of_the_only_title():
    schema, settings = _schema(), KeySettings(language="en")
    assert row_language(schema, settings, {"title_en": " ", "title_fr": "Vides"}) == "fr"
    assert row_language(schema, KeySettings(language="fr"), {"title_en": "Voids"}) == "en"
    assert row_language(schema, settings, {"title_en": "Voids", "title_fr": "Vides"}) == "en"
    assert row_language(schema, settings, {"title_fr": "Vides", "language": "en"}) == "en"
    assert row_language(schema, settings, {}) == "en"
    assert row_language(CategorySchema(name="plain"), settings, {"title_fr": "Vides"}) == "en"


def test_starter_grants_sharing_a_key_get_a_letter():
    from parcours.core.schema import load_all_schemas
    schema = load_all_schemas(Path(__file__).parents[2] / "parcours/starter_config/categories")["grants"]
    row = {"title_en": "Travel grant (Atlantis)", "funder": "Example Fund", "start_date": "2031-09"}
    assert propose_key(schema, KeySettings(), row, {"travel-grant-example-fund-2031"}) == "travel-grant-example-fund-2031-b"
