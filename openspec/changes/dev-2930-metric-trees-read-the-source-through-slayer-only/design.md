## Context

See proposal.md (Why). Today `events.py` holds interval models and `EventLog`, which filters by `as_of`, validates,
resolves lookups and answers `lookup(table, keys, on)`; `ledger.py` walks each account's intervals by step key and
calls `EventLog.lookup` for every value and every Shapley coalition; `trees.py` reads the intervals for cuts;
`duckdb_loader.py` reads tables laid out like the rows loader's input.

Constraints:
- The repo is public: examples and fixtures are a generic SaaS business.
- Pydantic v2 models, never dataclasses; keyword arguments for functions with more than one parameter.
- A base install needs pydantic only.
- The fixture's ledger, trees and golden outputs must not change.

## Goals / Non-Goals

**Goals:**
- One path from a source to the ledger: every read, including in-memory rows and snapshots, goes through SLayer.
- Dataset definitions hold the mapping and per-source oddities; as much as possible is queries over datasets.
- Python keeps the value expression, sequential and Shapley attribution, migration, residual, periods,
  roll-forwards and transition counts.

**Non-Goals:**
- A comparator keyed by anything but `seq`. DEV-2937 translates its ground truth's sequence numbers through the
  change log's `event_id`.
- The datasets, machine file and ground-truth comparison of other sources (DEV-2937).
- Engines other than DuckDB in tests.
- Rate nodes, and an access-based value measure.

## Module layout

| Module | Needs SLayer | Holds |
|---|---|---|
| `steps.py` | no | `StepLog` and its row models (line steps with levels and looked-up columns, combination rows, period-start states), the refusals of specs `event-log` "Change-log consistency", the attribute value at a period start that cuts need |
| `ledger.py` | no | `compute_ledger(steps)`; `Ledger.steps` replaces `Ledger.log` |
| `source/reader.py` | yes | `read_steps(*, storage, machine, as_of, accounts, lines, tables)` → `StepLog` |
| `source/queries.py` | yes | the query lists, built from the machine |
| `source/checks.py` | yes | conformance check, data check |
| `source/scaffold.py` | yes | `SourceMapping`, `scaffold_datasets` |
| `source/rows.py` | yes | `read_rows`, `read_snapshot` |
| `source/cli.py` | yes | the `metric-trees` command (`argparse`) |
| `skills/map-source/SKILL.md` | — | the mapping skill |

`events.py` and `duckdb_loader.py` are deleted. `AccountSnapshot` and `LineSnapshot` move to `steps.py`.
`metric_trees/source/__init__.py` imports `slayer` at its top inside a `try` and re-raises an `ImportError` naming
`metric-trees[slayer]`, as `duckdb_loader.py` does today.

## The reader's queries

All are SLayer query lists over the contract datasets with `distinct_dimension_values: false`, run with
`variables={"as_of": ...}` when `as_of` is given.

1. **Tie checks.** Per lookup table, a count grouped by keys (and start) having more than one row; per change log,
   a count grouped by its key.
2. **Spine.** Stages:
   - line change keys; the distinct (account, line) pairs; account change keys joined to the pairs; their `union`;
   - each key joined to the line row and the account row in effect at it. "In effect" is a band condition on
     (date, seq) against the row's own key and the next row's key (`LEAD` over the change log, per line or account);
   - `LEAD` of the date over that stage per line, then dated-table starts joined where the table's keys equal the
     line's current keys and the start is after the row's date and on or before the next row's date, as keys with
     seq −1;
   - the `union` of entity and table keys, joined again to the rows in effect and to every lookup table: by key for
     an undated table, through the as-of key at the key's date for a dated one;
   - ordered by account, line, date, seq.
   Python takes "before" as the previous spine row of the same line; the `LAG` over the spine is used inside the
   combination query, to know which keys changed.
3. **Combinations.** Per lookup table, the spine steps where one of the table's keys differs from its `LAG`, joined
   to the table where each key equals the before or the after value (and the as-of condition at the step's date for
   a dated table). A first-of-day table step needs no query: its before and after columns are the previous and the
   current spine rows.
4. **Period-start states.** Account change rows reduced to the last of each day, with the next such row's date as
   end; Python builds the list of period starts from the spine's date range and asks for the row in effect on the
   day before each.

Python computes, per table and step, the expected key tuples (every before/after mix of the changed keys) and
requires exactly one combination row for each.

## Probe results (SLayer 2.7.0, embedded local mode, the fixture as a change log in DuckDB)

- A windowed dataset field (`LAG`, `LEAD` ordered by date, seq) is computed over the dataset's filtered rows.
- `{? (recorded_at IS NULL OR recorded_at <= '{as_of}') ?}` in a `source` query filters before a `LEAD` field
  derives the end. The optional block collapses to `(1=1)` when `as_of` is not passed, so it must be a whole
  condition, never `AND ...` inside the block.
- `QUALIFY RANK() OVER (PARTITION BY keys, valid_from ORDER BY recorded_at DESC NULLS LAST) = 1` in a `source`
  query keeps the latest row and lets exact ties through.
- A joined population with `(p.k = l.k or p.k = l.prev_k)` per key returned four rows for a two-key step and one row
  where the after combination was missing.
- A query list with two `union` stages, band joins on (date, seq), a key join and a dated join returned all 37 line
  steps of the fixture with levels and looked-up columns; a window over a stage works as a query dimension.
- Dated-table keys built by the stage join above gave steps only for the USD account's line, and one fewer with
  `as_of` 2026-06-01.
- A relative DuckDB `database` resolves against the process's working directory. `${NAME}` in a datasource is read
  from the environment at use; an unset variable is an error.
