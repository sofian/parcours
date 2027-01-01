import pytest

from parcours.core.schema import CategorySchema, FieldSpec, Lookup, Provides, SchemaError, load_category_schema, load_all_schemas


def _write(path, text):
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_fields_dedup_and_require_one_of(tmp_path):
    schema_file = _write(tmp_path / "widgets.yaml", """
name: widgets
handler: generic
options:
  some_option: value
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: status, required: true, vocab: widget_status}
  - {name: start_date, type: date, precision: month, required: true}
  - {name: location, glossary: location}
require_one_of:
  - [title_en, title_fr]
dedup:
  - when: [{exact: id}]
    as: duplicate
""")
    schema = load_category_schema(schema_file)

    assert schema.name == "widgets"
    assert schema.handler == "generic"
    assert schema.options == {"some_option": "value"}
    assert schema.field_names() == ["id", "title_en", "title_fr", "status", "start_date", "location"]
    assert schema.require_one_of == [["title_en", "title_fr"]]

    status_field = schema.get_field("status")
    assert status_field.required is True
    assert status_field.vocab == "widget_status"

    date_field = schema.get_field("start_date")
    assert date_field.type == "date"
    assert date_field.precision == "month"

    location_field = schema.get_field("location")
    assert location_field.glossary == "location"

    assert schema.get_field("nonexistent") is None

    assert len(schema.dedup) == 1
    assert schema.dedup[0].conditions == [{"exact": "id"}]
    assert schema.dedup[0].outcome == "duplicate"


def test_handler_defaults_to_generic(tmp_path):
    schema_file = _write(tmp_path / "minimal.yaml", """
name: minimal
fields:
  - {name: id, generated: true}
""")
    schema = load_category_schema(schema_file)
    assert schema.handler == "generic"
    assert schema.options == {}
    assert schema.dedup == []
    assert schema.require_one_of == []


def test_load_all_schemas_keys_by_category_name(tmp_path):
    categories_dir = tmp_path / "categories"
    categories_dir.mkdir()
    _write(categories_dir / "widgets.yaml", "name: widgets\nfields: [{name: id, generated: true}]\n")
    _write(categories_dir / "gadgets.yaml", "name: gadgets\nfields: [{name: id, generated: true}]\n")

    schemas = load_all_schemas(categories_dir)

    assert set(schemas.keys()) == {"widgets", "gadgets"}
    assert schemas["widgets"].name == "widgets"


def test_default_date_field_prefers_start_date_over_date():
    schema = CategorySchema(
        name="grants",
        fields=[FieldSpec(name="start_date", type="date"), FieldSpec(name="date", type="date")],
    )
    assert schema.default_date_field() == "start_date"


def test_default_date_field_falls_back_to_plain_date():
    schema = CategorySchema(name="artworks", fields=[FieldSpec(name="date", type="date")])
    assert schema.default_date_field() == "date"


def test_default_date_field_none_when_neither_present():
    schema = CategorySchema(name="publications", fields=[FieldSpec(name="citekey")])
    assert schema.default_date_field() is None


def test_loads_required_unless(tmp_path):
    schema_file = _write(tmp_path / "works.yaml", """
name: works
fields:
  - {name: id, generated: true}
  - {name: status, vocab: work_status}
  - {name: date, type: date, required: true, required_unless: {status: in-progress}}
""")
    date_field = load_category_schema(schema_file).get_field("date")
    assert date_field.required_unless == {"status": "in-progress"}
    assert date_field.is_required({"status": "in-progress"}) is False
    assert date_field.is_required({"status": "completed"}) is True
    assert date_field.is_required({}) is True


def test_required_unless_matches_case_insensitively():
    from parcours.core.schema import FieldSpec
    country = FieldSpec(name="country", required=True, required_unless={"city": "Online"})
    assert country.is_required({"city": "online"}) is False
    assert country.is_required({"city": "Paris"}) is True


