## Context

See proposal.md (Why). `source/scaffold.py` writes contract datasets from a `SourceMapping`, over a relation (a SQL
`source`) or over a dataset (query stages: mapped → latest → ended). `source/run.py` holds `open_store` and `Runner`,
used by the reader and the checks only. `source/checks.py` reads a query-backed dataset's fields from its last
stage's dimensions.

Constraints:
- The repo is public: nothing may know a particular source's schema; examples and tests use the SaaS fixture.
- Pydantic v2 models, never dataclasses; keyword arguments for functions with more than one parameter.
- The fixture's checked-in store, ledger and golden outputs must not change.

## Goals / Non-Goals

**Goals:**
- Any dataset's rows readable as of a date from Python, with no machine.
- Each reshaping written once, as query stages, from field names in the mapping.
- A mapping that goes source → transform → contract through one `scaffold` run.

**Non-Goals:**
- Transforms over a bare relation.
- A transform command that needs no machine.
- Carried fields with an aggregate (min, max, first, last).
- Inclusive interval ends.
- Detecting overlapping intervals of one key.
- Materialising a transform's result as a table or view.
- A command-line form of `read_dataset`.

## Module layout

| Module | Change |
|---|---|
| `source/run.py` | adds `read_dataset`; `open_store` and `Runner` become public exports |
| `source/transforms.py` | new: the three entry models, their output fields, their query stages, and one function per kind |
| `source/scaffold.py` | `SourceMapping.transforms`; validation before any write; transforms written before contract datasets |
| `source/checks.py` | the field-reading helper is shared with `read_dataset` and the scaffold's validation |
| `source/cli.py` | unchanged in shape; `scaffold` prints every name `scaffold_datasets` returns |
| `source/__init__.py` | exports `open_store`, `Runner`, `read_dataset`, the entry models and the three functions |

## Mapping entries

`SourceMapping.transforms` is a list of a pydantic union discriminated by `kind`:

| `kind` | Fields |
|---|---|
| `intervals_to_changes` | `name`, `dataset`, `keys`, `start`, `end`, `levels`, `stops` (default true), `recorded_at` (optional) |
| `changes_to_days` | `name`, `dataset`, `keys`, `date`, `seq`, `levels`, `stopped` (optional), `recorded_at` (optional) |
| `changes_to_intervals` | as `changes_to_days`, plus `carried` (default empty) |

```json
{"datasource": "saas",
 "transforms": [
   {"name": "line_log", "kind": "intervals_to_changes", "dataset": "line_intervals",
    "keys": ["account", "line"], "start": "valid_from", "end": "valid_to", "levels": ["seats", "tier"]}
 ],
 "datasets": {"line_changes": {"dataset": "line_log", "columns": {"account": "account", "...": "..."}}}}
```

Each kind is also a function taking the storage, the datasource and the entry, which writes that one dataset.

## Stages

All stages are SLayer queries with `distinct_dimension_values: false`, as `_over_dataset` writes them. A stage that
reads `recorded_at` comes first and carries the `as_of` filter; the dataset then declares
`query_variables: {as_of: 9999-12-31}`, as a dataset-backed contract dataset does. Every transform ends in a plain
stage over whatever precedes it, so its output fields are its last stage's dimensions.

- **`intervals_to_changes`:** visible rows with `end` null or after `start` → the latest recorded per keys and start
  (`RANK`, only with `recorded_at`) → `LEAD(start)` per keys ordered by start → the change rows, in `union` with the
  stop rows (end not null and the next start null or different from the end) → a plain stage.
- **Day level, shared by the other two:** visible rows → `RANK` per keys and day by seq descending, keeping rank 1,
  with the carried fields kept → `LAG(stopped)` per keys ordered by date, dropping a stop whose previous row is
  missing or a stop.
- **`changes_to_days`:** the day-level stages, projected without carried fields.
- **`changes_to_intervals`:** over the day-level rows, a flag on each row that is a stop or whose levels differ
  null-safely from the previous row's, or whose previous row is a stop or missing → the flagged rows only (each is
  an interval's opening row or a stop) → `LEAD(date)` per keys over them as `valid_to` → the non-stop rows.

