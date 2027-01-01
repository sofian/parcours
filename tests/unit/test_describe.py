from parcours.core.describe import (
    category_summaries,
    close_matches,
    describe_category,
)
from parcours.core.schema import CategorySchema, FieldSpec


def _schema():
    return CategorySchema(
        name="grants",
        fields=[
            FieldSpec(name="id", generated=True),
            FieldSpec(name="weight", type="int"),
            FieldSpec(name="title_en", required=True),
            FieldSpec(name="status", required=True, vocab="grant_status"),
            FieldSpec(name="start_date", type="date", precision="month"),
            FieldSpec(name="end_date", type="date", required_unless={"status": "pending"}),
            FieldSpec(name="country", glossary="country"),
            FieldSpec(name="comment", type="text"),
        ],
        require_one_of=[["title_en", "title_fr"]],
    )


def _field(info, name):
    return next(f for f in info.fields if f.name == name)


def test_describe_lists_every_schema_field_in_order():
    info = describe_category(_schema(), vocab={})
    assert [f.name for f in info.fields] == [
        "id", "weight", "title_en", "status", "start_date", "end_date", "country", "comment",
    ]


def test_describe_resolves_vocab_values():
    info = describe_category(_schema(), vocab={"grant_status": ["awarded", "declined"]})
    status = _field(info, "status")
    assert status.vocab == "grant_status"
    assert status.values == ["awarded", "declined"]


def test_describe_reports_required_and_conditional_requirements():
    info = describe_category(_schema(), vocab={})
    assert _field(info, "title_en").required is True
    end_date = _field(info, "end_date")
    assert end_date.required is False
    assert end_date.required_unless == {"status": "pending"}


def test_describe_keeps_glossary_and_precision():
    info = describe_category(_schema(), vocab={})
    assert _field(info, "country").glossary == "country"
    assert _field(info, "start_date").precision == "month"


def test_usages_for_a_plain_field():
    info = describe_category(_schema(), vocab={})
    assert _field(info, "status").usages == ["--filter", "--order-by", "--by", "add/edit --status"]


def test_usages_for_the_category_date_field_include_year_and_range():
    info = describe_category(_schema(), vocab={})
    usages = _field(info, "start_date").usages
    assert "--by year" in usages
    assert "--after/--before" in usages


def test_a_generated_field_cannot_be_set_by_add_or_edit():
    info = describe_category(_schema(), vocab={})
    assert not any(u.startswith("add/edit") for u in _field(info, "id").usages)


def test_derived_fields_are_appended_and_usable_except_in_add_edit():
    info = describe_category(
        _schema(), vocab={}, derived_fields=["type"], derived_values={"type": ["book", "book-chapter"]},
    )
    derived = _field(info, "type")
    assert derived.derived is True
    assert derived.usages == ["--filter", "--order-by", "--by"]
    assert derived.values == ["book", "book-chapter"]
    assert info.fields[-1] is derived


def test_describe_exposes_date_field_and_unsearched_fields():
    info = describe_category(_schema(), vocab={})
    assert info.date_field == "start_date"
    assert info.unsearched == ["comment"]
    assert info.require_one_of == [["title_en", "title_fr"]]


def test_category_summaries_counts_rows_per_category(tmp_path):
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "grants.csv").write_text("id,title_en\na,One\nb,Two\n", encoding="utf-8")
    schemas = {
        "grants": _schema(),
        "skills": CategorySchema(name="skills", fields=[FieldSpec(name="name")]),
    }

    summaries = category_summaries(tmp_path, schemas)

    assert [(s.name, s.entries, s.date_field) for s in summaries] == [
        ("grants", 2, "start_date"),
        ("skills", 0, None),
    ]


def test_close_matches_suggests_a_likely_typo():
    assert close_matches("stauts", ["status", "start_date", "title_en"]) == ["status"]


def test_close_matches_empty_when_nothing_is_close():
    assert close_matches("zzz", ["status", "title_en"]) == []


def test_completion_installed_checks_the_shell_specific_script(tmp_path):
    from parcours.cli.discovery import completion_installed

    assert completion_installed("bash", home=tmp_path) is False
    (tmp_path / ".bash_completions").mkdir()
    (tmp_path / ".bash_completions" / "parco.sh").write_text("", encoding="utf-8")
    assert completion_installed("bash", home=tmp_path) is True
    assert completion_installed("powershell", home=tmp_path) is False


def test_describe_gives_each_field_its_help():
    schema = CategorySchema(name="widgets", fields=[FieldSpec("status", help="What stage it is at."), FieldSpec("url")])
    info = describe_category(schema, vocab={})
    assert [f.help for f in info.fields] == ["What stage it is at.", None]
