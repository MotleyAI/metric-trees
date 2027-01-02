## Context

`src/metric_trees/source/queries.py` builds, inside each read, the change logs' spans (`lsp`, `asp`), the step keys,
two in-effect edges from the step keys to the spans, a levels stage and one query-scoped edge per lookup table. The
store declares none of it.

Symptom: the lookup structure is invisible to anyone else querying the store. Structural cause: no stored dataset
holds both levels' attributes, so no stored dataset can carry an edge whose keys mix the levels. The fix is that
dataset, not a second copy of the edges.

Probes on the SLayer DEV-2831 branch (`f82140d33`, which contains DEV-2978), DuckDB, a scaffolded store with a dated
table keyed by an account attribute and two line attributes, a keyless dated table, a keyless undated table and a
keyed undated table:

- A query-backed `levels` dataset saved through `SlayerClient.create_dataset` is stored with a typed field per
  column and the range key `start: [date, seq], end: [next_date, next_seq]`.
- A query-scoped hop from a stage into it, on `account` and `line`, is proven to-one with no declared cardinality:
  at event grain with the pair test, at period grain with `instant >= at.date and (at.next_date is null or instant <
  at.next_date)`. Dimensions across it are read under `distinct_dimension_values: false`.
- `as_of()` in a stored edge of `levels` reads the date after either hop (`as_of()` is `as_of(1)`).
- Through the hop and the stored edges, all four table shapes return the values today's reader returns, at both
  grains.
- The `as_of` variable reaches the change logs through `levels`, with or without `query_variables` on `levels`, for
  relation-backed change logs: a row recorded after the cut-off is absent.
- Reading a stored `as_of()` edge from `levels` without a hop into it is refused (`MissingInstantError`), as it should
  be.
- Saving `levels` and a dry run over it work with the database file deleted; the dry run serves its column types.
- A stored relationship's name is an edge name of the whole query: a query-scoped relationship named like a stored
  one of `levels` is refused (`QueryExtensionError`), so the reader must not reuse `<table>_row`.
- SLayer's `validate_datasets` raises on a stored relationship with a condition and no key pairs (DEV-2996). The
  code is the same on SLayer `main`.

Other open changes: DEV-2993 modifies the `slayer-source` "Scaffold" requirement and adds a `meta.metric_trees` carry
to `scaffold_datasets`; DEV-2973 declares covariate datasets in the source store. Both merge before this change.

## Goals / Non-Goals

**Goals:**

- The lookup relationships are part of the stored semantic model, one per table, for every table shape.
- The reader declares one relationship of its own, the hop into `levels`.
- A store written before this change can be brought up to date without its mapping.

**Non-Goals:**

- Any change to what is read: the step log, combinations and ledgers stay identical at both grains.
- Turning the fanning joins into relationships.
- Changing the `slayer-source` "Scaffold" requirement, which DEV-2993 modifies.
- Materialising `levels`: it is a query over the change logs.

## Decisions

1. **`motley-slayer` from the DEV-2831 branch until it merges** `(user)`: `tool.uv.sources` names
   `egor/dev-2831-a-conditioned-relationship-into-a-query-backed`; then from the DEV-2996 branch while it is in
   review, then from `main`.

2. **DEV-2996 is fixed in SLayer; every table shape gets a stored edge** `(user)`: the user approved filing it.
   Keeping keyless tables on query-scoped edges would define the lookup join twice; skipping SLayer's validation for
   them would lose findings `data_check` reports today.

3. **Old stores are refused, and a `levels` command adds the dataset** `(default)`. `levels` follows from the machine
   and the store's `line_changes` (for `booked_value`) alone, so one function serves the scaffold and the command.
   Re-scaffolding from a mapping cannot serve a hand-written store.

4. **Structural conformance** `(default)`: fields and types, the range key, and per table a relationship by name,
   target, exact key pairs and left join, with a condition reading `as_of()` for a dated table. Not equality with the
   scaffold's definition: a conforming hand-built dataset must not be refused.

