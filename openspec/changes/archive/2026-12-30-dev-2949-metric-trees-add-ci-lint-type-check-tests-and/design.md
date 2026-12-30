## Context

See proposal.md for the motivation. The branch already carries a first version of the workflow, `pytest-xdist` and `addopts = "-n auto"` (commit `49f50ee`); this design says what the finished change looks like, and tasks.md lists what is still missing from that commit.

Measured on the tree with `main` merged (497 tests): 3 min 38 s serial; 1 min 43 s with 4 workers pinned to 4 cores, the size of a GitHub-hosted runner; the suite passes with 32 workers. A whole-suite `cProfile` run puts 400 of 447 s inside `SlayerClient.query_sync` (1,395 queries, mostly planning: `deepcopy`, pydantic validation, plan walks). All fixture setup together is 0.16 s. The full fixture is already cached per process by `saas_steps` and `saas_ledger` in `tests/builders.py`.

The suite passes on Python 3.12, 3.13 and 3.14. On 3.15 the environment does not build: `tantivy`, a dependency of `motley-slayer`, has no wheel and fails to compile.

## Goals / Non-Goals

**Goals:**

- Every pull request and every new tree on `main` is linted, format-checked, type-checked and tested.
- `uv run pytest` is parallel with no flag.
- A tree is not tested twice: once on its pull request and again on `main`.
- A commit cannot land unformatted or with a fixable lint finding from a clone that installed the hook.

**Non-Goals:**

- Publishing or release automation; integration tests against a warehouse (out of scope in the issue).
- A matrix of Python versions.
- Sharing fixtures among tests, or reducing SLayer's per-query cost (DEV-2950 covers the latter).
- pytest tests for the workflow, the hook or the config files.
- Running `actionlint` in CI.
- Capping `requires-python` below 3.15.

## Approach

### Workflow

`.github/workflows/ci.yml`, triggers `pull_request` and `push` to `main`. Top-level `permissions`: `contents: read`, `actions: read`. `env: UV_LOCKED: "1"`, so a lock file out of date with `pyproject.toml` fails instead of being re-resolved. `concurrency` group `${{ github.workflow }}-${{ github.ref }}` with `cancel-in-progress: true`, on `main` as well. Every action is referenced by commit SHA with its version in a trailing comment.

Jobs:

- `gate`: outputs `tree`, the git tree hash of the commit under test (`github.sha`; on a pull request that is the merge ref's commit), and `skip`. On a `push` event it lists the repository's artifacts named `ci-passed-<tree>` through the API; `skip` is `true` iff one exists that is not expired. It then writes the run that produced the marker to the job summary. On a `pull_request` event `skip` is always `false`. A failed lookup yields `false`.
- `lint` (needs `gate`, runs unless `skip`): `uv sync`, `uv run ruff check src tests examples`, `uv run ruff format --check src tests examples`, `uv run --with basedpyright==1.40.2 basedpyright`.
- `test` (needs `gate`, runs unless `skip`): `uv sync`, `uv run pytest`.
- `passed` (needs `lint` and `test`, runs only when both succeeded): uploads a small text file (tree hash, run URL) as the artifact `ci-passed-<tree>`, with the default retention.

Python comes from `.python-version` (3.12). `astral-sh/setup-uv` runs with `enable-cache: true`: it keeps uv's package cache keyed on `uv.lock`, not `.venv`; `uv sync` rebuilds the environment from that cache.

The marker is an optimisation that applies only on an exact tree match. The merge ref's tree equals the tree `main` gets only while `main` has not moved and nothing changes at merge time. In every other case the lookup finds nothing and the run on `main` is full: `main` moved under the pull request, a conflict was resolved at merge, the merge happened before the pull request run uploaded its marker, the marker expired, a fork's run could not upload it, or someone pushed to `main` directly. A cancelled run never reaches `passed`, so it writes no marker and can never authorise a skip.

### Commit hook

`lefthook.yml`: a `pre-commit` job over staged files matching `*.py` that runs `uv run ruff check --fix` and then `uv run ruff format` on them, with `stage_fixed: true`, and `assert_lefthook_installed: true` at the top level. `lefthook` is a dev dependency; a clone installs the hook with `uv run lefthook install`. The installed hook script finds lefthook through its `uv run lefthook` fallback when lefthook is not on `PATH`. A lint finding that `--fix` cannot fix fails the commit.

### Docs and config

- `README.md`: the hook and its install command, next to the existing paragraph on the four checks and `-n 0`.
- `CLAUDE.md`: `uv run ruff check src tests examples`, `uv run ruff format src tests examples`, `uv run pytest -n 0` to debug one test, `uv run lefthook install`.
- `living-architecture.yaml`: `commands.lint` becomes `uv run ruff check src tests examples`.

## Decisions

1. **Skip on `main` by a tree-hash marker artifact** `(user)`. Options: the marker; no `push` trigger plus the "branches up to date" protection rule; a merge queue. Taken: the marker. It is exact, works for every merge method, keeps `main` tested whenever the tree is new, and lives in the workflow file and not in repository settings. An `actions/cache` key cannot carry the signal: a cache written by a pull request run is not readable from `main`.
2. **One Python version, 3.12** `(user)`: "this is alpha software as yet". Options: 3.12 to 3.14; 3.12 and 3.14; 3.12 only. `requires-python` is left as it is.
3. **`addopts = "-n auto"` in `pyproject.toml`** `(user)`, over passing `-n auto` at each call site (CI, `commands.test`, `CLAUDE.md`). One home; debugging uses `-n 0`.
4. **Parallelise only, no shared fixtures** `(user: "profile the tests and decide")`. The profile in Context shows the time is SLayer's per-query planning, fixture setup is 0.16 s, the one expensive store is already cached, and the slow tests each read their own few rows, so there is nothing to share. DEV-2950 covers the planning cost.
5. **Formatting and lint enforced by a commit hook that rewrites files** `(user)`: "reformat, don't just check".
6. **CI keeps `ruff check` and `ruff format --check`** `(default)`: a hook exists only in clones that installed it, and `--no-verify` skips it.
7. **The hook's lint step uses `--fix`** `(default)`: ruff's safe fixes are applied; what remains blocks the commit.
8. **lefthook with `stage_fixed: true`** `(user)`. Options: lefthook; the pre-commit framework with local hooks; a hand-written script under `core.hooksPath`. pre-commit never re-stages: it fails the commit and leaves the fix to be added by hand. A hand-written script would have to handle partial staging itself. lefthook re-stages the fixed files and hides the unstaged parts of partially staged files while the hook runs. Both ruff calls go through `uv run`, so the hook uses the ruff version in `uv.lock`, as CI does.
9. **No pytest tests for the tooling; the marker lookup stays inline in the workflow** `(user)`: "don't have to write tests for tests". Verification is by observation (tasks.md, group 4).
10. **`actionlint` is run once during implementation, not in CI** `(default)`.
11. **Pull request runs never skip** `(default)`: the issue asks for the skip on `main` only.
12. **The basedpyright pin is written as `--with basedpyright==1.40.2`** `(default)` in the workflow, as the issue words it, so it appears in `ci.yml`, `living-architecture.yaml` and `README.md`. Alternative not taken: a pinned dev dependency and `uv run basedpyright` everywhere.
13. **A marker from a fork's pull request counts like any other** `(default)`. A fork can edit the workflow to upload a marker without running the tests, but only for its own tree, and the edit is visible in the pull request a maintainer has to merge.
14. **No spec delta, `skip_specs: true`** `(default)`: no behaviour of the package changes.
15. **`actions/checkout` pinned by SHA** `(codex)`: the first version of the workflow uses the tag `v7`.
16. **`assert_lefthook_installed: true`** `(codex)`. Codex pointed out the installed hook may not find a lefthook that lives only in the uv environment. The hook template does fall back to `uv run lefthook`; without this setting, a hook that finds nothing lets the commit through unchecked.
17. **The tree-equality claim is narrowed to an exact-match optimisation** `(codex)`: see Approach, last paragraph of Workflow.
18. **The upload-versus-lookup race is a stated fallback** `(codex)`: a merge before the marker is visible runs in full.
19. **A cancelled run on `main` writes no marker** `(codex)`: stated in Approach; the newest push runs in full unless its own tree has a marker.
20. **"Cache the uv environment" means uv's package cache** `(codex)`; no separate `.venv` cache.
21. **No verification matrix over merge methods, race orderings or a fork pull request** `rejected (codex)`. The lookup compares exact tree hashes, so each of those cases ends in one of two outcomes already covered: the marker matches and the run skips, or it does not and the run is full. A fork pull request cannot be staged without a fork; its fallback (no marker, full run) is stated in Approach.

## Risks / Trade-offs

- [The marker logic is first exercised for real after the merge to `main`] → task 4.6 observes that run; a wrong lookup that fails open runs everything, and one that skips wrongly is visible in the job summary, which names the run it relied on.
- [A 4-core runner gains less from xdist than a workstation] → measured 1 min 43 s on 4 cores; the real duration goes into the pull request description (task 4.3).
- [The hook's fix overlaps an unstaged change in the same file] → lefthook refuses the commit and restores the working tree; the author stages or sets aside the change and commits again.
- [An action reference or tool version in this plan does not exist] → task 2.1 resolves each action tag to a SHA against the action's repository before pinning.