## Probe results (SLayer 2.7, embedded local mode, the fixture in DuckDB)

- A query-backed dataset whose stage filters on `'{as_of}'` and declares `query_variables: {as_of: 9999-12-31}`
  returned 4 `fx` rows without `as_of` and 3 with `as_of` 2026-06-01.
- A second query-backed dataset over that one, which never mentions `as_of`, returned the same 4 and 3 rows: the
  variable of a read reaches a nested dataset.
- The same holds over a dataset whose SQL `source` carries the `{? ... ?}` block.
- From DEV-2930: a query list with `union` stages, windows as stage dimensions and stages over stages works.

## Decisions

1. **Where a transform lives.** Options: entries in the mapping file; a separate command with its own file; both.
   Taken: entries in the mapping file, written by `scaffold`, with a machine always given. (user)
2. **What a transform reads.** Options: datasets only; datasets and relations, each transform written as query
   stages and again as SQL. Taken: datasets only, so each transform exists once; a table becomes a dataset by
   ingesting it. (user, approved simplification)
3. **Carried columns in change log → intervals.** Options: levels only; carried fields taken from the opening row;
   carried fields with an aggregate each. Taken: opening-row values. (user)
4. **Day level and a stop that closes nothing.** Options: the literal last row per key and day; drop a stop whose
   key was not present before the day. Taken: drop it when the entry names a stopped field, because the reader
   refuses a stop of an absent line. (user, approved extension)
5. **`recorded_at`** is filtered inside the transform before anything is derived, and not exposed: an output row
   comes from several source rows, and filtering after the reshape gives wrong intervals. (default; probe)
6. **Dedupe on `recorded_at`.** Interval rows keep the latest per keys and start, as dated lookup rows do. Change
   rows are not deduped, as contract change logs are not. (default)
7. **Ties pass through** (`RANK`, not a row number), for the reader or the data check to refuse. (default)
8. **A `stops` switch on `intervals_to_changes`.** An account log has no stop, and a name mapping cannot filter the
   stop rows out. (default)
9. **A stop on a gap.** "None follows" is read as "none starts on the end date": the line does not exist during a
   gap. (default)
10. **Exclusive ends, `seq` 0 and fixed generated names,** matching the contract's `valid_to` and the snapshot
    input. (default)
11. **Overlapping intervals of one key are a documented precondition,** not detected. (default)
12. **Round-trip equality** is against the day-level rows without those that repeat the previous levels, ignoring
    `seq` and the levels of stop rows: merging removes the former, the constant `seq` replaces the latter, and a stop
    row carries the ended interval's levels whatever the source's stop row held. (default)
13. **No new command;** `read_dataset` is Python only. (default)
14. **A new capability `source-transforms`;** the reader and the scaffold changes go to `slayer-source`. (default)
15. **Carried fields survive the day-level stages** and are projected away only in `changes_to_days`' output.
    (codex)
16. **An interval whose end is on or before its start does not exist,** and is dropped before stops are derived;
    otherwise it would suppress its own stop. (codex)
17. **Every transform ends in a plain stage,** so its fields can be read from its definition; `read_dataset` without
    fields refuses a dataset whose last stage is not a plain query, naming it and asking for fields. (codex)
18. **Tie tests** cover the day-level stage inside `changes_to_intervals` and a refused read through the contract.
    (codex)
19. **An entry with no key is refused; an empty source is tested** for each transform. A keyless change log or
    interval set has no meaning here. (codex, folded in part)

## Risks / Trade-offs

- **[Overlapping intervals give a wrong change log silently]** → the skill states the precondition; a dataset
  cannot refuse rows.
- **[`read_dataset` cannot list the fields of a hand-written dataset ending in a union]** → it says so and takes
  the fields explicitly.
- **[The stage lists are the complex part]** → each transform is compared with rows computed in Python on the
  fixture, plus the round trip and a ledger read through a chain.
- **[A later SLayer release changes how variables reach nested datasets]** → the `as_of` scenarios on transforms
  and on a contract dataset over one fail.

## Migration Plan

Additive. Existing mappings have no `transforms` and scaffold as before.
