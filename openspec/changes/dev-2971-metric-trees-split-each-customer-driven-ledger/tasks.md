## 1. Prerequisite: DEV-2976

- [ ] 1.1 Before writing any test: confirm DEV-2976 is merged into `main`, commit local changes and merge `origin/main` into this branch, then run `openspec validate dev-2971-metric-trees-split-each-customer-driven-ledger --strict`. Compare the merged `ledger` spec's "Ledger contents" with this change's MODIFIED text (it must be DEV-2976's text plus the booked transitions and line changes), and the five contract points in design.md "Context" with the merged code. On any difference, stop and present the exact proposed plan diff to the user. Verified by the validate command passing and the comparison written into the stage's handoff comment on DEV-2971.
- [ ] 1.2 Move `duckdb` from the dev group to `[project].dependencies` in `pyproject.toml` and run `uv sync`; verified by `uv run python -c "import duckdb"` in a fresh environment without the dev group.

## 2. Machine declarations

- [ ] 2.1 Add `eligible`, `unit`, `increase`, `decrease` and `options` to the models in `models.py`, with the load-time refusals and the reserved names `periods_in_state` and `lines`; verified by tests for every scenario of the `state-machine` delta in `tests/test_state_machine.py`.
- [ ] 2.2 Add `items(machine)` in `factors.py` deriving name, unit, sign, shape and population of every item and the passed-through causes; verified by tests for the "Items" requirement in `tests/test_factors.py`.

## 3. Ledger: booked occurrences

- [ ] 3.1 Record booked transitions (with entry period for a cohort basis) and booked line changes on the `Ledger`, compute `Counts` from them, and keep them through `translate_ledger` and `group_causes`; verified by tests for the `ledger` delta in `tests/test_ledger.py`, `tests/test_translate.py` and `tests/test_grouping.py`.

## 4. Period facts

- [ ] 4.1 Probe every query shape of design.md "Queries" on a scratch DuckDB through SLayer before building on it: the cohort relation on four keys, two `by` attributes with association, shares with `partition_by=`, and an eligibility field built from a condition with `%` and `OR`. A shape that SLayer cannot express is a stop: present it to the user, do not write raw SQL. Verified by the probe script's output recorded in the handoff comment on DEV-2971.
- [ ] 4.2 Make the rates of `translate.py` reusable with the period-entry rule as one method, used by `translate_ledger` and the facts; verified by the existing translation tests still passing and a test of the method.
- [ ] 4.3 Implement `Facts`, `write_facts` and `Facts.load` in `facts.py`: refusals, the four tables, the takings from period entries and booked occurrences, prices from the value expression, booked-value scaling, the affinity and nullable-term refusals; verified by tests for "Writing the facts", "Period-start tables", "Takings" and "Terms the facts cannot price" in `tests/test_facts.py`.
- [ ] 4.4 Write the datasets, relationships and `eligible__<item>` fields into `target/store`, checking each condition's syntax by a query; verified by tests for "Datasets over the facts".
- [ ] 4.5 Translate the monetary columns by the period-entry rate rule; verified by tests for "Currency of the facts".

## 5. The split

- [ ] 5.1 Implement `FactorType`, `Factor`, `Cell`, `PassedThrough` and `Split` with the cell's closure check; verified by model tests for "Exact closure" and "Factor types and roles".
- [ ] 5.2 Implement the incidence queries (population, takers, strata, cohorts, arrivals, lines per taker); verified by tests for "Cells, takers and strata" and "Incidence".
- [ ] 5.3 Implement the known-value, quantity, gap and incidence-only shapes, with the zero-average rule; verified by tests for those requirements.
- [ ] 5.4 Implement the choice-then-quantity and choice-by-origin shapes, with ordered-choice typing and the undeclared-option refusal; verified by tests for those requirements.
- [ ] 5.5 Implement `by`: grouping, association, the `(none)` cell, the per-item "cells add up" mark, and the currency refusal; verified by tests for "Grouping and association" and "Currency of a split".
- [ ] 5.6 Check the whole split against the ledger; verified by the scenarios "Every cell closes" and "Split closes to the ledger" on the fixture, translated and untranslated by currency.

## 6. Tree, evaluation and display

- [ ] 6.1 Add `Decomposition.negated` and `Actual.value: float | None`; verified by tests in `tests/test_tree.py` and `tests/test_trees.py`.
- [ ] 6.2 Make `drivers_tree` take a split and build the factor nodes and their actuals, with the cut rules; verified by tests for the `metric-tree-generation` delta in `tests/test_trees.py`.
- [ ] 6.3 Make `evaluate` read non-sum decompositions and make the providers return None for an undefined factor; verified by tests for the `baselines` delta in `tests/test_baselines.py` and `tests/test_tree.py`, and by the existing "Product decomposition" test rewritten to the new scenario.
- [ ] 6.4 Check that `render` shows an undefined actual as `—` and factor nodes under their item; verified by a new golden of the fixture's drivers tree with factors in `tests/golden/`.

## 7. Example, docs and skill

- [ ] 7.1 Add the declarations to `examples/saas/machine.json` (a win-back window, a seat-decrease bound, ordered tiers, a cancel rule) and extend `examples/saas_tree.py` with the period read, `align_ledgers`, `write_facts`, `split` for one month and the drivers tree with factors; verified by `uv run python examples/saas_tree.py` and the example's golden test.
- [ ] 7.2 Write `docs/factors.md` (factor types, the chain, the shapes, the derivation table, strata, association, the period-grain netting, the facts tables, a worked example pasted from the example's output) and cut `docs/design.md` §5 to a summary linking to it; verified by reading the rendered page against the example's output, with no customer name, figure or schema in it.
- [ ] 7.3 Add the README section with the calls and the module table rows; verified by the snippets matching the example.
- [ ] 7.4 Write `skills/declare-machine/SKILL.md` with the seven questions of the issue, each answer landing in the machine file and each unanswered one listed as a declared assumption, and point `skills/map-source/SKILL.md` step 1 to it; verified by walking the skill against the fixture machine and getting its declarations.
- [ ] 7.5 Export the new names from `metric_trees/__init__.py`; verified by an import test.

## 8. Gates

- [ ] 8.1 Run the tests in the flow's local scope, `uv run ruff check src tests examples`, `uv run ruff format --check src tests examples` and `uv run --with basedpyright==1.40.2 basedpyright`; verified by all four passing.
