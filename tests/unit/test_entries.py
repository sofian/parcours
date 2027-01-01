import pytest

from parcours.core.entries import (
    AmbiguousKey, EntryNotFound, FileOpenElsewhere, InvalidKey, KeyRequired, add_entry, delete_entry, edit_entry, fill_missing_ids,
    new_id, outdated_keys, rename_entries,
)
from parcours.core.schema import CategorySchema, FieldSpec


def _schema():
    return CategorySchema(
        name="widgets",
        fields=[
            FieldSpec(name="id", generated=True),
            FieldSpec(name="title_en", required=True),
            FieldSpec(name="status"),
        ],
    )


def _no_commit(monkeypatch):
    calls = []

    def fake_commit(data_dir, filename, message, was_already_dirty):
        calls.append((data_dir, filename, message, was_already_dirty))

    monkeypatch.setattr("parcours.core.entries.git_commit", fake_commit)
    # These tests exercise add/edit/delete_entry behavior against a plain
    # tmp_path that is never a real git repo, so the real is_file_dirty
    # (which shells out to `git status`) would fail with "not a git
    # repository". Stub it to report clean, matching these tests' intent.
    monkeypatch.setattr("parcours.core.entries.is_file_dirty", lambda data_dir, filename: False)
    return calls


def test_id_without_key_templates_is_six_hex_chars(tmp_path):
    row_id = new_id(tmp_path, _schema(), {}, [])
    assert len(row_id) == 6
    int(row_id, 16)  # doesn't raise


def test_random_id_avoids_collision_with_taken_ids(tmp_path, monkeypatch):
    responses = iter(["abc123", "def456"])
    monkeypatch.setattr("parcours.core.entries.secrets.token_hex", lambda n: next(responses))

    row_id = new_id(tmp_path, _schema(), {}, ["abc123"])

    assert row_id == "def456"


