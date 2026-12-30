## 1. Fixture and failing tests (pr-tests)

- [ ] 1.1 Add `examples/saas/grouping.json` with `pricing` = `discount`, `custom_seat_price`, `price_version`; `lost` = `cancel`, `suspend`; `regained` = `win_back`, `unsuspend`; no declared roles. Add `saas_grouping()` and a grouped-ledger helper to `tests/builders.py`. Verify: the file parses as JSON.
- [ ] 1.2 `tests/test_grouping.py`: every scenario of `specs/cause-grouping` up to "Totals are preserved": declaration refusals, application refusals, ungrouped causes untouched, cause order, empty grouping, residual in a group, summed entries (the a3 step of 2026-04-10, the a2 key of 2026-03-01, different seq, cancelling parts, several lines), entry movement, group role, group movement, roll-forwards, counts, totals and role sums. Include the hand-built aggregation case of design decision 19. Verify: the tests collect and fail for the missing `group_causes` only.
- [ ] 1.3 `tests/test_ledger.py`: the `Cause list` scenario of `specs/ledger`.
- [ ] 1.4 `tests/test_compare.py`: the three scenarios of `specs/ledger-comparison`, building the grouped truth from `truth_rows()`.
- [ ] 1.5 `tests/test_movements.py`: the four new `Movement rules` scenarios (group of churn transitions under `term`, mixed group under `term` and under `event`, rules sum to the change when grouped).
- [ ] 1.6 `tests/test_trees.py`: grouped drivers tree shape and role placement, a group with a declared role, the cut on a grouped ledger, and the baseline on a group leaf (in `tests/test_baselines.py` if that is where evaluation is tested).
- [ ] 1.7 `tests/test_display.py`: render the grouped drivers tree for June 2026 against a new golden `tests/golden/grouped.txt`. `tests/golden/saas_tree.txt` gains the example's third block; its first two blocks stay byte-identical (design decision 14, already approved). Both goldens are written by hand from the expected numbers at this stage and confirmed against the output in 2.6.

## 2. Implementation (pr-implement)

- [ ] 2.1 `models.py`: `Cause.movement`, set for transitions in `StateMachine.causes`; `CauseKind.GROUP`. Verify: `tests/test_models.py` and `tests/test_state_machine.py` pass.
- [ ] 2.2 `ledger.py`: `Ledger.causes` and `Ledger.grouping`; `compute_ledger` fills `causes`; the period-entry aggregation becomes a function shared with grouping. Verify: `tests/test_ledger.py` passes.
- [ ] 2.3 `trees.py` reads `ledger.causes`; `movements.py` labels `term` by `cause.movement` or sign. Verify: the existing trees and movements tests pass unchanged.
- [ ] 2.4 `grouping.py`: `CauseGroup`, `CauseGrouping`, `group_causes`, with imports at the top of the file and no import cycle (see design, Approach). Export the three names from `__init__.py`. Verify: `tests/test_grouping.py` passes.
- [ ] 2.5 Verify the compare, movements, trees, baselines and display tests added in group 1 pass with no change to `compare.py` or `display.py`.
- [ ] 2.6 `examples/saas_tree.py` prints the grouped drivers tree as a third block. Verify: `tests/test_example.py` passes against the golden; if a hand-written golden differs from the output, stop and show the difference before changing either.
- [ ] 2.7 `README.md` and `docs/design.md`: a short section on cause grouping (what it is for, that it sums after attribution, role and movement of a group, counts unchanged).
- [ ] 2.8 `uv run ruff check src tests` and the type check pass; the local test scope passes.
