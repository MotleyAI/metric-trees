---
name: map-source
description: Map a source database to the change-log contract of metric-trees, through a SLayer store. Interviews whoever maps the source, scaffolds the contract datasets, edits them for what a name mapping cannot express, then runs the conformance check, the data check and a ledger read.
---

# Map a source to the change-log contract

The ledger reads a source only through a SLayer store. The store must hold one dataset for account changes
(`account_changes`), one for line changes (`line_changes`), one per lookup table the machine declares (the table's
name) and, when the machine names a `currency`, one for exchange rates (`fx_rates`), with fields named after the
contract. These names are fixed: a second machine over the same database gets a store of its own.
`metric_trees.source.contract` lists the fields of each; a dated table also needs `valid_from`, the derived end
`valid_to` and an as-of key over its keys from `valid_from`.

Work through the steps in order. Ask one question at a time and wait for the answer.

## 1. The machine and the store

1. Get the machine file (the `StateMachine` JSON) and the store directory. Without a machine file, or with one that
   has no roles or split declarations yet, run the `declare-machine` skill first. Create the store if it is new:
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
- **Exchange rates,** when the machine names a currency: the relation holding `currency`, `valid_from` and `rate`,
  and optionally `recorded_at`. The rates convert every account's amounts into one reporting currency: a rate is units
  of the account's currency per unit of the reporting currency, and amounts are divided by it. An account already in
  the reporting currency needs a row with rate 1. The rate stays out of the value formula: the ledger is computed in
  each account's own currency and translated afterwards.
- **The shape of each source:** a change log, state intervals, period snapshots, or several changes per day. Anything
  but a change log with the rows wanted needs a transform (section 3).
- **Groupings the source does not record,** such as account size by value band: each is a grouping field, a SLayer
  expression over the account's period-start columns (the account attributes, `state`, `value`, `periods_in_state`,
  `lines`), declared under `meta.metric_trees.account_periods.fields` of the dataset the mapping names for
  `account_changes` (through transforms, of the dataset the first reads), or, for a relation, in the mapping entry's
  own `meta`. The scaffold copies it onto `account_changes`, so it survives scaffolding again; declaring it in both
  places is refused. `write_facts` adds it to the facts, and `split(by=...)` and a tree's `cut` accept it.

Write the answers as a mapping file:

```json
{"datasource": "<datasource>", "datasets": {
  "account_changes": {"relation": "<table>", "columns": {"account": "<column>", "...": "..."},
    "meta": {"metric_trees": {"account_periods": {"fields": [
      {"name": "size", "datatype": "String", "expression": "CASE WHEN value >= 10000 THEN 'large' ELSE 'small' END"}]}}}},
  "fx_rates": {"dataset": "<dataset>", "columns": {"currency": "<field>", "valid_from": "<field>", "rate": "<field>"}}
}}
```

## 3. Transforms

A source that does not hold a change log is reshaped by a transform: an entry in the mapping's `"transforms"` list,
written by the scaffold as a query-backed dataset before the contract datasets. A contract dataset, or a later
transform, names a transform's output as its `dataset`.

| Use | When | Names | Gives |
|---|---|---|---|
| `intervals_to_changes` | the source holds state intervals | `keys`, `start`, `end`, `levels`; `stops` (default true) | `date`, `seq` 0, `stopped`, the keys and levels: a change row per start, and a stop row where an interval ends and none of its key starts that day |
| `changes_to_days` | the source has several changes per day and only the day's last matters | `keys`, `date`, `seq`, `levels`; `stopped` (optional) | the last row per key and day; with `stopped`, without a stop that closes nothing |
| `changes_to_intervals` | a consumer wants intervals | as the day level, plus `carried` (default empty) | `valid_from`, `valid_to`, the keys, levels and carried fields of each interval's opening row, with a range key |
| `snapshots_to_changes` | the source holds period snapshots | `keys`, `date`, `levels`; `within` (optional: the parent's `dataset`, `keys`, `date`, `recorded_at`) | `date` as given, `seq` 0, the keys and levels: a change row per snapshot row; with `within`, also `stopped` and a stop row on the parent's next snapshot date when the row's keys have no snapshot then |

What a transform expects of its source:

- **A dataset, not a bare relation.** Ingest the table, or write a dataset over it, and name that.
- **Exclusive ends.** An interval's end is the first day it no longer holds; a null end is an open interval, and an
  interval whose end is on or before its start does not exist.
- **No overlapping intervals of one key.** They are not detected, and give a wrong change log.
- **`stops: false` for a log with no stop,** such as account changes.
- **Snapshots: account snapshots without `within`, line snapshots `within` the account snapshots.** The parent's keys
  pair in order with the first of the entry's keys. Nothing stops after the parent's last snapshot, and when the
  parent's snapshots skip a date, a missing line stops at the parent's next one.
- **No key, level or carried field named like a generated field** (`date`, `seq`, `stopped`, `valid_from`, `valid_to`).
- **`recorded_at` named in the transform, not in the contract dataset over it.** The transform drops the rows recorded
  after `as_of` before it derives anything and does not expose the field. Interval rows sharing keys and start keep the
  one recorded latest; change rows are not deduplicated.

Tied rows pass through a transform, and the data check or the read refuses them.

```json
{"datasource": "<datasource>",
 "transforms": [
   {"name": "line_log", "kind": "intervals_to_changes", "dataset": "<dataset>",
    "keys": ["<account field>", "<line field>"], "start": "<field>", "end": "<field>", "levels": ["<field>", "..."]}
 ],
 "datasets": {"line_changes": {"dataset": "line_log", "columns": {"date": "date", "seq": "seq", "...": "..."}}}}
```

## 4. Scaffold and edit

1. `metric-trees scaffold --machine <machine.json> --mapping <mapping.json> --store <store>` writes the contract
   datasets, after the mapping's transforms, then `levels` (both levels in effect at each change point of a line,
   with a relationship per lookup table), and prints each name it wrote.
2. On a store written before `levels` existed, or after the machine's attributes, terms or tables changed,
   `metric-trees levels --machine <machine.json> --store <store>` writes `levels` again from the machine alone.
3. Edit them for what a name mapping cannot express (a filter on rows that move no value, a derived stop flag, a
   cast), keeping the `as_of` condition first and the derived end after it.

## 5. Check and read

1. `metric-trees check --machine <machine.json> --store <store>` checks the contract datasets without reading rows.
2. `metric-trees check --machine <machine.json> --store <store> --data` also reports tied rows and what SLayer's own
   dataset validation finds, such as repeated starts of an as-of key.
3. `metric-trees read --machine <machine.json> --store <store>` reads the steps and summarises their ledger; add
   `--as-of <date>` to read as of a date, `--through <date>` to run the periods to the one holding that date, and
   `--transition-paths` for snapshots, whose state changes may skip states no transition joins directly. A refused
   read names the account, line, date and what is wrong.

Fix each finding in the source datasets or the mapping and run the step again until all three pass.
