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


def _lookup_repo(tmp_path, grants_fields="", grants_rows="g1,FRQSC\ng2,Nobody\n", grants_header="id,funder",
                 organizations="o1,FRQSC,research-council\no2,CALQ,arts-council\n"):
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text(
        "name: grants\nfields:\n  - {name: id, generated: true}\n  - {name: funder}\n" + grants_fields
        + "lookups:\n  - {name: funder_type, table: organizations, match: funder, field: type}\n")
    (tmp_path / "categories" / "organizations.yaml").write_text(
        "name: organizations\nfields:\n  - {name: id, generated: true}\n  - {name: key, required: true}\n"
        "  - {name: type, vocab: organization_type}\n")
    (tmp_path / "vocab.yaml").write_text("organization_type: [research-council, arts-council]\n")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "grants.csv").write_text(f"{grants_header}\n{grants_rows}", encoding="utf-8")
    if organizations is not None:
        _write_organizations(tmp_path, organizations)
    return tmp_path


def _grants_handler(repo):
    from parcours.core.handlers import load_handler
    from parcours.core.handlers.base import HandlerContext
    from parcours.core.schema import load_category_schema
    return load_handler(load_category_schema(repo / "categories" / "grants.yaml"), HandlerContext(data_dir=repo))


def test_handler_derives_a_lookup(tmp_path):
    handler = _grants_handler(_lookup_repo(tmp_path))
    assert "funder_type" in handler.derived_fields()
    assert handler.derive({"funder": "FRQSC"})["funder_type"] == "research-council"
    assert "funder_type" not in handler.derive({"funder": "Nobody"})


def test_handler_offers_the_target_vocab_as_lookup_values(tmp_path):
    handler = _grants_handler(_lookup_repo(tmp_path))
    assert handler.derived_values("funder_type") == ["research-council", "arts-council"]


def test_query_exposes_lookup_columns(tmp_path):
    from parcours.core.data import run_select_query
    _, rows = run_select_query(_lookup_repo(tmp_path), "SELECT id, funder_type FROM grants ORDER BY id")
    assert [(r["id"], r["funder_type"]) for r in rows] == [("g1", "research-council"), ("g2", None)]


def test_query_lookup_works_alongside_converted_amounts(tmp_path):
    from parcours.core.data import run_select_query
    repo = _lookup_repo(
        tmp_path,
        grants_fields="  - {name: start_date, type: date}\n  - {name: amount, type: number}\n  - {name: currency}\n",
        grants_header="id,funder,start_date,amount,currency", grants_rows="g1,FRQSC,2020,1000,CAD\n",
    )
    (repo / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n")
    _, rows = run_select_query(repo, "SELECT id, amount_cad, funder_type FROM grants")
    assert rows == [{"id": "g1", "amount_cad": 1000.0, "funder_type": "research-council"}]


def test_query_and_handler_agree_on_lookups_with_duplicate_keys(tmp_path):
    from parcours.core.data import run_select_query
    repo = _lookup_repo(tmp_path, organizations="o1,FRQSC,research-council\no2,FRQSC,arts-council\n")
    _, rows = run_select_query(repo, "SELECT funder_type FROM grants WHERE id = 'g1'")
    assert rows[0]["funder_type"] == _grants_handler(repo).derive({"funder": "FRQSC"})["funder_type"] == "research-council"


def test_query_matches_a_key_with_surrounding_spaces(tmp_path):
    from parcours.core.data import run_select_query
    repo = _lookup_repo(tmp_path, grants_rows='g1," FRQSC "\n')
    _, rows = run_select_query(repo, "SELECT funder_type FROM grants")
    assert rows[0]["funder_type"] == "research-council"


def test_query_lookup_is_null_when_the_target_csv_is_missing(tmp_path):
    from parcours.core.data import run_select_query
    _, rows = run_select_query(_lookup_repo(tmp_path, organizations=None), "SELECT id, funder_type FROM grants ORDER BY id")
    assert [r["funder_type"] for r in rows] == [None, None]


def test_a_csv_missing_its_match_column_does_not_break_other_queries(tmp_path):
    from parcours.core.data import run_select_query
    repo = _lookup_repo(tmp_path, grants_header="id", grants_rows="g1\n")
    _, rows = run_select_query(repo, "SELECT count(*) AS n FROM organizations")
    assert rows == [{"n": 2}]


def _lint_repo(tmp_path, **kwargs):
    repo = _lookup_repo(tmp_path, **kwargs)
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\n")
    return repo


def test_lint_warns_on_a_lookup_key_with_no_target_row(tmp_path):
    from parcours.core.lint import run_lint
    issues = run_lint(_lint_repo(tmp_path))
    [issue] = [i for i in issues if i.category == "grants"]
    assert (issue.row_id, issue.field, issue.severity) == ("g2", "funder", "warning")
    assert "no organizations row with key 'Nobody'" in issue.message


def test_lint_is_quiet_for_matched_and_blank_keys(tmp_path):
    from parcours.core.lint import run_lint
    assert run_lint(_lint_repo(tmp_path, grants_rows="g1,FRQSC\ng2,\n")) == []


def test_lint_reports_a_misconfigured_lookup_once_as_an_error(tmp_path):
    from parcours.core.lint import run_lint
    repo = _lint_repo(tmp_path)
    schema_path = repo / "categories" / "grants.yaml"
    schema_path.write_text(schema_path.read_text().replace("table: organizations", "table: organisations"))
    [issue] = [i for i in run_lint(repo) if i.category == "grants"]
    assert (issue.row_id, issue.field, issue.severity) == (None, "funder_type", "error")
    assert "organisations" in issue.message
