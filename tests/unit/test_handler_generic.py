from parcours.core.schema import CategorySchema, DedupRule
from parcours.core.handlers.base import HandlerContext
from parcours.core.handlers.generic import GenericHandler


def _schema(dedup):
    return CategorySchema(name="widgets", handler="generic", dedup=dedup)


def _context(tmp_path):
    return HandlerContext(data_dir=tmp_path)


def test_exact_match_flags_duplicate(tmp_path):
    schema = _schema([DedupRule(conditions=[{"exact": "organization"}], outcome="duplicate")])
    handler = GenericHandler(schema, _context(tmp_path))
    entry = {"id": "new", "organization": "Acme"}
    existing = [{"id": "old", "organization": "Acme"}]

    matches = handler.find_matches(entry, existing)

    assert len(matches) == 1
    assert matches[0].existing_row_id == "old"
    assert matches[0].kind == "duplicate"


def test_no_match_when_condition_fails(tmp_path):
    schema = _schema([DedupRule(conditions=[{"exact": "organization"}], outcome="duplicate")])
    handler = GenericHandler(schema, _context(tmp_path))
    entry = {"id": "new", "organization": "Acme"}
    existing = [{"id": "old", "organization": "Widgets Inc"}]

    assert handler.find_matches(entry, existing) == []


def test_never_matches_itself_by_id(tmp_path):
    schema = _schema([DedupRule(conditions=[{"exact": "organization"}], outcome="duplicate")])
    handler = GenericHandler(schema, _context(tmp_path))
    entry = {"id": "same", "organization": "Acme"}
    existing = [{"id": "same", "organization": "Acme"}]

    assert handler.find_matches(entry, existing) == []


def test_fuzzy_and_overlap_combined_condition(tmp_path):
    schema = _schema([DedupRule(
        conditions=[{"fuzzy": "title"}, {"overlap": ["start_date", "end_date"]}],
        outcome="duplicate",
    )])
    handler = GenericHandler(schema, _context(tmp_path))
    entry = {"id": "new", "title": "Big Grant", "start_date": "2020-01", "end_date": "2020-06"}
    existing = [{"id": "old", "title": "Big Grant", "start_date": "2020-05", "end_date": "2020-12"}]

    matches = handler.find_matches(entry, existing)

    assert len(matches) == 1


def test_same_year_matcher(tmp_path):
    schema = _schema([DedupRule(conditions=[{"same_year": "date"}], outcome="duplicate")])
    handler = GenericHandler(schema, _context(tmp_path))
    entry = {"id": "new", "date": "2024-06-01"}
    existing = [{"id": "old", "date": "2024-01-15"}]

    assert len(handler.find_matches(entry, existing)) == 1


def test_related_outcome_is_preserved(tmp_path):
    schema = _schema([DedupRule(conditions=[{"exact": "student_name"}], outcome="related")])
    handler = GenericHandler(schema, _context(tmp_path))
    entry = {"id": "new", "student_name": "Ian Example"}
    existing = [{"id": "old", "student_name": "Ian Example"}]

    matches = handler.find_matches(entry, existing)

    assert matches[0].kind == "related"


def test_overlap_matcher_with_blank_start_date_does_not_crash(tmp_path):
    schema = _schema([DedupRule(conditions=[{"overlap": ["start_date", "end_date"]}], outcome="duplicate")])
    handler = GenericHandler(schema, _context(tmp_path))
    entry = {"id": "new", "start_date": "", "end_date": ""}
    existing = [{"id": "old", "start_date": "2020-01", "end_date": "2020-06"}]

    assert handler.find_matches(entry, existing) == []
    assert handler.find_matches(existing[0], [entry]) == []


def test_generic_handler_validate_returns_no_extra_issues(tmp_path):
    schema = _schema([])
    handler = GenericHandler(schema, _context(tmp_path))
    assert handler.validate({"id": "new"}) == []


def _money_handler(tmp_path, rates="month,from,to,rate\n2020-01,EUR,USD,1.1\n2020-01,EUR,CAD,1.45\n"):
    from parcours.core.schema import FieldSpec
    (tmp_path / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n", encoding="utf-8")
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "rates.csv").write_text(rates, encoding="utf-8")
    schema = CategorySchema(name="grants", handler="generic", fields=[
        FieldSpec(name="id", generated=True),
        FieldSpec(name="start_date", type="date", precision="year"),
        FieldSpec(name="amount", type="number"),
        FieldSpec(name="currency"),
    ])
    return GenericHandler(schema, _context(tmp_path))


def test_a_category_with_amount_and_currency_derives_the_report_currency_amount(tmp_path):
    handler = _money_handler(tmp_path)
    assert handler.derived_fields() == ["amount_cad"]
    assert handler.derive({"start_date": "2020", "amount": "1100", "currency": "USD"}) == {"amount_cad": "1450.00"}
    assert handler.derive({"start_date": "2020", "amount": "500", "currency": ""}) == {"amount_cad": "500.00"}


def test_an_amount_with_no_rate_yet_derives_nothing(tmp_path):
    handler = _money_handler(tmp_path)
    assert handler.derive({"start_date": "2024-03", "amount": "100", "currency": "USD"}) == {}
    assert handler.derive({"start_date": "2024-03", "amount": "", "currency": "USD"}) == {}


def test_a_category_without_amounts_derives_no_converted_field(tmp_path):
    (tmp_path / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n", encoding="utf-8")
    handler = GenericHandler(_schema([]), _context(tmp_path))
    assert handler.derived_fields() == []