def test_add_entry_creates_csv_with_header_and_generated_id(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    schema = _schema()

    row = add_entry(tmp_path, schema, {"title_en": "A Widget", "status": "draft"})

    assert row["title_en"] == "A Widget"
    assert len(row["id"]) == 6
    content = (tmp_path / "entries" / "widgets.csv").read_text(encoding="utf-8")
    assert content.splitlines()[0] == "id,title_en,status"
    assert row["id"] in content
    assert calls == [(tmp_path, ["entries/widgets.csv"], f"Added widgets entry {row['id']}", False)]


def test_add_entry_appends_to_existing_csv(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    schema = _schema()
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text("id,title_en,status\nabc123,First,draft\n", encoding="utf-8")

    add_entry(tmp_path, schema, {"title_en": "Second", "status": "published"})

    lines = (tmp_path / "entries" / "widgets.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    assert "First" in lines[1]
    assert "Second" in lines[2]


def test_edit_entry_updates_matching_row_and_keeps_others(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    schema = _schema()
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First,draft\ndef456,Second,draft\n", encoding="utf-8"
    )

    updated = edit_entry(tmp_path, schema, "abc123", {"title_en": "First (revised)", "status": "published"})

    assert updated == {"id": "abc123", "title_en": "First (revised)", "status": "published"}
    lines = (tmp_path / "entries" / "widgets.csv").read_text(encoding="utf-8").splitlines()
    assert "First (revised)" in lines[1]
    assert "Second" in lines[2]
    assert calls == [(tmp_path, ["entries/widgets.csv"], "Edited widgets entry abc123", False)]


def test_edit_entry_raises_for_unknown_id(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    schema = _schema()
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text("id,title_en,status\nabc123,First,draft\n", encoding="utf-8")

    with pytest.raises(EntryNotFound):
        edit_entry(tmp_path, schema, "nonexistent", {"title_en": "X", "status": "draft"})


def test_delete_entry_removes_matching_row(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    schema = _schema()
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text(
        "id,title_en,status\nabc123,First,draft\ndef456,Second,draft\n", encoding="utf-8"
    )

    delete_entry(tmp_path, schema, "abc123")

    lines = (tmp_path / "entries" / "widgets.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert "Second" in lines[1]
    assert calls == [(tmp_path, "entries/widgets.csv", "Deleted widgets entry abc123", False)]


def test_delete_entry_raises_for_unknown_id(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    schema = _schema()
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_text("id,title_en,status\nabc123,First,draft\n", encoding="utf-8")

    with pytest.raises(EntryNotFound):
        delete_entry(tmp_path, schema, "nonexistent")


def test_write_preserves_lf_line_endings(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    schema = _schema()
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "widgets.csv").write_bytes(b"id,title_en,status\nabc123,First,draft\n")

    add_entry(tmp_path, schema, {"title_en": "Second", "status": "published"})

    raw = (tmp_path / "entries" / "widgets.csv").read_bytes()
    assert b"\r\n" not in raw


import subprocess
from parcours.core.entries import git_commit, is_file_dirty


def _init_git_repo(path):
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True, capture_output=True)


def test_git_commit_commits_when_not_already_dirty(tmp_path):
    _init_git_repo(tmp_path)
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "widgets.csv").write_text("id,title_en\nabc123,First\n", encoding="utf-8")
    committed = git_commit(tmp_path, "widgets.csv", "Added widgets entry abc123", was_already_dirty=False)

    assert committed is True
    log = subprocess.run(["git", "log", "--oneline"], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert "Added widgets entry abc123" in log.stdout


def test_git_commit_skips_when_told_already_dirty(tmp_path):
    _init_git_repo(tmp_path)
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "widgets.csv").write_text("id,title_en\nabc123,First\n", encoding="utf-8")
    committed = git_commit(tmp_path, "widgets.csv", "Added widgets entry abc123", was_already_dirty=True)

    assert committed is False
    log = subprocess.run(["git", "log", "--oneline"], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert "Added widgets entry abc123" not in log.stdout
    # The write itself still happened — nothing was rolled back.
    assert "abc123" in (tmp_path / "widgets.csv").read_text(encoding="utf-8")


def test_git_commit_returns_false_on_true_noop_edit(tmp_path):
    _init_git_repo(tmp_path)
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=tmp_path, check=True, capture_output=True)

    # Identical content — nothing actually changed.
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    committed = git_commit(tmp_path, "widgets.csv", "No-op edit", was_already_dirty=False)

    assert committed is False
    log = subprocess.run(["git", "log", "--oneline"], cwd=tmp_path, check=True, capture_output=True, text=True)
    assert "No-op edit" not in log.stdout


def test_is_file_dirty_false_on_clean_tracked_file(tmp_path):
    _init_git_repo(tmp_path)
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=tmp_path, check=True, capture_output=True)

    assert is_file_dirty(tmp_path, "widgets.csv") is False


def test_is_file_dirty_true_on_unstaged_hand_edit(tmp_path):
    _init_git_repo(tmp_path)
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "widgets.csv").write_text("id,title_en\nzzz999,Pending\n", encoding="utf-8")

    assert is_file_dirty(tmp_path, "widgets.csv") is True


def test_is_file_dirty_true_on_staged_change(tmp_path):
    _init_git_repo(tmp_path)
    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "widgets.csv").write_text("id,title_en\nzzz999,Pending\n", encoding="utf-8")
    subprocess.run(["git", "add", "widgets.csv"], cwd=tmp_path, check=True, capture_output=True)

    assert is_file_dirty(tmp_path, "widgets.csv") is True


def test_is_file_dirty_false_on_untracked_file(tmp_path):
    _init_git_repo(tmp_path)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "Initial"], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "widgets.csv").write_text("id,title_en\n", encoding="utf-8")

    assert is_file_dirty(tmp_path, "widgets.csv") is False


def _write_widgets(tmp_path, body):
    (tmp_path / "entries").mkdir(exist_ok=True)
    path = tmp_path / "entries" / "widgets.csv"
    path.write_text("id,title_en,status\n" + body, encoding="utf-8")
    return path