def test_loads_skip_when(tmp_path):
    schema_file = _write(tmp_path / "jobs.yaml", """
name: jobs
fields:
  - {name: id, generated: true}
  - {name: type, vocab: job_type}
  - {name: status, vocab: job_status, skip_when: {type: affiliation}}
""")
    status_field = load_category_schema(schema_file).get_field("status")
    assert status_field.skip_when == {"type": "affiliation"}
    assert status_field.is_skipped({"type": "affiliation"}) is True
    assert status_field.is_skipped({"type": "academic"}) is False
    assert status_field.is_skipped({}) is False


def test_skip_when_matches_case_insensitively():
    from parcours.core.schema import FieldSpec
    status = FieldSpec(name="status", skip_when={"type": "affiliation"})
    assert status.is_skipped({"type": "Affiliation"}) is True


def test_field_without_skip_when_is_never_skipped():
    from parcours.core.schema import FieldSpec
    assert FieldSpec(name="status").is_skipped({"type": "affiliation"}) is False


def test_loads_list_fields(tmp_path):
    schema_file = _write(tmp_path / "widgets.yaml", """
name: widgets
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: status}
list_fields: [title, status]
""")
    assert load_category_schema(schema_file).list_fields == ["title", "status"]


def test_list_fields_defaults_to_empty(tmp_path):
    schema_file = _write(tmp_path / "widgets.yaml", """
name: widgets
fields:
  - {name: id, generated: true}
""")
    assert load_category_schema(schema_file).list_fields == []


def test_bilingual_bases(tmp_path):
    schema_file = _write(tmp_path / "widgets.yaml", """
name: widgets
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: note_en}
  - {name: status}
""")
    assert load_category_schema(schema_file).bilingual_bases() == {"title", "note"}


def test_plain_field_colliding_with_bilingual_pair_is_rejected(tmp_path):
    schema_file = _write(tmp_path / "widgets.yaml", """
name: widgets
fields:
  - {name: id, generated: true}
  - {name: title}
  - {name: title_en}
  - {name: title_fr}
""")
    with pytest.raises(SchemaError, match="title"):
        load_category_schema(schema_file)


def _write_grants_schema(tmp_path, lookups):
    path = tmp_path / "grants.yaml"
    path.write_text("name: grants\nfields:\n  - {name: id}\n  - {name: funder}\nlookups:\n" + lookups, encoding="utf-8")
    return path


def test_schema_reads_lookups(tmp_path):
    path = _write_grants_schema(tmp_path, "  - {name: funder_type, table: organizations, match: funder, field: type}\n")
    schema = load_category_schema(path)
    assert schema.lookups == [Lookup("funder_type", "organizations", "funder", "type")]


def test_schema_without_lookups_has_none(tmp_path):
    path = tmp_path / "grants.yaml"
    path.write_text("name: grants\nfields:\n  - {name: id}\n", encoding="utf-8")
    assert load_category_schema(path).lookups == []


def test_schema_rejects_a_lookup_named_like_a_field(tmp_path):
    path = _write_grants_schema(tmp_path, "  - {name: funder, table: organizations, match: funder, field: type}\n")
    with pytest.raises(SchemaError, match="funder"):
        load_category_schema(path)


def test_schema_rejects_a_lookup_matching_an_unknown_field(tmp_path):
    path = _write_grants_schema(tmp_path, "  - {name: funder_type, table: organizations, match: sponsor, field: type}\n")
    with pytest.raises(SchemaError, match="sponsor"):
        load_category_schema(path)


def test_schema_rejects_an_incomplete_lookup(tmp_path):
    path = _write_grants_schema(tmp_path, "  - {name: funder_type, table: organizations, match: funder}\n")
    with pytest.raises(SchemaError, match="funder_type"):
        load_category_schema(path)


def test_schema_rejects_two_lookups_with_the_same_name(tmp_path):
    lookup = "  - {name: funder_type, table: organizations, match: funder, field: type}\n"
    with pytest.raises(SchemaError, match="funder_type"):
        load_category_schema(_write_grants_schema(tmp_path, lookup + lookup))


def test_key_settings_and_language_field_load(tmp_path):
    schema = load_category_schema(_write(tmp_path / "shows.yaml", """
name: shows
key: [titled, "{title:3}"]
key_rename: manual
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: language, vocab: language, language_of: title}
"""))
    assert schema.key == ["titled", "{title:3}"]
    assert schema.key_rename == "manual"
    assert schema.language_field().name == "language"


