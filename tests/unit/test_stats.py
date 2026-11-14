import pytest

from parcours.core.schema import CategorySchema, FieldSpec
from parcours.core.stats import UnknownStatsField, aggregate_counts


def _schema():
    return CategorySchema(
        name="widgets",
        fields=[
            FieldSpec(name="id", generated=True),
            FieldSpec(name="status", required=True),
            FieldSpec(name="start_date", type="date"),
        ],
    )


def test_aggregates_by_a_plain_field():
    rows = [
        {"status": "draft"}, {"status": "published"}, {"status": "published"},
    ]

    counts = aggregate_counts(_schema(), rows, "status")

    assert counts == [("draft", 1), ("published", 2)]


def test_aggregates_blank_values_under_a_labeled_group():
    rows = [{"status": "draft"}, {"status": ""}]

    counts = aggregate_counts(_schema(), rows, "status")

    assert ("(blank)", 1) in counts


def test_aggregates_by_year_extracted_from_the_date_field():
    rows = [
        {"start_date": "2024-01"}, {"start_date": "2024-09"}, {"start_date": "2020"},
    ]

    counts = aggregate_counts(_schema(), rows, "year")

    assert counts == [("2020", 1), ("2024", 2)]


def test_by_year_ignores_unparseable_dates_rather_than_crashing():
    rows = [{"start_date": "2024-01"}, {"start_date": "not-a-date"}, {"start_date": ""}]

    counts = aggregate_counts(_schema(), rows, "year")

    assert counts == [("2024", 1)]


def test_by_year_raises_when_category_has_no_date_field():
    schema = CategorySchema(name="skills", fields=[FieldSpec(name="name")])

    with pytest.raises(UnknownStatsField):
        aggregate_counts(schema, [{"name": "Python"}], "year")


def test_unknown_field_raises():
    with pytest.raises(UnknownStatsField):
        aggregate_counts(_schema(), [{"status": "draft"}], "nonexistent")


def test_results_are_sorted_by_group_value():
    rows = [{"status": "published"}, {"status": "draft"}, {"status": "accepted"}]

    counts = aggregate_counts(_schema(), rows, "status")

    assert [value for value, _ in counts] == ["accepted", "draft", "published"]


def test_aggregates_by_a_derived_field_not_in_the_schema():
    rows = [{"type": "book"}, {"type": "book"}, {}]

    counts = aggregate_counts(_schema(), rows, "type", derived_fields=["type"])

    assert counts == [("(blank)", 1), ("book", 2)]


# --- Statistics on a number field ---------------------------------------

from datetime import date  # noqa: E402

from parcours.core.stats import (  # noqa: E402
    Measure, UnknownStatistic, active_year_counts, overlaps_window, resolve_statistics, summarize, year_span,
    yearly_totals,
)


def test_resolve_statistics_expands_all_and_drops_duplicates():
    assert resolve_statistics(["mean", "all"]) == ["mean", "sum", "median", "min", "max", "stddev"]


def test_resolve_statistics_rejects_an_unknown_name():
    with pytest.raises(UnknownStatistic):
        resolve_statistics(["average"])


def test_summarize_computes_each_statistic():
    result = summarize([1.0, 2.0, 6.0], ["sum", "mean", "median", "min", "max", "stddev"])
    assert result["sum"] == 9 and result["mean"] == 3 and result["median"] == 2
    assert result["min"] == 1 and result["max"] == 6
    assert result["stddev"] == pytest.approx(2.6458, abs=1e-4)   # sample (n-1)


def test_summarize_leaves_undefined_statistics_empty():
    assert summarize([], ["sum", "mean"]) == {"sum": None, "mean": None}
    assert summarize([5.0], ["stddev"]) == {"stddev": None}


def test_yearly_totals_fill_empty_years_with_zero():
    rows = [
        {"start_date": "2020-03", "amount": "100"},
        {"start_date": "2020", "amount": "50"},
        {"start_date": "2022", "amount": "10"},
        {"start_date": "2021", "amount": ""},
    ]
    assert yearly_totals(_schema(), rows, Measure("amount"), (2019, 2022)) == [0.0, 150.0, 0.0, 10.0]


def test_year_span_comes_from_rows_with_a_value_unless_bounded():
    rows = [{"start_date": "2018", "amount": ""}, {"start_date": "2020", "amount": "1"}, {"start_date": "2023", "amount": "2"}]
    assert year_span(_schema(), rows, Measure("amount")) == (2020, 2023)
    assert year_span(_schema(), rows, Measure("amount"), first=2015) == (2015, 2023)
    assert year_span(_schema(), [], Measure("amount")) is None


def _range_schema():
    return CategorySchema(name="grants", fields=[
        FieldSpec(name="id", generated=True),
        FieldSpec(name="start_date", type="date"),
        FieldSpec(name="end_date", type="date"),
        FieldSpec(name="amount", type="number"),
    ])


def test_spread_divides_by_the_days_in_each_year():
    row = {"start_date": "2020-09", "end_date": "2022-08", "amount": "730"}
    shares = Measure("amount", spread=True).contributions(_range_schema(), row)
    # 2020-09-01..2022-08-31 is 730 days: 122 in 2020, 365 in 2021, 243 in 2022.
    assert shares == pytest.approx({2020: 122, 2021: 365, 2022: 243})


def test_spread_reads_year_only_dates_as_whole_years():
    row = {"start_date": "2020", "end_date": "2022", "amount": "300000"}
    shares = Measure("amount", spread=True).contributions(_range_schema(), row)
    assert shares == pytest.approx({2020: 300000 * 366 / 1096, 2021: 300000 * 365 / 1096, 2022: 300000 * 365 / 1096})
    assert sum(shares.values()) == pytest.approx(300000)


def test_spread_keeps_the_whole_amount_in_the_start_year_without_an_end():
    measure = Measure("amount", spread=True)
    assert measure.contributions(_range_schema(), {"start_date": "2020-05", "end_date": "", "amount": "10"}) == {2020: 10}
    assert measure.contributions(_range_schema(), {"start_date": "2020", "end_date": "2018", "amount": "10"}) == {2020: 10}


def test_spread_window_keeps_only_the_share_inside_it():
    row = {"start_date": "2020", "end_date": "2023", "amount": "1461"}   # 1461 days, 1 a day
    measure = Measure("amount", spread=True, window=(date(2021, 1, 1), date(2022, 12, 31)))
    assert measure.contributions(_range_schema(), row) == pytest.approx({2021: 365, 2022: 365})
    assert measure.value(_range_schema(), row) == pytest.approx(730)


def test_overlaps_window_compares_the_whole_range():
    row = {"start_date": "2014", "end_date": "2017"}
    assert overlaps_window(_range_schema(), row, (date(2015, 1, 1), None))
    assert not overlaps_window(_range_schema(), row, (date(2018, 1, 1), None))


def test_active_year_counts_count_every_year_covered():
    rows = [{"start_date": "2020", "end_date": "2022"}, {"start_date": "2021-06", "end_date": ""}]
    assert active_year_counts(_range_schema(), rows) == [("2020", 1), ("2021", 2), ("2022", 1)]
