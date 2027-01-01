## 1. SLayer `main` and the tests it unblocks (pr-tests, before any new test)

- [x] 1.1 Take `motley-slayer` from the `main` branch of `https://github.com/MotleyAI/slayer` through
  `tool.uv.sources` in `pyproject.toml` (both the project and the dev-group entry resolve to it) and run `uv lock`;
  verify `uv run python -c "import slayer"` works and `uv.lock` names a git commit for `motley-slayer`
- [x] 1.2 Align the existing test the plan contradicts (approved in the plan): remove the
  `xfail(strict=True, reason="DEV-2944…")` marker from
  `tests/test_scaffold.py::test_slayer_validation_of_the_fixture_store`, and remove the "Until DEV-2944 lands" filter
  from `validation_findings` in `src/metric_trees/source/checks.py` with its `raw` switch and the `_failed` helper if
  nothing else uses them; name every other test that exercised the filter or `raw` before changing it; verify the
  whole suite passes on SLayer `main` (baseline measured while planning: 730 passed and this one test XPASS)

## 2. Failing tests (pr-tests)

- [x] 2.1 Probe, on the fixture store, that the period's last day can be written inside a query stage in SLayer's
  portable syntax for month, quarter and year grain (planning used
  `CAST(date_trunc(grain, d) + INTERVAL n MONTH - INTERVAL 1 DAY AS DATE)` on DuckDB); if it needs dialect-specific
  SQL, STOP and ask the user before writing any; verify with a throwaway query whose result is a `Date`
- [x] 2.2 Structure tests on `Queries`, across machine shapes (no table; keyed, keyless, dated and undated tables;
  keys of line level, account level and both): the levels stages and the stages reading lookups have plain
  populations and carry relationships; each table's lookup relationship (key pairs and condition) is the same at
  event and period grain; the in-effect relationships of the `entity` stage and the levels stages come from one
  definition per grain; the only joined populations are `account_keys`, `table_steps_i`, the key mixes and
  `currency_rates`; no condition outside `period_keys` calls `date_trunc`; verify each fails
- [x] 2.3 A test pinning the column names of `spine`, `period_spine`, `combinations` and `period_combinations` for
  the fixture machine as the reader consumes them, and that a period row carries `date` as the period start; verify
  it passes before and must still pass after (a guard, not a failing test)
- [x] 2.4 Table-shape matrix through `read_steps`: {keyed, keyless} × {dated, undated} × {line-level, account-level,
  mixed-level keys} × {event, period}, each checked against lookups and combinations worked out by hand, on stores
  built in `tests/stores.py`; reuse existing cases where they already cover a cell and list which; report to the user
  any cell that fails before the implementation (it would be an existing bug, not part of this plan)
- [x] 2.5 Period-grain cases: several line rows and several account rows on one date; quarter and year grain; a
  period ending on Feb 28 and on Feb 29; a dated row whose `valid_to` is exactly a period start; a stop followed by a
  reactivation; a stopped row whose lookup is unresolved; verify each passes before and after (guards for the
  one-instant restatement)
- [x] 2.6 A keyless undated table with two rows is refused by the tie check, and an overlapping dated table (every
  end NULL) is still refused as a repeated step (`test_repeated_step_from_joins` already covers the second; keep it
  unchanged)
- [x] 2.7 Conformance tests for the four new "Store conformance" scenarios, on stores built in `tests/stores.py`; the
  type check must run without a database behind the datasource; verify each fails except "Decimal column" and
  "Types not declared in the definition" (both conform today and must still conform)
- [x] 2.8 Scaffold test for "Query-backed dataset carries its field types", with and without a transform; verify it
  fails

## 3. Relationships in the reader

- [x] 3.1 Carry `instant` on step rows (the step date; the period's last day, computed in `period_keys`) and add the
  in-effect relationship builder (decision 4), named differently from its target stage; use it in the `entity` stage;
  verify the existing reader tests pass
- [x] 3.2 Add the levels stages `step_levels` and `period_levels` over plain populations (decision 5), with
  `prev_stopped` computed in `period_levels`; verify the existing reader and period tests pass
- [x] 3.3 Add the lookup relationship builder (decision 6: key pairs, the `instant` band for a dated table, a
  constant condition for a keyless undated one; `many_to_one`, `trusted`) and read every lookup column and the found
  marker through it with explicit aliases, applying the period filter in that stage; verify the structure tests, the
  matrix and the goldens pass
- [x] 3.4 Rebuild the explicit joins' conditions from the shared band function and `_all`, restate `_band_at_start`
  on plain dates against `instant`, carry `instant` into the key-mix stages, remove `_band_at_end` and the
  `date_trunc` form of `_in_effect`, and comment each remaining joined population with why it is not a relationship
  (decision 8); verify the combination tests at both grains and the no-`date_trunc` structure test pass

## 4. Field types

- [x] 4.1 Add the type check to `check_store`: one dry-run query per contract dataset over its contract fields,
  comparing the served `column_types` to the contract's (decisions 11 and 12), naming dataset, field, expected and
  served type; verify the conformance tests pass and that `check_store` still reads no rows
- [x] 4.2 Save the scaffold's query-backed datasets through `SlayerClient.create_dataset`; verify the scaffold tests pass,
  including "Fixture store is scaffold output" with `examples/saas/store` unchanged (if the checked-in store must
  change, show the user the diff before committing it)

## 5. Profiling and gates

- [x] 5.1 Profile `read_steps` at both grains, `check_store` and `scaffold_datasets` on the fixture before this
  change (at the merge base) and after, and the suite's wall time; report the numbers to the user, and ask before
  accepting a slowdown of any of them
- [x] 5.2 Run the local test scope, `uv run ruff check src tests examples`, `uv run ruff format --check src tests
  examples` and the type check; verify all are clean
- [x] 5.3 Run `tests/test_example.py` and verify the example's golden output and every file under `tests/golden/`
  are unchanged (`git status` shows none of them modified)
