from typer.testing import CliRunner

from parcours.cli.main import app

runner = CliRunner()


def _setup_data_repo(tmp_path):
    (tmp_path / "parco.yaml").write_text("name: test-repo\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text("""
name: grants
handler: generic
fields:
  - {name: id, generated: true}
  - {name: title_en, required: true}
  - {name: title_fr}
  - {name: funder, required: true}
  - {name: role, required: true}
  - {name: start_date, type: date, precision: month, required: true}
  - {name: end_date, type: date, precision: month}
""", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text(
        "id,category,en,fr\ngrants,section,Grants,Subventions\n", encoding="utf-8"
    )
    (tmp_path / "identity.yaml").write_text("""
name:
  first: Jane
  last: Doe
variants:
  academic:
    email: jane@example.edu
""", encoding="utf-8")
    (tmp_path / "views.yaml").write_text("""
grants:
  source: grants
  entry_type: NormalEntry
  fields:
    name: "{title}"
    start_date: start_date
    end_date: end_date
""", encoding="utf-8")
    (tmp_path / "profiles").mkdir()
    (tmp_path / "profiles" / "academic-en.yaml").write_text("""
meta:
  name: academic
  language: en
  format: pdf
  theme: sb2nov
  identity_variant: academic
sections:
  - id: grants
    source: grants
""", encoding="utf-8")
    return tmp_path


def test_build_writes_the_rendered_file(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "grants.csv").write_text(
        "id,title_en,title_fr,funder,role,start_date,end_date\n"
        "g1,Big Grant,Grande subvention,FRQSC,PI,2020-01,2022-01\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)

    def _fake_render(cmd, check, capture_output, text):
        # cmd = ["rendercv", "render", <input>, path_flag, <output>, ...disable_flags]
        output_path = cmd[4]
        __import__("pathlib").Path(output_path).write_bytes(b"fake pdf bytes")

    monkeypatch.setattr("parcours.core.build.subprocess.run", _fake_render)

    result = runner.invoke(app, ["build", "--profile", "academic-en"])

    assert result.exit_code == 0, result.stdout
    assert (repo / "build" / "cv-academic-en.pdf").is_file()


def test_build_refuses_on_lint_error_without_force(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "grants.csv").write_text(
        "id,title_en,title_fr,funder,role,start_date,end_date\n"
        "g1,,,,,2020-01,2022-01\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["build", "--profile", "academic-en"])

    assert result.exit_code == 1, result.stdout
    assert "lint error" in result.stdout


def test_build_force_bypasses_lint_gate(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "grants.csv").write_text(
        "id,title_en,title_fr,funder,role,start_date,end_date\n"
        "g1,,,,,2020-01,2022-01\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)

    def _fake_render(cmd, check, capture_output, text):
        output_path = cmd[4]
        __import__("pathlib").Path(output_path).write_bytes(b"fake pdf bytes")

    monkeypatch.setattr("parcours.core.build.subprocess.run", _fake_render)

    result = runner.invoke(app, ["build", "--profile", "academic-en", "--force"])

    assert result.exit_code == 0, result.stdout


def test_build_rejects_docx(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "grants.csv").write_text(
        "id,title_en,title_fr,funder,role,start_date,end_date\n"
        "g1,Big Grant,Grande subvention,FRQSC,PI,2020-01,2022-01\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "docx"])

    assert result.exit_code == 1
    assert "not yet supported" in result.stdout


def test_build_unknown_profile_exits_cleanly(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    monkeypatch.chdir(repo)

    result = runner.invoke(app, ["build", "--profile", "nonexistent"])

    assert result.exit_code == 2
    assert "profile" in result.stdout.lower()


def test_build_respects_custom_output_dir(tmp_path, monkeypatch):
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "grants.csv").write_text(
        "id,title_en,title_fr,funder,role,start_date,end_date\n"
        "g1,Big Grant,Grande subvention,FRQSC,PI,2020-01,2022-01\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)

    def _fake_render(cmd, check, capture_output, text):
        output_path = cmd[4]
        __import__("pathlib").Path(output_path).write_bytes(b"fake pdf bytes")

    monkeypatch.setattr("parcours.core.build.subprocess.run", _fake_render)

    result = runner.invoke(
        app, ["build", "--profile", "academic-en", "--output-dir", str(tmp_path / "custom")]
    )

    assert result.exit_code == 0, result.stdout
    assert (tmp_path / "custom" / "cv-academic-en.pdf").is_file()


def _grant_repo(tmp_path, monkeypatch, row="g1,Big Grant,Grande subvention,FRQSC,PI,2020-01,2022-01"):
    """A one-grant repo where calling RenderCV fails the test."""
    repo = _setup_data_repo(tmp_path)
    (repo / "entries" / "grants.csv").write_text(
        f"id,title_en,title_fr,funder,role,start_date,end_date\n{row}\n", encoding="utf-8"
    )
    monkeypatch.chdir(repo)

    def _no_render(*args, **kwargs):
        raise AssertionError("rendercv was called")

    monkeypatch.setattr("parcours.core.build.subprocess.run", _no_render)
    return repo


def test_build_markdown_writes_the_file_without_rendercv(tmp_path, monkeypatch):
    repo = _grant_repo(tmp_path, monkeypatch, "g1,Été,,FRQSC,PI,2020-01,2022-01")
    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "markdown"])
    assert result.exit_code == 0, result.stdout
    content = (repo / "build" / "cv-academic-en.md").read_bytes()
    assert "## Grants\n\n- Été, Jan 2020 – Jan 2022.\n".encode("utf-8") in content
    assert b"\r" not in content


def test_build_markdown_from_the_profiles_own_format(tmp_path, monkeypatch):
    repo = _grant_repo(tmp_path, monkeypatch)
    path = repo / "profiles" / "academic-en.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("format: pdf", "format: markdown"), encoding="utf-8")
    assert runner.invoke(app, ["build", "--profile", "academic-en"]).exit_code == 0
    assert (repo / "build" / "cv-academic-en.md").is_file()


def test_build_markdown_keeps_the_lint_gate(tmp_path, monkeypatch):
    _grant_repo(tmp_path, monkeypatch, "g1,,,,,2020-01,2022-01")
    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "markdown"])
    assert result.exit_code == 1 and "lint error" in result.stdout


def test_build_names_the_supported_formats(tmp_path, monkeypatch):
    _grant_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "odt"])
    assert result.exit_code == 1
    assert "Unknown format 'odt' (choose from pdf, typst, html, markdown)" in result.stdout
    assert "Pandoc" not in result.stdout


def test_build_pdf_from_a_profile_without_a_theme_exits_cleanly(tmp_path, monkeypatch):
    repo = _grant_repo(tmp_path, monkeypatch)
    path = repo / "profiles" / "academic-en.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("  theme: sb2nov\n", ""), encoding="utf-8")
    result = runner.invoke(app, ["build", "--profile", "academic-en", "--format", "pdf"])
    assert result.exit_code == 1
    assert "meta.theme" in result.stdout
