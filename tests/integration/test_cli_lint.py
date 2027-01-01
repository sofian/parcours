from typer.testing import CliRunner

from parcours.cli.main import app

from key_fixtures import ids_of, key_repo, rows_of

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
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\nwidgets,section,Widgets,Widgets\n", encoding="utf-8")
    return tmp_path


def test_lint_command_reports_no_issues_with_exit_code_zero(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["lint"])

    assert result.exit_code == 0
    assert "No lint issues found" in result.stdout


def test_lint_command_reports_issues_with_nonzero_exit_code(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["lint"])

    assert result.exit_code == 1
    assert "title_en" in result.stdout


def test_lint_command_fails_clearly_with_no_data_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path / "empty_home")

    result = runner.invoke(app, ["lint"])

    assert result.exit_code == 2
    assert "No data repo found" in result.stdout


def test_lint_command_exits_2_with_clear_message_on_missing_vocab_file(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")
    (repo / "vocab.yaml").unlink()
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["lint"])

    assert result.exit_code == 2
    assert "Config error" in result.stdout


def test_lint_command_accepts_a_category_filter(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["lint", "widgets"])

    assert result.exit_code == 0


def test_lint_command_reports_a_glossary_warning_but_exits_zero(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
  - {name: location, glossary: location}
""", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text(
        "id,title_en,status,location\nwidget-1,A Widget,draft,Montreal\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["lint"])

    assert result.exit_code == 0, result.stdout
    assert "WARNING" in result.stdout
    assert "Montreal" in result.stdout


def _on_terminal(monkeypatch):
    monkeypatch.setattr("parcours.cli.main._can_ask", lambda: True)


def _mock_git(monkeypatch):
    monkeypatch.setattr("parcours.core.entries.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.core.spellings.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.spellings.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.core.translations.git_commit", lambda *a, **k: None)
    monkeypatch.setattr("parcours.core.translations.is_file_dirty", lambda *a, **k: False)
    monkeypatch.setattr("parcours.cli.main.is_file_dirty", lambda *a, **k: False)


def test_fix_asks_fixes_a_blank_required_field(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)

    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="\nNew Title\ny\n")

    assert result.exit_code == 0, result.stdout
    assert "1 row(s) fixed" in result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "New Title" in content


def test_fix_asks_adds_a_translation_for_a_glossary_warning(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: widget_status}
  - {name: location, glossary: location}
""", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text(
        "id,title_en,status,location\nwidget-1,A Widget,draft,Montreal\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)

    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="\nMontreal\nMontréal\n")

    assert result.exit_code == 0, result.stdout
    assert "1 translation(s) added" in result.stdout
    translations = (repo / "entries" / "translations.csv").read_text(encoding="utf-8")
    assert "Montreal,location,Montreal,Montréal" in translations
    # The row itself is untouched — only translations.csv changed.
    widgets = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "Montreal" in widgets


def test_fix_asks_skip_leaves_the_issue_unresolved(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)

    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="s\n")

    assert result.exit_code == 0, result.stdout
    assert "0 row(s) fixed, 1 issue(s) skipped" in result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "widget-1,,draft" in content


def test_fix_asks_quit_stops_processing_remaining_rows(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nwidget-1,,draft\nwidget-2,,draft\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)

    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="q\n")

    assert result.exit_code == 0, result.stdout
    content = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert "widget-1,,draft" in content
    assert "widget-2,,draft" in content


def test_fix_fills_blank_ids_then_lints(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\n,A Widget,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)

    result = runner.invoke(app, ["lint", "--fix"])

    assert result.exit_code == 0, result.stdout
    assert "Generated 1 missing id(s) in widgets" in result.stdout
    assert "No lint issues found" in result.stdout
    row = (repo / "entries" / "widgets.csv").read_text(encoding="utf-8").splitlines()[1]
    assert len(row.split(",")[0]) == 6


