from typer.testing import CliRunner

from parcours.cli.main import app

runner = CliRunner()


def _ids(stdout):
    """First-column values of a parco list table (skips header + rule)."""
    return [line.split("|")[0].strip() for line in stdout.splitlines()[2:] if "|" in line]


def _header(stdout):
    return [cell.strip() for cell in stdout.splitlines()[0].split("|")]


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
        "id,title_en,status\nabc123,First Widget,draft\ndef456,Second Widget,published\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_shows_every_row_when_no_search_given(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 0
    assert "First Widget" in result.stdout
    assert "Second Widget" in result.stdout


def test_list_filters_by_search_text(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets", "--search", "First"])

    assert result.exit_code == 0
    assert "First Widget" in result.stdout
    assert "Second Widget" not in result.stdout


def test_list_reports_no_entries_for_empty_category(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "widgets.csv").unlink()
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 0
    assert "No entries found" in result.stdout


def test_list_no_search_matches_reports_no_entries(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets", "--search", "nonexistent"])

    assert result.exit_code == 0
    assert "No entries found" in result.stdout


def test_list_unknown_category_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "nonexistent"])

    assert result.exit_code == 2
    assert "Unknown category" in result.stdout
    assert "widgets" in result.stdout


def test_list_with_no_category_shows_available_categories_not_an_error(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list"])

    assert result.exit_code == 0
    assert result.stdout.strip() == "widgets"
    assert "Available categories" not in result.stdout
    assert "Unknown category" not in result.stdout
    assert "required" not in result.stdout.lower()


def test_list_is_read_only_and_does_not_write_or_commit(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)
    before = (repo / "entries" / "widgets.csv").read_bytes()

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 0
    assert (repo / "entries" / "widgets.csv").read_bytes() == before


def _setup_ordering_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "presentations.yaml").write_text("""
name: presentations
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: event_date, type: date, precision: year}
  - {name: weight, type: int}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "presentations.csv").write_text(
        "id,title_en,event_date,weight\n"
        "a1,Middle Talk,2022,5\n"
        "b2,Oldest Talk,2019,\n"
        "c3,Newest Talk,2024,\n"
        "d4,No Date Talk,,10\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_order_by_date_is_ascending_with_blanks_last(tmp_path, monkeypatch):
    repo = _setup_ordering_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "presentations", "--order-by", "event_date"])

    assert result.exit_code == 0, result.stdout
    assert _ids(result.stdout) == ["b2", "a1", "c3", "d4"]


def test_list_order_by_date_desc_still_puts_blanks_last(tmp_path, monkeypatch):
    repo = _setup_ordering_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "presentations", "--order-by", "event_date", "--desc"])

    assert result.exit_code == 0, result.stdout
    assert _ids(result.stdout) == ["c3", "a1", "b2", "d4"]


def test_list_order_by_int_field_sorts_numerically_not_lexically(tmp_path, monkeypatch):
    repo = _setup_ordering_repo(tmp_path)
    monkeypatch.chdir(repo)
    # weight=5 (a1) should sort before weight=10 (d4) numerically,
    # which a plain string sort would get backwards ("10" < "5").

    result = runner.invoke(app, ["list", "presentations", "--order-by", "weight"])

    assert result.exit_code == 0, result.stdout
    assert "weight" in _header(result.stdout)
    assert _ids(result.stdout) == ["a1", "d4", "b2", "c3"]


def test_list_order_by_unknown_field_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_ordering_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "presentations", "--order-by", "nonexistent"])

    assert result.exit_code == 2
    assert "Unknown field" in result.stdout


def test_list_desc_without_order_by_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_ordering_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "presentations", "--desc"])

    assert result.exit_code == 2
    assert "--desc requires --order-by" in result.stdout


def _setup_publications_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "publications.yaml").write_text("""
name: publications
handler: publications
options:
  json: reference/library.json
fields:
  - {name: id, generated: true}
  - {name: citekey, required: true}
""", encoding="utf-8")
    (tmp_path / "categories" / "widgets.yaml").write_text("""
name: widgets
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "widgets.csv").write_text("id,title_en\nw1,A Widget\n", encoding="utf-8")
    (tmp_path / "entries" / "publications.csv").write_text(
        "id,citekey\np1,doe2024widgets\np2,nonexistent-key\n", encoding="utf-8"
    )
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "library.json").write_text("""[
        {
            "id": "doe2024widgets",
            "type": "article-journal",
            "title": "On Widgets",
            "author": [{"given": "Jane", "family": "Doe"}],
            "container-title": "Journal of Widgets",
            "issued": {"date-parts": [[2024, 3]]}
        }
    ]""", encoding="utf-8")
    return tmp_path


