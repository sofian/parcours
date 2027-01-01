"""The entry form meeting names and words the data repo doesn't know."""

import pytest

from parcours.cli.form import EntryForm, FormContext
from parcours.cli.form_widgets import Ask, NamePanel
from parcours.core.data import load_category_rows
from parcours.core.entries import add_entry, edit_entry
from parcours.core.glossaries import load_glossaries
from parcours.core.handlers import load_handler
from parcours.core.handlers.base import HandlerContext
from parcours.core.keys import KeySettings
from parcours.core.schema import load_all_schemas
from parcours.core.vocab import load_vocab

from key_fixtures import git

from .test_form import drive, press, screen_text, settle, type_text

SHOWS = """
name: shows
key: "{title:2}"
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: venue, glossary: organization}
  - {name: role, glossary: role}
  - {name: city, glossary: city}
  - {name: note}
"""
LABS = """
name: labs
key: given
provides: {glossary: organization, name: name}
fields:
  - {name: id, generated: true}
  - {name: name_en}
  - {name: name_fr}
  - {name: type, vocab: lab_type}
  - {name: url, collapsed: true}
"""
ROW = "s1,Absences,Galerie Exemple,Curator,,\n"


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    for path, text in {
        "parco.yaml": "{}\n", "vocab.yaml": "lab_type: [university, gallery]\n",
        "categories/shows.yaml": SHOWS, "categories/labs.yaml": LABS,
        "entries/shows.csv": "id,title_en,venue,role,city,note\n" + ROW,
        "entries/labs.csv": "id,name_en,name_fr,type,url\nEXL,Example Lab,Labo Exemple,university,\n",
        "entries/translations.csv": "id,category,en,fr\nCurator,role,Curator,Commissaire\n",
    }.items():
        (tmp_path / path).write_text(text, encoding="utf-8")
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "ada@example.com")
    git(tmp_path, "config", "user.name", "Ada Exemple")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "Start")
    return tmp_path


def make(repo, prefill=None, original=None, save=None):
    schemas = load_all_schemas(repo / "categories")
    schema = schemas["shows"]
    context = FormContext(
        data_dir=repo, schema=schema, schemas=schemas, vocab=load_vocab(repo / "vocab.yaml"),
        handler=load_handler(schema, HandlerContext(data_dir=repo)), settings=KeySettings(),
        rows=load_category_rows(repo, "shows"), glossaries=load_glossaries(repo, schemas),
    )

    def write(result):
        if original is None:
            add_entry(repo, schema, result.values, key=result.key, additions=result.additions)
        else:
            edit_entry(repo, schema, original["id"], result.values, new_id=result.key, additions=result.additions)

    return EntryForm(context, {**(original or {}), **(prefill or {})}, original, save or write)


def lines(repo, name):
    return (repo / "entries" / f"{name}.csv").read_text(encoding="utf-8").splitlines()


def subjects(repo):
    return git(repo, "log", "--format=%s").splitlines()


def panel_of(form):
    assert isinstance(form.screen, NamePanel)
    return form.screen


def test_a_new_organization_shows_a_hint_and_a_known_one_does_not(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "Fonderie Inventée")
        assert form.note("venue") == "New organization. F3 adds its names"
        await press(pilot, "down")
        assert form.note("venue") == "New organization. F3 adds its names" and form.current == "role"
        for known in ("exl", "Galerie Exemple"):   # has a row; used by another entry
            form.control("venue").store(known)
            await settle(pilot)
            assert form.note("venue") == ""
    drive(make(repo), scenario)


def test_the_hint_follows_a_likely_misspelling(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "Galerie Exempl")
        await press(pilot, "escape", "down")
        assert form.note("venue") == "New name. Similar: Galerie Exemple. New organization? F3 adds its names"
    drive(make(repo), scenario)


