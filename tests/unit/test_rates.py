from datetime import date

import pytest

from parcours.core.rates import (
    RATES_PATH,
    RatesTable,
    conversion_month,
    converted_field,
    has_amount,
    load_rates,
    missing_rates,
    monthly_averages,
    refresh_rates,
)
from parcours.core.schema import CategorySchema, FieldSpec

# Newest first, like the real ECB file, with its trailing comma and N/A cells.
_ECB_CSV = """Date,USD,JPY,CAD,CYP,
2020-03-02,1.12,120.0,1.48,N/A,
2020-02-28,1.10,119.0,1.47,N/A,
2020-02-03,1.10,121.0,1.45,N/A,
2020-01-31,1.11,120.0,1.46,N/A,
2020-01-02,1.13,122.0,1.48,N/A,
"""


def _money_schema(date_field="start_date"):
    return CategorySchema(name="grants", fields=[
        FieldSpec(name="id", generated=True),
        FieldSpec(name=date_field, type="date", precision="year"),
        FieldSpec(name="amount", type="number"),
        FieldSpec(name="currency"),
    ])


def _repo(tmp_path, report="CAD", default="CAD"):
    (tmp_path / "parco.yaml").write_text(f"currency: {{default: {default}, report: {report}}}\n", encoding="utf-8")
    return tmp_path


def test_monthly_averages_keeps_only_complete_months():
    averages = monthly_averages(_ECB_CSV)
    # March 2020 is the latest month in the file, so it may still be running.
    assert {month for month, _ in averages} == {"2020-01", "2020-02"}
    assert averages[("2020-01", "USD")] == pytest.approx(1.12)
    assert averages[("2020-02", "CAD")] == pytest.approx(1.46)


def test_monthly_averages_skips_na_cells_and_the_trailing_empty_column():
    averages = monthly_averages(_ECB_CSV)
    assert not any(currency in ("CYP", "") for _, currency in averages)


def test_refresh_rates_writes_eur_based_monthly_rows(tmp_path):
    result = refresh_rates(tmp_path, fetch=lambda: _ECB_CSV)
    assert result.error is None
    assert result.months == ["2020-01", "2020-02"]
    lines = (tmp_path / RATES_PATH).read_text(encoding="utf-8").splitlines()
    assert lines[0] == "month,from,to,rate"
    assert "2020-01,EUR,USD,1.12" in lines
    assert len(lines) == 1 + 2 * 3  # two months × USD, JPY, CAD


def test_refresh_rates_never_rewrites_existing_rows(tmp_path):
    (tmp_path / "reference").mkdir()
    (tmp_path / RATES_PATH).write_text("month,from,to,rate\n2020-01,EUR,USD,9.99\n", encoding="utf-8")
    result = refresh_rates(tmp_path, fetch=lambda: _ECB_CSV)
    text = (tmp_path / RATES_PATH).read_text(encoding="utf-8")
    assert "2020-01,EUR,USD,9.99" in text
    assert "2020-01,EUR,USD,1.12" not in text
    assert result.added == 5


def test_refresh_rates_reports_nothing_new_when_up_to_date(tmp_path):
    refresh_rates(tmp_path, fetch=lambda: _ECB_CSV)
    result = refresh_rates(tmp_path, fetch=lambda: _ECB_CSV)
    assert result.added == 0 and result.months == []


def test_refresh_rates_returns_the_failure_instead_of_raising(tmp_path):
    def _offline():
        raise OSError("network unreachable")

    result = refresh_rates(tmp_path, fetch=_offline)
    assert result.added == 0
    assert "network unreachable" in result.error
    assert not (tmp_path / RATES_PATH).exists()


def test_convert_crosses_through_the_euro():
    rates = RatesTable({("2020-01", "USD"): 1.10, ("2020-01", "CAD"): 1.45})
    assert rates.convert(1100, "USD", "CAD", "2020-01") == pytest.approx(1450)
    assert rates.convert(100, "EUR", "CAD", "2020-01") == pytest.approx(145)
    assert rates.convert(145, "CAD", "EUR", "2020-01") == pytest.approx(100)


def test_convert_needs_no_rate_within_one_currency():
    assert RatesTable({}).convert(500, "CAD", "CAD", "1990-01") == 500


def test_convert_is_none_when_a_rate_is_missing():
    rates = RatesTable({("2020-01", "USD"): 1.10})
    assert rates.convert(100, "USD", "CAD", "2020-01") is None
    assert rates.convert(100, "USD", "CAD", "2021-05") is None


def test_load_rates_is_empty_without_a_rates_file(tmp_path):
    assert load_rates(tmp_path).convert(1, "USD", "CAD", "2020-01") is None


def test_conversion_month_reads_a_year_only_date_as_january():
    assert conversion_month("2020") == "2020-01"
    assert conversion_month("2020-06") == "2020-06"
    assert conversion_month("2020-06-15") == "2020-06"
    assert conversion_month("") is None


def test_has_amount_needs_both_an_amount_and_a_currency_field():
    assert has_amount(_money_schema())
    assert not has_amount(CategorySchema(name="x", fields=[FieldSpec(name="amount", type="number")]))


def test_converted_field_is_named_after_the_report_currency(tmp_path):
    assert converted_field(_repo(tmp_path, report="CAD")) == "amount_cad"


def test_converted_field_is_none_without_a_report_currency(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: x\n", encoding="utf-8")
    assert converted_field(tmp_path) is None


def test_missing_rates_lists_complete_months_still_to_fetch(tmp_path):
    repo = _repo(tmp_path)
    rows = [
        {"id": "a", "start_date": "2018", "amount": "100", "currency": "USD"},
        {"id": "b", "start_date": "2019-05", "amount": "100", "currency": ""},       # blank = default CAD
        {"id": "c", "start_date": "2019-05", "amount": "", "currency": "EUR"},       # no amount, nothing to convert
        {"id": "d", "start_date": "2026-11", "amount": "100", "currency": "USD"},   # month not over yet
    ]
    assert missing_rates(repo, _money_schema(), rows, RatesTable({}), today=date(2026, 11, 13)) == {
        ("USD", "2018-01"), ("CAD", "2018-01"),
    }


def test_missing_rates_is_empty_once_rates_are_there(tmp_path):
    repo = _repo(tmp_path)
    rows = [{"id": "a", "start_date": "2018", "amount": "100", "currency": "USD"}]
    rates = RatesTable({("2018-01", "USD"): 1.2, ("2018-01", "CAD"): 1.5})
    assert missing_rates(repo, _money_schema(), rows, rates, today=date(2026, 11, 13)) == set()
