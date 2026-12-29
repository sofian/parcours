import json

from typer.testing import CliRunner

from parcours.cli.main import app

runner = CliRunner()


def _ids(stdout):
    """First-column values of a parco list table (skips header + rule)."""
    return [line.split("|")[0].strip() for line in stdout.splitlines()[2:] if "|" in line]


def _header(stdout):
    return [cell.strip() for cell in stdout.splitlines()[0].split("|")]


def _setup_publications_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "publications.yaml").write_text("""
name: publications
handler: publications
options:
  json: reference/library.json
  type_map:
    article-journal: journal-article
    book: book
fields:
  - {name: id, generated: true}
  - {name: citekey, required: true}
  - {name: status, required: true}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "library.json").write_text(json.dumps([
        {"id": "a", "type": "book"},
        {"id": "b", "type": "article-journal"},
        {"id": "c", "type": "book"},
    ]), encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    (tmp_path / "entries" / "publications.csv").write_text(
        "id,citekey,status\n"
        "p1,a,published\n"
        "p2,b,published\n"
        "p3,c,submitted\n",
        encoding="utf-8",
    )
    return tmp_path


def test_list_filters_on_a_derived_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(app, ["list", "publications", "--filter", "type=book"])

    assert result.exit_code == 0, result.stdout
    assert "p1" in _ids(result.stdout)
    assert "p3" in _ids(result.stdout)
    assert "p2" not in _ids(result.stdout)


def test_list_shows_the_derived_field_it_filtered_on(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(app, ["list", "publications", "--filter", "type=book"])

    assert "type" in _header(result.stdout)
    assert "book" in result.stdout


def test_list_combines_derived_and_stored_filters(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(
        app, ["list", "publications", "--filter", "type=book", "--filter", "status=published"],
    )

    assert result.exit_code == 0, result.stdout
    assert "p1" in _ids(result.stdout)
    assert "p3" not in _ids(result.stdout)


def test_list_orders_by_a_derived_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(app, ["list", "publications", "--order-by", "type"])

    assert result.exit_code == 0, result.stdout
    assert _ids(result.stdout)[-1] == "p2"


def test_list_unknown_filter_suggests_the_derived_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(app, ["list", "publications", "--filter", "typ=book"])

    assert result.exit_code == 2
    assert "Did you mean: type?" in result.stdout
