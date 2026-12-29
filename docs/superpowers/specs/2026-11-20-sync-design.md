# `parco sync` — design (short)

## Intent

Back up the data repo to one or more git remotes configured in a file,
with one command. Pulling (syncing between machines) may come later; the
format must leave room for it without changes.

## Goals / non-goals

- Goal: `parco sync` = lint gate → commit pending changes → push to every
  remote in `sync.yaml` (or one, with `--remote`).
- Goal: remotes are configured in `sync.yaml`, by hand, by an optional
  `parco init` question, or by `parco sync --add URL [--name NAME]`
  (added 2026-12-28).
- Non-goal (for now): pulling/merging; `parco remote add/list/remove`
  commands; force-pushing ever.
- Anti-goal: silently removing or rewriting a git remote, or losing a
  remote's commits.

## Approaches

- **A. Push only, format ready for pull later** (chosen): smallest, does
  what is needed today.
- B. Push plus fast-forward-only pull: ready for several machines now, but
  more code and cases for a need that doesn't exist yet.

## Design

`sync.yaml` (data repo root, already a managed root file for `parco commit`):

```yaml
remotes:
  - {name: origin, url: git@github.com:<you>/parcours-data.git}
  - {name: drive,  url: /media/<drive>/parcours-data.git}
```

Unknown keys are ignored (room for later options such as `pull:`).
`parco init` writes a `sync.yaml` with `remotes: []` and a comment showing
the format. A missing file means "no remotes configured".

`parco sync [--remote NAME] [--non-interactive]`, in order:

1. **Config**: load `sync.yaml`; no remotes (or unknown `--remote`) → clear
   error, exit non-zero.
2. **Lint gate**: run lint; on errors print them and ask "Sync anyway?
   [y/N]". `--non-interactive` proceeds, prints the failures to stderr and
   appends them to `sync.log` in the platform user state dir
   (`platformdirs`), never in the data repo. Warnings alone don't gate.
3. **Commit**: reuse `parco commit`'s stage-and-commit (same skip rules);
   nothing pending is fine.
4. **Reconcile remotes** (each selected one): missing in git → `git remote
   add`; URL differs → warn and confirm before `git remote set-url`
   (`--non-interactive`: skip that remote with a warning); git remotes not
   in the file → left alone.
5. **Push**: `git push <name> <current branch>` (setting upstream). A
   rejected push (remote has commits we don't) is reported per remote with
   a hint, never forced; other remotes still get pushed. Exit non-zero if
   any remote failed.

Core/CLI split: `core/sync.py` loads config, reconciles and pushes, and
returns per-remote results / raises typed errors; the CLI owns the prompt,
output and the log write. Tests mock git (subprocess) for core and use
local bare repos for one end-to-end CLI test.

## Left to the builder

Exact messages, result dataclass shapes, how the state-dir log line is
formatted.
