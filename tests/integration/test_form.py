"""Drives the real entry form with simulated key presses. The schema and
its values are invented."""

import asyncio
from pathlib import Path

import pytest
from textual import events

import parcours
from parcours.cli.form import EntryForm, FormContext
from parcours.cli.form_widgets import Edited
from parcours.core.data import load_category_rows
from parcours.core.entries import InvalidKey
from parcours.core.glossaries import load_glossaries
from parcours.core.handlers import load_handler
from parcours.core.handlers.base import HandlerContext
from parcours.core.keys import KeySettings
from parcours.core.schema import load_all_schemas
from parcours.core.vocab import load_vocab

TALKS = """
name: talks
fields:
  - {name: id, generated: true}
  - {name: title_en, help: What the talk is called.}
  - {name: title_fr}
  - {name: language, vocab: language, language_of: title}
  - {name: status, vocab: status, default: draft}
  - {name: kind, vocab: kind, required: true}
  - {name: hours, vocab: kind, skip_when: {kind: poster}}
  - {name: city, required: true, glossary: city}
  - {name: country, glossary: country, fill_from: city}
  - {name: start_date, type: date, precision: month, required: true, help: When it was given.}
  - {name: end_date, type: date, collapsed: true}
  - {name: shared, type: bool}
  - {name: speakers, type: person_list}
  - {name: works, titles_in: works}
  - {name: comment, type: text, collapsed: true}
require_one_of:
  - [title_en, title_fr]
dedup:
  - when: [{fuzzy: [title_en, title_fr]}, {same_year: start_date}]
    as: duplicate
"""
WORKS = """
name: works
fields:
  - {name: id, generated: true}
  - {name: title_en}
"""
VOCAB = "language: [en, fr]\nstatus: [draft, done]\nkind: [talk, poster]\n"
FILLED = {"title_en": "Void", "kind": "talk", "city": "Lyon", "start_date": "2027-05"}


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    (tmp_path / "parco.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text(VOCAB, encoding="utf-8")
    (tmp_path / "categories" / "talks.yaml").write_text(TALKS, encoding="utf-8")
    (tmp_path / "categories" / "works.yaml").write_text(WORKS, encoding="utf-8")
    return tmp_path


def write_csv(repo, name, text):
    (repo / "entries" / f"{name}.csv").write_text(text, encoding="utf-8")


def make_form(repo, prefill=None, original=None, save=None, key=None):
    schemas = load_all_schemas(repo / "categories")
    schema = schemas["talks"]
    schema.key = key
    context = FormContext(
        data_dir=repo, schema=schema, schemas=schemas, vocab=load_vocab(repo / "vocab.yaml"),
        handler=load_handler(schema, HandlerContext(data_dir=repo)), settings=KeySettings(),
        rows=load_category_rows(repo, "talks"), glossaries=load_glossaries(repo, schemas, required=False),
    )
    if original is not None:
        prefill = {**original, **(prefill or {})}
    return EntryForm(context, prefill or {}, original, save)


def drive(form, scenario, size=(80, 24)):
    """Runs `scenario(form, pilot)` in the open form; returns its result."""
    async def run():
        async with form.run_test(size=size) as pilot:
            await settle(pilot)
            await scenario(form, pilot)
            await settle(pilot)
        return form.return_value
    return asyncio.run(run())


async def settle(pilot):
    """Waits until every message is handled: `pause` alone guesses it from the CPU's use, and can guess too early."""
    await pilot.pause()
    while any(node.message_queue_size for node in [pilot.app, pilot.app.screen, *pilot.app.screen.walk_children()]):
        await pilot.pause()


async def press(pilot, *keys):
    for key in keys:
        await pilot.press(key)
        await settle(pilot)


async def type_text(pilot, text):
    """The last character is a real key press, the rest arrives at once."""
    if text[:-1]:
        pilot.app.screen.focused.post_message(events.Paste(text[:-1]))
    await press(pilot, "space" if text[-1] == " " else text[-1])


def screen_text(form):
    return "\n".join("".join(segment.text for segment in strip) for strip in form.screen._compositor.render_strips())


async def go_to(form, pilot, name):
    form.go_to(name)
    await settle(pilot)


# --- Moving -----------------------------------------------------------------

def test_moving_between_fields(repo):
    async def scenario(form, pilot):
        assert form.current == "language"          # the language comes first
        await press(pilot, "down")
        assert form.current == "title_en"
        await press(pilot, "down", "down")
        assert form.current == "status"
        await press(pilot, "up")
        assert form.current == "title_fr"
        await press(pilot, "tab")
        assert form.current == "status"
        await press(pilot, "shift+tab", "shift+tab")
        assert form.current == "title_en"
        await type_text(pilot, "Void")
        await press(pilot, "enter")
        assert form.current == "title_fr"
        assert form.values()["title_en"] == "Void"
    drive(make_form(repo), scenario)


def test_choosing_in_a_list_goes_to_the_next_field(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "kind")
        assert "choose" in screen_text(form)
        await press(pilot, "enter", "down", "down", "enter")
        assert (form.values()["kind"], form.current) == ("poster", "city")
        await go_to(form, pilot, "kind")
        await press(pilot, "space", "escape")
        assert (form.values()["kind"], form.current) == ("poster", "kind")
        assert form.is_running
    drive(make_form(repo), scenario)


def test_every_field_can_be_reached_in_a_small_window(repo):
    async def scenario(form, pilot):
        await press(pilot, "end")
        form.show_more()
        await settle(pilot)
        await go_to(form, pilot, "language")
        seen = {}
        for _ in range(30):
            if form.current:
                region = form.control(form.current).region
                seen[form.current] = form.query_one("#body").region.contains_region(region)
            await press(pilot, "tab")
        assert set(seen) == {f.name for f in form.context.schema.fields} - {"id"}
        assert all(seen.values()), seen
    drive(make_form(repo), scenario)


# --- Values -----------------------------------------------------------------

def test_blank_and_default_choices(repo):
    async def scenario(form, pilot):
        assert "default" in screen_text(form)
        assert (form.values()["language"], form.values()["status"]) == ("", "draft")
    drive(make_form(repo), scenario)

    async def on_edit(form, pilot):
        assert form.values()["status"] == ""       # an old blank stays blank
    drive(make_form(repo, original={"id": "a", **FILLED, "status": None}), on_edit)


def test_saving_a_complete_entry(repo):
    async def scenario(form, pilot):
        await press(pilot, "ctrl+s")
    result = drive(make_form(repo, FILLED), scenario)
    assert result.key is None
    assert {name: value for name, value in result.values.items() if value} == {**FILLED, "status": "draft"}
    assert list(result.values) == [
        "title_en", "title_fr", "language", "status", "kind", "hours", "city", "country", "start_date", "end_date",
        "shared", "speakers", "works", "comment",
    ]


def test_an_old_value_its_list_no_longer_has_is_kept(repo):
    original = {"id": "a", **FILLED, "status": "archived", "shared": "maybe"}

    async def scenario(form, pilot):
        await go_to(form, pilot, "status")
        assert "archived" in screen_text(form)
        await press(pilot, "ctrl+s")
    result = drive(make_form(repo, original=original), scenario)
    assert (result.values["status"], result.values["shared"]) == ("archived", "maybe")


def test_square_brackets_are_text(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "title_fr")
        await type_text(pilot, "[b]Vide[/b]")
        await go_to(form, pilot, "status")
        shown = screen_text(form)
        assert "Work [remix]" in shown and "[b]Vide[/b]" in shown and "old [x]" in shown
        await press(pilot, "ctrl+s")
    prefill = {**FILLED, "title_en": "Work [remix]", "comment": "a [note]", "status": "old [x]"}
    result = drive(make_form(repo, original={"id": "a", **prefill}), scenario)
    assert result.values["title_en"] == "Work [remix]"
    assert result.values["title_fr"] == "[b]Vide[/b]"
    assert result.values["comment"] == "a [note]"


def test_yes_and_no(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "shared")
        await press(pilot, "enter", "down", "enter", "ctrl+s")
    assert drive(make_form(repo, FILLED), scenario).values["shared"] == "true"


def test_the_chosen_language_comes_first(repo):
    def order(form):
        names = [row.field_name for row in form.query("FieldRow")]
        return [name for name in names if name.startswith("title")]

    async def scenario(form, pilot):
        await go_to(form, pilot, "language")
        await press(pilot, "enter", "down", "down", "enter")
        assert order(form) == ["title_fr", "title_en"]
        assert form.current == "title_fr"
        assert (form.values()["title_en"], form.values()["title_fr"]) == ("Void", "Vide")
        await press(pilot, "up", "enter", "up", "up", "enter")
        assert form.values()["language"] == ""
        assert order(form) == ["title_en", "title_fr"]
    drive(make_form(repo, {**FILLED, "title_fr": "Vide"}), scenario)


def test_long_text_wraps_and_enter_goes_on(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "comment")
        assert form.control("comment").size.height == 1
        form.control("comment").insert("word " * 30)
        await settle(pilot)
        assert 2 <= form.control("comment").size.height <= 4
        await press(pilot, "enter")
        assert form.current != "comment"
        assert form.values()["comment"] == ("word " * 30).strip()
        await go_to(form, pilot, "comment")
        lines = 0
        while form.current == "comment":
            await press(pilot, "up")
            lines += 1
        assert (lines, form.current) == (form.control("comment").wrapped_document.height, "end_date")
    drive(make_form(repo), scenario)


# --- Collapsed and skipped fields -------------------------------------------

def test_collapsed_fields(repo):
    async def closed(form, pilot):
        assert not form.is_shown("end_date")
        assert "More fields" in screen_text(form)
        await go_to(form, pilot, "end_date")
        assert form.is_shown("end_date")
    drive(make_form(repo), closed, size=(80, 40))

    async def opened(form, pilot):
        assert form.is_shown("end_date")
    drive(make_form(repo, {"comment": "Check the date"}), opened)


def test_a_problem_opens_the_collapsed_fields(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "end_date")
        await type_text(pilot, "soon")
        form.show_more(False)
        await settle(pilot)
        await press(pilot, "ctrl+s")
        assert (form.is_shown("end_date"), form.current) == (True, "end_date")
    assert drive(make_form(repo, FILLED), scenario) is None


def test_a_field_that_does_not_apply_disappears(repo):
    async def scenario(form, pilot):
        assert form.is_shown("hours")
        await go_to(form, pilot, "kind")
        await press(pilot, "enter", "down", "enter")
        assert not form.is_shown("hours")
        assert form.current == "city"
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, {**FILLED, "hours": "talk"}), scenario).values["hours"] == ""


