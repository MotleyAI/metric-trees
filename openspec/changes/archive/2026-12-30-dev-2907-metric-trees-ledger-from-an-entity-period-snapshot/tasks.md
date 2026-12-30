## 1. Fixture and test scaffolding (pr-tests)

- [x] 1.1 Write the generic SaaS fixture in `examples/saas/`: machine, CSVs for account intervals, line intervals, the price and FX tables, and a hand-computed `truth.csv`. It must cover every hard case in design.md and plan section 9 (sequenced same-day changes, an unordered step, tier versus price version, same-day FX plus seats, a backdated FX rate, suspensions inside and across a month, a migration with unequal legs, a reappearing line, a booked-value residual, a direct purchase, a scheduled decrease). Verify: the truth's per-account-month sums equal closing − opening by hand.
- [x] 1.2 Align the existing machine fixtures in `tests/test_models.py` with the required `initial` state. This needs the user's approval first, naming the file and the change.
- [x] 1.3 Add `duckdb` to the dev dependency group and the `duckdb` optional extra in `pyproject.toml`. Verify: `uv sync` succeeds and `import duckdb` works in tests.

## 2. Failing tests per capability (pr-tests)

- [x] 2.1 `tests/test_state_machine.py`: every scenario in `specs/state-machine`. Verify: the tests collect and fail for missing behaviour only.
- [x] 2.2 `tests/test_expression.py`: the whitelist, `coalesce`, default product, unknown and unused terms, non-finite values.
- [x] 2.3 `tests/test_events.py`: every scenario in `specs/event-log`, including the as-of filter before validation, latest-recorded-wins, snapshot conversion, the CSV and DuckDB loaders.
- [x] 2.4 `tests/test_ledger.py`: every scenario in `specs/ledger`, plus roll-forward closure on the fixture at month, quarter and year grain, and boundary-day tests.
- [x] 2.5 `tests/test_movements.py` and `tests/test_trees.py`: every scenario in `specs/metric-tree-generation`, including each rule summing to closing − opening, and segments summing to nodes.
- [x] 2.6 `tests/test_baselines.py`: every scenario in `specs/baselines`.
- [x] 2.7 `tests/test_display.py`: golden-text tests for `specs/tree-display`.
- [x] 2.8 `tests/test_compare.py`: every scenario in `specs/ledger-comparison`, including the fixture ledger matching `truth.csv` in atomic mode.
- [x] 2.9 `tests/test_example.py`: running `examples/saas_tree.py` succeeds and prints the golden output.

## 3. Models and expression (pr-implement)

- [x] 3.1 Extend `models.py`: `initial`, `value`, `Lines`/`LineChange`, `Attribute` (accepting strings), `LookupTable`/`Lookup`, `RateBasis`, `Grain`, the cause namespace, and the `LedgerEntry` fields plus `PeriodEntry`. Verify: tests 2.1 pass.
- [x] 3.2 Implement `expression.py` (an `ast` whitelist, evaluation, the used-term set). Verify: tests 2.2 pass.

## 4. Event log (pr-implement)

- [x] 4.1 Implement `events.py`: row models, the `as_of` filter before validation, dated lookup resolution (next visible row, latest recorded), interval consistency, snapshot conversion, the rows loader. Verify: tests 2.3 pass except DuckDB.
- [x] 4.2 Implement `duckdb_loader.py`. Verify: the DuckDB tests in 2.3 pass.

## 5. Ledger (pr-implement)

- [x] 5.1 Implement steps and ordering (table steps first in the day), state-change booking, refusal of undeclared pairs. Verify: the related tests in 2.4 pass.
- [x] 5.2 Implement in-state attribution: line added and stopped, migration groups, changed-input detection (terms, keys, tables), exact Shapley, the residual. Verify: the related tests in 2.4 pass.
- [x] 5.3 Implement periods, roll-forwards, period entries, scheduled changes and counts (stocks, cohorts). Verify: all of 2.4 passes.

## 6. Trees, baselines, display, comparison (pr-implement)

- [x] 6.1 Implement `movements.py` (the three rules). Verify: the movement tests in 2.5 pass.
- [x] 6.2 Implement `trees.py` (movements and drivers trees, cuts, actuals series). Verify: all of 2.5 passes.
- [x] 6.3 Implement `baselines.py` and `evaluate.py`. Verify: 2.6 passes.
- [x] 6.4 Implement `display.py`. Verify: 2.7 passes.
- [x] 6.5 Implement `compare.py`. Verify: 2.8 passes.
- [x] 6.6 Export the new public names from `metric_trees/__init__.py`. Verify: imports in all tests resolve from `metric_trees`.

## 7. Example and docs (pr-implement)

- [x] 7.1 Write `examples/saas_tree.py`. Verify: 2.9 passes.
- [x] 7.2 Update `docs/design.md` (section 4 conventions as decisions; the ledger-computation open question answered), `docs/conventions.md` (what is ours; not yet represented) and `README.md` (status, example). Verify: the docs mention every convention in design.md's Decisions, with no customer names.
- [x] 7.3 Run `uv run pytest` and `uv run ruff check src tests examples`. Verify: both are clean.
