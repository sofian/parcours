"""A small data repo whose shows have readable keys, in a real git repo
(shared by the add/edit/lint/rename CLI tests)."""

import subprocess

SHOWS = """
name: shows
key: "{title|venue:2}-{date:year}"
fields:
  - {name: id, generated: true}
  - {name: title_en}
  - {name: title_fr}
  - {name: language, vocab: language, language_of: title}
  - {name: venue, required: true}
  - {name: date, type: date, required: true}
"""
PRESS = """
name: press
key: given
fields:
  - {name: id, generated: true}
  - {name: note}
"""
TOOLS = """
name: tools
fields:
  - {name: id, generated: true}
  - {name: name}
"""


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout


def key_repo(tmp_path, monkeypatch, shows="", press="", tools="", config="{}"):
    (tmp_path / "parco.yaml").write_text(config + "\n", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("language: [en, fr]\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    for name, schema, header, rows in (
        ("shows", SHOWS, "id,title_en,title_fr,language,venue,date", shows),
        ("press", PRESS, "id,note", press),
        ("tools", TOOLS, "id,name", tools),
    ):
        (tmp_path / "categories" / f"{name}.yaml").write_text(schema, encoding="utf-8")
        write_rows(tmp_path, name, header, rows)
    git(tmp_path, "init")
    git(tmp_path, "config", "user.email", "ada@example.com")
    git(tmp_path, "config", "user.name", "Ada Exemple")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "Initial")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write_rows(repo, name, header, rows):
    (repo / "entries" / f"{name}.csv").write_text(f"{header}\n{rows}", encoding="utf-8", newline="")


def rows_of(repo, name):
    return (repo / "entries" / f"{name}.csv").read_text(encoding="utf-8").splitlines()[1:]


def ids_of(repo, name):
    return [row.split(",")[0] for row in rows_of(repo, name)]


def last_message(repo):
    return git(repo, "log", "-1", "--format=%s").strip()
