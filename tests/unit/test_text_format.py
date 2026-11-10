from parcours.core.text_format import default_view_for, format_date_range, format_entry_line, strip_markup
from parcours.core.views import ViewSpec


def test_date_range_within_one_month_shares_month_and_year():
    assert format_date_range("2024-11-20", "2024-11-22", "en") == "Nov 20–22, 2024"


def test_date_range_within_one_month_in_french():
    assert format_date_range("2024-11-20", "2024-11-22", "fr") == "20–22 nov. 2024"


def test_date_range_across_months_shares_year():
    assert format_date_range("2024-11-28", "2024-12-02", "en") == "Nov 28 – Dec 2, 2024"


def test_date_range_across_years_spells_both_dates():
    assert format_date_range("2024-12-30", "2025-01-02", "en") == "Dec 30, 2024 – Jan 2, 2025"


def test_single_day_range_collapses_to_one_date():
    assert format_date_range("2024-11-20", "2024-11-20", "en") == "Nov 20, 2024"


def test_month_precision_range_within_one_year():
    assert format_date_range("2024-03", "2024-06", "fr") == "mars–juin 2024"


def test_year_precision_range():
    assert format_date_range("2022", "2024", "en") == "2022–2024"


def test_mixed_precision_range_formats_each_end_on_its_own():
    assert format_date_range("2022", "2024-06", "en") == "2022 – Jun 2024"


def test_open_range_leaves_end_blank():
    assert format_date_range("2020-09", None, "en") == "Sep 2020–"


def test_date_alone():
    assert format_date_range(None, None, "en", date="2024-05-03") == "May 3, 2024"


def test_non_date_label_passes_through():
    assert format_date_range(None, None, "en", date="in progress") == "in progress"


def test_unsupported_language_keeps_iso_dates():
    assert format_date_range("2024-11-20", "2024-11-22", "de") == "2024-11-20 – 2024-11-22"


def test_entry_line_puts_name_location_then_dates():
    entry = {
        "name": "XPANSE",
        "start_date": "2024-11-20",
        "end_date": "2024-11-22",
        "location": "Abu Dhabi, United Arab Emirates",
    }
    assert format_entry_line(entry, "en") == "XPANSE, Abu Dhabi, United Arab Emirates, Nov 20–22, 2024."


def test_entry_line_appends_summary_and_highlights_as_sentences():
    entry = {"name": "My Talk", "date": "2024", "summary": "ISEA", "highlights": ["Room A", "with Jo Doe"]}
    assert format_entry_line(entry, "en") == "My Talk, 2024. ISEA. Room A; with Jo Doe."


def test_entry_line_skips_values_already_shown():
    # The exhibitions view falls back to the event for an untitled show,
    # then lists the event again among its highlights.
    entry = {"name": "XPANSE", "highlights": ["XPANSE", "Manarat Al Saadiyat"]}
    assert format_entry_line(entry, "en") == "XPANSE. Manarat Al Saadiyat."


def test_entry_line_joins_list_values():
    entry = {"title": "A Paper", "authors": ["Ann Lee", "Bo Kim"], "journal": "Leonardo", "date": "2023-04"}
    assert format_entry_line(entry, "en") == "A Paper, Ann Lee, Bo Kim, Leonardo, Apr 2023."


def test_entry_line_does_not_double_periods():
    entry = {"name": "Is it art?", "summary": "Yes."}
    assert format_entry_line(entry, "en") == "Is it art? Yes."


def _view(name, source, **kwargs):
    return ViewSpec(name=name, source=source, entry_type="NormalEntry", **kwargs)


def test_default_view_prefers_view_named_after_category():
    views = {"showcases": _view("showcases", "exhibitions"), "exhibitions": _view("exhibitions", "exhibitions")}
    assert default_view_for(views, "exhibitions").name == "exhibitions"


def test_default_view_falls_back_to_first_view_reading_category():
    views = {"grants-recent": _view("grants-recent", "grants"), "other": _view("other", "grants")}
    assert default_view_for(views, "grants").name == "grants-recent"


def test_default_view_is_none_without_matching_view():
    assert default_view_for({"other": _view("other", "artworks")}, "grants") is None


def test_entry_line_lets_template_punctuation_end_a_part():
    # Templates often close a segment themselves: "{city}, {country}."
    entry = {"name": "Glow", "location": "Montreal, Canada.", "date": "2015", "highlights": ["Round table.", "With Jo."]}
    assert format_entry_line(entry, "en") == "Glow, Montreal, Canada. 2015. Round table. With Jo."


def test_strip_markup_drops_bold_and_italic_markers():
    assert strip_markup("**Eastern Bloc**, *Robotis Personae*, 2*3") == "Eastern Bloc, Robotis Personae, 2*3"
