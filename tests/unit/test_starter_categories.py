from pathlib import Path

import yaml

from parcours.core.keys import KeySettings, key_config_errors
from parcours.core.schema import Provides, load_category_schema
from parcours.core.translations import load_translations
from parcours.core.vocab import load_vocab

_STARTER_DIR = Path(__file__).parent.parent.parent / "parcours" / "starter_config"
_CATEGORIES_DIR = _STARTER_DIR / "categories"

_EXPECTED_CATEGORIES = {
    "publications", "review", "catalog", "grants", "artworks", "students",
    "teaching", "service", "outreach", "presentations", "press", "education",
    "positions", "recognitions", "exhibitions", "curatorship", "residencies",
    "software", "skills", "events", "organizations",
}


def test_starter_categories_directory_has_exactly_the_21_expected_files():
    names = {p.stem for p in _CATEGORIES_DIR.glob("*.yaml")}
    assert names == _EXPECTED_CATEGORIES


def test_every_starter_category_loads_and_matches_its_filename():
    for path in _CATEGORIES_DIR.glob("*.yaml"):
        schema = load_category_schema(path)
        assert schema.name == path.stem


def test_every_vocab_reference_across_starter_categories_exists_in_starter_vocab():
    vocab = load_vocab(_STARTER_DIR / "vocab.yaml")
    for path in _CATEGORIES_DIR.glob("*.yaml"):
        schema = load_category_schema(path)
        for field in schema.fields:
            if field.vocab:
                assert field.vocab in vocab, (
                    f"{schema.name}.{field.name} references vocab '{field.vocab}', "
                    f"not found in starter vocab.yaml"
                )


def test_starter_vocab_has_the_expected_lists():
    vocab = load_vocab(_STARTER_DIR / "vocab.yaml")
    assert vocab["publication_status"] == ["submitted", "under-review", "accepted", "in-press", "published"]
    assert vocab["degree_type"] == ["bachelors", "bachelors-honours", "masters", "doctorate", "postdoc"]
    assert vocab["degree_status"] == ["completed", "in-progress", "withdrawn", "all-but-degree"]
    assert vocab["skill_category"] == [
        "expertise", "programming", "framework", "platform", "software", "spoken-language", "other",
    ]
    assert vocab["presentation_format"] == [
        "talk", "keynote", "panel", "round-table", "workshop", "poster",
    ]
    assert vocab["selection"] == ["invited", "refereed", "organized"]
    assert vocab["presentation_role"] == ["speaker", "organizer", "moderator", "facilitator"]


def test_degree_type_and_degree_status_are_shared_between_students_and_education():
    students = load_category_schema(_CATEGORIES_DIR / "students.yaml")
    education = load_category_schema(_CATEGORIES_DIR / "education.yaml")
    assert students.get_field("degree_type").vocab == education.get_field("degree_type").vocab
    assert students.get_field("degree_status").vocab == education.get_field("degree_status").vocab


def test_starter_translations_has_a_section_row_for_every_starter_view():
    table = load_translations(_STARTER_DIR / "translations.csv")
    entries = [e for e in table.all() if e.category == "section"]
    assert len(entries) == 21
    assert {e.id for e in entries} == _EXPECTED_CATEGORIES - {"skills", "organizations"} | {"showcases", "performances"}


def test_starter_translations_has_195_pre_populated_country_rows_plus_official_aliases():
    table = load_translations(_STARTER_DIR / "translations.csv")
    entries = [e for e in table.all() if e.category == "country"]
    assert len(entries) == 209
    assert table.lookup("country", "France", "fr") == "France"
    assert table.lookup("country", "Canada", "fr") == "Canada"
    # Official ISO long-form names some data sources (e.g. CCV) use in place
    # of the common short form we key most rows on.
    assert table.lookup("country", "United States of America", "en") == "United States"
    assert table.lookup("country", "South Africa, Republic of", "en") == "South Africa"
    # Common acronyms people actually type.
    assert table.lookup("country", "USA", "fr") == "États-Unis"
    assert table.lookup("country", "UK", "en") == "United Kingdom"
    assert table.lookup("country", "UAE", "en") == "United Arab Emirates"


def test_starter_translations_has_no_missing_translations():
    table = load_translations(_STARTER_DIR / "translations.csv")
    assert table.missing_translations() == []


def test_starter_translations_grants_row_matches_the_agreed_wording():
    table = load_translations(_STARTER_DIR / "translations.csv")
    assert table.lookup("section", "grants", "en") == "Grants"
    assert table.lookup("section", "grants", "fr") == "Subventions"


