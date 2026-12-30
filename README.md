# metric-trees

Generate metric trees from a per-entity state machine.

Declare the entity, its states and transitions, a value formula and who controls each term. From a change log read
through SLayer (or an entity × period snapshot) this produces a ledger of signed changes per entity, line, period and cause. Metric
trees are pivots of that ledger, and baselines attach to their leaves by role.

Status: early. The design is in [docs/design.md](docs/design.md), and [docs/conventions.md](docs/conventions.md)
records which existing formats the vocabulary is taken from. The path from input to display works end to end:

| Step | Module |
|---|---|
| Machine schema, ledger rows | `metric_trees.models`, `metric_trees.expression` |
| Steps read from a change log, the ledger's input | `metric_trees.steps` |
| Reading a source through SLayer: contract datasets, scaffold, checks, CSV-style rows and snapshots | `metric_trees.source`, with the `slayer` extra |
| Ledger, roll-forwards, counts | `metric_trees.ledger` |
| Movements and drivers trees, per-attribute cuts | `metric_trees.movements`, `metric_trees.trees` |
| Baselines (previous period, previous year) and evaluation | `metric_trees.baselines`, `metric_trees.evaluate` |
| Plain-text display | `metric_trees.display` |
| Comparison with an external ground truth | `metric_trees.compare` |

## Example

`examples/saas/` holds a small generic SaaS fixture as a change log: six accounts, a price list, FX rates and a
hand-computed ground truth, with a mapping file and the SLayer store scaffolded from it. The example loads the CSV
files into a temporary DuckDB file and reads them through that store:

```bash
uv run python examples/saas_tree.py
```

```text
Movements (account_net), 2026-06 against the previous period
metric           actual  baseline  contribution  scenario  flags
net_change       137.00    -54.00       +191.00  PP
├─ new             0.00      0.00         +0.00  PP
├─ expansion       0.00      0.00         +0.00  PP
├─ contraction   -36.00    -26.00        -10.00  PP
├─ churn           0.00    -28.00        +28.00  PP
└─ reactivation  173.00      0.00       +173.00  PP
```

The drivers tree that follows splits the same change by role and cause; leaves whose role defaults to a plan or a
model baseline are flagged until such a provider is registered.

### Grouping causes

A source often changes several inputs in one business action: a custom price sets a base price and a seat price, and
the ledger books two causes. A `CauseGrouping` reads several causes as one, and `group_causes` applies it:

```python
grouping = CauseGrouping.model_validate(json.loads(Path("examples/saas/grouping.json").read_text()))
grouped = group_causes(ledger=ledger, grouping=grouping)
drivers = drivers_tree(ledger=grouped)  # one leaf per group: pricing, lost, regained
```

The result is a ledger like any other, so `compare_ledger`, both trees and `render` take it as it is. Grouping sums
the parts after attribution: entries of one group at one account, line and step become one entry, and no total
changes. A cause in no group keeps its name. A group takes the role its members share, or the one it declares when
they differ. Counts stay per transition and line change. The example's third block is the grouped drivers tree.

## Reading a source

Install the extra (`pip install 'metric-trees[slayer]'`), then map the source's tables to the contract datasets with
the `skills/map-source` skill, or by hand:

```bash
metric-trees scaffold --machine machine.json --mapping mapping.json --store store
metric-trees check --machine machine.json --store store --data
metric-trees read --machine machine.json --store store
```

`read_steps(storage=..., machine=...)` returns the `StepLog` that `compute_ledger` takes; `read_rows` and
`read_snapshot` read rows that are in no database. The fixture's store reads its DuckDB file from
`${METRIC_TREES_SAAS_DB}`, which SLayer 2.7 resolves on every read of the store, `check` included.

`read_dataset(storage=..., dataset=..., as_of=None, fields=None)` returns the rows of any dataset in the store, keyed
by field name, with no machine involved; `open_store` and `Runner` run other queries the same way.

### Reshaping a source

A source that holds state intervals, or several changes per day, is reshaped by a transform: an entry in the
mapping's `transforms` list, which `scaffold` writes as a query-backed dataset before the contract datasets. Nothing
is materialised, and a contract dataset or a later transform can read a transform's output by name.

| Kind | Reads | Gives |
|---|---|---|
| `intervals_to_changes` | intervals with a start and an exclusive end | a change row per start, and a stop row where an interval ends and none starts |
| `changes_to_days` | a change log | the last row per key and day |
| `changes_to_intervals` | a change log | intervals, merged while the levels stay equal, with a range key |

```json
{"datasource": "saas",
 "transforms": [
   {"name": "line_log", "kind": "intervals_to_changes", "dataset": "line_intervals",
    "keys": ["account", "line"], "start": "valid_from", "end": "valid_to", "levels": ["seats", "tier"]}
 ],
 "datasets": {"line_changes": {"dataset": "line_log", "columns": {"account": "account", "...": "..."}}}}
```

## Development

```bash
uv sync
uv run pytest
uv run ruff check src tests examples
uv run ruff format --check src tests examples
uv run --with basedpyright==1.40.2 basedpyright
```

`uv run pytest` runs the tests in parallel, one `pytest-xdist` worker per core; `uv run pytest -n 0` runs them in one
process, which a debugger needs. CI runs the same four checks on every pull request and on pushes to `main`.

Run `uv run lefthook install` once per clone: the commit hook then fixes lint findings in the staged Python files,
reformats them and re-stages them, and a finding it cannot fix stops the commit.

## License

MIT, see [LICENSE](LICENSE).
