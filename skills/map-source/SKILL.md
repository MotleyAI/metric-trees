---
name: map-source
description: Map a source database to the change-log contract of metric-trees, through a SLayer store. Interviews whoever maps the source, scaffolds the contract datasets, edits them for what a name mapping cannot express, then runs the conformance check, the data check and a ledger read.
---

# Map a source to the change-log contract

The ledger reads a source only through a SLayer store. The store must hold one dataset for account changes
(`account_changes`), one for line changes (`line_changes`) and one per lookup table the machine declares (the table's
name), with fields named after the contract. `metric_trees.source.contract` lists the fields of each; a dated table
also needs `valid_from`, the derived end `valid_to` and an as-of key over its keys from `valid_from`.

Work through the steps in order. Ask one question at a time and wait for the answer.

## 1. The machine and the store

1. Get the machine file (the `StateMachine` JSON) and the store directory. Create the store if it is new:
   `slayer datasources --storage <store> create <connection URL> --ingest`. Put secrets and file paths that differ
   between machines in `${VARIABLE}` references; they are read from the environment.
2. Inspect what the source holds: `slayer inspect --type dataset --storage <store>` lists the ingested datasets, and
   `slayer inspect --type dataset --storage <store> <name>` shows one with sample rows.

## 2. Interview

Ask, for each contract dataset:

- **Which relation or dataset holds it**, and which column holds each contract field. A source table that needs
  renaming, filtering or joining first becomes a SLayer dataset of its own, and the mapping names that dataset.
- **Account changes:** one row per change with `account`, `date` (the value date), `seq` (the order of an account's
  same-day changes, shared with its lines), `state` and every account attribute after the change.
- **Line changes:** one row per change with `account`, `line`, `date`, `seq`, `stopped`, every non-lookup term and line
  attribute after the change, and optionally `booked_value`.
- **Rows that move no value** (a billing-date change, a note): they must not reach the contract; filter them in the
  dataset.
- **How a line stop is recognised:** the contract needs an explicit stop row with `stopped` true. A suspended line that
  stays open with a value of 0 is not a stop.
- **Corrected rows:** whether rows carry a `recorded_at` date. Mapped, it makes reads as of a date possible and keeps
  the latest recorded lookup row per key and start.
- **Lookup tables:** the key columns, the value columns, and for a dated table the start column. A stored end column is
  not mapped; the end is derived after the as-of filter.

Write the answers as a mapping file:

```json
{"datasource": "<datasource>", "datasets": {
  "account_changes": {"relation": "<table>", "columns": {"account": "<column>", "...": "..."}},
  "fx": {"dataset": "<dataset>", "columns": {"currency": "<field>", "valid_from": "<field>", "rate": "<field>"}}
}}
```

## 3. Scaffold and edit

1. `metric-trees scaffold --machine <machine.json> --mapping <mapping.json> --store <store>` writes the contract
   datasets.
2. Edit them for what a name mapping cannot express (a filter on rows that move no value, a derived stop flag, a
   cast), keeping the `as_of` condition first and the derived end after it.

## 4. Check and read

1. `metric-trees check --machine <machine.json> --store <store>` checks the contract datasets without reading rows.
2. `metric-trees check --machine <machine.json> --store <store> --data` also reports tied rows and what SLayer's own
   dataset validation finds, such as repeated starts of an as-of key.
3. `metric-trees read --machine <machine.json> --store <store>` reads the steps and summarises their ledger; add
   `--as-of <date>` to read as of a date. A refused read names the account, line, date and what is wrong.

Fix each finding in the source datasets or the mapping and run the step again until all three pass.
