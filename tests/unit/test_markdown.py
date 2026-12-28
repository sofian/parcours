import json
from datetime import date

from parcours.core.build import resolve_sections
from parcours.core.markdown import build_markdown
from parcours.core.profiles import Profile

XPANSE = "a,XPANSE,solo,2024-11-20,2024-11-22,"


def _repo(tmp_path, rows, language="en", **meta):
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "shows.yaml").write_text("""
name: shows
handler: generic
fields:
  - {name: id, generated: true}
  - {name: venue}
  - {name: kind}
  - {name: start_date, type: date}
  - {name: end_date, type: date}
  - {name: note}
""", encoding="utf-8")
    (tmp_path / "views.yaml").write_text("""
shows:
  source: shows
  entry_type: NormalEntry
  fields:
    name: "**{venue}**"
    start_date: start_date
    end_date: end_date
    summary: "{note}"
""", encoding="utf-8")
    (tmp_path / "identity.yaml").write_text("""
name: {first: Jane, last: Doe}
variants:
  academic:
    title_en: Associate Professor
    title_fr: Professeure agrégée
    email: jane@example.edu
    homepage: example.edu
""", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text(
        "id,category,en,fr\n"
        "shows,section,Shows,Expositions\n"
        "solo,subsection,Solo shows,Expositions individuelles\n",
        encoding="utf-8",
    )
    (tmp_path / "entries" / "shows.csv").write_text(
        "\n".join(["id,venue,kind,start_date,end_date,note", *rows]) + "\n", encoding="utf-8"
    )
    # No `theme`: only RenderCV needs one.
    profile = Profile(
        meta={"name": "agent", "language": language, "identity_variant": "academic", **meta},
        sections=[{"id": "shows", "source": "shows"}],
    )
    return tmp_path, profile


def _build(tmp_path, rows, sections=None, **kwargs):
    repo, profile = _repo(tmp_path, rows, **kwargs)
    if sections is not None:
        profile.sections = sections
    return build_markdown(repo, profile, date(2026, 12, 28))


def test_whole_document(tmp_path):
    assert _build(tmp_path, [XPANSE]) == (
        "# Jane Doe\n\nAssociate Professor\n\n"
        "- jane@example.edu\n- https://example.edu\n\n"
        "`cv-agent-en` · 2026-12-28\n\n"
        "## Shows\n\n- **XPANSE**, Nov 20–22, 2024.\n"
    )


def test_subsections_become_headings(tmp_path):
    text = _build(tmp_path, [XPANSE], sections=[{"id": "shows", "source": "shows", "subsections": {
        "field": "kind", "groups": [{"id": "solo", "values": ["solo"]}]}}])
    assert "## Shows\n\n### Solo shows\n\n- **XPANSE**" in text


def test_french_titles_and_dates(tmp_path):
    text = _build(tmp_path, [XPANSE], language="fr")
    assert "## Expositions\n\n- **XPANSE**, 20–22 nov. 2024.\n" in text


def test_profile_date_options_apply(tmp_path):
    rows = [XPANSE, "b,Biennale,solo,2024-03-01,2024-03-02,"]
    text = _build(tmp_path, rows, date_style="year", hide_repeated_dates=True)
    assert "- **XPANSE**, 2024.\n- **Biennale**.\n" in text


def test_empty_section_is_left_out(tmp_path):
    assert "## " not in _build(tmp_path, [])


def test_line_breaks_in_a_field_stay_on_one_line(tmp_path):
    text = _build(tmp_path, ['a,XPANSE,solo,2024,2024,"One\n\ntwo\u00a0!"'])
    assert "- **XPANSE**, 2024. One two\u00a0!\n" in text


def test_an_entry_with_nothing_to_show_gets_no_bullet(tmp_path):
    text = _build(tmp_path, [XPANSE, "b,,solo,,,"])
    assert text.count("\n- **") == 1 and "\n- \n" not in text and "\n- .\n" not in text
    assert text.endswith("- **XPANSE**, Nov 20–22, 2024.\n")


def test_citations_are_printed_verbatim(tmp_path):
    repo, profile = _repo(tmp_path, [])
    (repo / "categories" / "publications.yaml").write_text("""
name: publications
handler: publications
options: {json: library.json}
fields:
  - {name: id, generated: true}
  - {name: citekey, required: true}
""", encoding="utf-8")
    (repo / "library.json").write_text(json.dumps([
        {"id": "doe2024", "type": "article-journal", "title": "On Widgets", "DOI": "10.1/x",
         "author": [{"given": "Jane", "family": "Doe"}], "issued": {"date-parts": [[2024]]}},
    ]), encoding="utf-8")
    (repo / "entries" / "publications.csv").write_text("id,citekey\np1,doe2024\np2,gone\n", encoding="utf-8")
    with open(repo / "views.yaml", "a", encoding="utf-8") as fh:
        fh.write("publications:\n  source: publications\n  entry_type: NormalEntry\n"
                 '  fields: {name: "{zotero_citation}", date: "{zotero_date}"}\n')
    profile.sections = [{"id": "publications", "source": "publications", "citation_style": "apa"}]

    text = build_markdown(repo, profile, date(2026, 12, 28))

    [(_, entries)] = resolve_sections(repo, profile, citation_entries=True)
    assert "Widgets" in entries[0]["citation"]
    assert text.endswith(
        f"\n- {entries[0]['citation']}\n- [citekey 'gone' not found in citation export]\n"
    )


def test_a_title_made_of_symbols_is_kept(tmp_path):
    text = _build(tmp_path, ["a,∞,solo,,,", "b,???,solo,,,"])
    assert "- **∞**.\n- **???**" in text
