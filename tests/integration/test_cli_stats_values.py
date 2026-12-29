"""`parco stats --of/--stat/--per` (see SPECS.md, "Stats")."""

from typer.testing import CliRunner

from parcours.cli.main import app

from .test_cli_rates import _RATES, _setup_grants_repo

runner = CliRunner()

# Fixture grants (amount_cad): g1 2020 1000, g2 2020-01 1450 (1100 USD),
# g3 2021 500, g4 2019 no amount.


def _stats(tmp_path, monkeypatch, *args):
    monkeypatch.chdir(_setup_grants_repo(tmp_path, rates=_RATES))
    return runner.invoke(app, ["stats", "grants", *args])


def test_several_statistics_on_one_field(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--of", "amount_cad", "--stat", "mean", "--stat", "median", "--stat", "max")
    assert result.exit_code == 0, result.output
    assert "Mean of amount_cad: 983.33" in result.stdout
    assert "Median of amount_cad: 1,000.00" in result.stdout
    assert "Max of amount_cad: 1,450.00" in result.stdout
    assert "Sum of" not in result.stdout
    assert "1 entry with no amount_cad, not counted" in result.stdout


def test_of_defaults_to_the_sum(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--of", "amount_cad")
    assert "Sum of amount_cad: 2,950.00" in result.stdout


def test_stat_all_lists_every_statistic(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--of", "amount_cad", "--stat", "all")
    assert result.exit_code == 0, result.output
    for name in ("Sum", "Mean", "Median", "Min", "Max", "Stddev"):
        assert f"{name} of amount_cad:" in result.stdout


def test_statistics_per_group(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--by", "funder", "--of", "amount_cad", "--stat", "sum", "--stat", "mean")
    assert "FRQSC: 2 (amount_cad sum: 1,500.00, mean: 750.00)" in result.stdout
    assert "CALQ: 1 (no amount_cad)" in result.stdout


def test_stddev_is_undefined_for_a_single_value(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--by", "funder", "--of", "amount_cad", "--stat", "stddev")
    assert "Fondation: 1 (amount_cad stddev: —)" in result.stdout


def test_a_group_with_some_blank_amounts_says_how_many(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--by", "role", "--of", "amount_cad", "--stat", "mean")
    assert "pi: 3 (amount_cad mean: 1,225.00; 1 without)" in result.stdout


def test_per_year_averages_yearly_totals_over_the_data_span(tmp_path, monkeypatch):
    # Years with an amount: 2020 (2450) and 2021 (500); 2019 has none, so
    # the span is 2020–2021.
    result = _stats(tmp_path, monkeypatch, "--of", "amount_cad", "--per", "year")
    assert result.exit_code == 0, result.output
    assert "Per year, 2020–2021 (2 years" in result.stdout
    assert "Mean of amount_cad per year: 1,475.00" in result.stdout


def test_per_year_counts_empty_years_as_zero(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--of", "amount_cad", "--per", "year",
                    "--after", "2018", "--before", "2021", "--stat", "mean", "--stat", "min")
    assert "Per year, 2018–2021 (4 years" in result.stdout
    assert "Mean of amount_cad per year: 737.50" in result.stdout   # 2950 / 4
    assert "Min of amount_cad per year: 0.00" in result.stdout


def test_per_year_by_group_uses_the_shared_span(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--by", "funder", "--of", "amount_cad", "--per", "year")
    assert "FRQSC: 2 (amount_cad per year mean: 750.00)" in result.stdout      # 1000 + 500 over 2 years
    assert "Fondation: 1 (amount_cad per year mean: 725.00)" in result.stdout   # 1450 + 0


def test_sum_and_of_on_different_fields_is_an_error(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--sum", "amount", "--of", "amount_cad")
    assert result.exit_code == 2
    assert "different fields" in result.output


def test_stat_without_of_is_an_error(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--stat", "mean")
    assert result.exit_code == 2
    assert "--of" in result.output


def test_unknown_statistic_lists_the_choices(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--of", "amount_cad", "--stat", "average")
    assert result.exit_code == 2
    assert "Unknown statistic 'average'" in result.output
    assert "median" in result.output


def test_per_only_accepts_year(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--of", "amount_cad", "--per", "month")
    assert result.exit_code == 2
    assert "only accepts 'year'" in result.output


def _spread_repo(tmp_path):
    repo = _setup_grants_repo(tmp_path, rates=_RATES)
    (repo / "categories" / "grants.yaml").write_text("""
name: grants
handler: generic
fields:
  - {name: id, generated: true}
  - {name: funder}
  - {name: start_date, type: date, precision: year}
  - {name: end_date, type: date, precision: year}
  - {name: amount, type: number}
  - {name: currency, default: $currency.default}
""", encoding="utf-8")
    (repo / "entries" / "grants.csv").write_text(
        "id,funder,start_date,end_date,amount,currency\n"
        "g1,FRQSC,2019,2022,1461,CAD\n"        # 1461 days: 365/366/365/365 a year
        "g2,CALQ,2021,,100,CAD\n",             # no end: stays in 2021
        encoding="utf-8",
    )
    return repo


def test_spread_by_year_divides_amounts_across_their_years(tmp_path, monkeypatch):
    monkeypatch.chdir(_spread_repo(tmp_path))
    result = runner.invoke(app, ["stats", "grants", "--by", "year", "--of", "amount", "--spread"])
    assert result.exit_code == 0, result.output
    assert "2019: 1 active (amount sum: 365.00)" in result.stdout
    assert "2020: 1 active (amount sum: 366.00)" in result.stdout
    assert "2021: 2 active (amount sum: 465.00)" in result.stdout    # g1 and g2
    assert "Total: 2" in result.stdout
    assert "Sum of amount: 1,561.00" in result.stdout
    assert "1 entry with no usable end date, counted whole in the start year" in result.stdout


def test_spread_per_year_with_a_window_counts_overlapping_entries(tmp_path, monkeypatch):
    monkeypatch.chdir(_spread_repo(tmp_path))
    result = runner.invoke(app, ["stats", "grants", "--of", "amount", "--spread", "--per", "year",
                                 "--after", "2020", "--before", "2021"])
    assert result.exit_code == 0, result.output
    # g1 starts in 2019, before the window, but still counts for 2020–2021.
    assert "Total: 2" in result.stdout
    assert "Mean of amount per year: 415.50" in result.stdout   # (366 + 365 + 100) / 2


def test_spread_without_of_is_an_error(tmp_path, monkeypatch):
    monkeypatch.chdir(_spread_repo(tmp_path))
    result = runner.invoke(app, ["stats", "grants", "--spread"])
    assert result.exit_code == 2
    assert "--of" in result.output


def test_spread_needs_an_end_date_field(tmp_path, monkeypatch):
    result = _stats(tmp_path, monkeypatch, "--of", "amount", "--spread")
    assert result.exit_code == 2
    assert "nothing to spread over" in result.output


def test_spreading_is_the_default_for_a_start_end_range(tmp_path, monkeypatch):
    monkeypatch.chdir(_spread_repo(tmp_path))
    result = runner.invoke(app, ["stats", "grants", "--by", "year", "--of", "amount"])
    assert "2020: 1 active (amount sum: 366.00)" in result.stdout


def test_no_spread_counts_each_amount_in_its_start_year(tmp_path, monkeypatch):
    monkeypatch.chdir(_spread_repo(tmp_path))
    result = runner.invoke(app, ["stats", "grants", "--by", "year", "--of", "amount", "--no-spread"])
    assert "2019: 1 (amount sum: 1,461.00)" in result.stdout
    assert "2020" not in result.stdout.split("Total")[0]


def test_counting_alone_is_unchanged_by_the_default(tmp_path, monkeypatch):
    monkeypatch.chdir(_spread_repo(tmp_path))
    result = runner.invoke(app, ["stats", "grants", "--by", "year"])
    assert "2019: 1\n" in result.stdout and "active" not in result.stdout