# --- Problems ---------------------------------------------------------------

def test_nothing_is_flagged_before_a_field_is_left(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "start_date")
        assert form.note("start_date") == ""
        await type_text(pilot, "2027-13")
        assert form.note("start_date") == ""
        await press(pilot, "enter")
        assert "not a valid date" in form.note("start_date")
        assert form.note("city") == form.note("title_en") == ""
        await go_to(form, pilot, "start_date")
        await press(pilot, "backspace", "2")
        assert form.note("start_date") == ""        # corrected: gone at once
    drive(make_form(repo), scenario)


def test_an_invalid_value_stops_saving(repo):
    async def scenario(form, pilot):
        await press(pilot, "ctrl+s")
        assert form.current == "start_date"
        assert "not a valid date" in form.note("start_date")
    assert drive(make_form(repo, {**FILLED, "start_date": "2027-13"}), scenario) is None


def test_an_old_invalid_value_only_warns(repo):
    async def scenario(form, pilot):
        assert "not a valid date" in form.note("start_date")
        await press(pilot, "ctrl+s")
    original = {"id": "a", **FILLED, "start_date": "2027-13"}
    assert drive(make_form(repo, original=original), scenario).values["start_date"] == "2027-13"


def test_missing_values_can_wait(repo):
    async def go_back(form, pilot):
        await press(pilot, "ctrl+s")
        assert "Missing: City" in screen_text(form)
        await press(pilot, "enter")
        assert form.current == "city"
        assert "Missing" in form.note("city")
        await press(pilot, "ctrl+s", "escape")
        assert form.is_running
    assert drive(make_form(repo, {**FILLED, "city": ""}), go_back) is None

    async def save_incomplete(form, pilot):
        await press(pilot, "ctrl+s", "right", "enter")
    result = drive(make_form(repo, {**FILLED, "city": "", "title_en": ""}), save_incomplete)
    assert (result.values["city"], result.values["title_en"]) == ("", "")