def test_fix_reports_a_file_left_alone_because_it_is_open(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\n,A Widget,draft\n", encoding="utf-8")
    (repo / "entries" / ".~lock.widgets.csv#").write_text("lock", encoding="utf-8")
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)

    result = runner.invoke(app, ["lint", "--fix"])

    assert result.exit_code == 1
    assert "widgets.csv is open in another program" in result.stdout


def test_fix_asks_proposes_a_new_key_like_edit(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows="void,Void,,,Oboro,\n")
    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="f\n2009\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "Key: void → void-2009" in result.stdout
    assert rows_of(repo, "shows") == ["void-2009,Void,,,Oboro,2009"]


def test_fix_asks_no_key_when_it_still_fits(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows="void-2009,Void,,,,2009\n")
    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="f\nOboro\ny\n")
    assert result.exit_code == 0, result.stdout
    assert rows_of(repo, "shows") == ["void-2009,Void,,,Oboro,2009"]


def test_fix_asks_for_another_key_when_two_differ_only_by_case(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, press="exemple2024,A\nExemple2024,B\n")
    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="f\nexemple2025\ny\n")
    assert result.exit_code == 0, result.stdout
    assert ids_of(repo, "press") == ["exemple2024", "exemple2025"]


def test_fix_asks_leaves_a_duplicated_id_to_the_csv(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows="twice,Void,Vide,,Oboro,2009\ntwice,Vide,,,Avatar,2010\n")
    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="")
    assert result.exit_code == 0, result.stdout
    assert "entries/shows.csv" in result.stdout
    assert ids_of(repo, "shows") == ["twice", "twice"]


def test_fix_writes_readable_ids_and_reports_missing_given_keys(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch, shows=",Absences,,,Oboro,2009\n", press=",A note\n")
    result = runner.invoke(app, ["lint", "--fix"])
    assert result.exit_code == 1
    assert ids_of(repo, "shows") == ["absences-2009"]
    assert "type its key in entries/press.csv" in result.stdout


def test_fix_asks_for_the_field_of_a_name_that_looks_wrong(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "widgets.yaml").write_text("""
name: widgets
fields:
  - {name: id, generated: true}
  - {name: city, glossary: city}
  - {name: country, glossary: country}
""", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text(
        "id,city,country\nw1,Exempleville,Canada\nw2,Exempleville,Canada\nw3,Exemplevile,Canda\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)

    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"], input="1\nf\nCanada\ny\n")

    assert result.exit_code == 0, result.stdout
    assert "1 row(s) fixed" in result.stdout and "0 translation(s) added" in result.stdout
    assert (repo / "entries" / "widgets.csv").read_text(encoding="utf-8").splitlines()[-1] == "w3,Exempleville,Canada"
    assert runner.invoke(app, ["lint"]).stdout.strip() == "No lint issues found."


def test_fix_asks_names_the_command_for_a_leftover_translation(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "labs.yaml").write_text(
        "name: labs\nkey: given\nprovides: {glossary: organization, name: name}\n"
        "fields: [{name: id, generated: true}, {name: name_en}, {name: name_fr}]\n", encoding="utf-8")
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\nEXL,organization,Lab,Labo\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    _on_terminal(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"])
    assert "belongs in labs.csv" in result.stdout and "parco translation delete" in result.stdout


def test_fix_asks_nothing_outside_a_terminal(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\n,A Widget,draft\nw2,,draft\n", encoding="utf-8")
    monkeypatch.chdir(repo)
    _mock_git(monkeypatch)
    result = runner.invoke(app, ["lint", "--fix"])
    assert result.exit_code == 1
    assert "Generated 1 missing id(s)" in result.stdout and "ERROR: widgets[w2].title_en" in result.stdout
    assert "[f]ix" not in result.stdout


def test_fix_interactive_is_gone():
    assert runner.invoke(app, ["lint", "--fix-interactive"]).exit_code == 2