def test_f3_adds_the_names_with_the_entry(repo):
    async def scenario(form, pilot):
        await type_text(pilot, "Void")
        await press(pilot, "down")
        await type_text(pilot, "NEW")
        await press(pilot, "f3")
        panel = panel_of(form)
        assert "New organization: NEW" in screen_text(form)
        assert panel.values() == {"name_en": "", "name_fr": "", "type": ""}   # capitals: an acronym
        await type_text(pilot, "New Lab")
        await press(pilot, "enter")
        await type_text(pilot, "Nouveau labo")
        await press(pilot, "ctrl+s")
        assert form.current == "venue" and lines(repo, "labs")[1:] == ["EXL,Example Lab,Labo Exemple,university,"]
        assert form.note("venue") == "New organization, with its names. F3 changes them"
        await press(pilot, "ctrl+s")
    result = drive(make(repo), scenario)
    assert [a.values for a in result.additions] == [{"name_en": "New Lab", "name_fr": "Nouveau labo", "type": ""}]
    assert lines(repo, "shows")[-1] == "void,Void,NEW,,,"
    assert lines(repo, "labs")[-1] == "NEW,New Lab,Nouveau labo,,"
    assert subjects(repo) == ["Added shows entry void", "Start"]


def test_the_panel_opens_again_as_it_was_left(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "Example Hall")
        await press(pilot, "f3")
        assert panel_of(form).values()["name_fr"] == "Example Hall"   # a full name: most of the work is done
        panel_of(form).control("name_fr").store("Salle Exemple")
        await press(pilot, "ctrl+s", "f3")
        assert panel_of(form).values()["name_fr"] == "Salle Exemple"
        await press(pilot, "escape")                                  # leaves what was accepted
        await press(pilot, "f3")
        assert panel_of(form).values()["name_fr"] == "Salle Exemple"
    drive(make(repo), scenario)


@pytest.mark.parametrize("field, value", [("title_en", "Void"), ("city", "Exempleville"), ("venue", "EXL"), ("venue", "")])
def test_f3_does_nothing_without_a_new_name(repo, field, value):
    async def scenario(form, pilot):
        form.go_to(field)
        await press(pilot, "f3")
        assert form.current == field and not isinstance(form.screen, NamePanel)
    drive(make(repo, {field: value}), scenario)


def test_leaving_a_new_word_asks_for_its_translation_once(repo):
    async def scenario(form, pilot):
        form.go_to("role")
        await type_text(pilot, "Juror")
        await press(pilot, "down")
        assert panel_of(form).values() == {"en": "Juror", "fr": "Juror"}
        await press(pilot, "down")
        await press(pilot, *["backspace"] * 5)
        await type_text(pilot, "Membre du jury")
        await press(pilot, "enter")                 # the last line: accepts
        assert form.current == "city"               # and goes where it was going
        await press(pilot, "up", "down")
        assert form.current == "city"
        await press(pilot, "ctrl+s")
    drive(make(repo, {"title_en": "Void"}), scenario)
    assert lines(repo, "translations")[-1] == "Juror,role,Juror,Membre du jury"
    assert lines(repo, "shows")[-1] == "void,Void,,Juror,,"
    assert subjects(repo) == ["Added shows entry void", "Start"]


def test_a_skipped_word_is_not_asked_about_again(repo):
    async def scenario(form, pilot):
        form.go_to("role")
        await type_text(pilot, "Juror")
        await press(pilot, "down", "escape")
        assert form.current == "city" and form.note("role") == "No translation. F3 adds it"
        await press(pilot, "up", "down", "ctrl+s")
    result = drive(make(repo, {"title_en": "Void"}), scenario)
    assert result.additions == [] and len(lines(repo, "translations")) == 2
    assert lines(repo, "shows")[-1] == "void,Void,,Juror,,"


def test_a_word_needs_both_languages(repo):
    async def scenario(form, pilot):
        form.go_to("role")
        await type_text(pilot, "Juror")
        await press(pilot, "down")
        panel_of(form).control("fr").store("")
        await press(pilot, "ctrl+s")
        assert "Fill in both languages, or Esc to skip." in screen_text(form)
        assert panel_of(form).values() == {"en": "Juror", "fr": ""}
    drive(make(repo), scenario)


def test_saving_from_a_new_word_asks_then_saves(repo):
    async def scenario(form, pilot):
        form.go_to("role")
        await type_text(pilot, "Juror")
        await press(pilot, "ctrl+s")
        assert panel_of(form) and len(lines(repo, "shows")) == 2
        await press(pilot, "ctrl+s")
    drive(make(repo, {"title_en": "Void"}), scenario)
    assert lines(repo, "translations")[-1] == "Juror,role,Juror,Juror"
    assert lines(repo, "shows")[-1] == "void,Void,,Juror,,"


