import json

import pytest

from parcours.core.lint import ConfigError, run_lint


def _setup_data_repo(tmp_path):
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
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\nwidgets,section,Widgets,Widgets\n", encoding="utf-8")
    return tmp_path


def test_no_issues_for_valid_data(tmp_path):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")

    assert run_lint(repo) == []


def test_flags_a_missing_required_field(tmp_path):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,,draft\n", encoding="utf-8")

    issues = run_lint(repo)

    assert any(i.field == "title_en" for i in issues)


def test_flags_a_missing_translation(tmp_path):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\nwidgets,section,Widgets,\n", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")

    issues = run_lint(repo)

    assert any(i.category == "translations" for i in issues)


def test_category_filter_only_checks_that_category(tmp_path):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "gadgets.yaml").write_text("""
name: gadgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
""", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,,draft\n", encoding="utf-8")
    (repo / "entries" / "gadgets.csv").write_text("id,title_en\ngadget-1,,\n", encoding="utf-8")

    issues = run_lint(repo, category_filter="widgets")

    assert all(i.category in ("widgets", "translations") for i in issues)
    assert any(i.category == "widgets" for i in issues)


def test_publications_handler_is_wired_up(tmp_path):
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "publications.yaml").write_text("""
name: publications
handler: publications
options:
  json: reference/library.json
fields:
  - {name: id, generated: true}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "library.json").write_text(json.dumps([]), encoding="utf-8")
    (tmp_path / "entries" / "publications.csv").write_text("id\nnonexistent-key\n", encoding="utf-8")

    issues = run_lint(tmp_path)

    assert any(i.field == "id" for i in issues)


def test_flags_a_glossary_value_with_no_matching_entry_as_a_warning(tmp_path):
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

    issues = run_lint(repo)

    matches = [i for i in issues if i.field == "location"]
    assert len(matches) == 1
    assert matches[0].severity == "warning"
    assert "Montreal" in matches[0].message


def test_glossary_field_with_a_matching_entry_has_no_issue(tmp_path):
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
    (repo / "entries" / "translations.csv").write_text(
        "id,category,en,fr\nwidgets,section,Widgets,Widgets\nMontreal,location,Montreal,Montréal\n", encoding="utf-8"
    )
    (repo / "entries" / "widgets.csv").write_text(
        "id,title_en,status,location\nwidget-1,A Widget,draft,Montreal\n", encoding="utf-8"
    )

    issues = run_lint(repo)

    assert not any(i.field == "location" for i in issues)


def test_glossary_warning_never_counts_toward_error_severity(tmp_path):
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

    issues = run_lint(repo)

    assert all(i.severity == "warning" for i in issues if i.field == "location")
    assert not any(i.severity == "error" for i in issues if i.field == "location")


def test_unregistered_vocab_name_raises_config_error_not_a_crash(tmp_path):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: status, required: true, vocab: nope}
""", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="nope"):
        run_lint(repo)


def _titles_repo(tmp_path, shown):
    repo = _setup_data_repo(tmp_path)
    (repo / "categories" / "artworks.yaml").write_text("""
name: artworks
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
""", encoding="utf-8")
    (repo / "categories" / "shows.yaml").write_text("""
name: shows
handler: generic
fields:
  - {name: id, generated: true}
  - {name: artworks, titles_in: artworks}
""", encoding="utf-8")
    (repo / "entries" / "translations.csv").write_text(
        "id,category,en,fr\nwidgets,section,Widgets,Widgets\nartworks,section,Artworks,Œuvres\nshows,section,Shows,Expos\n", encoding="utf-8"
    )
    (repo / "entries" / "artworks.csv").write_text("id,title_en,title_fr\nw1,Tidal Map,\nw2,,Night Garden\n", encoding="utf-8")
    (repo / "entries" / "shows.csv").write_text(f'id,artworks\ns1,"{shown}"\n', encoding="utf-8")
    return repo


def test_titles_matching_the_referenced_category_have_no_issue(tmp_path):
    repo = _titles_repo(tmp_path, "tidal map; Night Garden")
    assert run_lint(repo) == []


def test_a_title_missing_from_the_referenced_category_is_a_warning(tmp_path):
    repo = _titles_repo(tmp_path, "Tidal Map; Glass Choir")
    issues = run_lint(repo)
    assert [(i.field, i.severity) for i in issues] == [("artworks", "warning")]
    assert "Glass Choir" in issues[0].message and "Tidal Map" not in issues[0].message


def test_flags_a_row_with_a_blank_id(tmp_path):
    # Rows typed straight into the CSV have no id; lint points at --fix.
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\n,A Widget,draft\n", encoding="utf-8")

    issues = run_lint(repo)

    blank = [i for i in issues if i.field == "id"]
    assert len(blank) == 1
    assert blank[0].severity == "error"
    assert "--fix" in blank[0].message


