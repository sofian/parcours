import json
from types import SimpleNamespace

from typer.testing import CliRunner

from parcours.cli.discovery import complete_by, complete_category, complete_field, complete_filter
from parcours.cli.main import app

runner = CliRunner()


def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text("""
name: grants
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: status, required: true, vocab: grant_status}
  - {name: start_date, type: date, precision: month}
  - {name: end_date, type: date, required: true, required_unless: {status: pending}}
  - {name: country, glossary: country}
  - {name: shared, type: bool}
  - {name: comment, type: text}
require_one_of:
  - [title_en, title_fr]
""", encoding="utf-8")
    (tmp_path / "categories" / "publications.yaml").write_text("""
name: publications
handler: publications
options:
  json: reference/library.json
  type_map: {article-journal: journal-article}
fields:
  - {name: id, generated: true}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("grant_status: [awarded, declined, pending]\n", encoding="utf-8")
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "library.json").write_text(json.dumps([]), encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "grants.csv").write_text(
        "id,title_en,title_fr,status,start_date,end_date,country,shared,comment\n"
        "g1,One,,awarded,2020-01,2021-01,Canada,false,\n"
        "g2,Two,,pending,2024-01,,,,\n",
        encoding="utf-8",
    )
    return tmp_path


# --- parco schema -----------------------------------------------------------

def test_schema_without_category_lists_categories_with_entry_counts(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["schema"])

    assert result.exit_code == 0, result.stdout
    lines = result.stdout.splitlines()
    grants_line = next(line for line in lines if line.startswith("grants"))
    assert "2" in grants_line
    assert "start_date" in grants_line
    assert any(line.startswith("publications") for line in lines)
    assert "parco schema <category>" in result.stdout


def test_schema_for_a_category_shows_fields_types_and_vocab_values(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["schema", "grants"])

    assert result.exit_code == 0, result.stdout
    status_line = next(line for line in result.stdout.splitlines() if line.startswith("status"))
    assert "yes" in status_line
    assert "awarded, declined, pending" in status_line
    assert "unless status=pending" in result.stdout
    assert "glossary: country" in result.stdout
    assert "At least one of: title_en, title_fr" in result.stdout
    assert "comment" in result.stdout.split("--search")[1]


def test_schema_for_publications_includes_the_derived_type_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["schema", "publications"])

    assert result.exit_code == 0, result.stdout
    type_line = next(line for line in result.stdout.splitlines() if line.startswith("type"))
    assert "derived" in type_line
    assert "journal-article" in type_line


def test_schema_json_output(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["schema", "grants", "--format", "json"])

    assert result.exit_code == 0, result.stdout
    data = json.loads(result.stdout)
    status = next(f for f in data["fields"] if f["name"] == "status")
    assert status["values"] == ["awarded", "declined", "pending"]


def test_schema_unknown_category_suggests_a_close_match(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["schema", "grant"])

    assert result.exit_code == 2
    assert "Did you mean: grants?" in result.stdout


# --- error messages ---------------------------------------------------------

def test_unknown_filter_field_suggests_and_lists_valid_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["list", "grants", "--filter", "stauts=awarded"])

    assert result.exit_code == 2
    assert "Did you mean: status?" in result.stdout
    assert "Valid fields: id, title_en" in result.stdout
    assert "parco schema grants" in result.stdout


def test_unknown_stats_by_field_lists_year_and_derived_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["stats", "publications", "--by", "typ"])

    assert result.exit_code == 2
    assert "Did you mean: type?" in result.stdout


def test_unknown_add_flag_suggests_a_writable_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["add", "grants", "--stauts", "awarded"])

    assert result.exit_code == 2
    assert "--stauts: did you mean --status?" in result.stdout
    assert "Writable fields:" in result.stdout
    assert "id," not in result.stdout.split("Writable fields:")[1]


# --- --help -----------------------------------------------------------------

def test_help_with_a_category_lists_its_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["stats", "grants", "--help"])

    assert result.exit_code == 0, result.stdout
    assert "Fields in 'grants':" in result.stdout
    assert "status" in result.stdout
    assert "also accepts: year" in result.stdout


def test_help_of_commands_without_by_omits_the_stats_by_hint(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    for command in ("list", "add", "edit", "delete"):
        result = runner.invoke(app, [command, "grants", "--help"])

        assert result.exit_code == 0, result.stdout
        assert "Fields in 'grants':" in result.stdout
        assert "--by" not in result.stdout, command


def test_help_without_a_category_points_to_parco_schema(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(app, ["list", "--help"])

    assert result.exit_code == 0, result.stdout
    assert "parco schema" in result.stdout


def test_help_outside_a_data_repo_still_works(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PARCO_DATA_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    result = runner.invoke(app, ["stats", "grants", "--help"])

    assert result.exit_code == 0, result.stdout
    assert "parco schema" in result.stdout


# --- completion -------------------------------------------------------------

def _ctx(category):
    return SimpleNamespace(params={"category": category})


def test_complete_category(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))
    assert complete_category("gr") == ["grants"]
    assert complete_category("") == ["grants", "publications"]


def test_complete_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))
    assert complete_field(_ctx("grants"), "st") == ["status", "start_date"]


def test_complete_by_includes_year_and_derived_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))
    assert "year" in complete_by(_ctx("grants"), "")
    assert complete_by(_ctx("publications"), "ty") == ["type"]


def test_complete_filter_offers_field_names_then_vocab_values(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))
    assert complete_filter(_ctx("grants"), "sta") == ["status=", "start_date="]
    assert complete_filter(_ctx("grants"), "status=") == ["status=awarded", "status=declined", "status=pending"]
    assert complete_filter(_ctx("grants"), "status=a") == ["status=awarded"]
    assert complete_filter(_ctx("grants"), "shared=") == ["shared=true", "shared=false"]


def test_completion_is_empty_outside_a_data_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PARCO_DATA_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert complete_category("") == []
    assert complete_filter(_ctx("grants"), "") == []


def test_completion_works_end_to_end_through_the_shell_protocol(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))

    result = runner.invoke(
        app, [],
        prog_name="parco",
        env={"_PARCO_COMPLETE": "complete_bash", "COMP_WORDS": "parco stats gr", "COMP_CWORD": "2"},
    )

    assert "grants" in result.stdout


def test_complete_filter_offers_derived_fields_and_their_values(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))
    assert complete_filter(_ctx("publications"), "ty") == ["type="]
    assert complete_filter(_ctx("publications"), "type=") == ["type=journal-article"]


def test_complete_field_offers_derived_fields_for_order_by(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_data_repo(tmp_path))
    assert complete_field(_ctx("publications"), "ty") == ["type"]


def test_schema_shows_the_help_of_each_field(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "widgets.yaml").write_text("""
name: widgets
fields:
  - {name: id, generated: true}
  - {name: status, help: What stage it is at.}
""", encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["schema", "widgets"])
    assert result.exit_code == 0, result.stdout
    assert "status: What stage it is at." in [line.strip() for line in result.stdout.splitlines()]

    fields = json.loads(runner.invoke(app, ["schema", "widgets", "--format", "json"]).stdout)["fields"]
    assert {f["name"]: f["help"] for f in fields} == {"id": None, "status": "What stage it is at."}