def test_a_refused_save_keeps_the_form_open(repo):
    answers = ["The file is locked.", None]
    seen = []

    def save(result):
        seen.append(result.values["title_en"])
        return answers[len(seen) - 1]

    async def scenario(form, pilot):
        await press(pilot, "ctrl+s")
        assert "The file is locked." in screen_text(form)
        assert form.values()["title_en"] == "Void"
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, FILLED, save=save), scenario).values["title_en"] == "Void"
    assert seen == ["Void", "Void"]


# --- Leaving ----------------------------------------------------------------

def test_escape_leaves_an_untouched_form(repo):
    async def scenario(form, pilot):
        await press(pilot, "escape")
        assert not form.is_running
    assert drive(make_form(repo, FILLED), scenario) is None


@pytest.mark.parametrize("quit_key", ["escape", "ctrl+q"])
def test_leaving_a_changed_form_asks(repo, quit_key):
    async def scenario(form, pilot):
        await go_to(form, pilot, "title_en")
        await type_text(pilot, "Void")
        await press(pilot, quit_key, "enter")       # Keep editing
        assert form.is_running and form.values()["title_en"] == "Void"
        await press(pilot, quit_key, "right", "enter")
        assert not form.is_running
    assert drive(make_form(repo), scenario) is None


# --- Suggestions ------------------------------------------------------------

