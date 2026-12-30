## Why

DEV-2930 reads a source through a SLayer store only, and its scaffold writes the contract datasets from a name
mapping. Two things a consumer needs next are missing or private. Reading the rows of any dataset as of a date is
done by `open_store` and `Runner`, which are not exported. And a source often holds state intervals or several
changes per day instead of the change log the contract wants, so each consumer hand-writes the multi-stage
query-backed datasets that reshape it. That logic is the same for every source and belongs here.

## What Changes

- `metric_trees.source` exports `open_store`, `Runner` and a new `read_dataset`, which returns the rows of any
  dataset in a store, optionally as of a date and for chosen fields, with no machine or contract involved.
- Three table-shape transforms, each written by the scaffold as one query-backed dataset over a dataset in the
  store, taking every field name from a mapping entry:
  - intervals → change log: a change row per interval start, and a stop row where an interval ends and none starts;
  - change log → day level: the last row per key and day, without a stop that closes nothing;
  - change log → intervals: day-level rows merged while their levels stay equal, with carried fields from the
    opening row and a range key over the result.
- A source mapping gains a list of transforms. The scaffold writes them before the contract datasets, so a mapping
  goes source → transform → contract with nothing materialised.
- `metric-trees scaffold` writes a mapping's transforms; the `map-source` skill says when to use which.

## Capabilities

### New Capabilities

- `source-transforms`: the three transforms: their mapping entries, the rows each returns, how `recorded_at`, ties,
  nulls and stops are treated, and how they chain.

### Modified Capabilities

- `slayer-source`: a dataset reader requirement is added; the scaffold accepts and validates transforms; the command
  line writes them; the mapping skill covers them.

## Impact

- New module `src/metric_trees/source/transforms.py`; changes to `source/scaffold.py`, `source/run.py`,
  `source/checks.py`, `source/cli.py` and `source/__init__.py`.
- `skills/map-source/SKILL.md`, `README.md` and `docs/design.md`.
- New tests on the SaaS fixture. The checked-in fixture store and the golden outputs do not change.
- No new dependency. Unblocks DEV-2937 and DEV-2948.
