# Test fixtures

`sample_repo/` is a complete data repo, as `parco init` produces it, for
an invented person (Ada Exemple). Every entry is made up. The test suite
and CI lint it and build its two profiles.

- **Never run a writing command inside it** (`parco add`, `edit`,
  `delete`, `lint --fix`, `commit`, `sync`, `translation`, `refresh`).
  `stats` and `query` write too when an exchange rate is missing: give any
  new amount a row in `reference/rates.csv`. The repo is plain files with no
  `.git` of its own, so git would commit to this code repo instead.
- A test that needs git, or that writes, copies it to a temp dir first
  (and runs `git init` there if needed).
- Its `categories/`, `vocab.yaml` and `views.yaml` must stay identical to
  `parcours/starter_config/`: when a starter file changes, copy it here,
  and give any new category at least two rows.

`sample_repo_cv/` holds the text of its two CVs, which a test compares
with what the code builds.
