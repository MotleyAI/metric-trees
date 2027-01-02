## 1. Prerequisite: DEV-2976

- [x] 1.1 Before writing any test: confirm DEV-2976 is merged into `main`, commit local changes and merge `origin/main` into this branch, then run `openspec validate dev-2971-metric-trees-split-each-customer-driven-ledger --strict`. Compare the merged `ledger` spec's "Ledger contents" with this change's MODIFIED text (it must be DEV-2976's text plus the booked transitions and line changes), and the five contract points in design.md "Context" with the merged code. On any difference, stop and present the exact proposed plan diff to the user. Verified by the validate command passing and the comparison written into the stage's handoff comment on DEV-2971.
- [x] 1.2 Move `duckdb` from the dev group to `[project].dependencies` in `pyproject.toml` and run `uv sync`; verified by `uv run python -c "import duckdb"` in a fresh environment without the dev group.

## 2. Machine declarations

- [x] 2.1 Add `eligible`, `unit`, `increase`, `decrease` and `options` to the models in `models.py`, with the load-time refusals and the reserved names `periods_in_state` and `lines`; verified by tests for every scenario of the `state-machine` delta in `tests/test_state_machine.py`.
- [x] 2.2 Add `items(machine)` in `items.py` deriving name, unit, sign, shape and population of every item and the passed-through causes; verified by tests for the "Items" requirement in `tests/test_factors.py`.

## 3. Ledger: booked occurrences

- [x] 3.1 Record booked transitions (with entry period for a cohort basis) and booked line changes on the `Ledger`, compute `Counts` from them, and keep them through `translate_ledger` and `group_causes`; verified by tests for the `ledger` delta in `tests/test_ledger.py`, `tests/test_translate.py` and `tests/test_grouping.py`.

## 4. Period facts

- [x] 4.1 Probe every query shape of design.md "Queries" on a scratch DuckDB through SLayer before building on it: the cohort relation on four keys, two `by` attributes with association, shares with `partition_by=`, and an eligibility field built from a condition with `%` and `OR`. A shape that SLayer cannot express is a stop: present it to the user, do not write raw SQL. Verified by the probe script's output recorded in the handoff comment on DEV-2971.
- [x] 4.2 Make the rates of `translate.py` reusable with the period-entry rule as one method, used by `translate_ledger` and the facts; verified by the existing translation tests still passing and a test of the method.
- [x] 4.3 Implement `Facts`, `write_facts` and `Facts.load` in `facts.py`: refusals, the four tables, the takings from period entries and booked occurrences, prices from the value expression, booked-value scaling, the affinity and nullable-term refusals; verified by tests for "Writing the facts", "Period-start tables", "Takings" and "Terms the facts cannot price" in `tests/test_facts.py`.
- [x] 4.4 Write the datasets, relationships and `eligible__<item>` fields into `target/store`, checking each condition's syntax by a query; verified by tests for "Datasets over the facts".
- [x] 4.5 Translate the monetary columns by the period-entry rate rule; verified by tests for "Currency of the facts".

## 5. The split

- [x] 5.1 Implement `FactorType`, `Factor`, `Cell`, `PassedThrough` and `Split` with the cell's closure check; verified by model tests for "Exact closure" and "Factor types and roles".
- [x] 5.2 Implement the incidence queries (population, takers, strata, cohorts, arrivals, lines per taker); verified by tests for "Cells, takers and strata" and "Incidence".
- [x] 5.3 Implement the known-value, quantity, gap and incidence-only shapes, with the zero-average rule; verified by tests for those requirements.
- [x] 5.4 Implement the choice-then-quantity and choice-by-origin shapes, with ordered-choice typing and the undeclared-option refusal; verified by tests for those requirements.
- [x] 5.5 Implement `by`: grouping, association, the `(none)` cell, the per-item "cells add up" mark, and the currency refusal; verified by tests for "Grouping and association" and "Currency of a split".
- [x] 5.6 Check the whole split against the ledger; verified by the scenarios "Every cell closes" and "Split closes to the ledger" on the fixture, translated and untranslated by currency.

## 6. Tree, evaluation and display

- [x] 6.1 Add `Decomposition.negated` and `Actual.value: float | None`; verified by tests in `tests/test_tree.py` and `tests/test_trees.py`.
- [x] 6.2 Make `drivers_tree` take a split and build the factor nodes and their actuals, with the cut rules; verified by tests for the `metric-tree-generation` delta in `tests/test_trees.py`.
- [x] 6.3 Make `evaluate` read non-sum decompositions and make the providers return None for an undefined factor; verified by tests for the `baselines` delta in `tests/test_baselines.py` and `tests/test_tree.py`, and by the existing "Product decomposition" test rewritten to the new scenario.
- [x] 6.4 Check that `render` shows an undefined actual as `—` and factor nodes under their item; verified by a new golden of the fixture's drivers tree with factors in `tests/golden/`.

## 7. Example, docs and skill

- [x] 7.1 Add the declarations (a win-back window, a seat-decrease bound, ordered tiers, a cancel rule) to `examples/saas/machine_declared.json`, a copy of `examples/saas/machine.json`, which stays the tests' fixture without them, and extend `examples/saas_tree.py` with the period read, `align_ledgers`, `write_facts`, `split` for one month and the drivers tree with factors; verified by `uv run python examples/saas_tree.py`, the example's golden test and a test that the two machine files differ only by the declarations.
- [x] 7.2 Write `docs/factors.md` (factor types, the chain, the shapes, the derivation table, strata, association, the period-grain netting, the facts tables, a worked example pasted from the example's output) and cut `docs/design.md` §5 to a summary linking to it; verified by reading the rendered page against the example's output, with no customer name, figure or schema in it.
- [x] 7.3 Add the README section with the calls and the module table rows; verified by the snippets matching the example.
- [x] 7.4 Write `skills/declare-machine/SKILL.md` with the seven questions of the issue, each answer landing in the machine file and each unanswered one listed as a declared assumption, and point `skills/map-source/SKILL.md` step 1 to it; verified by walking the skill against the fixture machine and getting its declarations.
- [x] 7.5 Export the new names from `metric_trees/__init__.py`; verified by an import test.

## 8. Within-period paths (decisions 36–38)

- [ ] 8.1 Resolve a tied shortest path to the one declared first in `StateMachine.path`, refusing only a pair with no path; verified by tests for the modified "Transition paths" scenarios in `tests/test_state_machine.py` and the modified "Tied paths" scenario in `tests/test_ledger.py`, the two refusal tests rewritten to them.
- [ ] 8.2 Book a path stretch that starts in an unvalued state to its first transition, in event and period reads; verified by tests for "Entry then a move within one period" and "Entry then a move in one event step", with every existing path-step test still passing.
- [ ] 8.3 Write `state_periods` (period-start state plus every state entered along the period's path), its dataset with the relationships to `account_periods` and `takings`, the source state on every transition taking, and the eligibility fields of state-population transitions on it; verified by tests for "States of a period" and the modified "Datasets over the facts" in `tests/test_facts.py`.
- [x] 8.4 Take a state-population transition's population from `state_periods` in `split`, and keep the check that an ungrouped split's cells hold every taking as an invariant; verified by tests for "Entrant into the source state" and "Path within the period" in `tests/test_factors.py`, and by the fixture's closure tests still passing.
  - Needs SLayer DEV-2983 (merged) and DEV-2984 (PR #909). Rooted at `state_periods`, an unfixed SLayer spreads line-held takings over a line attribute instead of partitioning them, and reads a `state_periods` filter or stratum from one arbitrary row for an account with several state rows in a period. Until #909 merges, `pyproject.toml` pins `motley-slayer` to its branch `egor/dev-2984-nested-untrusted-to-one-projections-read-a-to` (user decision). Once it merges, set the source back to `branch = "main"`, run `uv lock --upgrade-package motley-slayer`, re-run the tests, and only then open the PR. No workaround in metric-trees (user decision).
- [ ] 8.5 Update `docs/factors.md` (populations during the period, the netting bullet, the `state_periods` table) and regenerate the example's golden from its output; verified by the example's golden test.
  - The golden and the worked example are generated on that pinned SLayer; re-check them after the re-pin to `main`.

## 9. Gates

- [ ] 9.1 Run the tests in the flow's local scope, `uv run ruff check src tests examples`, `uv run ruff format --check src tests examples` and `uv run --with basedpyright==1.40.2 basedpyright`; verified by all four passing.
