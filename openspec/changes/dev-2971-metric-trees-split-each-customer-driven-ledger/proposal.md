## Why

A ledger total such as "churn took 40k in March" mixes things that need different baselines: how many entities could
have taken the event, how many did, which ones, what they chose and how much, and what the company charges for it.
This change splits each customer-driven item of a period ledger into those factors, exactly, so that the next issue can
put a modelled baseline on each behaviour. It estimates nothing.

It builds on DEV-2976 (ordered attribution, the period-grain read, opening-rate translation, `align_ledgers`), under
which every customer cause's amount is already at period-start lever terms, so each factor is a plain ratio of totals
and no remainder is left.

## What Changes

- The machine gains the declarations the split needs: `eligible` (a SLayer filter expression) on transitions, line
  changes, attributes and each direction of a term; `unit` (line or account); `increase` and `decrease` on a term;
  `options` (in order) on an attribute.
- The ledger records each transition and line change it booked per account, including those that moved no value.
- Paths: a tied shortest path resolves to the one declared first instead of being refused, and a path stretch that
  starts in an unvalued state is booked to its first transition, the one that creates its value.
- `write_facts` materializes a period ledger and the period-start state of every account and line into a local DuckDB
  file with a SLayer store over it: `account_periods`, `state_periods`, `line_periods`, `cohort_periods` and `takings`.
  A transition's population is every account in its source state during the period, so the split refuses no
  history the machine allows.
- `split` computes, by SLayer queries on those facts, every item's cells per period, grouping and stratum: population,
  takers, the typed factors and the ledger amount, with `sign × factors = amount` checked per cell. Other causes are
  passed through with their exact amounts.
- `drivers_tree` takes a split and puts each item's factors under its cause as product and sum nodes; `evaluate` reads
  a tree with such nodes, treating a non-sum node as an additive leaf.
- The SaaS example declares its machine's split and shows it; `docs/factors.md` describes the factor types, the shapes,
  the derivation, strata, association and the facts tables, with a worked example; `docs/design.md` §5 becomes a
  summary; the README gains the calls.
- A new `skills/declare-machine` skill interviews for the machine file, and `skills/map-source` points to it.
- DuckDB becomes a runtime dependency.

## Capabilities

### New Capabilities

- `period-facts`: the period ledger and period-start state materialized as DuckDB tables with SLayer datasets.
- `factor-split`: items, populations, strata, shapes and the exact split of each item into typed factors.

### Modified Capabilities

- `state-machine`: the split's declarations and their validation; tied paths resolved by declaration order.
- `ledger`: the ledger carries the transitions and line changes it booked; a path stretch from an unvalued state is
  booked to its first transition, and a tied path is booked along the one declared first.
- `metric-tree-generation`: factors under the drivers tree's causes; undefined actuals.
- `baselines`: a tree with non-sum decompositions is evaluated, a non-sum node being an additive leaf.

## Impact

- Code: `src/metric_trees/models.py`, `ledger.py`, `trees.py`, `tree.py`, `evaluate.py`, `display.py`,
  `translate.py` (rates made reusable), `__init__.py`; new `facts.py` and `factors.py`.
- Dependencies: `duckdb` moves from the dev group to the package's dependencies.
- Example and tests: `examples/saas/machine_declared.json` (new), `examples/saas_tree.py`, goldens that print the
  example.
- Docs and skills: `docs/factors.md` (new), `docs/design.md`, `README.md`, `skills/declare-machine/SKILL.md` (new),
  `skills/map-source/SKILL.md`.
- Unblocks DEV-2972 and DEV-2973. Needs DEV-2976 merged before tests are written.
