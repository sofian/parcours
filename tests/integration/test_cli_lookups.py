"""Lookups through the CLI: a grant's funder type from `organizations`
(see SPECS.md, "Lookups")."""

from typer.testing import CliRunner

from parcours.cli.main import app

from lookup_fixtures import lint_repo

runner = CliRunner()


def test_stats_groups_by_a_lookup(tmp_path, monkeypatch):
    monkeypatch.chdir(lint_repo(tmp_path, grants_rows="g1,FRQSC\ng2,Nobody\ng3,CALQ\ng4,FRQSC\n"))
    result = runner.invoke(app, ["stats", "grants", "--by", "funder_type"])
    assert result.exit_code == 0, result.output
    assert "research-council: 2" in result.stdout
    assert "arts-council: 1" in result.stdout
    assert "Total: 4" in result.stdout


def test_list_filters_on_a_lookup(tmp_path, monkeypatch):
    monkeypatch.chdir(lint_repo(tmp_path))
    result = runner.invoke(app, ["list", "grants", "--filter", "funder_type=research-council"])
    assert result.exit_code == 0, result.output
    assert "g1" in result.stdout and "g2" not in result.stdout


def test_schema_lists_a_lookup_as_derived_with_its_values(tmp_path, monkeypatch):
    monkeypatch.chdir(lint_repo(tmp_path))
    result = runner.invoke(app, ["schema", "grants"])
    assert result.exit_code == 0, result.output
    line = next(l for l in result.stdout.splitlines() if l.startswith("funder_type"))
    assert "derived" in line and "research-council" in line
