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
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,draft\n",
        encoding="utf-8",
    )
    return tmp_path


def test_edit_finds_by_search_and_updates(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.entries.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.cli.main.is_file_dirty", lambda *a, **k: False)

    result = runner.invoke(
        app, ["edit", "widgets", "--search", "First"], input="1\nFirst Widget (revised)\n2\ny\n"
    )

    assert result.exit_code == 0, result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "First Widget (revised)" in content
    assert ",published" in content
    assert "abc123" in content


def test_edit_prefills_wizard_with_existing_values(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)
    monkeypatch.setattr("parcours.core.entries.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.cli.main.is_file_dirty", lambda *a, **k: False)

    result = runner.invoke(
        app, ["edit", "widgets", "--search", "First"], input="1\n\n\ny\n"
    )

    assert result.exit_code == 0, result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "First Widget" in content
    assert ",draft" in content


def test_edit_with_no_category_shows_a_real_error_and_the_available_categories(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["edit", "--search", "First"])

    assert result.exit_code == 2
    assert "required" in result.stdout.lower()
    assert "Available categories" in result.stdout
    assert "widgets" in result.stdout


def test_edit_no_matches_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["edit", "widgets", "--search", "nonexistent"])

    assert result.exit_code == 0
    assert "No matching entries found" in result.stdout
    assert "Nothing selected" not in result.stdout


def test_edit_cancel_at_picker_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["edit", "widgets", "--search", "Widget"], input="\n")

    assert result.exit_code == 0
    assert "Nothing selected" in result.stdout


def test_edit_picker_survives_unknown_require_one_of_name(tmp_path, monkeypatch):
    from parcours.cli import wizard
    from parcours.core.schema import CategorySchema, FieldSpec

    schema = CategorySchema(
        name="widgets",
        fields=[FieldSpec(name="id", generated=True), FieldSpec(name="title_en")],
        require_one_of=[["title_en", "titel_fr"]],
    )
    monkeypatch.setattr(wizard.typer, "prompt", lambda *a, **k: "1")
    monkeypatch.setattr(wizard.typer, "echo", lambda *a, **k: None)

    assert wizard.pick_row(schema, [{"id": "abc123", "title_en": "A"}])["id"] == "abc123"


# --- Readable keys. `edit` prompts: pick, title_en, title_fr, venue, date, key, review.

_VIDE = "vide-2009,,Vide,,Oboro,2009\n"


def _edit(repo, answers, category="shows", search="Oboro"):
    result = runner.invoke(app, ["edit", category, "--search", search], input=answers)
    assert result.exit_code == 0, result.stdout
    return result.stdout


def test_edit_offers_the_new_key_and_enter_uses_it(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_VIDE)
    out = _edit(repo, "1\n\nPlein\n\n\n\ny\n")
    assert "Key: vide-2009 → plein-2009\n  1. use the new key\n  2. keep the current one\n  3. type another\n" in out
    assert "id: vide-2009 → plein-2009" in out.split("Review:")[1]
    assert rows_of(repo, "shows") == ["plein-2009,,Plein,,Oboro,2009"]
    assert last_message(repo) == "Edited shows entry plein-2009 (was vide-2009)"


def test_a_kept_key_is_not_questioned_again(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_VIDE)
    _edit(repo, "1\n\nPlein\n\n\n2\ny\n")
    assert ids_of(repo, "shows") == ["vide-2009"]
    out = _edit(repo, "1\n\nTrop plein\n\n\n\ny\n")
    assert "Key:" not in out
    assert "id [vide-2009]" in out
    assert ids_of(repo, "shows") == ["vide-2009"]


def test_edit_can_type_another_key(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_VIDE + "taken,,Autre,,Avatar,2010\n")
    out = _edit(repo, "1\n\nPlein\n\n\n3\nTaken\nmine\ny\n")
    assert "'taken' is already used" in out
    assert ids_of(repo, "shows") == ["mine", "taken"]


def test_edit_can_rename_when_nothing_else_changes(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_VIDE)
    out = _edit(repo, "1\n\n\n\n\nmine\ny\n")
    assert "id [vide-2009]" in out
    assert ids_of(repo, "shows") == ["mine"]


def test_edit_id_flag_prefills_the_key(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=_VIDE)
    result = runner.invoke(app, ["edit", "shows", "--search", "Oboro", "--id", "mine"], input="1\n\n\n\n\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert ids_of(repo, "shows") == ["mine"]


def test_edit_a_given_key_keeps_it_by_default(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, press="exemple2024,Old\n")
    _edit(repo, "1\n\nNew\ny\n", category="press", search="Old")
    assert rows_of(repo, "press") == ["exemple2024,New"]


def test_edit_and_delete_refuse_a_shared_id(tmp_path, monkeypatch):
    shows = "twice,Absences,,,Oboro,2009\ntwice,Vide,,,Avatar,2010\n"
    repo = key_repo(tmp_path, monkeypatch, shows=shows)
    for command in ("edit", "delete"):
        result = runner.invoke(app, [command, "shows", "--search", "Oboro"], input="1\n")
        assert result.exit_code == 1
        assert "share the id 'twice'" in result.stdout
    assert ids_of(repo, "shows") == ["twice", "twice"]


def test_edit_does_not_report_a_publication_as_its_own_duplicate(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, press="exemple2024,Old\n")
    path = repo / "categories" / "press.yaml"
    path.write_text(
        path.read_text(encoding="utf-8") + "handler: publications\noptions: {json: library.json}\n", encoding="utf-8")
    (repo / "library.json").write_text('[{"id": "exemple2024", "DOI": "10.1/x"}]', encoding="utf-8")
    out = _edit(repo, "1\n\nNew\ny\n", category="press", search="Old")
    assert "duplicates" not in out
    assert rows_of(repo, "press") == ["exemple2024,New"]


def test_edit_a_row_without_id_gives_it_one(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=",,Vide,,Oboro,2009\n")
    out = _edit(repo, "1\n\n\n\n\n\ny\n")
    assert "None" not in out
    assert ids_of(repo, "shows") == ["vide-2009"]