5. **Rows continue after a stop** `(default)`: the period read gives a stopped line's step the account's state at
   period end, which may follow the stop. The reader takes as entity steps the rows of a line not stopped and the
   rows where a line change row sits (`line_changed`), so a stop following a stop is still a step and is refused.

6. **Names `levels` and `<table>_row`** `(default)`. The hop is named `at`. `levels` is refused as a table name where
   `fx_rates` is, at machine load.

7. **New requirements instead of modifying "Scaffold"** `(default)`, so DEV-2993's delta and this one do not both
   restate that requirement. The scaffold's writing of `levels` is specified under "Levels command".

8. **`as_of()` reads the date after the pair hop** `(default)`, as DEV-2978 decided; probed.

9. **`levels` declares no `query_variables`** `(default)`: the cut-off passes through without them for relation-backed
   change logs; task 1.3 probes a dataset-backed `line_changes`, whose own dataset declares the default.

10. **Fanning joins stay joined populations** `(default)`: `account_keys` moves into the `levels` definition;
    `table_steps_i` (now over `levels` spans), the key mixes and `currency_rates` stay in the reader. SLayer refuses
    a dimension across a fanning hop when it lists one row per population row.

11. **One band builder** `(default)`: the dated test takes the day expression, `as_of()` for the stored condition and
    the mix's instant for the key mixes, so one spelling serves both.

12. **`levels` is saved through `SlayerClient.create_dataset`** `(default)`, as DEV-2977 decided for query-backed
    datasets, so it carries typed fields; it needs `fields` for its stored conditions to bind.

13. **Successor over the combined change points** `(codex)`: `next_date` / `next_seq` come from the account's and
    line's combined points, so a stop row followed by an account change ends at that change; only the last point is
    open.

14. **Exact key pairs and a left join are checked; the condition's text is not** `(codex)`, in part. An inner edge
    would drop steps with an unresolved lookup instead of refusing them. Comparing condition text was rejected: an
    equivalent spelling is a conforming store.

15. **A full field contract for `levels`** `(codex)`: every field is required and type-checked, `booked_value`
    exactly when `line_changes` exposes it.

16. **The `levels` command replaces the dataset** `(codex)`. It is re-run after the machine's attributes, terms or
    tables change or `booked_value` is added; conformance reports each as a missing field or relationship. Rejected
    from the same finding: re-running after source data changes, since `levels` is a query.

17. **One row per `(account, line, date, seq)`** `(codex)`: a line row and an account row sharing a point give one
    row; tested at both grains.

18. **More edge cases tested** `(codex)`: table steps with seq -1, a machine without lookup tables, one without
    account attributes, an account change before a line's first row, a stop followed by an account change and a
    reactivation.

19. **The cut-off is tested for both source forms** `(codex)`: relation-backed and dataset-backed change logs.

20. **The change datasets' own field names are reserved** `(codex)`: an attribute or term named like a field of
    `account_changes`, `line_changes` or `levels` made SLayer refuse the scaffold or the read with a name collision;
    the machine now refuses it at load.

## Risks / Trade-offs

- [A store that is read today is refused for lacking `levels`] → intended; the refusal names the `levels` command.
- [`motley-slayer` follows an unmerged branch] → `uv.lock` pins the commit; decision 1 records the way back.
- [`data_check` raises for a machine with a keyless table until DEV-2996 is on the pinned SLayer] → its test stays
  failing until then; the PR does not merge before.
- [`levels` goes stale when the machine changes] → conformance reports the missing field or relationship and names
  the command.
- [A hand-built `levels` with a wrong condition conforms] → as a hand-built `valid_to` does today; the reader's
  repeated-step and unresolved-lookup refusals still apply.
- [The read runs the `levels` query inside each step query] → the same stages run inside the reader today; task 5.3
  measures it.

## Migration Plan

Run `metric-trees levels --machine <machine> --store <store>` on every existing store, or scaffold it again. Nothing
to roll back in the data: `levels` is a definition.

## Open Questions

None.