PLACES = "id,city,country\na,Lyon,France\nb,Lyon,France\nc,Lyallpur,Pakistan\nd,Montréal,Canada\n"


def test_enter_keeps_what_was_typed(repo):
    write_csv(repo, "talks", PLACES)

    async def scenario(form, pilot):
        await go_to(form, pilot, "city")
        await type_text(pilot, "Ly")
        assert form.suggestions() == ["Lyon", "Lyallpur"]
        assert "Lyallpur" in screen_text(form)
        await press(pilot, "enter")
        assert (form.values()["city"], form.current) == ("Ly", "country")
        assert form.suggestions() == []
    drive(make_form(repo), scenario)


def test_taking_a_suggestion(repo):
    write_csv(repo, "talks", PLACES)

    async def scenario(form, pilot):
        await go_to(form, pilot, "city")
        await type_text(pilot, "Ly")
        await press(pilot, "down", "up")            # back to the text
        assert form.current == "city" and form.suggestions()
        await press(pilot, "down", "down", "enter")
        assert (form.values()["city"], form.current) == ("Lyallpur", "country")
        assert form.values()["country"] == "Pakistan"
        await press(pilot, "up", "backspace")
        assert form.suggestions() == ["Lyallpur"]
        await press(pilot, "escape")
        assert form.suggestions() == [] and form.is_running
        await press(pilot, "down")
        assert form.current == "country"
    drive(make_form(repo), scenario)


def test_a_similar_known_value_is_pointed_out(repo):
    write_csv(repo, "talks", PLACES)

    async def scenario(form, pilot):
        await go_to(form, pilot, "city")
        await type_text(pilot, "Montreal")
        assert form.note("city") == ""
        await press(pilot, "enter")
        assert form.note("city") == "New name. Similar: Montréal"
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, {**FILLED, "city": ""}), scenario).values["city"] == "Montreal"


def test_the_country_follows_the_city(repo):
    write_csv(repo, "talks", PLACES)

    async def follows(form, pilot):
        await go_to(form, pilot, "city")
        await type_text(pilot, "Lyon")
        assert form.values()["country"] == "France"
        await press(pilot, "backspace", "backspace")
        assert form.values()["country"] == ""
        await type_text(pilot, "allpur")
        assert form.values()["country"] == "Pakistan"
    drive(make_form(repo), follows)

    async def by_hand(form, pilot):
        await go_to(form, pilot, "country")
        await type_text(pilot, "Elsewhere")
        await go_to(form, pilot, "city")
        await type_text(pilot, "Lyon")
        assert form.values()["country"] == "Elsewhere"
    drive(make_form(repo), by_hand)

    async def cleared(form, pilot):
        await go_to(form, pilot, "city")
        await type_text(pilot, "Lyon")
        await go_to(form, pilot, "country")
        await press(pilot, *["backspace"] * 6)
        await go_to(form, pilot, "city")
        await press(pilot, "backspace", "n")
        assert form.values()["country"] == ""
    drive(make_form(repo), cleared)


def test_walking_through_an_old_entry_fills_nothing(repo):
    write_csv(repo, "talks", PLACES)
    original = {"id": "z", **FILLED, "country": None}

    async def scenario(form, pilot):
        await go_to(form, pilot, "city")
        await press(pilot, "enter", "enter", "up", "up", "ctrl+s")
    assert drive(make_form(repo, original=original), scenario).values["country"] == ""


