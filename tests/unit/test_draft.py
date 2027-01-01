import pytest

from parcours.core.draft import check_draft, duplicates
from parcours.core.handlers.base import CategoryHandler, Match
from parcours.core.handlers.generic import GenericHandler
from parcours.core.schema import CategorySchema, DedupRule, FieldSpec
from parcours.core.validation import LintIssue

SCHEMA = CategorySchema(
    name="talks",
    fields=[
        FieldSpec("id", generated=True),
        FieldSpec("title_en"), FieldSpec("title_fr"),
        FieldSpec("status", vocab="status", required=True),
        FieldSpec("city", required=True),
        FieldSpec("country", required=True, required_unless={"city": "Online"}),
        FieldSpec("start_date", type="date", precision="month"),
        FieldSpec("end_date", type="date"),
        FieldSpec("weight", type="int"),
        FieldSpec("amount", type="number"),
        FieldSpec("people", type="person_list"),
    ],
    require_one_of=[["title_en", "title_fr"]],
    dedup=[
        DedupRule([{"fuzzy": ["title_en"]}, {"same_year": "start_date"}], "duplicate"),
        DedupRule([{"exact": "city"}], "related"),
    ],
)
VOCAB = {"status": ["draft", "done"]}
GOOD = {"title_en": "Void", "status": "done", "city": "Lyon", "country": "France", "start_date": "2027-05"}


def _check(values, original=None, handler=None):
    return check_draft(SCHEMA, VOCAB, handler or GenericHandler(SCHEMA, None), {**GOOD, **values}, original)


def test_a_complete_entry_has_nothing_to_report():
    check = _check({})
    assert (check.invalid, check.missing, check.warnings) == ({}, {}, {})


@pytest.mark.parametrize("values, missing", [
    ({"city": " "}, ["city"]),
    ({"status": ""}, ["status"]),
    ({"title_en": ""}, ["title_en"]),                 # the first of its group
    ({"city": "Online", "country": ""}, []),
])
def test_missing_values(values, missing):
    check = _check(values)
    assert list(check.missing) == missing
    assert check.invalid == {}


@pytest.mark.parametrize("values, field", [
    ({"start_date": "2027-13"}, "start_date"),
    ({"start_date": "2027"}, "start_date"),           # less precise than a month
    ({"end_date": "soon"}, "end_date"),               # no precision declared
    ({"end_date": "2027-04"}, "end_date"),
    ({"weight": "high"}, "weight"),
    ({"weight": "1.5"}, "weight"),
    ({"amount": "12 000"}, "amount"),
    ({"amount": "nan"}, "amount"),
    ({"status": "lost"}, "status"),
    ({"people": "Sample, Rosa, Jr"}, "people"),
])
def test_invalid_values_unless_they_were_already_there(values, field):
    check = _check(values)
    assert list(check.invalid) == [field] and check.invalid[field]
    assert check.missing == {}

    check = _check(values, original={**GOOD, **values})
    assert check.invalid == {}
    assert list(check.warnings) == [field]


def test_a_valid_end_becomes_invalid_when_the_start_moves():
    original = {**GOOD, "end_date": "2027-06"}
    assert list(_check({"end_date": "2027-06", "start_date": "2027-07"}, original).invalid) == ["end_date"]


def test_valid_numbers():
    assert _check({"weight": "-3", "amount": "12000.50"}).invalid == {}


def test_what_a_handler_reports_is_a_warning():
    class Strict(GenericHandler):
        def validate(self, entry):
            return [LintIssue("talks", None, "id", "not in the export"), LintIssue("talks", None, None, "odd")]

    check = _check({}, handler=Strict(SCHEMA, None))
    assert check.invalid == {}
    assert check.warnings == {"id": "not in the export", "": "odd"}


ROWS = [
    {"id": "void-2027", "title_en": "Void", "start_date": "2027-01", "city": "Oslo"},
    {"id": "bad-date", "title_en": "Void", "start_date": "someday", "city": "Oslo"},
    {"id": "other", "title_en": None, "start_date": None, "city": "Lyon"},
    {"id": None, "title_en": "Void", "start_date": "2027", "city": None},
]


def test_duplicates_and_related_entries():
    found = duplicates(GenericHandler(SCHEMA, None), {**GOOD, "id": "new"}, ROWS, None)
    assert [(m.existing_row_id, m.kind) for m in found] == [
        ("void-2027", "duplicate"), ("other", "related"), (None, "duplicate"),
    ]


def test_duplicates_leave_out_the_entry_itself():
    handler = GenericHandler(SCHEMA, None)
    found = duplicates(handler, {**GOOD, "id": "renamed"}, ROWS, "void-2027")
    assert [m.existing_row_id for m in found] == ["other", None]
    assert "other" == duplicates(handler, GOOD, ROWS[2:], "")[0].existing_row_id
    assert len(duplicates(handler, GOOD, ROWS[2:], "")) == 1


def test_duplicates_while_a_date_is_half_typed():
    assert duplicates(GenericHandler(SCHEMA, None), {**GOOD, "start_date": "20"}, ROWS[:1], None) == []
