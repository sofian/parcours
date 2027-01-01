from parcours.core.lookups import lookup_config_errors, lookup_index, lookup_value, references
from parcours.core.schema import CategorySchema, FieldSpec, Lookup

from lookup_fixtures import lint_repo, lookup_repo, write_organizations

_FUNDER_TYPE = Lookup("funder_type", "organizations", "funder", "type")


def test_index_maps_keys_to_the_target_field(tmp_path):
    write_organizations(tmp_path, "FRQSC,research-council\nCALQ,arts-council\n")
    assert lookup_index(tmp_path, _FUNDER_TYPE) == {"frqsc": "research-council", "calq": "arts-council"}


def test_index_skips_blank_keys_and_keeps_the_first_duplicate(tmp_path):
    write_organizations(tmp_path, ",orphan\n FRQSC ,research-council\nfrqsc,other\n")
    assert lookup_index(tmp_path, _FUNDER_TYPE) == {"frqsc": "research-council"}


def test_index_is_empty_when_the_target_csv_is_missing(tmp_path):
    assert lookup_index(tmp_path, _FUNDER_TYPE) == {}


def test_value_matches_a_stripped_key():
    assert lookup_value({"frqsc": "research-council"}, {"funder": " Frqsc "}, _FUNDER_TYPE) == "research-council"


def test_value_is_none_for_blank_or_unknown_keys_or_blank_targets():
    index = {"frqsc": "research-council", "calq": ""}
    assert lookup_value(index, {"funder": ""}, _FUNDER_TYPE) is None
    assert lookup_value(index, {}, _FUNDER_TYPE) is None
    assert lookup_value(index, {"funder": "Nobody"}, _FUNDER_TYPE) is None
    assert lookup_value(index, {"funder": "CALQ"}, _FUNDER_TYPE) is None


def _schema(name, fields, lookups=()):
    return CategorySchema(name=name, fields=[FieldSpec(name=f) for f in fields], lookups=list(lookups))


def test_config_errors_name_unknown_table_missing_key_and_unknown_field():
    organizations = _schema("organizations", ["id", "type"])
    places = _schema("places", ["name", "type"])
    schemas = {"organizations": organizations, "places": places}

    def errors(lookup):
        grants = _schema("grants", ["id", "funder"], [lookup])
        return lookup_config_errors({**schemas, "grants": grants}, grants)

    assert errors(_FUNDER_TYPE) == []
    [(name, message)] = errors(Lookup("funder_type", "organisations", "funder", "type"))
    assert name == "funder_type" and "organisations" in message
    [(_, message)] = errors(Lookup("funder_type", "places", "funder", "type"))
    assert "no 'id' field" in message
    [(_, message)] = errors(Lookup("funder_type", "organizations", "funder", "kind"))
    assert "kind" in message


def _grants_handler(repo):
    from parcours.core.handlers import load_handler
    from parcours.core.handlers.base import HandlerContext
    from parcours.core.schema import load_category_schema
    return load_handler(load_category_schema(repo / "categories" / "grants.yaml"), HandlerContext(data_dir=repo))


def test_handler_derives_a_lookup(tmp_path):
    handler = _grants_handler(lookup_repo(tmp_path))
    assert "funder_type" in handler.derived_fields()
    assert handler.derive({"funder": "FRQSC"})["funder_type"] == "research-council"
    assert "funder_type" not in handler.derive({"funder": "Nobody"})


def test_handler_offers_the_target_vocab_as_lookup_values(tmp_path):
    handler = _grants_handler(lookup_repo(tmp_path))
    assert handler.derived_values("funder_type") == ["research-council", "arts-council"]


def test_query_exposes_lookup_columns(tmp_path):
    from parcours.core.data import run_select_query
    _, rows = run_select_query(lookup_repo(tmp_path), "SELECT id, funder_type FROM grants ORDER BY id")
    assert [(r["id"], r["funder_type"]) for r in rows] == [("g1", "research-council"), ("g2", None)]


