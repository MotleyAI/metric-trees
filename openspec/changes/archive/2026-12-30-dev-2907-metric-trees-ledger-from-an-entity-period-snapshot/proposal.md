## Why

`metric-trees` has Pydantic models for the state machine, the ledger row and the metric tree, but no logic. This change adds the first end-to-end path: dated data that conforms to a machine goes in, and a metric tree comes out with a baseline and a contribution on every node, displayed. The ledger must also be checkable against an external simulator's ground truth (rentman-mock-data) without customer data entering this public repo.

## What Changes

- **State machine.** `StateMachine` gains:
  - a required unvalued `initial` state (**BREAKING**: existing machines must declare it);
  - a per-line `value` expression over the terms (`+ − × ÷`, constants, `coalesce`), defaulting to the product of the terms;
  - an optional `lines` block (line added, stopped and migration);
  - attributes with a role and a level;
  - lookup tables and lookup terms;
  - a rate basis per transition;
  - grain limited to month, quarter or year;
  - a single cause namespace.

  `LedgerEntry` gains `line_id`, `date` and `seq`. A new `PeriodEntry` aggregates entries per account × line × period × cause.
- **Event log input.** Level-carrying account and line intervals, plus dated lookup rows, validated against the machine.
  - An `as_of` cutoff on `recorded_at`, applied before validation.
  - Period snapshots convert to unordered steps.
  - Loaders: rows of mappings (CSV-ready), plus a `metric-trees[duckdb]` extra.
- **Ledger.**
  - Steps are ordered by (date, seq), with dated table changes first in the day.
  - A state change books its whole change to the declared transition; an undeclared pair is refused.
  - An in-state change is split sequentially, or by exact Shapley over the changed inputs within one step: terms, lookup key attributes and dated tables.
  - Line changes, including an opt-in same-day migration, and a residual against booked values.
  - Half-open periods, a validated roll-forward per account × period, and counts, stocks and entry cohorts.
- **Trees.**
  - Three movement rules: `event`, `term`, and `account_net` (the default).
  - A generated movements tree and drivers tree (role, then cause), with an optional per-attribute cut.
  - An actuals series per leaf, segment and period.
- **Baselines.** A pluggable `BaselineProvider` interface with `PreviousPeriod` and `PreviousYear`.
  - Baselines are defined at the leaves and rolled up; a baseline set on a parent is refused.
  - A missing provider is flagged, and an override can be passed per run.
- **Display.** A plain-text tree with actual, baseline, contribution and scenario per node.
- **Comparison.** `compare_ledger` checks a computed ledger against a generic ground-truth row model, in `atomic` or `aggregate` mode, with a cause mapping.
- **Fixture and example.** A generic SaaS fixture with a hand-computed ground truth, and a runnable example.
- **Docs.** design.md, conventions.md and README record the conventions chosen.

## Capabilities

### New Capabilities

- `state-machine`: the machine schema and its validation: initial state, value expression, lines, attributes, lookups, rate basis, grain and the cause namespace.
- `event-log`: dated input (account and line intervals, lookup rows), `as_of` visibility, period snapshots, and loaders.
- `ledger`: steps, attribution of each change to causes, the residual, periods, roll-forwards, period entries and counts.
- `metric-tree-generation`: the movement rules, the generated movements and drivers trees, per-attribute cuts, and actuals.
- `baselines`: the provider interface, PP and PY, leaf roll-up and evaluation.
- `tree-display`: the plain-text rendering of an evaluated tree.
- `ledger-comparison`: comparing a computed ledger with an external ground truth.

### Modified Capabilities

(none: the repository has no specs yet)

## Impact

- **Code.** `src/metric_trees/models.py` changes. New modules for events, the expression, the ledger, movements, trees, baselines, evaluation, display and comparison. New exports in `src/metric_trees/__init__.py`.
- **Tests.** Machine fixtures in `tests/test_models.py` must add `initial`. New tests for every module.
- **Dependencies.** An optional extra `duckdb`; `duckdb` is added to the dev group.
- **Files.** `examples/saas/` (CSV fixture and ground truth) and `examples/saas_tree.py`.
- **Docs.** `docs/design.md`, `docs/conventions.md` and `README.md`.
- **Downstream.** rentman-mock-data maps its tables to the event log and runs the real-sample comparison.
