"""Help shown for bare, incomplete and invalid command lines."""

import tomllib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parcours.cli.main import app

runner = CliRunner()


@pytest.fixture
def data_repo(tmp_path, monkeypatch):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text(
        "name: grants\nhandler: generic\nfields:\n  - {name: id, generated: true}\n  - {name: funder}\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize("args", [
    [], ["add"], ["edit"], ["delete"], ["build"], ["query"], ["refresh"], ["import"], ["import", "ccv"],
    ["translation"], ["translation", "add"], ["translation", "edit"], ["translation", "delete"],
])
def test_bare_command_shows_its_help_without_an_error(data_repo, args):
    result = runner.invoke(app, args)

    assert " ".join(["Usage:", "root", *args]) in result.stdout
    assert "Show this message and exit" in result.stdout
    assert "Missing" not in result.output
    assert "Error" not in result.output


def test_bare_add_lists_the_categories(data_repo):
    assert "Categories: grants" in runner.invoke(app, ["add"]).stdout


@pytest.mark.parametrize("args, usage, error", [
    (["nope"], "Usage: root [OPTIONS] COMMAND", "No such command 'nope'"),
    (["--nope"], "Usage: root [OPTIONS] COMMAND", "No such option: --nope"),
    (["refresh", "nope"], "Usage: root refresh", "No such command 'nope'"),
    (["lint", "--nope"], "Usage: root lint", "No such option: --nope"),
    (["build", "--force"], "Usage: root build", "Missing option '--profile'"),
])
def test_invalid_command_line_shows_help_then_the_error(data_repo, args, usage, error):
    result = runner.invoke(app, args)

    assert result.exit_code == 2
    # On stderr, so redirected output never ends up holding a help page.
    assert result.stdout == ""
    assert result.stderr.count("Usage:") == 1
    assert "Show this message and exit" in result.stderr
    assert result.stderr.index(usage) < result.stderr.index(error)


def test_incomplete_command_shows_the_named_categorys_fields(data_repo):
    result = runner.invoke(app, ["edit", "grants"])

    assert result.exit_code == 2
    assert "Fields in 'grants': id, funder" in result.stderr
    assert "Missing option '--search'" in result.stderr


def test_category_used_as_a_command_points_to_the_category_commands(data_repo):
    result = runner.invoke(app, ["grants"])

    assert result.exit_code == 2
    assert "'grants' is a category" in result.stderr
    assert "parco list grants" in result.stderr


def test_bare_parco_works_outside_a_data_repo(tmp_path, monkeypatch):
    monkeypatch.setattr("parcours.cli.discovery.find_data_repo", lambda: (_ for _ in ()).throw(RuntimeError))
    assert "Usage: root" in runner.invoke(app, []).stdout
    assert "No such command" in runner.invoke(app, ["grants"]).stderr


def test_parcours_is_installed_as_an_alias_of_parco():
    pyproject = Path(__file__).parents[2] / "pyproject.toml"
    scripts = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["scripts"]

    assert scripts["parcours"] == scripts["parco"]