def test_a_short_title_or_series_name_also_matches(tmp_path):
    # Exhibitions often name a work by its short title, or a whole series at once.
    repo = _titles_repo(tmp_path, "glass choir; Tides")
    (repo / "categories" / "artworks.yaml").write_text("""
name: artworks
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: short_title}
  - {name: series}
""", encoding="utf-8")
    (repo / "entries" / "artworks.csv").write_text(
        "id,title_en,short_title,series\n"
        "w1,Glass Choir: Songs for Breaking Windows,Glass Choir,\n"
        "w2,Tidal Map I,,Tides\n"
        "w3,Tidal Map II,,Tides\n", encoding="utf-8"
    )
    assert run_lint(repo) == []


def _grants_repo(tmp_path, rates):
    (tmp_path / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text("""
name: grants
handler: generic
fields:
  - {name: id, generated: true}
  - {name: start_date, type: date, precision: year}
  - {name: amount, type: number}
  - {name: currency}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "grants.csv").write_text(
        "id,start_date,amount,currency\ng1,2020,1100,USD\ng2,2020,500,CAD\ng3,2021,,USD\n", encoding="utf-8"
    )
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "rates.csv").write_text(rates, encoding="utf-8")
    return tmp_path


def test_warns_about_an_amount_with_no_exchange_rate_without_fetching(tmp_path):
    repo = _grants_repo(tmp_path, "month,from,to,rate\n")
    issues = run_lint(repo)
    assert [(i.row_id, i.field, i.severity) for i in issues] == [("g1", "amount", "warning")]
    assert "USD" in issues[0].message and "2020-01" in issues[0].message
    assert "parco refresh rates" in issues[0].message


def test_no_exchange_rate_warning_once_the_rate_is_there(tmp_path):
    repo = _grants_repo(tmp_path, "month,from,to,rate\n2020-01,EUR,USD,1.1\n2020-01,EUR,CAD,1.45\n")
    assert run_lint(repo) == []


def test_lint_flags_unknown_list_fields(tmp_path):
    repo = _setup_data_repo(tmp_path)
    schema_path = repo / "categories" / "widgets.yaml"
    schema_path.write_text(schema_path.read_text(encoding="utf-8") + "list_fields: [title, bogus]\n", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")

    issues = run_lint(repo)

    assert len(issues) == 1
    assert issues[0].category == "widgets"
    assert issues[0].field == "list_fields"
    assert "bogus" in issues[0].message


def test_lint_reports_no_list_fields_issue_without_list_fields(tmp_path):
    repo = _setup_data_repo(tmp_path)
    schema_path = repo / "categories" / "widgets.yaml"
    schema_path.write_text(schema_path.read_text(encoding="utf-8") + "require_one_of:\n  - [title_en, titel_fr]\n", encoding="utf-8")
    (repo / "entries" / "widgets.csv").write_text("id,title_en,status\nwidget-1,A Widget,draft\n", encoding="utf-8")

    assert [i for i in run_lint(repo) if i.field == "list_fields"] == []


def _setup_shows(tmp_path, rows, key="'{title:2}'", config="{}"):
    (tmp_path / "parco.yaml").write_text(config + "\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "shows.yaml").write_text(f"""
name: shows
key: {key}
fields:
  - {{name: id, generated: true}}
  - {{name: title_en}}
  - {{name: title_fr}}
  - {{name: language, vocab: language, language_of: title}}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("language: [en, fr]\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "shows.csv").write_text("id,title_en,title_fr,language\n" + rows, encoding="utf-8")
    return tmp_path


def test_ids_equal_ignoring_case_are_an_error(tmp_path):
    [issue] = run_lint(_setup_shows(tmp_path, "vide,Vide,,\nVide,Vide,,\nautre,Autre,,\n"))
    assert (issue.severity, issue.row_id, issue.field) == ("error", "Vide", "id")
    assert "'vide'" in issue.message


def test_invalid_key_is_an_error(tmp_path):
    [issue] = run_lint(_setup_shows(tmp_path, "a;b,Vide,,\n"))
    assert (issue.severity, issue.field) == ("error", "id")


def test_blank_given_key_asks_to_type_it(tmp_path):
    [issue] = run_lint(_setup_shows(tmp_path, ",Vide,,\n", key="given"))
    assert (issue.severity, issue.field) == ("error", "id")
    assert "type its key" in issue.message


def test_key_config_errors_are_reported_per_category(tmp_path):
    [issue] = run_lint(_setup_shows(tmp_path, "vide,Vide,,\n", key="nope"))
    assert (issue.severity, issue.row_id, issue.field) == ("error", None, "key")
    assert "nope" in issue.message


def test_malformed_keys_section_stops_lint(tmp_path):
    with pytest.raises(ConfigError, match="maybe"):
        run_lint(_setup_shows(tmp_path, "", config="keys: {rename: maybe}"))


def test_two_different_titles_need_no_language(tmp_path):
    assert run_lint(_setup_shows(tmp_path, "a,Void,Vide,\nb,Void,Vide,fr\nc,Void,,\n")) == []


def _names_repo(tmp_path, shows, labs="", translations="", trips=""):
    """Shows and trips naming places and people's roles; labs provide the
    organizations."""
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    fields = "".join(f", {{name: {name}, glossary: {glossary}}}" for name, glossary in (
        ("venue", "organization"), ("role", "role"), ("city", "city"), ("country", "country")))
    for name in ("shows", "trips"):
        (tmp_path / "categories" / f"{name}.yaml").write_text(
            f"name: {name}\nfields: [{{name: id, generated: true}}{fields}]\n", encoding="utf-8")
    (tmp_path / "categories" / "labs.yaml").write_text(
        "name: labs\nkey: given\nprovides: {glossary: organization, name: name}\n"
        "fields: [{name: id, generated: true}, {name: name_en}, {name: name_fr}]\n", encoding="utf-8")
    header = "id,venue,role,city,country\n"
    for name, text in {
        "shows": header + shows, "trips": header + trips, "labs": "id,name_en,name_fr\n" + labs,
        "translations": "id,category,en,fr\n" + translations,
    }.items():
        (tmp_path / "entries" / f"{name}.csv").write_text(text, encoding="utf-8")
    return tmp_path


def _found(issues):
    assert all(issue.severity == "warning" for issue in issues)
    return [(issue.category, issue.row_id, issue.field, issue.message) for issue in issues]


def test_an_unknown_name_is_not_an_issue(tmp_path):
    assert run_lint(_names_repo(tmp_path, "a,Galerie X,,Exempleville,Canada\n")) == []


def test_a_word_needs_a_translation(tmp_path):
    [issue] = run_lint(_names_repo(tmp_path, "a,,Juror,,\nb,,Curator,,\n", translations="Curator,role,Curator,Commissaire\n"))
    assert _found([issue]) == [("shows", "a", "role", "'Juror' has no 'role' translation in translations.csv")]
    assert issue.kind == "untranslated"


def test_a_country_must_be_listed(tmp_path):
    repo = _names_repo(tmp_path, "a,,,,Germny\nb,,,,USA\nc,,,,Atlantis\nd,,,,Germany\n", translations="Atlantis,country,Atlantis,Atlantide\n")
    [issue] = run_lint(repo)
    assert _found([issue]) == [
        ("shows", "a", "country", "'Germny' is not a known country: check its spelling, or add it to translations.csv")]
    assert issue.kind == "invalid"


def test_names_too_much_alike_are_reported_once_on_the_less_used(tmp_path):
    repo = _names_repo(
        tmp_path, "a,Exemple Media Centre,,,\nb,Exemple Media Center,,,\n", trips="c,Exemple Media Centre,,,\nd,Exemple Media Center,,,\ne,Exemple Media Centre,,,\n")
    assert _found(run_lint(repo)) == [
        ("shows", "b", "venue", "'Exemple Media Center' looks like 'Exemple Media Centre', used 3 times")]


def test_the_name_with_a_row_is_the_right_one(tmp_path):
    repo = _names_repo(tmp_path, "a,Exemple Media Centre,,,\nb,Exemple Media Center,,,\n", labs="Exemple Media Center,,\n")
    assert _found(run_lint(repo)) == [
        ("shows", "a", "venue", "'Exemple Media Centre' looks like 'Exemple Media Center', used once")]


@pytest.mark.parametrize("shows, labs", [
    # Each has its own row: known to be distinct.
    ("a,Exemple Media Centre,,,\nb,Exemple Media Center,,,\n", "Exemple Media Center,,\nExemple Media Centre,,\n"),
])
def test_known_names_are_never_compared(tmp_path, shows, labs):
    assert run_lint(_names_repo(tmp_path, shows, labs=labs)) == []


@pytest.mark.parametrize("shows, labs, translations, expected", [
    ("a,EXL,,,\nb,exl,,,\nc,exl,,,\n", "EXL,Example Lab,\n", "", ("b", "venue", "'exl' is also written 'EXL'")),   # its row's spelling
    ("a,,,Montreal,Canada\nb,,,Montréal,Canada\nc,,,Montréal,Canada\n", "", "", ("a", "city", "'Montreal' is also written 'Montréal'")),
    ("a,,jury Member,,\nb,,Jury member,,\n", "", "Jury member,role,Jury member,Membre\n", ("a", "role", "'jury Member' is also written 'Jury member'")),
])
def test_one_name_in_two_spellings_is_reported(tmp_path, shows, labs, translations, expected):
    row_id, field, message = expected
    assert _found(run_lint(_names_repo(tmp_path, shows, labs=labs, translations=translations))) == [
        ("shows", row_id, field, f"{message}: `parco lint --fix` makes them one")]


def test_a_category_filter_reports_only_its_own_entries(tmp_path):
    repo = _names_repo(tmp_path, "a,Exemple Centre,,,\nb,Exemple Centre,,,\n", trips="c,Exemple Center,,,\n")
    assert run_lint(repo, "shows") == []
    assert _found(run_lint(repo, "trips")) == [("trips", "c", "venue", "'Exemple Center' looks like 'Exemple Centre', used 2 times")]


def test_a_leftover_translation_of_a_provided_name_is_reported_once(tmp_path):
    repo = _names_repo(tmp_path, "", translations="EXL,organization,Example Lab,\nOnline,city,Online,En ligne\n")
    assert _found(run_lint(repo)) == [
        ("translations", "EXL", "organization", "belongs in labs.csv, which holds the 'organization' names")]