def test_query_lookup_works_alongside_converted_amounts(tmp_path):
    from parcours.core.data import run_select_query
    repo = lookup_repo(
        tmp_path,
        grants_fields="  - {name: start_date, type: date}\n  - {name: amount, type: number}\n  - {name: currency}\n",
        grants_header="id,funder,start_date,amount,currency", grants_rows="g1,FRQSC,2020,1000,CAD\n",
    )
    (repo / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n", encoding="utf-8")  # replaces the empty one
    _, rows = run_select_query(repo, "SELECT id, amount_cad, funder_type FROM grants")
    assert rows == [{"id": "g1", "amount_cad": 1000.0, "funder_type": "research-council"}]


def test_query_and_handler_agree_on_lookups_with_duplicate_keys(tmp_path):
    from parcours.core.data import run_select_query
    repo = lookup_repo(tmp_path, organizations="FRQSC,research-council\nFRQSC,arts-council\n")
    _, rows = run_select_query(repo, "SELECT funder_type FROM grants WHERE id = 'g1'")
    assert rows[0]["funder_type"] == _grants_handler(repo).derive({"funder": "FRQSC"})["funder_type"] == "research-council"


def test_query_matches_a_key_with_surrounding_spaces(tmp_path):
    from parcours.core.data import run_select_query
    repo = lookup_repo(tmp_path, grants_rows='g1," FRQSC "\n')
    _, rows = run_select_query(repo, "SELECT funder_type FROM grants")
    assert rows[0]["funder_type"] == "research-council"


def test_query_lookup_is_null_when_the_target_csv_is_missing(tmp_path):
    from parcours.core.data import run_select_query
    _, rows = run_select_query(lookup_repo(tmp_path, organizations=None), "SELECT id, funder_type FROM grants ORDER BY id")
    assert [r["funder_type"] for r in rows] == [None, None]


def test_a_csv_missing_its_match_column_does_not_break_other_queries(tmp_path):
    from parcours.core.data import run_select_query
    repo = lookup_repo(tmp_path, grants_header="id", grants_rows="g1\n")
    _, rows = run_select_query(repo, "SELECT count(*) AS n FROM organizations")
    assert rows == [{"n": 2}]


def test_lint_warns_on_a_lookup_key_with_no_target_row(tmp_path):
    from parcours.core.lint import run_lint
    issues = run_lint(lint_repo(tmp_path))
    [issue] = [i for i in issues if i.category == "grants"]
    assert (issue.row_id, issue.field, issue.severity) == ("g2", "funder", "warning")
    assert "no organizations row with key 'Nobody'" in issue.message


def test_lint_is_quiet_for_matched_and_blank_keys(tmp_path):
    from parcours.core.lint import run_lint
    assert run_lint(lint_repo(tmp_path, grants_rows="g1,FRQSC\ng2,\n")) == []


def test_lint_reports_a_misconfigured_lookup_once_as_an_error(tmp_path):
    from parcours.core.lint import run_lint
    repo = lint_repo(tmp_path)
    schema_path = repo / "categories" / "grants.yaml"
    schema_path.write_text(schema_path.read_text(encoding="utf-8").replace("table: organizations", "table: organisations"), encoding="utf-8")
    [issue] = [i for i in run_lint(repo) if i.category == "grants"]
    assert (issue.row_id, issue.field, issue.severity) == (None, "funder_type", "error")
    assert "organisations" in issue.message


def _money_lookup_repo(tmp_path, lookup_name):
    repo = lookup_repo(
        tmp_path,
        grants_fields="  - {name: start_date, type: date}\n  - {name: amount, type: number}\n  - {name: currency}\n",
        grants_header="id,funder,start_date,amount,currency", grants_rows="g1,FRQSC,2020,1000,CAD\n",
    )
    (repo / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n", encoding="utf-8")
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    schema_path = repo / "categories" / "grants.yaml"
    schema_path.write_text(schema_path.read_text(encoding="utf-8").replace("name: funder_type", f"name: {lookup_name}"), encoding="utf-8")
    return repo


def test_lint_errors_on_a_lookup_named_like_another_derived_column(tmp_path):
    from parcours.core.lint import run_lint
    for name in ("amount_cad", "year"):
        (tmp_path / name).mkdir()
        repo = _money_lookup_repo(tmp_path / name, name)
        [issue] = [i for i in run_lint(repo) if i.category == "grants"]
        assert (issue.field, issue.severity) == (name, "error")


def test_a_lookup_never_overrides_the_converted_amount(tmp_path):
    from parcours.core.data import run_select_query
    repo = _money_lookup_repo(tmp_path, "amount_cad")
    assert _grants_handler(repo).derive({"funder": "FRQSC", "start_date": "2020", "amount": "1000", "currency": "CAD"}) == {"amount_cad": "1000.00"}
    columns, rows = run_select_query(repo, "SELECT * FROM grants")
    assert columns.count("amount_cad") == 1 and rows[0]["amount_cad"] == 1000.0


def test_query_lookup_is_null_when_the_target_csv_is_empty(tmp_path):
    from parcours.core.data import run_select_query
    repo = lookup_repo(tmp_path, organizations=None)
    (repo / "entries" / "organizations.csv").write_text("", encoding="utf-8")
    _, rows = run_select_query(repo, "SELECT id, funder_type FROM grants ORDER BY id")
    assert [r["funder_type"] for r in rows] == [None, None]


def test_query_lookup_is_null_when_the_csv_lacks_its_match_column(tmp_path):
    from parcours.core.data import run_select_query
    _, rows = run_select_query(lookup_repo(tmp_path, grants_header="id", grants_rows="g1\n"), "SELECT id, funder_type FROM grants")
    assert rows == [{"id": "g1", "funder_type": None}]


def test_query_keeps_other_lookups_when_one_target_is_unreadable(tmp_path):
    from parcours.core.data import run_select_query
    repo = lookup_repo(tmp_path)
    (repo / "categories" / "places.yaml").write_text("name: places\nfields:\n  - {name: id}\n  - {name: kind}\n", encoding="utf-8")
    (repo / "entries" / "places.csv").write_text("", encoding="utf-8")
    schema_path = repo / "categories" / "grants.yaml"
    schema_path.write_text(schema_path.read_text(encoding="utf-8") + "  - {name: funder_kind, table: places, match: funder, field: kind}\n", encoding="utf-8")
    _, rows = run_select_query(repo, "SELECT funder_type, funder_kind FROM grants WHERE id = 'g1'")
    assert rows == [{"funder_type": "research-council", "funder_kind": None}]


def test_references_counts_entries_that_look_a_key_up(tmp_path):
    from parcours.core.schema import load_all_schemas

    repo = lookup_repo(tmp_path, grants_rows="g1,FRQSC\ng2, FRQSC \ng3,CALQ\n")
    schemas = load_all_schemas(repo / "categories")
    assert references(repo, schemas, "organizations", "FRQSC") == {"grants": 2}
    assert references(repo, schemas, "organizations", "Nobody") == {}
    assert references(repo, schemas, "grants", "FRQSC") == {}


def test_a_lookup_ignores_case_everywhere(tmp_path):
    from parcours.core.data import run_select_query
    from parcours.core.lint import run_lint
    from parcours.core.schema import load_all_schemas

    repo = lint_repo(tmp_path, grants_rows="g1,frqsc\n")
    schemas = load_all_schemas(repo / "categories")
    assert lookup_value(lookup_index(repo, _FUNDER_TYPE), {"funder": "frqsc"}, _FUNDER_TYPE) == "research-council"
    _, rows = run_select_query(repo, "SELECT funder_type FROM grants")
    assert rows == [{"funder_type": "research-council"}]
    assert references(repo, schemas, "organizations", "FRQSC") == {"grants": 1}
    assert run_lint(repo) == []


def test_entries_showing_a_provided_name_refer_to_its_row(tmp_path):
    from parcours.core.schema import load_all_schemas

    repo = lookup_repo(tmp_path)
    (repo / "categories" / "organizations.yaml").write_text(
        "name: organizations\nprovides: {glossary: organization, name: name}\n"
        "fields: [{name: id}, {name: type}, {name: name_en}, {name: name_fr}]\n", encoding="utf-8")
    (repo / "categories" / "shows.yaml").write_text(
        "name: shows\nfields: [{name: id}, {name: venue, glossary: organization}]\n", encoding="utf-8")
    (repo / "entries" / "shows.csv").write_text("id,venue\ns1,FRQSC\ns2,Nobody\n", encoding="utf-8")
    assert references(repo, load_all_schemas(repo / "categories"), "organizations", "FRQSC") == {"grants": 1, "shows": 1}
