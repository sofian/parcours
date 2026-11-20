import pytest

from parcours.core.listing import UnknownListField, list_cells, list_columns
from parcours.core.schema import CategorySchema, FieldSpec


def _schema(list_fields=None, require_one_of=None):
    return CategorySchema(
        name="grants",
        fields=[
            FieldSpec(name="id", generated=True),
            FieldSpec(name="weight", type="int"),
            FieldSpec(name="title_en"),
            FieldSpec(name="title_fr"),
            FieldSpec(name="funder", required=True),
            FieldSpec(name="role", required=True),
            FieldSpec(name="start_date", type="date"),
            FieldSpec(name="end_date", type="date"),
        ],
        list_fields=["title", "start_date", "end_date"] if list_fields is None else list_fields,
        require_one_of=require_one_of or [],
    )


def test_default_columns_come_from_list_fields():
    assert list_columns(_schema()) == ["id", "title", "start_date", "end_date"]


def test_falls_back_to_required_and_require_one_of():
    schema = _schema(list_fields=[], require_one_of=[["title_en", "title_fr"]])
    assert list_columns(schema) == ["id", "funder", "role", "title_en", "title_fr"]


def test_requested_replaces_list_fields():
    assert list_columns(_schema(), requested=["end_date"]) == ["id", "end_date"]


def test_requested_all_is_every_schema_field():
    schema = _schema()
    assert list_columns(schema, requested=["all"]) == schema.field_names()


def test_extra_is_appended_once():
    assert list_columns(_schema(), extra=["weight", "title"]) == ["id", "title", "start_date", "end_date", "weight"]


def test_requested_bilingual_base_is_accepted():
    assert list_columns(_schema(), requested=["title"]) == ["id", "title"]


def test_duplicates_and_id_are_collapsed():
    assert list_columns(_schema(), requested=["title", "id", "title"]) == ["id", "title"]


def test_unknown_names_raise_with_all_of_them():
    with pytest.raises(UnknownListField) as exc:
        list_columns(_schema(), requested=["nope", "title", "zip"])
    assert exc.value.names == ["nope", "zip"]


def test_unknown_name_in_list_fields_raises():
    with pytest.raises(UnknownListField):
        list_columns(_schema(list_fields=["title", "bogus"]))


def test_derived_field_is_accepted():
    assert list_columns(_schema(), requested=["amount_cad"], derived=["amount_cad"]) == ["id", "amount_cad"]


def test_cells_resolve_bilingual_with_fallback():
    row = {"id": "a1", "title_en": "", "title_fr": "Titre", "start_date": "2022-06"}
    assert list_cells(row, ["id", "title", "start_date"], "en") == {"id": "a1", "title": "Titre", "start_date": "2022-06"}


def test_cells_blank_for_missing_values():
    assert list_cells({"id": "a1"}, ["id", "end_date"], "en") == {"id": "a1", "end_date": ""}


def test_fallback_skips_unknown_require_one_of_names():
    # Older repos have no list_fields; a typo in require_one_of must not block listing.
    schema = _schema(list_fields=[], require_one_of=[["title_en", "titel_fr"]])
    assert list_columns(schema) == ["id", "funder", "role", "title_en"]
