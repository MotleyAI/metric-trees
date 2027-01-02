## Why

The reader defines each lookup join once (DEV-2977), but as a query-scoped relationship attached to its own stages.
The stored semantic model declares no relationship between the contract's datasets, so the structure lives in reader
code and nobody else querying the store sees it.

It could not be stored before: a lookup table's keys may mix account-level and line-level attributes, so the edge
needs a dataset holding both levels; that dataset is query-backed, and a hop onto one was not an interval hop
(DEV-2831); and the row in effect at a step is picked by `(date, seq)`, which a range key could not bound (DEV-2978).
DEV-2978 is on SLayer `main` and DEV-2831 is in late review.

## What Changes

- A stored `levels` dataset, query-backed over `line_changes` and `account_changes`: one row per account, line and
  change point, with both levels' attributes, the state, the stop flag, the input terms and the booked value in
  effect from that point, its own `(date, seq)` and its successor's, and a range key bounded by those pairs.
- Stored relationships from `levels` to every lookup table, one per table.
- The scaffold writes `levels` after the contract datasets. A new `levels` command writes it into an existing store
  from the machine alone.
- The reader hops from its step keys into `levels` and reads levels and lookup columns through the stored
  relationships. Its `lsp` / `asp` span stages, both in-effect edges and the query-scoped lookup edges go.
- **BREAKING**: `check_store` refuses a store without a conforming `levels` dataset. The `levels` command brings a
  store written before this change up to date.
- No lookup table may be named `levels`.
- `motley-slayer` comes from the DEV-2831 branch until it merges into SLayer `main`.
- `examples/saas/store`, the docs, the README and the `map-source` skill gain the dataset.

What is read does not change: the step log, combinations and ledgers come out identical at both grains.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `slayer-source`: adds the `levels` dataset, its stored lookup relationships and the `levels` command; store
  conformance requires them; the read takes levels and lookups through them; the data check covers them.

## Impact

- Code: `src/metric_trees/source/` (`queries.py`, `scaffold.py`, `checks.py`, `contract.py`, `cli.py`,
  `__init__.py`), `src/metric_trees/models.py` (the reserved table name).
- Stores: every store needs `levels`; scaffolded stores get it from the scaffold, others from the `levels` command.
- Dependencies: `motley-slayer` from git, first the DEV-2831 branch, then `main`. `data_check` on a machine with a
  keyless table needs DEV-2996 (SLayer) on the pinned commit.
- Files: `examples/saas/store/semantic_models/saas/levels.dataset.yaml`, `docs/design.md`, `README.md`,
  `skills/map-source/SKILL.md`, `pyproject.toml`, `uv.lock`.
- Tests: `tests/test_queries.py` and `tests/test_scaffold.py` are aligned with the new shape; new tests for the
  dataset, its relationships, conformance and the command.
- Other open changes: DEV-2993 modifies the `slayer-source` "Scaffold" requirement and `scaffold_datasets`; this
  change leaves that requirement untouched. DEV-2993 and DEV-2973 both edit `skills/map-source/SKILL.md`.
