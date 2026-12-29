"""A small data repo whose grants look up their funder type in organizations
(shared by the lookup unit and CLI tests)."""


def write_organizations(repo, body):
    (repo / "entries").mkdir(exist_ok=True)
    (repo / "entries" / "organizations.csv").write_text("id,key,type\n" + body, encoding="utf-8")


def lookup_repo(tmp_path, grants_fields="", grants_rows="g1,FRQSC\ng2,Nobody\n", grants_header="id,funder",
                 organizations="o1,FRQSC,research-council\no2,CALQ,arts-council\n"):
    (tmp_path / "parco.yaml").write_text("{}\n", encoding="utf-8")
    (tmp_path / "categories").mkdir()
    (tmp_path / "categories" / "grants.yaml").write_text(
        "name: grants\nfields:\n  - {name: id, generated: true}\n  - {name: funder}\n" + grants_fields
        + "lookups:\n  - {name: funder_type, table: organizations, match: funder, field: type}\n", encoding="utf-8")
    (tmp_path / "categories" / "organizations.yaml").write_text(
        "name: organizations\nfields:\n  - {name: id, generated: true}\n  - {name: key, required: true}\n"
        "  - {name: type, vocab: organization_type}\n", encoding="utf-8")
    (tmp_path / "vocab.yaml").write_text("organization_type: [research-council, arts-council]\n", encoding="utf-8")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / "grants.csv").write_text(f"{grants_header}\n{grants_rows}", encoding="utf-8")
    if organizations is not None:
        write_organizations(tmp_path, organizations)
    return tmp_path


def lint_repo(tmp_path, **kwargs):
    repo = lookup_repo(tmp_path, **kwargs)
    (repo / "entries" / "translations.csv").write_text("id,category,en,fr\n", encoding="utf-8")
    return repo
