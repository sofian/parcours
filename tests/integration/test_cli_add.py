from typer.testing import CliRunner

from parcours.cli.main import app

from key_fixtures import ids_of, key_repo, last_message, rows_of

runner = CliRunner()


def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
dedup:
  - when: [{exact: title_en}]
    as: duplicate
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    return tmp_path


def test_add_writes_a_new_row_and_commits(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.entries.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.cli.main.is_file_dirty", lambda *a, **k: False)

    result = runner.invoke(app, ["add", "widgets"], input="A Widget\n1\ny\n")

    assert result.exit_code == 0, result.stdout
    assert "Added widgets entry" in result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "A Widget" in content
    assert ",draft" in content


def test_add_aborts_when_confirm_declined(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.entries.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda *a, **k: False)

    result = runner.invoke(app, ["add", "widgets"], input="A Widget\n1\nn\n")

    assert result.exit_code == 0
    assert "Aborted" in result.stdout
    assert not (repo / "entries" / "widgets.csv").exists()


def test_add_warns_on_duplicate_and_can_proceed_anyway(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nabc123,A Widget,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.entries.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.cli.main.is_file_dirty", lambda *a, **k: False)

    result = runner.invoke(app, ["add", "widgets"], input="A Widget\n1\ny\ny\n")

    assert result.exit_code == 0, result.stdout
    assert "Possible duplicates found" in result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert content.count("A Widget") == 2


def test_add_prefill_flags_are_used_as_wizard_defaults(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.entries.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.cli.main.is_file_dirty", lambda *a, **k: False)

    result = runner.invoke(
        app, ["add", "widgets", "--title_en", "Prefilled Widget"], input="\n1\ny\n"
    )

    assert result.exit_code == 0, result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "Prefilled Widget" in content


def test_add_rejects_unknown_flag(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["add", "widgets", "--nope", "x"])

    assert result.exit_code == 2
    assert "Unknown or non-writable" in result.stdout


def test_add_unknown_category_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["add", "nonexistent"])

    assert result.exit_code == 2
    assert "Unknown category" in result.stdout
    assert "widgets" in result.stdout


def test_edit_with_no_category_shows_a_real_error_and_the_available_categories(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["edit", "--search", "x"])

    assert result.exit_code == 2
    assert "required" in result.stdout.lower()
    assert "Available categories" in result.stdout
    assert "widgets" in result.stdout


def test_add_missing_vocab_file_reports_config_error(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "vocab.yaml").unlink()
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["add", "widgets"])

    assert result.exit_code == 2
    assert "Config error" in result.stdout


# --- Readable keys: the prompts are title_en, title_fr, [language], venue, date, id, review.

def test_add_proposes_a_key_and_enter_accepts_it(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["add", "shows"], input="\nTable ronde conclusive\nOboro\n2026-03\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "id [table-ronde-2026]" in result.stdout
    assert "id: table-ronde-2026" in result.stdout.split("Review:")[1]
    assert ids_of(repo, "shows") == ["table-ronde-2026"]
    assert last_message(repo) == "Added shows entry table-ronde-2026"


def test_add_explains_a_refused_key_and_asks_again(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows="my-show,Vide,,,Oboro,2009\n")
    result = runner.invoke(app, ["add", "shows"], input="Absences\n\nOboro\n2009\nMy-Show\na;b\nother\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "'my-show' is already used" in result.stdout
    assert "no ';'" in result.stdout
    assert ids_of(repo, "shows") == ["my-show", "other"]


def test_add_id_flag_prefills_the_key(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["add", "shows", "--id", "my-key"], input="Absences\n\nOboro\n2009\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert ids_of(repo, "shows") == ["my-key"]


def test_add_asks_a_given_key_first_without_default(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["add", "press"], input="exemple2024\nA note\ny\n")
    assert result.exit_code == 0, result.stdout
    assert result.stdout.index("id:") < result.stdout.index("note")
    assert rows_of(repo, "press") == ["exemple2024,A note"]


def test_add_asks_the_language_only_for_two_different_titles(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["add", "shows"], input="Void\nVide\n2\nOboro\n2009\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert rows_of(repo, "shows") == ["vide-2009,Void,Vide,fr,Oboro,2009"]
    result = runner.invoke(app, ["add", "shows"], input="Void\nVoid\nOboro\n2010\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "language:\n" not in result.stdout.split("Review:")[0]


def test_add_without_key_templates_asks_no_key(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["add", "tools"], input="Drill\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "id" not in result.stdout.split("Review:")[0]
    assert len(ids_of(repo, "tools")[0]) == 6
    assert runner.invoke(app, ["add", "tools", "--id", "x"]).exit_code == 2


def test_add_reports_a_broken_key_template(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, config="keys: {rename: maybe}")
    result = runner.invoke(app, ["add", "shows"])
    assert result.exit_code == 2
    assert "Config error" in result.stdout and "maybe" in result.stdout
    assert ids_of(repo, "shows") == []


def test_schema_tells_where_the_key_comes_from(tmp_path, monkeypatch):
    key_repo(tmp_path, monkeypatch)
    shows = runner.invoke(app, ["schema", "shows"]).stdout
    assert "Key: {title|venue:2}-{date:year}" in shows
    press = runner.invoke(app, ["schema", "press"]).stdout
    assert "Key: given (typed by hand)" in press
    assert "generated" not in next(line for line in press.splitlines() if line.startswith("id "))
    assert "Key:" not in runner.invoke(app, ["schema", "tools"]).stdout
