"""Checks on the sample data repo (tests/fixtures/sample_repo): it must
stay valid and in step with the starter config that `parco init` ships."""

import csv
import datetime
import os
import shutil
import sysconfig
from pathlib import Path

import pytest

import parcours
from parcours.core.build import run_build
from parcours.core.entries import outdated_keys
from parcours.core.lint import run_lint
from parcours.core.markdown import build_markdown
from parcours.core.profiles import load_profile
from parcours.core.schema import load_all_schemas

SAMPLE_REPO = Path(__file__).resolve().parents[1] / "fixtures" / "sample_repo"
SAMPLE_CVS = SAMPLE_REPO.parent / "sample_repo_cv"
STARTER = Path(parcours.__file__).resolve().parent / "starter_config"


def _rows(category: str) -> list[dict]:
    with open(SAMPLE_REPO / "entries" / f"{category}.csv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _category_names(root: Path) -> list[str]:
    return sorted(path.stem for path in (root / "categories").glob("*.yaml"))


def test_sample_repo_is_plain_files():
    assert (SAMPLE_REPO / "parco.yaml").is_file()
    assert not (SAMPLE_REPO / ".git").exists()


def test_sample_repo_lints_clean():
    assert (SAMPLE_REPO / "parco.yaml").is_file()
    assert run_lint(SAMPLE_REPO) == []  # no errors and no warnings


def test_sample_repo_config_matches_the_starter():
    assert _category_names(SAMPLE_REPO) == _category_names(STARTER)
    relative = [f"categories/{name}.yaml" for name in _category_names(STARTER)] + ["vocab.yaml", "views.yaml"]
    for path in relative:
        assert (SAMPLE_REPO / path).read_text(encoding="utf-8") == (STARTER / path).read_text(encoding="utf-8"), path


def test_sample_repo_keys_match_their_templates():
    for name, schema in load_all_schemas(SAMPLE_REPO / "categories").items():
        assert outdated_keys(SAMPLE_REPO, schema) == {}, name


def test_sample_repo_has_rows_in_every_category():
    # Names come from the starter: a category added there needs sample rows.
    for name in _category_names(STARTER):
        assert len(_rows(name)) >= 2, name


def test_sample_repo_has_text_outside_latin1():
    text = (SAMPLE_REPO / "entries" / "exhibitions.csv").read_text(encoding="utf-8")
    assert any(ord(char) > 0xFF for char in text)


@pytest.mark.parametrize("profile_name, heading", [("academic-en", "Grants"), ("academic-fr", "Subventions")])
def test_sample_repo_builds_markdown(tmp_path, profile_name, heading):
    profile = load_profile(SAMPLE_REPO / "profiles", profile_name)
    text = run_build(SAMPLE_REPO, profile, "markdown", tmp_path).read_text(encoding="utf-8")
    assert "Ada Exemple" in text
    assert heading in text


@pytest.mark.parametrize("profile_name", ["academic-en", "academic-fr"])
def test_sample_cv_reads_as_expected(profile_name):
    """Every word of it, so that no change goes unnoticed. When one is
    meant, build the profile again into `sample_repo_cv/` and review it."""
    expected = (SAMPLE_CVS / f"cv-{profile_name}.md").read_text(encoding="utf-8")
    profile = load_profile(SAMPLE_REPO / "profiles", profile_name)
    assert build_markdown(SAMPLE_REPO, profile, datetime.date(2026, 12, 31)) == expected


@pytest.mark.parametrize("profile_name, line", [
    ("academic-en", "Moderated by Ada Exemple."), ("academic-fr", "Modération : Ada Exemple."),
])
def test_sample_cv_names_the_moderator_of_a_presentation(tmp_path, profile_name, line):
    profile = load_profile(SAMPLE_REPO / "profiles", profile_name)
    text = run_build(SAMPLE_REPO, profile, "markdown", tmp_path).read_text(encoding="utf-8")
    assert text.count(line) == 1
    assert text.count(line.split(" Ada")[0]) == 1   # nothing for the presentations without one


@pytest.mark.parametrize("profile_name", ["academic-en", "academic-fr"])
def test_sample_repo_renders_through_the_real_rendercv(tmp_path, monkeypatch, profile_name):
    """The one test that runs RenderCV itself: it alone can show that our
    data passes its validation and that it starts on each platform."""
    monkeypatch.setenv("PATH", sysconfig.get_path("scripts") + os.pathsep + os.environ["PATH"])
    # What a system whose encoding isn't UTF-8 (Windows) gives RenderCV.
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    profile = load_profile(SAMPLE_REPO / "profiles", profile_name)
    text = run_build(SAMPLE_REPO, profile, "typst", tmp_path).read_text(encoding="utf-8")
    assert "Festival Światło" in text


def test_sample_repo_lints_clean_with_windows_line_endings(tmp_path):
    copy = tmp_path / "repo"
    shutil.copytree(SAMPLE_REPO, copy)
    for path in copy.rglob("*"):
        if path.suffix in {".csv", ".yaml", ".json"}:
            data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            path.write_bytes(data)
    assert run_lint(copy) == []
