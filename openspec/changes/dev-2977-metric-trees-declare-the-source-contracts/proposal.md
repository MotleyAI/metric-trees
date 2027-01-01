## Why

The reader builds every join as a hand-written `on` string. "The row in effect at a step" is assembled in six
places, with one spelling at event grain (dates) and another at period grain (`date_trunc`), and nothing makes them
agree: in DEV-2976 the key-mix join concatenated `" AND " + band` and produced invalid SQL for a keyless dated table
at period grain, while the spine join handled it. SLayer's relationships carry key pairs and a condition, so each
to-one join can be one definition (DEV-2977).

Planning also found that the contract datasets are not held to the contract's field types: conformance checks field
names only, and the scaffold writes query-backed datasets through SLayer's storage layer, which stores no fields for
them. A store serving a date field as a timestamp is read today, with results that depend on the time of day.

## What Changes

- Each to-one join of the reader becomes one query-scoped SLayer relationship, used at both grains:
  - the row of a line or account in effect at a step (step keys → the change-log span stages);
  - a lookup table's row for a step's keys, in effect at the step's instant for a dated table.
- A step row carries one `instant` (the step date; at period grain the period's last day), and every in-effect test
  reads it. The `date_trunc` spellings of those tests are removed.
- The joins that fan out by design stay joined populations, each with its reason, and build their conditions from the
  same shared pieces.
- Conformance refuses a contract field served with another type than the contract's. **BREAKING** for a store that
  serves a date field as a timestamp, or any other contract field with the wrong type: it was read, and is now
  refused.
- The scaffold saves datasets through SLayer's client, so a query-backed dataset is stored with its fields and types.
- `motley-slayer` is taken from the `main` branch of its repository. The DEV-2944 workaround in the data check, and
  the strict xfail pinned against it, are removed (fixed on `main`).

Storing the lookup relationships in the semantic model is deferred to DEV-2979: it needs a stored dataset holding
both levels, which SLayer cannot yet hop into at a step (DEV-2831, DEV-2978).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `slayer-source`: "Store conformance" gains the field-type refusal; "Scaffold" gains that every written dataset
  carries its fields and types. What a read returns does not change.

## Impact

- `src/metric_trees/source/queries.py`: the spine, period and levels stages; the shared in-effect and lookup
  relationship builders; the explicit fanning joins.
- `src/metric_trees/source/checks.py`: the type check; removal of the DEV-2944 filter.
- `src/metric_trees/source/scaffold.py`: saving through `SlayerClient.create_dataset`.
- `pyproject.toml`, `uv.lock`: `motley-slayer` from git `main`.
- `tests/`: new structure, table-shape and type tests; `tests/test_scaffold.py` loses the DEV-2944 xfail marker.
- The step log, combinations and ledgers, the goldens and `examples/saas` output stay identical.
