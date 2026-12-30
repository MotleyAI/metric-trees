## 1. Fixture and test scaffolding (pr-tests)

- [x] 1.1 Replace the `duckdb` extra with `slayer = ["motley-slayer>=2.7,<3"]` in `pyproject.toml`, add `motley-slayer` to the dev group, and add `[project.scripts] metric-trees = "metric_trees.source.cli:main"`. Verify: `uv sync` succeeds and `uv run python -c "import slayer"` works.
- [x] 1.2 Rewrite `examples/saas/accounts.csv`, `lines.csv` and `fx.csv` as a change log: `date` for `valid_from` on accounts and lines, no `valid_to`, a `stopped` column on lines, a stop row (seq 0) where an interval ended with no interval of the line starting that day. `truth.csv` and `machine.json` stay. Keep the unordered multi-input steps. Verify by hand: the rows describe the same history as before.
- [x] 1.3 Add `examples/saas/mapping.json` (datasource `saas`, relations `account_changes`, `line_changes`, `price`, `fx`, identity column names, `recorded_at` named where the CSV has it). Add `embeddings.db`, `.write.lock` and `memories/` under `examples/saas/store/` to `.gitignore`.
- [x] 1.4 Rewrite `tests/builders.py` on the rows input: `saas_steps`, `saas_ledger` (session-cached per `as_of` and machine updates), typed row helpers for accounts, lines, stops and tables. The existing tests it serves pin `EventLog` and interval shapes the plan removes; aligning each test file needs the user's approval first, naming the file and the change.

## 2. Failing tests per capability (pr-tests)

- [x] 2.1 `tests/test_steps.py` (replaces `tests/test_events.py`): every scenario of `specs/event-log`: change log, each consistency refusal, rows input, as-of visibility including "Hidden later change", snapshots. Verify: they collect and fail for missing behaviour only.
- [x] 2.2 `tests/test_ledger.py`: move to change-log rows with unchanged expected numbers; add the new scenarios of `specs/ledger` (account and line change at one key, two dated tables on one day, table change for other keys, two keys of one table, missing combination, key of a dated table changes).
- [x] 2.3 `tests/test_source.py`: every scenario of `specs/slayer-source` for contract datasets, store conformance, steps and lookups, mixed combinations, period-start states and ties, including a null lookup key, a repeated combination row and a repeated step after joins.
- [x] 2.4 `tests/test_scaffold.py` and `tests/test_cli.py`: scaffold scenarios (other column names, fixture store equals scaffold output, source without `recorded_at`, scaffold over a dataset), data check scenarios, both command-line scenarios, and the skill's commands existing.
- [x] 2.5 `tests/test_extra.py`: base import without SLayer, and the reader's ImportError naming `metric-trees[slayer]`.
- [x] 2.6 Move `tests/test_trees.py`, `test_movements.py`, `test_compare.py`, `test_baselines.py` and `test_display.py` to the new builders with unchanged expected values; `tests/test_example.py` keeps the golden output.

## 3. Steps contract and ledger (pr-implement)

- [x] 3.1 Implement `steps.py`: row models, `StepLog` with the refusals of "Change-log consistency", unresolved lookups, combination completeness, and the attribute value at a period start. Move `AccountSnapshot` and `LineSnapshot` here. Verify: the pure parts of 2.1 pass.
- [x] 3.2 Rework `ledger.py` on `StepLog`: steps grouped by (account, date, seq), values and coalitions from step and combination rows, stocks and boundary states from the period-start states; `Ledger.steps`. Rework `trees.py` cuts on `StepLog`. Delete `events.py` and `duckdb_loader.py`; update `__init__.py`. Verify: 2.2 and 2.6 pass once 4.x is in.

## 4. Source package (pr-implement)

- [x] 4.1 `source/__init__.py` with the guarded `slayer` import; `source/scaffold.py` (`SourceMapping`, `scaffold_datasets`), with dataset sources in the scaffold: `DatasetMapping` gains `dataset: str | None` as the alternative to `relation` (exactly one is set). Follow design.md "Probe results" for the `as_of` block, the dedupe and the storage calls. Verify: scaffold tests of 2.4 pass.
- [x] 4.2 `source/checks.py`: the conformance check and the data check. Verify: conformance and data check tests pass.
- [x] 4.3 `source/queries.py` and `source/reader.py`: tie checks, spine, combinations, period-start states, prefix stripping, `Decimal` to `float`, a read-only store. Verify: 2.3 passes.
- [x] 4.4 `source/rows.py`: `read_rows` and `read_snapshot` over a temporary DuckDB file typed from the machine, closing the writer before the read. Verify: 2.1 passes in full.
- [x] 4.5 `source/cli.py`. Verify: 2.4's command-line tests pass.

## 5. Example, skill and docs (pr-implement)

- [x] 5.1 Generate `examples/saas/store/` with the scaffold from `mapping.json`, with the datasource `database: ${METRIC_TREES_SAAS_DB}`; rewrite `examples/saas_tree.py` to load the CSVs into a temporary DuckDB file, set the variable and read through the store. Verify: `tests/test_example.py` and "Fixture store is scaffold output" pass.
- [ ] 5.2 Write `skills/map-source/SKILL.md` as specs `slayer-source` "Mapping skill" describes. Verify: the skill-commands test passes, and one run of the skill against the fixture's DuckDB tables reproduces the checked-in store.
- [x] 5.3 Update `README.md` (modules table, the extra, the example) and `docs/design.md` section 4 (input is a change log read through SLayer; backdated rows; the open design question on how the ledger is computed). Verify: no mention of intervals, `EventLog` or the `duckdb` extra remains in either.

## 6. Verification (pr-implement)

- [x] 6.1 Run the tests in the flow's local scope, `uv run ruff check src tests examples` and the type check. Verify: all pass with no new warnings.
