## 1. Test helpers (pr-tests)

- [x] 1.1 `tests/builders.py`: test machines for the path scenarios, built on `simple_machine`: a funnel without
  `purchase` (`trial_start`, `conversion` with `entry_cohort`); a tie (`lead → demo → active`, `lead → trial →
  active`); two valued states (`monthly`, `annual`, `cancel`, `win_back`); a valued run (`monthly → annual →
  enterprise`, and `annual → churned`). `transition_paths` passes through `simple_steps` / `simple_ledger` /
  `saas_steps` / `saas_ledger` / `read`. Verify: the helpers import and build valid machines.

## 2. Failing tests (pr-tests)

- [x] 2.1 `tests/test_state_machine.py`: `One transition per state pair`; every `Transition paths` scenario (declared
  pair, intermediate state, shortest of several, tied, no path), asserting the path's transition names.
- [x] 2.2 `tests/test_ledger.py`: the modified `Undeclared pair` scenario (refused with the option off, message as
  today); every `Path steps` and `Path step counts` scenario. In `Conversion counted at age 0`, `trial` is only an
  intermediate state of the path, never a recorded one, and the test asserts the cohort size and the cohort
  transition count (design 14). `Reactivation after a path through a valued state` asserts `valued_before` from the
  path's states (design 13).
- [x] 2.3 `tests/test_movements.py`, `tests/test_grouping.py`, `tests/test_translate.py`, `tests/test_trees.py`: the
  `Movement rules close` and `Grouped and translated` scenarios on a ledger with path steps.
- [x] 2.4 `tests/test_source.py` (or `tests/test_transforms.py`, next to `test_fixture_through_snapshots`) and
  `tests/test_cli.py`: the `Transition paths option` scenarios on a snapshot store mapped through
  `snapshots_to_changes`.
- [x] 2.5 `tests/test_compare.py`: every `Period comparison` scenario, including several dates and seqs in one period
  and an unlined truth row against two lines (design 15).
- [x] 2.6 Verify: the new and changed tests collect and fail only for the missing implementation; commit at the reset
  point.

## 3. Implementation (pr-implement)

- [x] 3.1 `models.py`: refuse a duplicate state pair; `StateMachine.path(source=, target=)` returning the unique
  shortest path, or saying there is none or naming the tied paths, computed once per machine (breadth-first over the
  transitions, counting shortest paths). Verify: `tests/test_state_machine.py`.
- [x] 3.2 `steps.py`: `StepLog.transition_paths: bool = False`. `source/reader.py`: `read_steps(...,
  transition_paths=False)` passes it. Verify: `tests/test_steps.py`, `tests/test_source.py`.
- [x] 3.3 `ledger.py`: `_transition` books along the path (one code path for declared pairs and paths when the option
  is on; length 1 only when off, with today's message): stretches cut at intermediate unvalued states, each stretch's
  change to its last transition. Counts and cohort tallies loop over the path's transitions in order, updating
  `entered` before each (design 14). `valued_before` sees the states a path step passed through (design 13). Verify:
  `tests/test_ledger.py`, `tests/test_movements.py`.
- [x] 3.4 `compare.py`: `CompareMode.PERIOD`, keys at the period start of the ledger's grain, unlined rows per period.
  Verify: `tests/test_compare.py`.
- [x] 3.5 `source/cli.py`: `read --transition-paths`. Verify: `tests/test_cli.py`.
- [x] 3.6 Docs: `docs/design.md` (the snapshot input, "The machine is the contract", "Ground truth" with `period`),
  `README.md` where it lists read options or comparator modes. Verify: the docs name `transition_paths` and `period`.
- [x] 3.7 `uv run ruff check src tests examples`, `uv run ruff format`, the type check and the local test scope pass.
  DEV-2964 archives first: no delta here modifies a requirement DEV-2964 modifies, so neither change's archive
  rewrites the other's.
