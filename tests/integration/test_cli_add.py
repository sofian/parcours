import pytest
from typer.testing import CliRunner

from parcours.cli.main import app
from parcours.cli.wizard import ask_additions

from key_fixtures import git, ids_of, key_repo, last_message, rows_of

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


# --- Readable keys: the prompts are title_en, title_fr, venue, date, id, review.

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


def test_add_asks_the_language_only_when_given_one(tmp_path, monkeypatch):
    repo = key_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["add", "shows", "--language", "fr"], input="Void\nVide\n\nOboro\n2009\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert rows_of(repo, "shows") == ["vide-2009,Void,Vide,fr,Oboro,2009"]
    result = runner.invoke(app, ["add", "shows"], input="Void\nVide\nOboro\n2010\n\ny\n")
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


# --- New names, asked with --plain -------------------------------------------

@pytest.fixture
def names_repo(tmp_path, monkeypatch):
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    for path, text in {
        "parco.yaml": "{}\n", "vocab.yaml": "lab_type: [university, gallery]\n",
        "categories/shows.yaml": "name: shows\nkey: given\nfields: [{name: id, generated: true}, "
                                 "{name: venue, glossary: organization}, {name: role, glossary: role}]\n",
        "categories/labs.yaml": "name: labs\nkey: given\nprovides: {glossary: organization, name: name}\n"
                                "fields: [{name: id, generated: true}, {name: name_en}, {name: name_fr}, {name: type, vocab: lab_type}]\n",
        "entries/shows.csv": "id,venue,role\ns1,Galerie Exemple,Curator\n",
        "entries/labs.csv": "id,name_en,name_fr,type\nEXL,Example Lab,Labo Exemple,university\n",
        "entries/translations.csv": "id,category,en,fr\nCurator,role,Curator,Commissaire\n",
    }.items():
        (tmp_path / path).write_text(text, encoding="utf-8")
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "ada@example.com")
    git(tmp_path, "config", "user.name", "Ada Exemple")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "Start")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _last(repo, name):
    return (repo / "entries" / f"{name}.csv").read_text(encoding="utf-8").splitlines()[-1]


def test_plain_add_asks_about_new_names_and_words(names_repo):
    answers = "s2\nNEW\nJuror\n" "y\nNew Lab\nNouveau labo\n2\n" "y\n\nMembre du jury\n" "y\n"
    result = runner.invoke(app, ["add", "shows", "--plain"], input=answers)
    assert result.exit_code == 0, result.stdout
    assert "'NEW' is a new organization. Add its names?" in result.stdout
    assert "'Juror' has no translation. Add it?" in result.stdout
    assert "Added shows entry s2, with organization NEW and role Juror." in result.stdout
    assert _last(names_repo, "shows") == "s2,NEW,Juror"
    assert _last(names_repo, "labs") == "NEW,New Lab,Nouveau labo,gallery"
    assert _last(names_repo, "translations") == "Juror,role,Juror,Membre du jury"
    assert git(names_repo, "log", "--format=%s").splitlines() == ["Added shows entry s2", "Start"]


def test_plain_add_can_skip_both(names_repo):
    result = runner.invoke(app, ["add", "shows", "--plain"], input="s2\nNEW\nJuror\n\n\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "Added shows entry s2." in result.stdout
    assert _last(names_repo, "labs").startswith("EXL") and _last(names_repo, "translations").startswith("Curator")


def test_plain_add_asks_nothing_about_known_or_used_names(names_repo):
    result = runner.invoke(app, ["add", "shows", "--plain"], input="s2\nGalerie Exemple\ncurator\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "Add it" not in result.stdout


def test_plain_add_refused_at_the_end_writes_nothing(names_repo):
    result = runner.invoke(app, ["add", "shows", "--plain"], input="s2\nNEW\n\ny\nNew Lab\n\n0\nn\n")
    assert "Aborted, nothing written." in result.stdout
    assert git(names_repo, "status", "--porcelain") == ""


def test_plain_add_names_the_files_with_pending_changes(names_repo):
    with open(names_repo / "entries" / "labs.csv", "a", encoding="utf-8") as fh:
        fh.write("HAND,By hand,,\n")
    result = runner.invoke(app, ["add", "shows", "--plain"], input="s2\nNEW\n\ny\nNew Lab\n\n0\ny\n")
    assert "not committed — entries/labs.csv has other pending changes" in result.stdout.replace("\n", " ")


def test_plain_edit_asks_only_about_a_changed_value(names_repo):
    (names_repo / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    result = runner.invoke(app, ["edit", "shows", "--search", "Galerie", "--plain"], input="1\n\nNEW\n\ny\nNew Lab\n\n0\ny\n")
    assert result.exit_code == 0, result.stdout
    assert "has no translation" not in result.stdout
    assert "Edited shows entry s1, with organization NEW." in result.stdout
    assert _last(names_repo, "labs") == "NEW,New Lab,,"


def test_plain_add_translates_a_word_with_a_semicolon(names_repo):
    result = runner.invoke(app, ["add", "shows", "--plain"], input="s2\n\nJuror; chair\ny\n\nJury\ny\n")
    assert result.exit_code == 0, result.stdout
    assert _last(names_repo, "translations") == "Juror; chair,role,Juror; chair,Jury"


@pytest.mark.parametrize("command, answers", [
    (["add", "shows", "--plain"], "s2\n\nJuror\ny\n\nJury\ny\n"),
    (["edit", "shows", "--search", "Galerie", "--plain"], "1\n\n\nJuror\ny\n\nJury\ny\n"),
])
@pytest.mark.parametrize("name, row, saved", [("translations", "Juror,role,Theirs,Le leur", True), ("shows", "S2,,", False)])
def test_plain_questions_survive_a_row_added_meanwhile(names_repo, monkeypatch, command, answers, name, row, saved):
    path = names_repo / "entries" / f"{name}.csv"

    def ask_then_meanwhile(*args, **kwargs):
        additions = ask_additions(*args, **kwargs)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(row + "\n")
        return additions

    monkeypatch.setattr("parcours.cli.main.ask_additions", ask_then_meanwhile)
    result = runner.invoke(app, command, input=answers)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.exception
    if command[0] == "edit" and name == "shows":
        return   # its key isn't the one taken
    assert "already used" in result.stdout
    shows = (names_repo / "entries" / "shows.csv").read_text(encoding="utf-8")
    assert ("Juror" in shows) == saved and (result.exit_code == 0) == saved
    assert path.read_text(encoding="utf-8").count("Juror,role") == (name == "translations")