# --- People and works -------------------------------------------------------

PEOPLE = 'id,title_en,speakers\na,One,"Vert, Ada; Ligne, Zoé"\n'


async def type_person(form, pilot, text, *keys):
    await go_to(form, pilot, "speakers")
    await type_text(pilot, text)
    await press(pilot, *keys)


@pytest.mark.parametrize("text, keys, stored", [
    ("Rosa Sample", ["enter", "enter"], "Sample, Rosa"),
    ("Rosa Sample", ["enter", "down", "enter"], "Rosa Sample"),
    ("Sample, Rosa", ["enter"], "Sample, Rosa"),
    ("Björk", ["enter"], "Björk"),
    ("Ada Vert", ["enter"], "Vert, Ada"),            # someone already known
    ("ver", ["down", "enter"], "Vert, Ada"),
])
def test_adding_a_person(repo, text, keys, stored):
    write_csv(repo, "talks", PEOPLE)

    async def scenario(form, pilot):
        await type_person(form, pilot, text, *keys)
        assert form.values()["speakers"] == stored
        assert form.current == "speakers"            # stays, for the next person
        assert stored in screen_text(form)
        await press(pilot, "enter")
        assert form.current == "works"
    drive(make_form(repo), scenario)


def test_the_two_readings_of_a_name(repo):
    async def scenario(form, pilot):
        await type_person(form, pilot, "Rosa Sample", "enter")
        shown = screen_text(form)
        assert "family name: Sample" in shown and "keep exactly as written" in shown
        await press(pilot, "escape")
        assert form.suggestions() == [] and form.is_running
        assert form.control("speakers").pending == "Rosa Sample"
        assert form.values()["speakers"] == ""
    drive(make_form(repo), scenario)


def test_removing_people(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "speakers")
        await press(pilot, "backspace")
        assert form.values()["speakers"] == "A, One; B, Two"
        await pilot.click("#field-speakers .item")
        await settle(pilot)
        assert form.values()["speakers"] == "B, Two"
    drive(make_form(repo, {"speakers": "A, One; B, Two; C, Three"}), scenario)


@pytest.mark.parametrize("leave", ["ctrl+s", "down", "tab"])
def test_a_pending_name_is_asked_about_first(repo, leave):
    async def scenario(form, pilot):
        await type_person(form, pilot, "Rosa Sample", leave)
        assert "family name: Sample" in screen_text(form)
        await press(pilot, "enter")
        assert form.values()["speakers"] == "Sample, Rosa"
        if leave == "ctrl+s":
            assert not form.is_running
        else:
            assert form.current == "works"
    result = drive(make_form(repo, FILLED), scenario)
    if leave == "ctrl+s":
        assert result.values["speakers"] == "Sample, Rosa"


def test_a_pending_name_is_asked_about_after_a_click_elsewhere(repo):
    async def scenario(form, pilot):
        await type_person(form, pilot, "Rosa Sample")
        await pilot.click("#field-city")
        await settle(pilot)
        assert "family name: Sample" in screen_text(form)
        await press(pilot, "enter")
        assert (form.values()["speakers"], form.current) == ("Sample, Rosa", "city")
    drive(make_form(repo), scenario, size=(80, 40))


def test_an_unreadable_name_stops_saving(repo):
    async def scenario(form, pilot):
        await type_person(form, pilot, "A, B, C", "ctrl+s")
        assert form.is_running and form.current == "speakers"
        assert "A, B, C" in form.note("speakers")
        assert form.control("speakers").pending == "A, B, C"
    assert drive(make_form(repo, FILLED), scenario) is None


def test_several_names_pasted_at_once(repo):
    async def scenario(form, pilot):
        await type_person(form, pilot, "A, One; B, Two", "enter")
        assert form.values()["speakers"] == "A, One; B, Two"
    drive(make_form(repo), scenario)


def test_a_similar_person_is_pointed_out(repo):
    write_csv(repo, "talks", PEOPLE)

    async def scenario(form, pilot):
        await type_person(form, pilot, "Lignes, Zoé", "enter")
        assert form.note("speakers") == "New name. Similar: Ligne, Zoé"
    drive(make_form(repo), scenario)