- A YAML store gains `embeddings.db` and `.write.lock` files when written.
- Result keys are dataset- or alias-prefixed (`k.account`); `Decimal` comes back for decimal columns.
- Client methods `create_datasource` and `list_datasets_sync` call a server even in local mode; use
  `storage.save_datasource` / `storage.save_dataset` with `slayer.async_utils.run_sync`. Import the client from
  `slayer.client.slayer_client`.
- A DuckDB connection held open in the process makes SLayer's read-only connection fail, so `read_rows` and the
  example close their writer before reading.

## Decisions

1. **One path through SLayer.** Options: one path, with in-memory rows loaded into a temporary DuckDB; or a
   resolved-steps contract with a second, pure-Python producer. Taken: one path; `EventLog`'s step and lookup logic
   is deleted, so the two cannot drift. (user)
2. **SLayer as an extra.** Options: `metric-trees[slayer]` or a core dependency. Taken: the extra, so SLayer can
   import metric-trees later and plain trees need pydantic only. (user)
3. **Who authors the contract datasets.** Options: generated from a mapping; added by the reader at query time;
   hand-written against a documented contract; a skill that interviews the mapper and generates as much as
   possible, with tooling. Taken: the skill over a scaffold and checks. (user)
4. **The skill lands in this issue**, with the scaffold and checks, not in a follow-up. (user, approved extension)
5. **Rows and snapshot input.** Options: a public entry that hides the temporary database, or a test helper only.
   Taken: public `read_rows` and `read_snapshot`, so nothing that works today is lost. (user)
6. **Comparator key.** Options: no change, or an event id carried through the ledger. Taken: no change; DEV-2937
   translates sequence numbers itself. (user)
7. **Ties.** Options: the scaffold dedupes and the reader refuses remaining ties; or SLayer's as-of join picks one,
   as the issue's decision 3 accepts. Taken: dedupe and refuse, which is stricter than the issue. (user, approved
   extension)
8. **Where before and after are computed.** Options: over a spine the reader builds as a query list; or `LAG`
   fields on the line dataset, as the issue words it. Taken: the spine, stored nowhere, because account changes and
   dated-table dates are steps with no line row. (user)
9. **Split of logic.** Only what is odd about a source goes into dataset definitions; as much as possible is framed
   as queries over datasets. (user)
10. **A dated table's `as_of` condition, derived end and as-of key live in its dataset.** They are SLayer's own
    declaration of a versioned table, and the issue's decision 3 relies on SLayer's as-of join. Change-log datasets
    carry only the `as_of` condition, because their order key is two columns and a range key takes one start.
    (default; follows from 9 and the issue)
11. **Period-start states come from SLayer** by day-level as-of lookup, as the issue says. (default)
12. **The checked-in store's datasource path** is `${METRIC_TREES_SAAS_DB}`, because a relative path resolves
    against the working directory. (default; probe)
13. **`as_of` on change logs.** Hiding a late change leaves the earlier levels in effect; today a stored `valid_to`
    makes the line stop. Follows from having no stored end. (default)
14. **`LookupRow` and the interval models are removed;** lookup rows enter as mappings. (default; follows from 1)
15. **Dated-table steps only for lines holding the changed keys.** Today every line gets a step on every table date
    and books nothing. Same ledger, fewer rows. (default)
16. **One spine row per account, line, date and seq.** All dated-table changes of a day share one first-of-day
    step, and an account change and a line change at one key are one step. (codex)
17. **Combination completeness.** Per table and step, the expected key tuples are every before/after mix of that
    table's changed keys; exactly one row each, and a missing or repeated one is refused. (codex)
18. **A key change on a dated table** takes its combinations from the combination query as of the step's date; only
    a pure first-of-day table step reads the previous and current spine rows. (codex)
19. **What cuts read.** `StepLog` gives an account's or line's attribute value at a period start, or its first
    value in the period. (codex)
20. **Snapshot conversion** as today: tables as row mappings; a line absent from the next period while its account
    has a row there stops on that period's first day; nothing stops after the account's last period. (codex)
21. **A repeated step after the reader's joins is refused.** Stop rows need no check; their levels are ignored.
    (codex)
22. **Tests added** for several dated tables on one day, a dated table whose key changes, an account and a line
    change at one key, a null lookup key, missing and repeated combinations, and repeated rows from joins. (codex)
23. **Null lookup keys need no null-safe join.** rejected (codex): a lookup row cannot hold a null key today, so a
    null key attribute never resolves and is refused; plain equality keeps that, and a test pins it.
24. **Exact pin `motley-slayer==2.7.0`.** rejected (codex): an exact pin in a library's extra blocks any install
    beside another SLayer version, including SLayer importing metric-trees. The fixture read through the checked-in
    store against the golden ledger is the compatibility test, and `uv.lock` pins the tested version.

## Risks / Trade-offs

- **[The test suite gets slower]** every test read creates a temporary DuckDB file and store and runs several
  queries → fixture ledgers are session-scoped in `tests/builders.py`; small cases stay small.
- **[The spine query list is the most complex piece]** → the fixture's golden ledger, the ground-truth comparison
  and the focused step tests pin it end to end.
- **[A hand-edited dataset can filter after deriving an end]** → the conformance check verifies the `as_of`
  condition is in the source and the end is a derived field; the "End derived after the as-of filter" scenario runs
  on the scaffolded store.
- **[A later SLayer release changes a query's result]** → the fixture tests fail; the extra is capped below 3.
- **[Input errors surface from a read, not from model construction]** → every refusal names the account, line and
  date.

## Migration Plan

No deployed users. Callers replace `EventLog.from_rows(...)` with `read_rows(...)` on change-log rows,
`EventLog.from_snapshot(...)` with `read_snapshot(...)`, and `read_duckdb(...)` with `read_steps(...)` on a store.
