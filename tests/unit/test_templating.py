from parcours.core.templating import resolve_field, resolve_template


def test_resolve_field_prefers_the_requested_language():
    row = {"title_en": "English Title", "title_fr": "Titre français"}
    assert resolve_field(row, "title", "en") == "English Title"
    assert resolve_field(row, "title", "fr") == "Titre français"


def test_resolve_field_falls_back_to_the_other_language_when_blank():
    row = {"title_en": "", "title_fr": "Titre français"}
    assert resolve_field(row, "title", "en") == "Titre français"


def test_resolve_field_falls_back_to_a_plain_field_with_no_bilingual_pair():
    row = {"organization": "Acme"}
    assert resolve_field(row, "organization", "en") == "Acme"


def test_resolve_field_returns_none_when_nothing_matches():
    row = {}
    assert resolve_field(row, "title", "en") is None


def test_resolve_field_falls_back_when_the_primary_language_key_is_entirely_absent():
    row = {"title_fr": "Titre francais"}
    assert resolve_field(row, "title", "en") == "Titre francais"


def test_resolve_field_falls_back_when_the_other_language_key_is_entirely_absent():
    row = {"title_en": "English Title"}
    assert resolve_field(row, "title", "fr") == "English Title"


def test_resolve_template_compound_string_stringifies_a_list_value():
    row = {"zotero_authors": ["Jane Doe", "John Smith"]}
    result = resolve_template("Authors: {zotero_authors}", row, "en")
    assert result == "Authors: ['Jane Doe', 'John Smith']"


def test_resolve_template_with_no_braces_is_a_direct_field_copy():
    row = {"start_date": "2020-01", "weight": "5"}
    assert resolve_template("start_date", row, "en") == "2020-01"


def test_resolve_template_direct_copy_of_a_missing_field_is_none():
    assert resolve_template("start_date", {}, "en") is None


def test_resolve_template_bare_placeholder_resolves_bilingual():
    row = {"title_en": "English", "title_fr": "Français"}
    assert resolve_template("{title}", row, "fr") == "Français"


def test_resolve_template_bare_placeholder_passes_through_a_list_unchanged():
    row = {"zotero_authors": ["Jane Doe", "John Smith"]}
    assert resolve_template("{zotero_authors}", row, "en") == ["Jane Doe", "John Smith"]


def test_resolve_template_compound_string_substitutes_each_placeholder():
    row = {"funder": "FRQSC", "role": "PI"}
    assert resolve_template("{funder} — {role}", row, "en") == "FRQSC — PI"


def test_resolve_template_compound_string_drops_the_separator_of_a_blank_field():
    row = {"funder": "FRQSC", "role": ""}
    assert resolve_template("{funder} — {role}", row, "en") == "FRQSC"


def test_resolve_template_list_resolves_each_item_and_drops_blanks():
    row = {"funder": "FRQSC", "role": "PI", "co_investigators": ""}
    result = resolve_template(
        ["{funder} — {role}", "{co_investigators}", "amount"], row, "en"
    )
    assert result == ["FRQSC — PI"]


def test_resolve_template_non_string_non_list_passes_through():
    assert resolve_template(None, {"x": "y"}, "en") is None


def test_resolve_template_pipe_falls_back_to_the_next_field_when_blank():
    row = {"title_en": "", "title_fr": "", "event": "MUTEK", "venue": "SAT"}
    assert resolve_template("{title|event|venue}", row, "en") == "MUTEK"


def test_resolve_template_pipe_uses_the_first_field_when_present():
    row = {"title_en": "Show", "event": "MUTEK"}
    assert resolve_template("{title|event}", row, "en") == "Show"


def test_resolve_template_pipe_works_inside_a_compound_string():
    row = {"title_en": "", "event_fr": "Festival", "city": "Paris"}
    assert resolve_template("{title|event} ({city})", row, "en") == "Festival (Paris)"


def test_resolve_template_compound_trims_separators_left_by_a_blank_field():
    assert resolve_template("{city}, {country}", {"city": "Online", "country": ""}, "en") == "Online"
    assert resolve_template("{city}, {country}", {"city": "", "country": "France"}, "en") == "France"
    assert resolve_template("{city}, {country}", {"city": "Paris", "country": "France"}, "en") == "Paris, France"


def test_optional_segment_keeps_its_literal_text_when_a_field_is_filled():
    row = {"title": "Vessels", "curator": "Jane"}
    assert resolve_template("{title}[[. Curator: {curator}]].", row, "en") == "Vessels. Curator: Jane."


def test_optional_segment_is_dropped_when_its_fields_are_blank():
    row = {"title": "Vessels", "curator": ""}
    assert resolve_template("{title}[[. Curator: {curator}]].", row, "en") == "Vessels."


def test_optional_segment_is_kept_when_any_of_its_fields_is_filled():
    row = {"city": "", "country": "Canada"}
    assert resolve_template("x[[, {city}{country}]]", row, "en") == "x, Canada"


def test_a_label_alone_does_not_keep_an_optional_segment():
    row = {"label_advisor": "Advisor:", "advisor": ""}
    assert resolve_template("x[[ {label_advisor} {advisor}.]]", row, "en") == "x"


def test_a_label_shows_when_its_optional_segment_is_filled():
    row = {"label_advisor": "Direction :", "advisor": "Jane"}
    assert resolve_template("x[[ {label_advisor} {advisor}.]]", row, "fr") == "x Direction : Jane."


_PLACE = "**{venue|event}**[[, *{title|event}*]]."


def test_a_fallback_skips_a_value_already_shown_in_the_template():
    # An untitled festival appearance with no venue: name the festival once.
    assert resolve_template(_PLACE, {"event": "Fest", "venue": "", "title": ""}, "en") == "**Fest**."


def test_a_fallback_still_fills_in_when_its_value_is_new():
    row = {"event": "Fest", "venue": "Hall", "title": ""}
    assert resolve_template(_PLACE, row, "en") == "**Hall**, *Fest*."


def test_an_optional_segment_left_with_nothing_new_is_dropped():
    assert resolve_template(_PLACE, {"event": "", "venue": "Hall", "title": ""}, "en") == "**Hall**."


def test_the_same_field_named_twice_without_fallbacks_is_repeated():
    assert resolve_template("{title} / {title}", {"title": "A"}, "en") == "A / A"


def test_a_title_ending_in_a_period_gets_no_second_one():
    row = {"title": "Tidal Map.", "description": "Installation."}
    assert resolve_template("**{title}**.[[ {description}]]", row, "en") == "**Tidal Map.** Installation."