def test_an_old_list_is_kept_as_it_was(repo):
    original = {"id": "a", **FILLED, "speakers": "A,One ;B, Two", "works": "Void;Absences"}

    async def scenario(form, pilot):
        await press(pilot, "ctrl+s")
    result = drive(make_form(repo, original=original), scenario)
    assert (result.values["speakers"], result.values["works"]) == ("A,One ;B, Two", "Void;Absences")


def test_works_are_added_as_written(repo):
    write_csv(repo, "works", "id,title_en\na,Absences\nb,Void [remix]\n")

    async def scenario(form, pilot):
        await go_to(form, pilot, "works")
        await type_text(pilot, "rem")
        await press(pilot, "down", "enter")
        await type_text(pilot, "New Work, Again")
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, FILLED), scenario).values["works"] == "Void [remix]; New Work, Again"


# --- The key ----------------------------------------------------------------

KEY = "{title:2}-{start_date:year}"


def header(form):
    return str(form.query_one("#key").content)


def test_the_key_follows_the_title_until_it_is_typed(repo):
    write_csv(repo, "talks", "id,title_en,start_date\nvoid-2027,Other,2020\n")

    async def scenario(form, pilot):
        assert header(form) == "2027"
        await go_to(form, pilot, "title_en")
        await type_text(pilot, "Vast Void")
        assert header(form) == "vast-void-2027"
        await go_to(form, pilot, "id")
        assert form.current == "id"
        assert form.control("id").value == "vast-void-2027"
        await press(pilot, *["backspace"] * 14)
        await type_text(pilot, "void-2027")
        await press(pilot, "ctrl+s")
        assert form.is_running and form.current == "id"
        assert "already used" in form.note("id")
        await press(pilot, *["backspace"] * 9)
        await type_text(pilot, "mine")
        await go_to(form, pilot, "title_en")
        await type_text(pilot, "s")
        assert header(form) == "mine"
        await press(pilot, "ctrl+s")
    prefill = {**FILLED, "title_en": ""}
    assert drive(make_form(repo, prefill, key=KEY), scenario).key == "mine"


def test_no_key_shows_before_there_is_something_to_make_it_from(repo):
    async def scenario(form, pilot):
        assert header(form) == ""
    drive(make_form(repo, key=KEY), scenario)


def test_a_cleared_key_is_generated_again(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "id")
        await press(pilot, *["backspace"] * 4)
        await press(pilot, "shift+tab")
        assert form.control("id").value == header(form) == "void-2027"
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, {**FILLED, "id": "mine"}, key=KEY), scenario).key == "void-2027"


def test_a_given_key_comes_first(repo):
    async def scenario(form, pilot):
        assert form.current == "id"
        await press(pilot, "ctrl+s")
        assert form.is_running and form.current == "id"
        assert "can't be blank" in form.note("id")
        await type_text(pilot, "sample2027")
        assert header(form) == "sample2027"
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, FILLED, key="given"), scenario).key == "sample2027"


def test_no_key_without_templates(repo):
    async def scenario(form, pilot):
        assert header(form) == "" and not form.query("#row-id")
    drive(make_form(repo, FILLED), scenario)


OLD = {"id": "void-2027", **FILLED}


@pytest.mark.parametrize("answer, key", [(["enter"], "vides-2027"), (["right", "enter"], "void-2027")])
def test_a_key_that_no_longer_fits(repo, answer, key):
    async def scenario(form, pilot):
        await go_to(form, pilot, "title_en")
        await press(pilot, *["backspace"] * 3)
        await type_text(pilot, "ides")
        await press(pilot, "ctrl+s")
        shown = screen_text(form)
        assert "void-2027" in shown and "vides-2027" in shown and "Keep the current one" in shown
        await press(pilot, *answer)
    assert drive(make_form(repo, original=OLD, key=KEY), scenario).key == key


def test_a_chosen_key_is_never_questioned(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "title_en")
        await type_text(pilot, "s")
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, original={**OLD, "id": "my-talk"}, key=KEY), scenario).key == "my-talk"


# --- Duplicates and help ----------------------------------------------------

def test_a_likely_duplicate(repo):
    write_csv(repo, "talks", "id,title_en,start_date\nvoid-a,Void,2027-01\n")

    async def scenario(form, pilot):
        assert "Looks like: void-a" not in screen_text(form)
        await go_to(form, pilot, "title_en")
        await type_text(pilot, "id")
        await pilot.pause(0.3)
        assert "Looks like: void-a" in screen_text(form)
        await press(pilot, "ctrl+s", "enter")       # Go back
        assert form.is_running
        await press(pilot, "ctrl+s", "right", "enter")
    result = drive(make_form(repo, {**FILLED, "title_en": "Vo"}), scenario)
    assert result.values["title_en"] == "Void"