def test_list_format_citation_renders_a_resolved_citekey(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "publications", "--format", "citation"])

    assert result.exit_code == 0, result.stdout
    assert "*Journal of Widgets*" in result.stdout
    assert "Doe" in result.stdout


def test_list_format_citation_shows_a_note_for_an_unresolved_citekey(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(
        app, ["list", "publications", "--format", "citation", "--search", "nonexistent-key"]
    )

    assert result.exit_code == 0, result.stdout
    assert "not found in citation export" in result.stdout


def test_list_format_citation_rejects_a_non_capable_category(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets", "--format", "citation"])

    assert result.exit_code == 2
    assert "publications" in result.stdout


def test_list_format_citation_uses_custom_style_flag(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(
        app,
        ["list", "publications", "--format", "citation", "--style", "chicago-author-date",
         "--search", "doe2024widgets"],
    )

    assert result.exit_code == 0, result.stdout
    assert "Doe" in result.stdout
    # APA (the default) wraps the year in parentheses ("Doe, J. (2024)...");
    # chicago-author-date does not ("Doe, J. 2024...") — verified empirically
    # against the real installed citeproc-py. This confirms the requested
    # style was actually used, not just that some citation rendered.
    assert "(2024)" not in result.stdout


def test_list_format_citation_reads_default_style_from_parco_yaml(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    (repo / "parco.yaml").write_text("citation_style: chicago-author-date\n", encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(
        app, ["list", "publications", "--format", "citation", "--search", "doe2024widgets"]
    )

    assert result.exit_code == 0, result.stdout
    assert "Doe" in result.stdout
    # Same distinguishing check as test_list_format_citation_uses_custom_style_flag:
    # APA (the fallback if parco.yaml's citation_style were ignored) would
    # render "(2024)"; chicago-author-date does not.
    assert "(2024)" not in result.stdout


def test_list_format_citation_handles_duplicate_citekeys_without_crashing(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    monkeypatch.chdir(repo)
    # A second row citing the SAME resolvable citekey as an existing row.
    with open(repo / "entries" / "publications.csv", "a", encoding="utf-8") as fh:
        fh.write("p3,doe2024widgets\n")

    result = runner.invoke(app, ["list", "publications", "--format", "citation"])

    assert result.exit_code == 0, result.stdout
    # Both rows citing the same key must render the SAME citation, not crash.
    lines = [line for line in result.stdout.splitlines() if "Journal of Widgets" in line]
    assert len(lines) == 2
    assert lines[0] == lines[1]


def test_list_format_citation_blank_citekey_does_not_print_the_word_none(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    monkeypatch.chdir(repo)
    with open(repo / "entries" / "publications.csv", "a", encoding="utf-8") as fh:
        fh.write("p4,\n")

    result = runner.invoke(app, ["list", "publications", "--format", "citation"])

    assert result.exit_code == 0, result.stdout
    assert "'None'" not in result.stdout


def test_list_unknown_format_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_publications_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets", "--format", "xml"])

    assert result.exit_code == 2
    assert "table" in result.stdout.lower()


def test_list_filter_flag(tmp_path, monkeypatch):
    repo = _setup_ordering_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "presentations", "--filter", "weight=5"])

    assert result.exit_code == 0, result.stdout
    assert "a1" in _ids(result.stdout)
    assert "d4" not in _ids(result.stdout)


def _setup_date_filter_repo(tmp_path):
    # A separate fixture from `_setup_ordering_repo`: that one names its date
    # field `event_date`, which `CategorySchema.default_date_field()` doesn't
    # recognize (by design, it only matches `start_date`/`date` — see
    # core/schema.py). `--after`/`--before` need a field literally named
    # `date` to resolve, so this uses that name instead, mirroring the real
    # `presentations` schema in SPECS.md.
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "presentations.yaml").write_text("""
name: presentations
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: date, type: date, precision: year}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "presentations.csv").write_text(
        "id,title_en,date\n"
        "a1,Middle Talk,2022\n"
        "b2,Oldest Talk,2019\n"
        "c3,Newest Talk,2024\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_after_before(tmp_path, monkeypatch):
    repo = _setup_date_filter_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "presentations", "--after", "2020", "--before", "2022"])

    assert result.exit_code == 0, result.stdout
    assert "a1" in _ids(result.stdout)
    assert "b2" not in _ids(result.stdout)
    assert "c3" not in _ids(result.stdout)


def test_list_after_with_no_date_field_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets", "--after", "2020"])

    assert result.exit_code == 2
    assert "date field" in result.stdout


def _setup_text_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "shows.yaml").write_text("""
name: shows
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: format}
  - {name: country, glossary: country}
  - {name: start_date, type: date}
  - {name: end_date, type: date}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "views.yaml").write_text("""
shows:
  source: shows
  entry_type: NormalEntry
  filter: {format: exhibition}
  fields:
    name: "{title}"
    start_date: start_date
    end_date: end_date
    location: "{country}"
performances:
  source: shows
  entry_type: NormalEntry
  filter: {format: performance}
  fields:
    name: "Live: {title}"
    date: start_date
""", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text(
        "id,category,en,fr\nGermany,country,Germany,Allemagne\n", encoding="utf-8",
    )
    (tmp_path / "entries" / "shows.csv").write_text(
        "id,title_en,title_fr,format,country,start_date,end_date\n"
        "abc123,Glow,Lueur,exhibition,Germany,2024-11-20,2024-11-22\n"
        "def456,Pulse,,performance,,2023-05-03,\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_text_format_renders_rows_through_category_view(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_text_repo(tmp_path))

    result = runner.invoke(app, ["list", "shows", "--format", "text"])

    assert result.exit_code == 0
    assert "Glow, Germany, Nov 20–22, 2024." in result.stdout
    # The default view formats every row; its filter only applies when picked with --view.
    assert "Pulse, May 3, 2023–." in result.stdout
    assert "id |" not in result.stdout


def test_list_text_format_follows_language(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_text_repo(tmp_path))

    result = runner.invoke(app, ["list", "shows", "--format", "text", "--lang", "fr", "--search", "Glow"])

    assert result.exit_code == 0
    assert "Lueur, Allemagne, 20–22 nov. 2024." in result.stdout


def test_list_text_format_defaults_to_repo_language(tmp_path, monkeypatch):
    repo = _setup_text_repo(tmp_path)
    (repo / "parco.yaml").write_text("name: test-repo\nlanguage: fr\n", encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "shows", "--format", "text", "--search", "Glow"])

    assert "Lueur, Allemagne" in result.stdout


def test_list_view_option_picks_view_and_applies_its_filter(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_text_repo(tmp_path))

    result = runner.invoke(app, ["list", "shows", "--format", "text", "--view", "performances"])

    assert result.exit_code == 0
    assert "Live: Pulse, May 3, 2023." in result.stdout
    assert "Glow" not in result.stdout


def test_list_view_option_rejects_view_of_another_category(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_text_repo(tmp_path))

    result = runner.invoke(app, ["list", "shows", "--format", "text", "--view", "nope"])

    assert result.exit_code == 2
    assert "shows, performances" in result.stdout


def test_list_markdown_format_prints_bullets(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_text_repo(tmp_path))

    result = runner.invoke(app, ["list", "shows", "--format", "markdown", "--search", "Glow"])

    assert result.stdout.strip() == "- Glow, Germany, Nov 20–22, 2024."


def test_list_text_format_without_view_falls_back_to_summary(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets", "--format", "text"])

    assert result.exit_code == 0
    assert "abc123" in _ids(result.stdout)
    assert "No view in views.yaml reads 'widgets'" in result.output


def test_list_view_option_requires_text_format(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_text_repo(tmp_path))

    result = runner.invoke(app, ["list", "shows", "--view", "performances"])

    assert result.exit_code == 2
    assert "--view" in result.stdout


def _with_publications_view(repo):
    (repo / "views.yaml").write_text("""
publications:
  source: publications
  entry_type: NormalEntry
  fields:
    name: "{zotero_citation}"
    date: "{zotero_date}"
""", encoding="utf-8")
    return repo


def test_list_text_format_prints_citations_without_markup(tmp_path, monkeypatch):
    monkeypatch.chdir(_with_publications_view(_setup_publications_repo(tmp_path)))

    result = runner.invoke(app, ["list", "publications", "--format", "text"])

    assert result.exit_code == 0, result.stdout
    assert "Journal of Widgets" in result.stdout
    assert "*" not in result.stdout
    assert "[citekey 'nonexistent-key' not found in citation export]" in result.stdout


def test_list_markdown_format_keeps_citation_emphasis(tmp_path, monkeypatch):
    monkeypatch.chdir(_with_publications_view(_setup_publications_repo(tmp_path)))

    result = runner.invoke(app, ["list", "publications", "--format", "markdown", "--search", "doe2024"])

    assert result.stdout.startswith("- ")
    assert "*Journal of Widgets*" in result.stdout


def _setup_table_repo(tmp_path, parco_yaml="name: test-repo\n", list_fields="[title, status]"):
    (tmp_path / "parco.yaml").write_text(parco_yaml, encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "widgets.yaml").write_text(f"""
name: widgets
handler: generic
fields:
  - {{name: id, generated: true}}
  - {{name: title_en}}
  - {{name: title_fr}}
  - {{name: status, required: true, vocab: widget_status}}
  - {{name: end_date, type: date, precision: year}}
list_fields: {list_fields}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("widget_status: [draft, published]\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,title_fr,status,end_date\n"
        "abc123,First Widget,Premier gadget,draft,2024\n"
        f"def456,{'Long ' * 60}Widget,,published,\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_prints_a_table_with_list_fields_columns(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 0, result.stdout
    assert _header(result.stdout) == ["id", "title", "status"]
    assert "First Widget" in result.stdout
    assert _ids(result.stdout) == ["abc123", "def456"]


def test_list_fields_flag_overrides_columns(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets", "--fields", "status,end_date"])

    assert result.exit_code == 0, result.stdout
    assert _header(result.stdout) == ["id", "status", "end_date"]
    assert "2024" in result.stdout


def test_list_fields_all_shows_every_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets", "--fields", "all"])

    assert result.exit_code == 0, result.stdout
    assert _header(result.stdout) == ["id", "title_en", "title_fr", "status", "end_date"]


def test_list_unknown_field_in_fields_exits_2(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets", "--fields", "title,bogus"])

    assert result.exit_code == 2
    assert "bogus" in result.output


def test_list_fields_rejected_with_text_format(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets", "--format", "text", "--fields", "status"])

    assert result.exit_code == 2
    assert "--fields needs --format table" in result.output


def test_list_lang_picks_french_title(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets", "--lang", "fr"])

    assert result.exit_code == 0, result.stdout
    assert "Premier gadget" in result.stdout
    assert "First Widget" not in result.stdout


def test_list_table_defaults_to_repo_language(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path, parco_yaml="name: t\nlanguage: fr\n"))

    result = runner.invoke(app, ["list", "widgets"])

    assert "Premier gadget" in result.stdout


def test_list_default_format_from_parco_yaml(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path, parco_yaml="name: t\nlist: {format: text}\n"))

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 0, result.output
    # No view reads widgets, so text falls back to the table — but the notice proves text was chosen.
    assert "No view in views.yaml reads 'widgets'" in result.output


def test_list_invalid_default_format_in_parco_yaml_exits_2(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path, parco_yaml="name: t\nlist: {format: xml}\n"))

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 2
    assert "Unknown format" in result.output


def test_list_piped_output_is_not_truncated(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets"])

    assert ("Long " * 60) + "Widget" in result.stdout


def test_list_order_by_field_is_added_as_column(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path))

    result = runner.invoke(app, ["list", "widgets", "--order-by", "end_date"])

    assert _header(result.stdout) == ["id", "title", "status", "end_date"]


def test_list_bad_list_fields_does_not_block_text_view(tmp_path, monkeypatch):
    repo = _setup_text_repo(tmp_path)
    schema_path = repo / "categories" / "shows.yaml"
    schema_path.write_text(schema_path.read_text(encoding="utf-8") + "list_fields: [bogus]\n", encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "shows", "--format", "text"])

    assert result.exit_code == 0, result.output


def test_list_schema_collision_is_a_clean_config_error(tmp_path, monkeypatch):
    repo = _setup_table_repo(tmp_path)
    schema_path = repo / "categories" / "widgets.yaml"
    schema_path.write_text(schema_path.read_text(encoding="utf-8").replace("  - {name: status,", "  - {name: title}\n  - {name: status,"), encoding="utf-8")
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 2
    assert "Config error" in result.output
    assert "title_en" in result.output


def test_list_fields_implies_table_over_parco_yaml_text_default(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path, parco_yaml="name: t\nlist: {format: text}\n"))

    result = runner.invoke(app, ["list", "widgets", "--fields", "status"])

    assert result.exit_code == 0, result.output
    assert _header(result.stdout) == ["id", "status"]


def test_list_config_that_is_not_a_mapping_is_a_clean_error(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_table_repo(tmp_path, parco_yaml="name: t\nlist: text\n"))

    result = runner.invoke(app, ["list", "widgets"])

    assert result.exit_code == 2
    assert "parco.yaml" in result.output