def test_clicking_elsewhere_asks_too(repo):
    async def scenario(form, pilot):
        form.go_to("role")
        await type_text(pilot, "Juror")
        await pilot.click("#field-note")
        await settle(pilot)
        assert panel_of(form)
        await press(pilot, "ctrl+s")
        assert form.current == "note"
    drive(make(repo), scenario)


def test_names_of_a_value_changed_since_are_dropped(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "NEW")
        await press(pilot, "f3", "ctrl+s")
        form.control("venue").store("EXL")
        await press(pilot, "ctrl+s")
    result = drive(make(repo, {"title_en": "Void"}), scenario)
    assert result.additions == [] and len(lines(repo, "labs")) == 2


def test_cancelling_the_entry_writes_nothing(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "NEW")
        await press(pilot, "f3", "ctrl+s", "escape")
        assert isinstance(form.screen, Ask)
        await press(pilot, "right", "enter")
    assert drive(make(repo), scenario) is None
    assert git(repo, "status", "--porcelain") == "" and subjects(repo) == ["Start"]


def test_a_refused_save_keeps_the_names(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "NEW")
        await press(pilot, "f3")
        await type_text(pilot, "New Lab")
        await press(pilot, "ctrl+s")
        (repo / "entries" / "shows.csv").write_text(
            "id,title_en,venue,role,city,note\n" + ROW + "void,Other,,,,\n", encoding="utf-8")   # by another program
        await press(pilot, "ctrl+s")
        assert form.return_value is None and "already used" in screen_text(form)
        form.go_to("venue")
        await press(pilot, "f3")
        assert panel_of(form).values()["name_en"] == "New Lab"
        await press(pilot, "escape", "ctrl+s")
    drive(make(repo, {"title_en": "Void"}), scenario)
    assert lines(repo, "labs")[-1].startswith("NEW,New Lab")


def test_a_name_added_meanwhile_is_used_as_it_is(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "NEW")
        await press(pilot, "f3", "ctrl+s")
        with open(repo / "entries" / "labs.csv", "a", encoding="utf-8") as fh:
            fh.write("NEW,Theirs,Le leur,,\n")
        await press(pilot, "ctrl+s")
        assert "already used" in screen_text(form) and form.current == "venue" and form.note("venue") == ""
        await press(pilot, "ctrl+s")
    assert drive(make(repo, {"title_en": "Void"}), scenario).additions == []
    assert lines(repo, "labs")[-1] == "NEW,Theirs,Le leur,,"


def test_editing_asks_only_about_what_changed(repo):
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    original = load_category_rows(repo, "shows")[0]
    async def scenario(form, pilot):
        form.go_to("role")
        await press(pilot, "down")
        assert form.current == "city"     # an older word, left alone
        await press(pilot, "up", "f3")
        panel_of(form).control("fr").store("Commissaire")
        await press(pilot, "ctrl+s", "ctrl+s")
    drive(make(repo, original=original), scenario)
    assert lines(repo, "translations")[-1] == "Curator,role,Curator,Commissaire"


def test_the_panel_fits_a_small_terminal(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "Example Hall")
        await press(pilot, "f3")
        text = screen_text(form)
        for part in ("New organization: Example Hall", "Name (en)", "Name (fr)", "Type", "Add", "Skip"):
            assert part in text
    drive(make(repo), scenario, size=(80, 24))


def test_a_word_with_a_semicolon_can_be_translated_and_saved(repo):
    async def scenario(form, pilot):
        form.go_to("role")
        await type_text(pilot, "Juror; chair")
        await press(pilot, "down", "ctrl+s", "ctrl+s")
    drive(make(repo, {"title_en": "Void"}), scenario)
    assert lines(repo, "translations")[-1] == "Juror; chair,role,Juror; chair,Juror; chair"
    assert lines(repo, "shows")[-1] == "void,Void,,Juror; chair,,"


def test_ctrl_q_over_the_panel_loses_nothing(repo):
    async def scenario(form, pilot):
        form.go_to("venue")
        await type_text(pilot, "NEW")
        await press(pilot, "f3")
        await type_text(pilot, "New Lab")
        await press(pilot, "ctrl+q", "ctrl+s")
        assert form.note("venue") == "New organization, with its names. F3 changes them"
        await press(pilot, "ctrl+s")
    drive(make(repo, {"title_en": "Void"}), scenario)
    assert lines(repo, "labs")[-1].startswith("NEW,New Lab")