def test_fill_missing_ids_gives_each_blank_row_a_unique_id_and_keeps_the_others(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    path = _write_widgets(tmp_path, "abc123,First,draft\n,Second,draft\n,Third,\n")

    result = fill_missing_ids(tmp_path, {"widgets": _schema()})

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[1] == "abc123,First,draft"
    new_ids = [line.split(",")[0] for line in lines[2:]]
    assert [line.split(",", 1)[1] for line in lines[2:]] == ["Second,draft", "Third,"]
    assert all(len(i) == 6 for i in new_ids) and len(set(new_ids + ["abc123"])) == 3
    assert result.filled == {"widgets": new_ids}
    assert calls[0][1:3] == ("entries/widgets.csv", "Filled 2 missing widgets ids")


def test_fill_missing_ids_leaves_complete_files_untouched(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    path = _write_widgets(tmp_path, "abc123,First,draft\n")
    before = path.read_bytes()

    result = fill_missing_ids(tmp_path, {"widgets": _schema()})

    assert result.filled == {} and calls == []
    assert path.read_bytes() == before


def test_fill_missing_ids_skips_a_file_open_in_libreoffice(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    path = _write_widgets(tmp_path, ",Second,draft\n")
    (tmp_path / "entries" / ".~lock.widgets.csv#").write_text("lock", encoding="utf-8")
    before = path.read_bytes()

    result = fill_missing_ids(tmp_path, {"widgets": _schema()})

    assert result.locked == ["widgets"] and result.filled == {} and calls == []
    assert path.read_bytes() == before


def _shows(key="{title:2}-{date:year}", **kwargs):
    names = ("title_en", "venue", "date")
    return CategorySchema(name="shows", key=key, fields=[FieldSpec("id", generated=True), *map(FieldSpec, names)], **kwargs)


def _write_shows(tmp_path, *rows):
    csv_path = tmp_path / "entries" / "shows.csv"
    csv_path.parent.mkdir(exist_ok=True)
    csv_path.write_text("\n".join(["id,title_en,venue,date", *rows]) + "\n", encoding="utf-8")
    return csv_path


def _ids(csv_path):
    return [line.split(",")[0] for line in csv_path.read_text(encoding="utf-8").splitlines()[1:]]


_VALUES = {"title_en": "Absences", "venue": "Avatar", "date": "2009"}


def test_add_entry_writes_the_proposed_key(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "absences-2009,Absences,Oboro,2009")
    assert add_entry(tmp_path, _shows(), _VALUES)["id"] == "absences-2009-b"
    assert _ids(csv_path) == ["absences-2009", "absences-2009-b"]
    assert calls[-1][2] == "Added shows entry absences-2009-b"


def test_add_entry_uses_the_repo_key_settings(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    (tmp_path / "parco.yaml").write_text("keys: {templates: {short: '{venue:1}'}}\n", encoding="utf-8")
    assert add_entry(tmp_path, _shows("short"), _VALUES)["id"] == "avatar"


def test_add_entry_writes_a_typed_key(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    assert add_entry(tmp_path, _shows(), _VALUES, key="My show")["id"] == "My show"


@pytest.mark.parametrize("key", ["ABSENCES-2009", "a;b", ""])
def test_add_entry_refuses_a_taken_or_invalid_key(tmp_path, monkeypatch, key):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "absences-2009,Absences,Oboro,2009")
    with pytest.raises(InvalidKey):
        add_entry(tmp_path, _shows(), _VALUES, key=key)
    assert _ids(csv_path) == ["absences-2009"] and calls == []


def test_add_entry_needs_a_typed_key_when_given(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    with pytest.raises(KeyRequired, match="shows"):
        add_entry(tmp_path, _shows("given"), _VALUES)
    assert add_entry(tmp_path, _shows("given"), _VALUES, key="exemple2009")["id"] == "exemple2009"


def test_edit_entry_can_change_the_key(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "old,Old,Oboro,2009", "other,Other,Oboro,2010")
    row = edit_entry(tmp_path, _shows(), "old", _VALUES, new_id="absences-2009")
    assert row["id"] == "absences-2009"
    assert csv_path.read_text(encoding="utf-8").splitlines()[1:] == [
        "absences-2009,Absences,Avatar,2009", "other,Other,Oboro,2010"]
    assert calls[-1][2] == "Edited shows entry absences-2009 (was old)"


def test_edit_entry_refuses_a_taken_key(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "old,Old,Oboro,2009", "other,Other,Oboro,2010")
    with pytest.raises(InvalidKey):
        edit_entry(tmp_path, _shows(), "old", _VALUES, new_id="Other")
    assert _ids(csv_path) == ["old", "other"]


def test_rename_entries_commit_messages(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "a,A,,", "b,B,,", "c,C,,")
    rename_entries(tmp_path, _shows(), {"a": "x"})
    assert calls[-1][2] == "Renamed shows entry a to x"
    rename_entries(tmp_path, _shows(), {"x": "1", "b": "2", "c": "3"})
    assert calls[-1][2] == "Renamed 3 shows entries"
    assert _ids(csv_path) == ["1", "2", "3"]


@pytest.mark.parametrize("renames, expected", [
    ({"a": "b", "b": "c", "c": "d"}, ["b,A", "c,B", "d,C"]),
    ({"a": "b", "b": "a"}, ["b,A", "a,B", "c,C"]),
    ({"a": "A"}, ["A,A", "b,B", "c,C"]),
])
def test_rename_handles_chains_and_swaps(tmp_path, monkeypatch, renames, expected):
    _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "a,A,,", "b,B,,", "c,C,,")
    rename_entries(tmp_path, _shows(), renames)
    assert [line[:3] for line in csv_path.read_text(encoding="utf-8").splitlines()[1:]] == expected


@pytest.mark.parametrize("renames, error", [
    ({"a": "c"}, InvalidKey), ({"a": "x", "b": "X"}, InvalidKey), ({"a": " "}, InvalidKey), ({"z": "x"}, EntryNotFound),
])
def test_rename_refuses_clashes_and_unknown_keys(tmp_path, monkeypatch, renames, error):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "a,A,,", "b,B,,", "c,C,,")
    with pytest.raises(error):
        rename_entries(tmp_path, _shows(), renames)
    assert _ids(csv_path) == ["a", "b", "c"] and calls == []


def test_shared_id_is_refused(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "a,A,,", "a,B,,")
    before = csv_path.read_text(encoding="utf-8")
    for action in (
        lambda: edit_entry(tmp_path, _shows(), "a", _VALUES),
        lambda: rename_entries(tmp_path, _shows(), {"a": "x"}),
        lambda: delete_entry(tmp_path, _shows(), "a"),
    ):
        with pytest.raises(AmbiguousKey, match="'a'"):
            action()
    assert csv_path.read_text(encoding="utf-8") == before and calls == []


def test_outdated_keys_lists_chosen_keys_and_keeps_proposals_distinct(tmp_path):
    _write_shows(
        tmp_path, "x1,Absences,Avatar,2009", "x2,Absences,Oboro,2009", "my-show,Vide,,2010", "tour-2011,Tour,,2011",
        "twice,Deux,,2012", "twice,Trois,,2012", ",Blank,,2012",
    )
    assert outdated_keys(tmp_path, _shows()) == {
        "x1": "absences-2009", "x2": "absences-2009-b", "my-show": "vide-2010"}


def test_outdated_keys_may_reuse_a_key_that_is_freed(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "vide-2010,Absences,,2009", "x,Vide,,2010")
    renames = outdated_keys(tmp_path, _shows())
    assert renames == {"vide-2010": "absences-2009", "x": "vide-2010"}
    rename_entries(tmp_path, _shows(), renames)
    assert _ids(csv_path) == ["absences-2009", "vide-2010"]


@pytest.mark.parametrize("schema", [_shows("given"), _shows(None), _shows(key_rename="manual")])
def test_outdated_keys_skips_categories_that_never_follow(tmp_path, schema):
    _write_shows(tmp_path, "x1,Absences,Avatar,2009")
    assert outdated_keys(tmp_path, schema) == {}


def test_fill_missing_ids_writes_readable_keys(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, ",Absences,Avatar,2009", "kept,Vide,,2010", ",Absences,Oboro,2009")
    result = fill_missing_ids(tmp_path, {"shows": _shows()})
    assert result.filled == {"shows": ["absences-2009", "absences-2009-b"]}
    assert _ids(csv_path) == ["absences-2009", "kept", "absences-2009-b"]


def test_fill_missing_ids_leaves_given_keys_to_the_user(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, ",Absences,Avatar,2009")
    result = fill_missing_ids(tmp_path, {"shows": _shows("given")})
    assert (result.filled, result.needs_key) == ({}, ["shows"])
    assert _ids(csv_path) == [""] and calls == []


def test_rename_refuses_a_file_open_in_libreoffice(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    csv_path = _write_shows(tmp_path, "a,A,,")
    (tmp_path / "entries" / ".~lock.shows.csv#").write_text("", encoding="utf-8")
    with pytest.raises(FileOpenElsewhere, match="entries/shows.csv"):
        rename_entries(tmp_path, _shows(), {"a": "x"})
    assert _ids(csv_path) == ["a"] and calls == []


def test_several_blank_ids_point_to_lint_fix(tmp_path, monkeypatch):
    _no_commit(monkeypatch)
    _write_shows(tmp_path, ",A,,", ",B,,")
    for key, advice in (("{title}", "lint --fix"), ("given", "entries/shows.csv")):
        with pytest.raises(AmbiguousKey, match=advice) as caught:
            delete_entry(tmp_path, _shows(key), None)
        assert "None" not in str(caught.value)


def test_edit_gives_a_blank_id_its_key_without_naming_none(tmp_path, monkeypatch):
    calls = _no_commit(monkeypatch)
    _write_shows(tmp_path, ",A,,")
    edit_entry(tmp_path, _shows(), None, _VALUES, new_id="absences-2009")
    assert calls[-1][2] == "Edited shows entry absences-2009 (had no id)"