def test_artwork_status_values_have_en_fr_labels_and_waive_the_date():
    vocab = load_vocab(_STARTER_DIR / "vocab.yaml")
    table = load_translations(_STARTER_DIR / "translations.csv")
    for value in vocab["artwork_status"]:
        assert table.lookup("artwork_status", value, "en")
        assert table.lookup("artwork_status", value, "fr")
    assert table.lookup("artwork_status", "in-progress", "fr") == "en cours"

    date_field = load_category_schema(_CATEGORIES_DIR / "artworks.yaml").get_field("date")
    assert date_field.is_required({"status": "in-progress"}) is False
    assert date_field.is_required({"status": ""}) is True


def test_grants_title_is_optional_and_dates_accept_a_bare_year():
    # Some grants (travel or operating support) have no title of their own,
    # and older ones are only known to the year.
    schema = load_category_schema(_CATEGORIES_DIR / "grants.yaml")
    assert not any("title_en" in group for group in schema.require_one_of)
    by_name = {f.name: f for f in schema.fields}
    assert by_name["start_date"].precision == "year"
    assert by_name["end_date"].precision == "year"


def test_grant_role_has_co_applicant_and_every_value_is_translated():
    # Art grants often have equal co-applicants rather than a PI.
    vocab = load_vocab(_STARTER_DIR / "vocab.yaml")
    table = load_translations(_STARTER_DIR / "translations.csv")
    assert "co-applicant" in vocab["grant_role"]
    for value in vocab["grant_role"]:
        assert table.lookup("grant_role", value, "en")
        assert table.lookup("grant_role", value, "fr")
    assert table.lookup("grant_role", "co-applicant", "fr") == "Cocandidat·e"

    role_field = load_category_schema(_CATEGORIES_DIR / "grants.yaml").get_field("role")
    assert role_field.glossary == "grant_role"


def test_press_is_backed_entirely_by_the_citation_export():
    schema = load_category_schema(_CATEGORIES_DIR / "press.yaml")
    assert schema.handler == "publications"
    assert schema.options["json"] == "reference/library.json"
    assert schema.key == "given"
    assert schema.field_names() == ["id", "weight", "program", "description_en", "description_fr", "comment"]


def test_teaching_dates_are_a_required_month_precision_range():
    schema = load_category_schema(_CATEGORIES_DIR / "teaching.yaml")
    assert "date" not in schema.field_names()
    for name in ("start_date", "end_date"):
        field = schema.get_field(name)
        assert field.type == "date"
        assert field.precision == "month"
        assert field.required


def test_exhibitions_and_residencies_require_an_end_date():
    for category in ("exhibitions", "residencies"):
        assert load_category_schema(_CATEGORIES_DIR / f"{category}.yaml").get_field("end_date").required


def test_artwork_descriptions_are_sentences():
    schema = load_category_schema(_CATEGORIES_DIR / "artworks.yaml")
    assert schema.get_field("description_en").sentence and schema.get_field("description_fr").sentence


def test_every_starter_category_ends_with_an_optional_comment():
    for path in sorted(_CATEGORIES_DIR.glob("*.yaml")):
        schema = load_category_schema(path)
        last = schema.fields[-1]
        assert (last.name, last.type, last.required) == ("comment", "text", False), path.name


def test_exhibitions_have_a_format_defaulting_to_exhibition_and_list_their_artworks():
    schema = load_category_schema(_CATEGORIES_DIR / "exhibitions.yaml")
    fmt = schema.get_field("format")
    assert fmt.vocab == "exhibition_format" and fmt.default == "exhibition" and not fmt.required
    assert schema.get_field("artworks").titles_in == "artworks"
    vocab = yaml.safe_load((_STARTER_DIR / "vocab.yaml").read_text(encoding="utf-8"))
    assert vocab["exhibition_format"] == ["exhibition", "showcase", "performance"]


def test_residency_dates_need_at_least_a_month():
    schema = load_category_schema(_CATEGORIES_DIR / "residencies.yaml")
    assert [schema.get_field(n).precision for n in ("start_date", "end_date")] == ["month", "month"]


def test_artworks_have_an_optional_short_title_and_series():
    schema = load_category_schema(_CATEGORIES_DIR / "artworks.yaml")
    names = schema.field_names()
    assert names.index("language") + 1 == names.index("short_title")
    assert names.index("short_title") + 1 == names.index("series")
    assert not schema.get_field("short_title").required and not schema.get_field("series").required


