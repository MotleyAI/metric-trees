## Why

The repo has no CI: lint, the type check and the tests run only on the author's machine. The suite is also slow to run serially (497 tests in 3 min 38 s), and nothing stops an unformatted or lint-failing file from being committed.

## What Changes

- A GitHub Actions workflow on pull requests and on pushes to `main`: ruff lint, ruff format check, the type check (`basedpyright` 1.40.2) and the tests, on Python 3.12.
- The tests run in parallel: `pytest-xdist` in the dev group and `addopts = "-n auto"`, so plain `uv run pytest` uses one worker per core locally and in CI.
- CI cost: the uv package cache is kept between runs, a superseded run of the same ref is cancelled, and a push to `main` skips lint and tests when the same tree already passed (a marker artifact named after the tree hash).
- A commit hook (lefthook) that fixes lint findings and reformats the staged Python files, and re-stages them, so the commit lands formatted.
- `README.md`, `CLAUDE.md` and `living-architecture.yaml` name the same commands and paths as CI.

## Capabilities

### New Capabilities

None. This is tooling: no behaviour of the package changes, so the change sets `skip_specs: true`.

### Modified Capabilities

None.

## Impact

- New: `.github/workflows/ci.yml`, `lefthook.yml`.
- Changed: `pyproject.toml` and `uv.lock` (dev dependencies `pytest-xdist`, `lefthook`; pytest `addopts`), `README.md`, `CLAUDE.md`, `living-architecture.yaml`.
- No change under `src/` or `tests/`.
- Each clone needs `uv run lefthook install` once; worktrees share the hooks of their main checkout.
