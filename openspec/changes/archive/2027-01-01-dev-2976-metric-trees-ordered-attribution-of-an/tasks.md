## 1. Failing tests (pr-tests)

- [x] 1.1 Align the existing tests the plan contradicts (approved in the plan): `tests/test_ledger.py` (`a3` amounts
  17.5 / −20 → 20 / −22.5; two-term step 18 / −42 → 20 / −44), `tests/test_transforms.py` (same 18 / −42),
  `tests/test_movements.py` (17.5 / −20), `tests/test_grouping.py` (`a3` pricing −20 → −22.5), the
  missing-combination refusals in `tests/test_steps.py` and `tests/test_source.py` (now fallback tests), the
  `through`-before-last-step refusal (now ignored), and `examples/saas/truth.csv`; verify they fail only for the
  planned reasons
- [x] 1.2 Recompute every other fixture step that changes inputs of more than one stage; if any amount other than
  `a3`'s moves, or a golden under `tests/golden/` changes, report the list to the user before editing it
- [x] 1.3 Ledger tests for every scenario of "Ordered attribution", "Missing key mixes", the modified "In-state
  changes go to their inputs" and "Periods and roll-forward", built on hand-made `StepLog`s; verify each fails
- [x] 1.4 Ledger tests for "Period steps" and "Period step state path" on hand-made period `StepLog`s, including the
  `StepLog` refusals; verify each fails
- [x] 1.5 Reader and CLI tests for "Period read", the modified "Mixed combinations from the source" and "Command
  line", on stores built in `tests/stores.py`; verify each fails
- [x] 1.6 Translation tests for the modified "Translated entries"; verify each fails
- [x] 1.7 Alignment tests for "Ledger alignment", with one store where every line and account changes one input once
  per period (no difference) and the fixture read both ways; verify each fails

## 2. Ordered attribution

- [x] 2.1 Stage the inputs in `_Valuer.split` and run Shapley per stage; verify the "Ordered attribution" tests pass
- [x] 2.2 Resolve an absent mix to the ending row in `_Valuer._lookups`, and drop the missing-row refusal from
  `StepLog._check_combinations` while keeping the repeated-row and unexpected-row refusals; verify the "Missing key
  mixes" tests pass
- [x] 2.3 Ignore a `through` earlier than the last step in `StepLog` and `compute_ledger`; verify the "Through before
  the last step" test passes

## 3. Period read

- [x] 3.1 Probe how SLayer 2.7 expresses, inside a query stage, the period start of a date at month, quarter and
  year grain, the period's last day and the day before the period, on DuckDB; if it needs dialect-specific SQL, STOP
  and ask the user before writing any; verify with a throwaway query on the fixture store
- [x] 3.2 Add `StepLog.period_steps`, `AccountChange.states` and `Combination.starting` with their checks; verify
  the `StepLog` refusal tests pass
- [x] 3.3 Collapse account changes per period in the reader and add the period-mode spine and combination query
  lists to `Queries`; add `period_steps` to `read_steps` and `--period-steps` to the CLI; verify the "Period read"
  tests pass
- [x] 3.4 Build the period step's path (expand, concatenate, erase loops) and book it by the existing path rule or as
  an in-state step; make dated tables last-stage inputs of a period step with starting and ending rows; set
  `Ledger.period_steps`; verify the "Period steps" and "Period step state path" tests pass

## 4. Translation and alignment

- [x] 4.1 Translate the entries of a period ledger at the opening rate with the in-period first-rate fallback;
  verify the "Translated entries" tests pass
- [x] 4.2 Add `align_ledgers` and its result models to `compare.py` and export them from `metric_trees`; verify the
  "Ledger alignment" tests pass

## 5. Docs and gates

- [x] 5.1 `docs/design.md` §4: rewrite "Several changes at once" for the ordered rule and the first-price fallback;
  add the period read, its netting, the migration note, the opening-rate translation, the alignment check and the
  new meaning of `through`; update the Shapley answer under "Open design questions"; verify no customer names,
  figures or schemas
- [x] 5.2 README: `period_steps` / `--period-steps`, `align_ledgers`, and `through` as "at least to here"; verify the
  commands shown run
- [x] 5.3 Run the local test scope, `uv run ruff check src tests examples`, `uv run ruff format --check src tests
  examples` and the type check; verify all pass