def test_presentations_have_a_venue_and_record_keynotes_as_a_format():
    schema = load_category_schema(_CATEGORIES_DIR / "presentations.yaml")
    names = schema.field_names()
    assert "keynote" not in names
    assert names.index("series") + 1 == names.index("venue")
    assert schema.get_field("venue").glossary == "organization" and not schema.get_field("venue").required


def test_publications_and_presentations_share_one_selection_field():
    publications = load_category_schema(_CATEGORIES_DIR / "publications.yaml")
    presentations = load_category_schema(_CATEGORIES_DIR / "presentations.yaml")
    for schema in (publications, presentations):
        names = schema.field_names()
        assert "invited" not in names and "refereed" not in names
        assert schema.get_field("selection").vocab == "selection"
        assert not schema.get_field("selection").required


def test_presentations_record_the_role_played():
    schema = load_category_schema(_CATEGORIES_DIR / "presentations.yaml")
    names = schema.field_names()
    assert names.index("selection") + 1 == names.index("role")
    assert schema.get_field("role").vocab == "presentation_role"
    assert not schema.get_field("role").required


def test_presentations_have_a_start_date_and_an_optional_end_date():
    schema = load_category_schema(_CATEGORIES_DIR / "presentations.yaml")
    names = schema.field_names()
    assert "date" not in names
    assert names.index("start_date") + 1 == names.index("end_date")
    assert schema.get_field("start_date").required and schema.get_field("start_date").precision == "year"
    assert not schema.get_field("end_date").required and schema.get_field("end_date").type == "date"
    assert schema.default_date_field() == "start_date"


def test_presentations_view_treats_a_blank_end_date_as_a_single_day():
    views = yaml.safe_load((_STARTER_DIR / "views.yaml").read_text(encoding="utf-8"))
    fields = views["presentations"]["fields"]
    assert fields["start_date"] == "start_date"
    assert fields["end_date"] == "{end_date|start_date}"
    assert "date" not in fields


def test_events_record_organized_events_like_curatorship_records_curated_ones():
    schema = load_category_schema(_CATEGORIES_DIR / "events.yaml")
    assert schema.handler == "generic"
    assert schema.get_field("organization").glossary == "organization"
    assert schema.get_field("role").glossary == "role"
    assert schema.get_field("selection").vocab == "selection"
    assert schema.get_field("format").vocab == "event_format"
    assert schema.get_field("co_organizers").type == "person_list"
    assert schema.get_field("start_date").required and not schema.get_field("end_date").required
    assert schema.default_date_field() == "start_date"
    assert ["title_en", "title_fr"] in schema.require_one_of


def test_events_have_a_section_title_in_both_languages():
    table = load_translations(_STARTER_DIR / "translations.csv")
    assert table.lookup("section", "events", "en") == "Events Organized"
    assert table.lookup("section", "events", "fr") == "Événements organisés"


def test_presentations_keep_event_session_and_series_apart():
    schema = load_category_schema(_CATEGORIES_DIR / "presentations.yaml")
    names = schema.field_names()
    for name in ("event_en", "event_fr", "session_en", "session_fr", "series"):
        assert name in names
    assert names.index("event_fr") < names.index("session_en") < names.index("series")


def test_events_record_the_series_they_belong_to():
    schema = load_category_schema(_CATEGORIES_DIR / "events.yaml")
    assert schema.get_field("series") is not None


def test_presentations_view_shows_the_session_after_the_event():
    views = yaml.safe_load((_STARTER_DIR / "views.yaml").read_text(encoding="utf-8"))
    assert views["presentations"]["fields"]["summary"] == "{event}[[, {session}]]"


def test_every_starter_category_declares_valid_list_fields():
    from parcours.core.listing import list_columns

    for path in sorted(_CATEGORIES_DIR.glob("*.yaml")):
        schema = load_category_schema(path)
        # review and catalog hold only a citekey, which is always listed.
        assert schema.list_fields or schema.name in ("review", "catalog"), f"{schema.name} has no list_fields"
        list_columns(schema)  # raises UnknownListField on a bad name


def test_organizations_are_keyed_and_typed():
    schema = load_category_schema(_CATEGORIES_DIR / "organizations.yaml")
    assert schema.field_names() == ["id", "weight", "name_en", "name_fr", "type", "city", "country", "url", "comment"]
    assert schema.key == "given"
    assert schema.get_field("type").vocab == "organization_type"
    assert schema.get_field("city").glossary == "city" and schema.get_field("country").glossary == "country"
    assert schema.list_fields == ["name", "type", "city", "country"]
    vocab = load_vocab(_STARTER_DIR / "vocab.yaml")
    assert vocab["organization_type"] == [
        "university", "research-council", "arts-council", "government",
        "foundation", "cultural-organization", "company", "other",
    ]


