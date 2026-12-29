# metric-trees

Generate metric trees from a per-entity state machine.

Declare the entity, its states and transitions, a value formula and who controls each term. From an entity × period
snapshot this produces a ledger of signed changes per entity, period and cause. Metric trees are pivots of that
ledger, and baselines attach to the nodes by role.

Status: early. The design is in [docs/design.md](docs/design.md). The code so far is the Pydantic models, which are
the golden source for both representations: the machine and its ledger (`metric_trees.models`) and the metric tree
(`metric_trees.tree`). [docs/conventions.md](docs/conventions.md) records which existing formats their vocabulary is
taken from.

## Development

```bash
uv sync
uv run pytest
uv run ruff check src tests
```

## License

MIT, see [LICENSE](LICENSE).
