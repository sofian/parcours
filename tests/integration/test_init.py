import re
import subprocess

import pytest
import yaml

from parcours.core.init import (
    GitIdentityMissing,
    GitInitFailed,
    InitAnswers,
    RepoAlreadyExists,
    ScaffoldInsideSourceRepo,
    check_git_identity_configured,
    scaffold_repo,
)
from parcours.core.lint import run_lint
from parcours.core.schema import load_all_schemas


def _answers(**overrides) -> InitAnswers:
    defaults = dict(
        first_name="Jane",
        last_name="Doe",
        variant_name="academic",
        languages=["en"],
        currency="CAD",
        title_en="Associate Professor",
    )
    defaults.update(overrides)
    return InitAnswers(**defaults)


def _set_git_env(monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")


def test_scaffold_repo_creates_every_expected_file(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers())

    assert (repo / "parco.yaml").is_file()
    assert (repo / "vocab.yaml").is_file()
    assert (repo / "entries" / "translations.csv").is_file()
    assert (repo / "views.yaml").is_file()
    assert (repo / "identity.yaml").is_file()
    assert (repo / "profiles" / "academic-en.yaml").is_file()

    assert run_lint(repo) == []

    schemas = load_all_schemas(repo / "categories")
    assert len(schemas) == 21
    for name, schema in schemas.items():
        csv_path = repo / "entries" / f"{name}.csv"
        assert csv_path.is_file()
        header = csv_path.read_text(encoding="utf-8").splitlines()[0]
        assert header.split(",") == schema.field_names()


def test_scaffold_repo_refuses_if_parco_yaml_already_exists(tmp_path):
    repo = tmp_path / "existing"
    repo.mkdir()
    (repo / "parco.yaml").write_text("currency: {default: CAD, report: CAD}\n", encoding="utf-8")

    with pytest.raises(RepoAlreadyExists):
        scaffold_repo(repo, _answers())

    assert not (repo / "vocab.yaml").exists()


def test_scaffold_repo_writes_currency_to_both_default_and_report(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers(currency="EUR"))

    config = yaml.safe_load((repo / "parco.yaml").read_text(encoding="utf-8"))
    assert config["currency"] == {"default": "EUR", "report": "EUR"}


def test_scaffold_repo_writes_the_key_settings(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers())

    keys = yaml.safe_load((repo / "parco.yaml").read_text(encoding="utf-8"))["keys"]
    assert (keys["language"], keys["rename"], list(keys["templates"])) == ("en", "auto", ["titled"])
    assert len(keys["templates"]["titled"]) == 2


def test_scaffold_repo_writes_a_flat_profile_for_one_language(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers(languages=["en"]))

    assert (repo / "profiles" / "academic-en.yaml").is_file()
    assert not (repo / "profiles" / "_academic.yaml").exists()
    profile = yaml.safe_load((repo / "profiles" / "academic-en.yaml").read_text(encoding="utf-8"))
    assert profile["meta"]["language"] == "en"
    assert "extends" not in profile
    assert len(profile["sections"]) == 21  # every starter view: one per non-skills category, plus showcases and performances


def test_scaffold_repo_writes_a_base_plus_extends_children_for_two_languages(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers(languages=["en", "fr"], title_fr="Professeure agrégée"))

    base = yaml.safe_load((repo / "profiles" / "_academic.yaml").read_text(encoding="utf-8"))
    assert "language" not in base["meta"]
    assert len(base["sections"]) == 21

    en_child = yaml.safe_load((repo / "profiles" / "academic-en.yaml").read_text(encoding="utf-8"))
    assert en_child == {"extends": "_academic", "meta": {"language": "en"}}
    fr_child = yaml.safe_load((repo / "profiles" / "academic-fr.yaml").read_text(encoding="utf-8"))
    assert fr_child == {"extends": "_academic", "meta": {"language": "fr"}}


def test_scaffold_repo_omits_blank_optional_identity_fields(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers(phone="", homepage=""))

    identity = yaml.safe_load((repo / "identity.yaml").read_text(encoding="utf-8"))
    variant = identity["variants"]["academic"]
    assert "phone" not in variant
    assert "homepage" not in variant
    assert variant["title_en"] == "Associate Professor"


def test_scaffold_repo_generated_sections_use_the_generic_order_by_rule(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers())

    profile = yaml.safe_load((repo / "profiles" / "academic-en.yaml").read_text(encoding="utf-8"))
    by_id = {s["id"]: s for s in profile["sections"]}
    assert by_id["grants"]["order_by"] == "start_date desc"
    assert by_id["artworks"]["order_by"] == "date desc"
    assert by_id["publications"]["order_by"] == "zotero_date desc"


def test_scaffold_repo_creates_a_real_git_repo_with_one_commit(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers())

    log = subprocess.run(
        ["git", "log", "--oneline"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout
    assert len(log.splitlines()) == 1
    assert "Initialized parco data repo" in log

    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout
    assert status.strip() == ""


def test_scaffold_repo_wraps_git_failure(tmp_path, monkeypatch):
    def _fail(cmd, *args, **kwargs):
        if cmd[:2] == ["git", "var"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")
        raise subprocess.CalledProcessError(1, "git", stderr=b"fatal: unable to auto-detect email address")

    monkeypatch.setattr("parcours.core.init.subprocess.run", _fail)
    repo = tmp_path / "my-cv"

    with pytest.raises(GitInitFailed):
        scaffold_repo(repo, _answers())


def test_check_git_identity_configured_passes_when_identity_is_set(monkeypatch):
    _set_git_env(monkeypatch)
    check_git_identity_configured()  # must not raise


def test_check_git_identity_configured_raises_when_git_cannot_resolve_identity(monkeypatch):
    def _fail(*args, **kwargs):
        raise subprocess.CalledProcessError(
            128, ["git", "var", "GIT_AUTHOR_IDENT"],
            stderr=b"fatal: unable to auto-detect email address",
        )

    monkeypatch.setattr("parcours.core.init.subprocess.run", _fail)

    with pytest.raises(GitIdentityMissing, match="git config --global"):
        check_git_identity_configured()


def test_scaffold_repo_leaves_default_citation_export_path_when_blank(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers(citation_export_path=""))

    for name in ("publications", "catalog", "review"):
        content = (repo / "categories" / f"{name}.yaml").read_text(encoding="utf-8")
        assert "json: reference/library.json" in content


def test_scaffold_repo_writes_a_custom_citation_export_path(tmp_path, monkeypatch):
    _set_git_env(monkeypatch)
    repo = tmp_path / "my-cv"

    scaffold_repo(repo, _answers(citation_export_path="/home/jane/Zotero/library.json"))

    for name in ("publications", "catalog", "review"):
        content = (repo / "categories" / f"{name}.yaml").read_text(encoding="utf-8")
        assert "json: /home/jane/Zotero/library.json" in content
        # The rest of the file's comments/formatting must survive untouched.
        assert "bib:" in content


def test_scaffold_repo_refuses_a_target_inside_the_source_checkout(tmp_path, monkeypatch):
    fake_source_root = tmp_path / "parcours-checkout"
    fake_source_root.mkdir()
    (fake_source_root / ".git").mkdir()
    monkeypatch.setattr("parcours.core.init._find_git_root", lambda start: fake_source_root)

    target = fake_source_root / "my-cv"

    with pytest.raises(ScaffoldInsideSourceRepo, match=re.escape(str(fake_source_root))):
        scaffold_repo(target, _answers())

    assert not (target / "parco.yaml").exists()


def test_scaffold_repo_allows_a_target_outside_the_source_checkout(tmp_path, monkeypatch):
    fake_source_root = tmp_path / "parcours-checkout"
    fake_source_root.mkdir()
    (fake_source_root / ".git").mkdir()
    monkeypatch.setattr("parcours.core.init._find_git_root", lambda start: fake_source_root)
    _set_git_env(monkeypatch)

    target = tmp_path / "my-cv"

    scaffold_repo(target, _answers())

    assert (target / "parco.yaml").is_file()


def test_scaffold_repo_raises_git_identity_missing_and_writes_nothing(tmp_path, monkeypatch):
    def _fail_identity_check(cmd, *args, **kwargs):
        if cmd[:2] == ["git", "var"]:
            raise subprocess.CalledProcessError(
                128, cmd, stderr=b"fatal: unable to auto-detect email address",
            )
        raise AssertionError(f"unexpected subprocess call after identity check should have stopped everything: {cmd}")

    monkeypatch.setattr("parcours.core.init.subprocess.run", _fail_identity_check)
    repo = tmp_path / "my-cv"

    with pytest.raises(GitIdentityMissing):
        scaffold_repo(repo, _answers())

    assert not (repo / "parco.yaml").exists()
    assert not (repo / "identity.yaml").exists()
    assert not (repo / "categories").exists()