def test_key_settings_default_to_none(tmp_path):
    schema = load_category_schema(_write(tmp_path / "shows.yaml", "name: shows\nfields: [{name: id}]\n"))
    assert (schema.key, schema.key_rename, schema.language_field()) == (None, None, None)


def test_language_of_unknown_title_is_rejected(tmp_path):
    with pytest.raises(SchemaError, match="name"):
        load_category_schema(_write(tmp_path / "shows.yaml", """
name: shows
fields:
  - {name: title_en}
  - {name: title_fr}
  - {name: language, language_of: name}
"""))


def _form_schema(tmp_path, extra=""):
    return load_category_schema(_write(tmp_path / "talks.yaml", f"""
name: talks
fields:
  - {{name: id, generated: true}}
  - {{name: title_en}}
  - {{name: event_en}}
  - {{name: event_fr}}
  - {{name: series, suggest: true, fill_from: event, help: "The recurring event."}}
  - {{name: city}}
  - {{name: country, fill_from: city}}
  - {{name: url, collapsed: true}}
{extra}
"""))


def test_form_settings_of_a_field(tmp_path):
    schema = _form_schema(tmp_path)
    series, url, city = (schema.get_field(name) for name in ("series", "url", "city"))
    assert (series.help, series.suggest, series.fill_from, series.collapsed) == ("The recurring event.", True, "event", False)
    assert url.collapsed is True
    assert (city.help, city.suggest, city.fill_from, city.collapsed) == (None, False, None, False)


def test_fill_from_an_unknown_field_is_an_error(tmp_path):
    with pytest.raises(SchemaError, match="venue_type.*nowhere"):
        _form_schema(tmp_path, "  - {name: venue_type, fill_from: nowhere}")


def test_source_fields_are_the_field_or_its_bilingual_pair(tmp_path):
    schema = _form_schema(tmp_path)
    assert schema.source_fields("event") == ["event_en", "event_fr"]
    assert schema.source_fields("title") == ["title_en"]
    assert schema.source_fields("city") == ["city"]
    assert schema.source_fields("nowhere") == []


@pytest.mark.parametrize("name, label", [
    ("title_en", "Title (en)"), ("title_fr", "Title (fr)"), ("start_date", "Start date"), ("url", "URL"),
    ("co_presenters", "Co-presenters"), ("id", "Key"),
])
def test_labels(name, label):
    assert CategorySchema(name="talks").label(name) == label


_PROVIDES = """
name: {name}
fields:
  - {{name: id, generated: true}}
  - {{name: name_en}}
  - {{name: name_fr}}
provides: {provides}
"""


def _providing(tmp_path, provides, name="labs"):
    path = tmp_path / f"{name}.yaml"
    path.write_text(_PROVIDES.format(name=name, provides=provides), encoding="utf-8")
    return path


def test_provides_names_a_glossary_and_a_bilingual_field(tmp_path):
    schema = load_category_schema(_providing(tmp_path, "{glossary: lab, name: name}"))
    assert schema.provides == Provides(glossary="lab", name="name")


def test_a_schema_provides_nothing_by_default(tmp_path):
    path = tmp_path / "labs.yaml"
    path.write_text("name: labs\nfields:\n  - {name: id, generated: true}\n", encoding="utf-8")
    assert load_category_schema(path).provides is None


@pytest.mark.parametrize("provides, message", [
    ("{glossary: lab}", "needs name"),
    ("{name: name}", "needs glossary"),
    ("lab", "needs glossary, name"),
    ("{glossary: lab, name: title}", "title_en"),
])
def test_an_unusable_provides_is_refused(tmp_path, provides, message):
    with pytest.raises(SchemaError, match=message):
        load_category_schema(_providing(tmp_path, provides))


def test_two_categories_cannot_provide_the_same_glossary(tmp_path):
    _providing(tmp_path, "{glossary: lab, name: name}", "labs")
    _providing(tmp_path, "{glossary: Lab, name: name}", "studios")
    with pytest.raises(SchemaError, match="labs and studios both provide"):
        load_all_schemas(tmp_path)
