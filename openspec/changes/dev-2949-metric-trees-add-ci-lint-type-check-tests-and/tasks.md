## 1. Tests (pr-tests)

- [x] 1.1 Nothing to write: this change adds no pytest tests (design decision 9) and has no spec scenarios (`skip_specs: true`). Verify: `git diff --name-only main...HEAD -- tests` lists only files that came from merging `main`. Go on to group 2.

## 2. Workflow (pr-implement)

- [x] 2.1 `.github/workflows/ci.yml`: reference every action by commit SHA with the version in a comment. `actions/checkout@v7` is a tag today; resolve each tag against the action's own repository, do not guess a SHA. Verify: no `uses:` line ends in a bare tag.
- [x] 2.2 Add `actions: read` to `permissions`. Add the `gate` job with outputs `tree` and `skip` as in design.md, Approach; the lookup runs on `push` only, a failed lookup yields `skip=false`, and a skip writes the marker's run to the job summary. Verify: read the job against design.md.
- [x] 2.3 `lint` and `test` need `gate` and do not run when `skip` is `true`. Add the `passed` job: needs both, runs only when both succeeded, uploads the artifact `ci-passed-<tree>`. Verify: read the jobs against design.md.
- [x] 2.4 Run `actionlint` once over the workflow (for example `uvx --from actionlint-py actionlint`); it is not added to CI. Verify: no findings.

## 3. Hook, docs and config (pr-implement)

- [x] 3.1 Add `lefthook` to the dev group in `pyproject.toml` and relock. Verify: `UV_LOCKED=1 uv sync` succeeds.
- [x] 3.2 `lefthook.yml` as in design.md, Approach: staged `*.py`, `uv run ruff check --fix` then `uv run ruff format`, `stage_fixed: true`, `assert_lefthook_installed: true`. Check the job syntax against lefthook's documentation for the locked version. Verify: `uv run lefthook validate` passes.
- [x] 3.3 `README.md`, `CLAUDE.md` and `living-architecture.yaml` as listed in design.md, "Docs and config". Verify: `la-config get commands.lint` prints the command with `examples`.

## 4. Verification by observation (pr-implement, then after the merge)

- [x] 4.1 `uv run ruff check src tests examples`, `uv run ruff format --check src tests examples` and the type check pass on the tree with `main` merged. Verify: all three exit 0.
- [x] 4.2 Hook: run `uv run lefthook install`; then, from this worktree with no virtualenv activated, stage a deliberately misformatted Python file and commit it. Verify: the commit succeeds in one step and `git show` has the file formatted. Remove the file again in the same stage; it must not reach the pull request.
- [x] 4.3 The pull request run passes, with `lint` and `test` both run and a `ci-passed-<tree>` artifact on the run. Record the duration of the `test` job in the pull request description.
- [x] 4.4 A second push to the branch while a run is in progress cancels the first run. Verify: the first run shows as cancelled.
- [x] 4.5 A second run's `uv sync` restores from the uv cache. Verify: the `setup-uv` step logs a cache hit.
- [ ] 4.6 After the merge, with `main` not moved since the last pull request run: the run on `main` skips `lint` and `test`, and the `gate` job summary names the pull request run. This is observed after the pull request is merged, so it stays open until then.
