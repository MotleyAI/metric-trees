# metric-trees

Generate metric trees from a per-entity state machine.

Declare the entity, its states and transitions, a value formula and who controls each term. From a dated event log
(or an entity × period snapshot) this produces a ledger of signed changes per entity, line, period and cause. Metric
trees are pivots of that ledger, and baselines attach to their leaves by role.

Status: early. The design is in [docs/design.md](docs/design.md), and [docs/conventions.md](docs/conventions.md)
records which existing formats the vocabulary is taken from. The path from input to display works end to end:

| Step | Module |
|---|---|
| Machine schema, ledger rows | `metric_trees.models`, `metric_trees.expression` |
| Event log: intervals, lookup tables, snapshots, CSV-style rows | `metric_trees.events`; DuckDB with the `duckdb` extra |
| Ledger, roll-forwards, counts | `metric_trees.ledger` |
| Movements and drivers trees, per-attribute cuts | `metric_trees.movements`, `metric_trees.trees` |
| Baselines (previous period, previous year) and evaluation | `metric_trees.baselines`, `metric_trees.evaluate` |
| Plain-text display | `metric_trees.display` |
| Comparison with an external ground truth | `metric_trees.compare` |

## Example

`examples/saas/` holds a small generic SaaS fixture: six accounts, a price list, FX rates and a hand-computed ground
truth. Run it end to end:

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

## Development

```bash
uv sync
uv run pytest
uv run ruff check src tests examples
```

## License

MIT, see [LICENSE](LICENSE).