def test_starter_grants_declare_no_lookup():
    assert load_category_schema(_CATEGORIES_DIR / "grants.yaml").lookups == []


def test_every_starter_category_declares_its_key():
    given = set()
    for path in _CATEGORIES_DIR.glob("*.yaml"):
        schema = load_category_schema(path)
        assert schema.key is not None, schema.name
        assert key_config_errors(schema, KeySettings()) == []
        if schema.key == "given":
            given.add(schema.name)
    assert given == {"publications", "press", "review", "catalog", "organizations"}


def test_language_field_is_where_two_titles_can_differ():
    schemas = [load_category_schema(path) for path in _CATEGORIES_DIR.glob("*.yaml")]
    with_language = {schema.name for schema in schemas if schema.language_field()}
    assert with_language == {"presentations", "exhibitions", "curatorship", "artworks", "events", "grants"}
    for schema in schemas:
        if schema.language_field():
            names = schema.field_names()
            assert names[names.index("title_fr") + 1] == "language"


# --- The entry form -----------------------------------------------------------

_COLLAPSED = {
    "artworks": {"short_title", "series", "collaborators", "url"},
    "education": {"note_en", "note_fr"},
    "events": {"url"},
    "exhibitions": {"format"},
    "grants": {"short_title", "note_en", "note_fr"},
    "organizations": {"city", "country", "url"},
    "outreach": {"url"},
    "presentations": {"session_en", "session_fr", "end_date", "url"},
    "press": {"program", "description_en", "description_fr"},
    "publications": {"featured", "note_en", "note_fr"},
    "recognitions": {"description_en", "description_fr"},
    "skills": {"level"},
    "software": {"url"},
}


def _starter_schemas():
    return [load_category_schema(path) for path in sorted(_CATEGORIES_DIR.glob("*.yaml"))]


def test_every_starter_field_has_a_help_text():
    missing = [f"{schema.name}.{spec.name}" for schema in _starter_schemas()
               for spec in schema.fields if spec.name not in ("id", "weight") and not (spec.help or "").strip()]
    assert missing == []


def test_a_typed_key_has_a_help_text():
    assert [schema.name for schema in _starter_schemas() if schema.key == "given" and not schema.get_field("id").help] == []


def test_the_rarely_filled_fields_are_collapsed():
    for schema in _starter_schemas():
        collapsed = {spec.name for spec in schema.fields if spec.collapsed}
        assert collapsed == _COLLAPSED.get(schema.name, set()) | {"weight", "comment"}, schema.name


def test_recurring_free_text_is_suggested():
    suggested = {(schema.name, spec.name) for schema in _starter_schemas() for spec in schema.fields if spec.suggest}
    assert suggested == {
        ("artworks", "series"), ("education", "degree_name_en"), ("education", "degree_name_fr"),
        ("education", "specialization_en"), ("education", "specialization_fr"),
        ("events", "event_en"), ("events", "event_fr"), ("events", "series"),
        ("presentations", "event_en"), ("presentations", "event_fr"),
        ("presentations", "session_en"), ("presentations", "session_fr"), ("presentations", "series"),
        ("press", "program"), ("teaching", "course_label"),
    }


def test_the_country_and_the_series_are_filled_from_past_entries():
    filled = {(schema.name, spec.name): spec.fill_from
              for schema in _starter_schemas() for spec in schema.fields if spec.fill_from}
    countries = {(schema.name, "country"): "city" for schema in _starter_schemas() if schema.get_field("country")}
    assert filled == {**countries, ("presentations", "series"): "event", ("events", "series"): "title"}


def test_presentations_name_their_moderators():
    schema = load_category_schema(_CATEGORIES_DIR / "presentations.yaml")
    names = schema.field_names()
    assert names.index("moderators") + 1 == names.index("co_presenters")
    assert schema.get_field("moderators").type == "person_list" and not schema.get_field("moderators").required


def test_organizations_provide_their_own_names():
    schema = load_category_schema(_CATEGORIES_DIR / "organizations.yaml")
    assert schema.provides == Provides(glossary="organization", name="name")
    assert schema.field_names()[:4] == ["id", "weight", "name_en", "name_fr"]
