## 1. Prerequisites

- [x] 1.1 Point `tool.uv.sources` for `motley-slayer` at the branch
      `egor/dev-2831-a-conditioned-relationship-into-a-query-backed`, `uv lock`, and run the local test scope to see
      it pass before anything else changes.
- [x] 1.2 Profile the read and scaffold paths as they are (the fixture read at both grains, `scaffold_datasets` of
      the fixture), for comparison in 5.3.
- [x] 1.3 Probe the `as_of` cut-off through `levels` over a dataset-backed `line_changes` (a mapping naming a
      dataset, whose contract dataset declares the `as_of` default): a late-recorded row is hidden with a cut-off and
      shown without one, and `levels` needs no `query_variables` of its own. If it does need them, stop and raise it.

## 2. Tests (failing first)

- [x] 2.1 `levels` rows: both levels at each change point; an account change before the line's first row; an account
      change after a stop, then a reactivation; a line row and an account row sharing a date and seq; several rows on
      one date; `booked_value` present and absent; a row recorded after the as-of date, for relation-backed and
      dataset-backed change logs.
- [x] 2.2 The stored definition: the range key; each table shape's relationship (name, target, key pairs, left join,
      condition or none); no relationship for a machine without tables; typed fields for every column.
- [x] 2.3 Writing: `scaffold_datasets` names `levels` last and the store conforms; the `levels` command on a store
      without `levels`, after a machine gains a table, after `booked_value` is added, and with the database file
      absent; the command replaces an existing `levels`; the fixture's scaffolded `levels` equals the checked-in one.
- [x] 2.4 Conformance: each refusal of the "Store conformance" requirement's `levels` scenarios; the swapped-operand
      condition and a dataset outside the contract conform.
- [x] 2.5 A table named `levels` is refused at machine load.
- [x] 2.6 Reader structure, in `tests/test_queries.py`: replace the tests pinning `lsp` / `asp`, `step_levels` /
      `period_levels` and the query-scoped lookup edges with ones pinning one relationship per step query (from the
      step keys to `levels`), lookup columns read through `levels`' stored relationships, no stage over
      `line_changes` or `account_changes`, and the joins that stay explicit. Keep the column-name pins.
- [x] 2.7 `tests/test_scaffold.py`: the assertions on the exact set of written datasets and of store files gain
      `levels`.
- [x] 2.8 Reader behaviour: a stop, a later account change and a reactivation at both grains; a dated-table step
      with seq -1 between change points; a machine without account attributes; a machine without lookup tables.
      Check that `tests/test_table_shapes.py`, `tests/test_period_read.py` and `tests/test_period_steps.py` already
      cover the stop filter, `prev_stopped` and the dated keys, and add what is missing.
- [x] 2.9 `data_check` on a clean store with a keyless dated and a keyless undated table reports nothing. It fails
      until DEV-2996 is on the pinned SLayer.
- [x] 2.10 The `levels` command line: exit code and printed name.

## 3. Implementation

- [x] 3.1 The `levels` definition from a machine: the stages (today's `lsp`, `asp`, `pairs`, `line_keys`,
      `account_keys`, `entity_keys`, then both rows in effect, the `line_changed` flag and the successor's key over
      the combined points), the range key and the per-table relationships, with the band built by the one shared
      builder.
- [x] 3.2 `scaffold_levels`, saving through `SlayerClient.create_dataset` and replacing an existing dataset;
      `scaffold_datasets` calls it last. It carries no `meta.metric_trees`.
- [x] 3.3 The `levels` command in `cli.py`; export `scaffold_levels` from `metric_trees.source`.
- [x] 3.4 `check_store`: the `levels` field contract with types, the range key and the relationships.
      `data_check` validates `levels` with the contract datasets.
- [x] 3.5 `levels` refused as a table name in `models.py`, beside `fx_rates`.
- [x] 3.6 The reader: entity step keys from `levels`, table steps over `levels` spans, the hop `at` at both grains,
      levels and lookups through the stored relationships with explicit aliases, `prev_stopped` before the period
      filter; remove the span stages, `_in_effect` and `_lookup`.
- [x] 3.7 Refuse attributes and terms named like a change dataset's or `levels`' own field in `models.py`, with a test
      per name kind in `tests/test_state_machine.py`.

## 4. Example, docs, skill

- [x] 4.1 Regenerate `examples/saas/store` with the scaffold so it holds `levels.dataset.yaml`.
- [x] 4.2 `docs/design.md` (the contract description) and `README.md` (the source section): `levels`, its
      relationships and the `levels` command.
- [x] 4.3 `skills/map-source/SKILL.md`: the scaffold writes `levels`; run `levels` on a store written earlier or
      after the machine changes. Merge with DEV-2993's and DEV-2973's edits of the file if they have landed.

## 5. Gates

- [ ] 5.1 Merge `origin/main` (DEV-2993 and DEV-2973 merge before this change): `scaffold_datasets` keeps
      DEV-2993's `meta.metric_trees` carry and still writes `levels` last; DEV-2993's scaffold tests that iterate the
      contract datasets expect no `meta` on `levels`; a store built by DEV-2973's `examples/simulate.py` conforms.
- [ ] 5.2 While DEV-2996 is in review, point `tool.uv.sources` at its branch (it contains DEV-2831 via `main`);
      once it is on SLayer `main`, point back at `main`, `uv lock`, and see 2.9 pass. The PR does not merge before this.
- [x] 5.3 Profile the read and scaffold paths again and compare with 1.2; report the figures in the PR.
- [ ] 5.4 Lint, format, type check and the local test scope pass; `openspec validate --strict` passes.
