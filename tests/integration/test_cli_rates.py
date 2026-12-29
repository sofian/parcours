import subprocess

from typer.testing import CliRunner

from parcours.cli.main import app

runner = CliRunner()

_ECB_CSV = """Date,USD,CAD,
2020-03-02,1.12,1.48,
2020-01-31,1.10,1.45,
2020-01-02,1.10,1.45,
"""


def _setup_grants_repo(tmp_path, rates=None, git=False):
    (tmp_path / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text("""
name: grants
handler: generic
fields:
  - {name: id, generated: true}
  - {name: funder}
  - {name: role}
  - {name: start_date, type: date, precision: year}
  - {name: amount, type: number}
  - {name: currency, default: $currency.default}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "grants.csv").write_text(
        "id,funder,role,start_date,amount,currency\n"
        "g1,FRQSC,pi,2020,1000,CAD\n"
        "g2,Fondation,pi,2020-01,1100,USD\n"
        "g3,FRQSC,co-pi,2021,500,\n"
        "g4,CALQ,pi,2019,,\n",
        encoding="utf-8",
    )
    if rates is not None:
        (tmp_path / "reference").mkdir()
        (tmp_path / "reference" / "rates.csv").write_text(rates, encoding="utf-8")
    if git:
        for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "test@example.com"],
                    ["git", "config", "user.name", "Test"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "init"]):
            subprocess.run(cmd, cwd=tmp_path, check=True, capture_output=True)
    return tmp_path


_RATES = "month,from,to,rate\n2020-01,EUR,USD,1.1\n2020-01,EUR,CAD,1.45\n"


def test_stats_sums_the_converted_amount(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_grants_repo(tmp_path, rates=_RATES))
    result = runner.invoke(app, ["stats", "grants", "--sum", "amount_cad"])
    assert result.exit_code == 0, result.output
    assert "Total: 4" in result.stdout
    assert "amount_cad: 2,950.00" in result.stdout     # 1000 + 1450 + 500
    assert "1 entry with no amount_cad" in result.stdout


def test_stats_sums_per_group(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_grants_repo(tmp_path, rates=_RATES))
    result = runner.invoke(app, ["stats", "grants", "--by", "funder", "--sum", "amount_cad", "--filter", "role=pi"])
    assert result.exit_code == 0, result.output
    assert "Fondation: 1 (amount_cad sum: 1,450.00)" in result.stdout
    assert "FRQSC: 1 (amount_cad sum: 1,000.00)" in result.stdout
    assert "amount_cad: 2,450.00" in result.stdout


def test_stats_sums_a_stored_number_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_grants_repo(tmp_path, rates=_RATES))
    result = runner.invoke(app, ["stats", "grants", "--sum", "amount", "--filter", "currency=CAD"])
    assert result.exit_code == 0, result.output
    assert "amount: 1,000.00" in result.stdout


def test_stats_rejects_summing_a_non_numeric_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_grants_repo(tmp_path, rates=_RATES))
    result = runner.invoke(app, ["stats", "grants", "--sum", "funder"])
    assert result.exit_code == 2
    assert "not a number field" in result.output


def test_stats_fetches_missing_rates_on_demand_and_commits_them(tmp_path, monkeypatch):
    repo = _setup_grants_repo(tmp_path, git=True)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.rates.fetch_ecb_history", lambda: _ECB_CSV)
    result = runner.invoke(app, ["stats", "grants", "--sum", "amount_cad"])
    assert result.exit_code == 0, result.output
    assert "amount_cad: 2,950.00" in result.stdout
    assert "Fetched exchange rates" in result.output
    log = subprocess.run(["git", "log", "--format=%s", "-1"], cwd=repo, capture_output=True, text=True).stdout
    assert log.strip() == "Updated exchange rates"


def test_stats_reports_amounts_it_still_cannot_convert(tmp_path, monkeypatch):
    def _offline():
        raise OSError("network unreachable")

    monkeypatch.chdir(_setup_grants_repo(tmp_path))
    monkeypatch.setattr("parcours.core.rates.fetch_ecb_history", _offline)
    result = runner.invoke(app, ["stats", "grants", "--sum", "amount_cad"])
    assert result.exit_code == 0, result.output
    assert "amount_cad: 1,500.00" in result.stdout     # the CAD amounts only
    assert "network unreachable" in result.output
    assert "1 amount could not be converted" in result.output


def test_refresh_rates_appends_and_commits(tmp_path, monkeypatch):
    repo = _setup_grants_repo(tmp_path, git=True)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.rates.fetch_ecb_history", lambda: _ECB_CSV)
    result = runner.invoke(app, ["refresh", "rates"])
    assert result.exit_code == 0, result.output
    assert "Added 2 exchange rate(s) for 2020-01" in result.stdout
    assert (repo / "reference" / "rates.csv").is_file()
    again = runner.invoke(app, ["refresh", "rates"])
    assert "already up to date" in again.stdout


def test_refresh_rates_does_not_commit_a_rates_file_that_had_hand_edits(tmp_path, monkeypatch):
    repo = _setup_grants_repo(tmp_path, rates="month,from,to,rate\n", git=True)
    (repo / "reference" / "rates.csv").write_text("month,from,to,rate\n2019-12,EUR,USD,1.11\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.rates.fetch_ecb_history", lambda: _ECB_CSV)
    result = runner.invoke(app, ["refresh", "rates"])
    assert result.exit_code == 0, result.output
    assert "not committed" in result.stdout
    log = subprocess.run(["git", "log", "--format=%s", "-1"], cwd=repo, capture_output=True, text=True).stdout
    assert log.strip() == "init"


def test_refresh_rates_reports_a_failed_download(tmp_path, monkeypatch):
    def _offline():
        raise OSError("network unreachable")

    monkeypatch.chdir(_setup_grants_repo(tmp_path))
    monkeypatch.setattr("parcours.core.rates.fetch_ecb_history", _offline)
    result = runner.invoke(app, ["refresh", "rates"])
    assert result.exit_code == 1
    assert "network unreachable" in result.output


def test_query_exposes_the_converted_amount_column(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_grants_repo(tmp_path, rates=_RATES))
    result = runner.invoke(app, ["query", "SELECT id, amount_cad FROM grants ORDER BY id", "--format", "csv"])
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == ["id,amount_cad", "g1,1000.0", "g2,1450.0", "g3,500.0", "g4,"]


def test_query_and_handler_agree_on_converted_amounts(tmp_path, monkeypatch):
    from parcours.core.data import load_category_rows, run_select_query
    from parcours.core.handlers import load_handler
    from parcours.core.handlers.base import HandlerContext
    from parcours.core.schema import load_category_schema

    repo = _setup_grants_repo(tmp_path, rates=_RATES)
    handler = load_handler(load_category_schema(repo / "categories" / "grants.yaml"), HandlerContext(data_dir=repo))
    by_handler = {row["id"]: handler.derive(row).get("amount_cad") for row in load_category_rows(repo, "grants")}
    _, rows = run_select_query(repo, "SELECT id, amount_cad FROM grants")
    by_sql = {row["id"]: (f"{row['amount_cad']:.2f}" if row["amount_cad"] is not None else None) for row in rows}
    assert by_sql == by_handler


def test_stats_says_so_when_a_group_has_no_amounts(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_grants_repo(tmp_path, rates=_RATES))
    result = runner.invoke(app, ["stats", "grants", "--by", "funder", "--sum", "amount_cad"])
    assert "CALQ: 1 (no amount_cad)" in result.stdout