def test_an_entry_is_not_its_own_duplicate(repo):
    write_csv(repo, "talks", "id,title_en,kind,city,start_date\nvoid-2027,Void,talk,Lyon,2027-05\n")

    async def scenario(form, pilot):
        assert "Looks like" not in screen_text(form)
        await press(pilot, "ctrl+s")
    assert drive(make_form(repo, original=OLD, key=KEY), scenario) is not None


def test_help_follows_the_cursor(repo):
    async def scenario(form, pilot):
        await go_to(form, pilot, "title_en")
        assert "What the talk is called." not in screen_text(form)
        await press(pilot, "f2")
        shown = screen_text(form)
        assert "Title (en)" in shown and "at least one of Title (en), Title (fr)" in shown and "What the talk is called." in shown
        await go_to(form, pilot, "start_date")
        shown = screen_text(form)
        assert "When it was given." in shown and "required" in shown and "YYYY-MM or YYYY-MM-DD" in shown
        assert "What the talk is called." not in shown
        await go_to(form, pilot, "country")
        assert "optional" in screen_text(form)
        await go_to(form, pilot, "start_date")
        await press(pilot, "f2")
        assert "When it was given." not in screen_text(form)
    drive(make_form(repo, FILLED), scenario)


# --- After the final review -------------------------------------------------

STARTER = Path(parcours.__file__).parent / "starter_config"


def starter_form(tmp_path, name):
    schemas = load_all_schemas(STARTER / "categories")
    context = FormContext(
        data_dir=tmp_path, schema=schemas[name], schemas=schemas, vocab=load_vocab(STARTER / "vocab.yaml"),
        handler=load_handler(schemas[name], HandlerContext(data_dir=tmp_path)), settings=KeySettings(), rows=[],
        glossaries=load_glossaries(tmp_path, schemas, required=False),
    )
    return EntryForm(context, {}, None, None)


@pytest.mark.parametrize("name", sorted(path.stem for path in (STARTER / "categories").glob("*.yaml")))
def test_a_starter_form_opens_on_its_first_field_with_the_rest_closed(tmp_path, name):
    async def scenario(form, pilot):
        schema = form.context.schema
        expected = "id" if schema.key == "given" else next(iter(
            # The language of the title comes before the title.
            [spec.name for spec in schema.fields if spec.language_of]
            + [spec.name for spec in schema.fields if spec.name != "id" and not spec.collapsed]
        ))
        assert form.current == expected
        assert not form.is_shown("weight")
    drive(starter_form(tmp_path, name), scenario)


def test_a_generated_key_taken_meanwhile_is_explained_and_the_duplicate_noticed(repo):
    saved = []

    def save(result):
        if not saved:
            saved.append(None)
            write_csv(repo, "talks", "id,title_en,kind,city,start_date\nvoid-2027,Void,talk,Lyon,2027-05\n")
            raise InvalidKey("'void-2027' is already used")
        saved.append(result.key)

    async def scenario(form, pilot):
        await press(pilot, "ctrl+s")
        await pilot.pause(0.3)
        assert "already used" in screen_text(form)
        assert "Looks like: void-2027" in screen_text(form)
        assert header(form) == "void-2027-b"
        assert form.control("title_en").value == "Void"
        await press(pilot, "ctrl+s")
        assert "already have" in screen_text(form)
        assert saved == [None]
    drive(make_form(repo, FILLED, save=save, key="{title}-{start_date:year}"), scenario)


@pytest.mark.parametrize("late", [
    lambda form: form.on_descendant_focus(),
    lambda form: form.on_descendant_blur(events.DescendantBlur(form.control("title_en"))),
    lambda form: form._on_edited(Edited("title_en")),
    lambda form: form._go_on(),
], ids=["focus", "blur", "edited", "done"])
def test_an_event_handled_once_the_form_is_closed_is_harmless(repo, late):
    form = make_form(repo, FILLED)

    async def run():
        async with form.run_test() as pilot:
            await go_to(form, pilot, "title_en")
        assert not form.screen_stack
        late(form)
    asyncio.run(run())
