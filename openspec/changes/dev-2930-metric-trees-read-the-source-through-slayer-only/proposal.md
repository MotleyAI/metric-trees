## Why

The ledger is computed from level-carrying intervals that Python loads, orders and resolves itself, and a source must
lay its tables out in one fixed physical shape. DEV-2930 makes SLayer the only way metric-trees reads a source: the
mapping from a source schema lives in SLayer datasets, and steps, lookup resolution and the combinations Shapley needs
are SLayer queries. Python keeps the attribution arithmetic. The input also becomes a change log, because the
zero-length intervals existed only to carry the order of same-day changes.

## What Changes

- **BREAKING** The input is a change log: one row per change keyed by account, line, date and `seq`, carrying every
  level after the change, with no `valid_to`. A line stop is an explicit row.
- **BREAKING** `EventLog`, `AccountInterval`, `LineInterval`, `LookupRow` and `read_duckdb` are removed, with the
  `duckdb` extra. `Ledger.log` becomes `Ledger.steps`.
- A reader, behind the new `metric-trees[slayer]` extra, reads a SLayer store in embedded local mode and returns the
  resolved steps the ledger consumes. Its queries build the step spine, resolve lookups (key join for undated tables,
  as-of for dated ones), fetch the mixed combinations of multi-input steps and the states at period starts.
- Contract datasets hold the mapping from a source schema plus per-source oddities. Dated tables carry the `as_of`
  condition, a derived end and an as-of key. The reader refuses a store that does not conform.
- Rows that are not in a database (CSV rows, typed snapshot rows) enter through the same reader, by way of a
  temporary DuckDB file and a scaffolded store.
- A scaffold writes contract datasets from a machine and a mapping. A data check reports ties and what SLayer's
  `validate-datasets` finds. Both are on a `metric-trees` command line.
- A skill interviews whoever maps a source and drives the scaffold and the checks.
- The SaaS fixture becomes a change log read through a checked-in store. Its ledger, trees and golden outputs do not
  change.

## Capabilities

### New Capabilities

- `slayer-source`: reading a source through SLayer: the contract datasets and their conformance check, the reader's
  queries and refusals, the scaffold, the data check, the command line, the optional extra and the mapping skill.

### Modified Capabilities

- `event-log`: the input becomes a change log; interval requirements and the loaders are removed; as-of visibility
  and period snapshots are restated for it; rows input goes through the reader.
- `ledger`: steps come from change rows, with one first-of-day step for all dated-table changes; Shapley coalitions
  take their looked-up values from the source's combination rows.

## Impact

- **Code:** `events.py` and `duckdb_loader.py` are removed. New `steps.py` and the `metric_trees/source/` package.
  `ledger.py` and `trees.py` read `StepLog`. `__init__.py` exports change.
- **Dependencies:** the `duckdb` extra goes; `slayer` extra = `motley-slayer>=2.7,<3`, also in the dev group. A base
  install still needs pydantic only.
- **Fixture and docs:** `examples/saas/` CSVs, a mapping file and a checked-in store; `examples/saas_tree.py`;
  `README.md`, `docs/design.md` section 4.
- **Tests:** every test that builds an `EventLog` moves to the rows reader and the change-log fixture, with unchanged
  expected numbers.
- **Downstream:** DEV-2937 maps another source with the skill and translates its ground truth's sequence numbers
  itself.
