from parcours.core.lookups import lookup_config_errors, lookup_index, lookup_value
from parcours.core.schema import CategorySchema, FieldSpec, Lookup

_FUNDER_TYPE = Lookup("funder_type", "organizations", "funder", "type")


def _write_organizations(repo, body):
    (repo / "entries").mkdir(exist_ok=True)
    (repo / "entries" / "organizations.csv").write_text("id,key,type\n" + body, encoding="utf-8")


def test_index_maps_keys_to_the_target_field(tmp_path):
    _write_organizations(tmp_path, "o1,FRQSC,research-council\no2,CALQ,arts-council\n")
    assert lookup_index(tmp_path, _FUNDER_TYPE) == {"FRQSC": "research-council", "CALQ": "arts-council"}


def test_index_skips_blank_keys_and_keeps_the_first_duplicate(tmp_path):
    _write_organizations(tmp_path, "o1,,orphan\no2, FRQSC ,research-council\no3,FRQSC,other\n")
    assert lookup_index(tmp_path, _FUNDER_TYPE) == {"FRQSC": "research-council"}


def test_index_is_empty_when_the_target_csv_is_missing(tmp_path):
    assert lookup_index(tmp_path, _FUNDER_TYPE) == {}


def test_value_matches_a_stripped_key():
    assert lookup_value({"FRQSC": "research-council"}, {"funder": " FRQSC "}, _FUNDER_TYPE) == "research-council"


def test_value_is_none_for_blank_or_unknown_keys_or_blank_targets():
    index = {"FRQSC": "research-council", "CALQ": ""}
    assert lookup_value(index, {"funder": ""}, _FUNDER_TYPE) is None
    assert lookup_value(index, {}, _FUNDER_TYPE) is None
    assert lookup_value(index, {"funder": "Nobody"}, _FUNDER_TYPE) is None
    assert lookup_value(index, {"funder": "CALQ"}, _FUNDER_TYPE) is None


def _schema(name, fields, lookups=()):
    return CategorySchema(name=name, fields=[FieldSpec(name=f) for f in fields], lookups=list(lookups))


def test_config_errors_name_unknown_table_missing_key_and_unknown_field():
    organizations = _schema("organizations", ["id", "key", "type"])
    places = _schema("places", ["id", "name", "type"])
    schemas = {"organizations": organizations, "places": places}

    def errors(lookup):
        grants = _schema("grants", ["id", "funder"], [lookup])
        return lookup_config_errors({**schemas, "grants": grants}, grants)

    assert errors(_FUNDER_TYPE) == []
    [(name, message)] = errors(Lookup("funder_type", "organisations", "funder", "type"))
    assert name == "funder_type" and "organisations" in message
    [(_, message)] = errors(Lookup("funder_type", "places", "funder", "type"))
    assert "key" in message
    [(_, message)] = errors(Lookup("funder_type", "organizations", "funder", "kind"))
    assert "kind" in message
