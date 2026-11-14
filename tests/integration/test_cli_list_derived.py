import json

from typer.testing import CliRunner

from parcours.cli.main import app

runner = CliRunner()


def _setup_publications_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n")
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
""")
    (tmp_path / "vocab.yaml").write_text("{}\n")
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference" / "library.json").write_text(json.dumps([
        {"id": "a", "type": "book"},
        {"id": "b", "type": "article-journal"},
        {"id": "c", "type": "book"},
    ]), encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n")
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
    assert "id=p1" in result.stdout
    assert "id=p3" in result.stdout
    assert "id=p2" not in result.stdout


def test_list_shows_the_derived_field_it_filtered_on(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(app, ["list", "publications", "--filter", "type=book"])

    assert "type=book" in result.stdout


def test_list_combines_derived_and_stored_filters(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(
        app, ["list", "publications", "--filter", "type=book", "--filter", "status=published"],
    )

    assert result.exit_code == 0, result.stdout
    assert "id=p1" in result.stdout
    assert "id=p3" not in result.stdout


def test_list_orders_by_a_derived_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(app, ["list", "publications", "--order-by", "type"])

    assert result.exit_code == 0, result.stdout
    ids = [line.split(",")[0] for line in result.stdout.splitlines() if line.startswith("id=")]
    assert ids[-1] == "id=p2"


def test_list_unknown_filter_suggests_the_derived_field(tmp_path, monkeypatch):
    monkeypatch.chdir(_setup_publications_repo(tmp_path))

    result = runner.invoke(app, ["list", "publications", "--filter", "typ=book"])

    assert result.exit_code == 2
    assert "Did you mean: type?" in result.stdout
