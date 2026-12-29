# metric-trees

Generate metric trees from a per-entity state machine.

Declare the entity, its states and transitions, a value formula and who controls each term. From an entity × period
snapshot this produces a ledger of signed changes per entity, period and cause. Metric trees are pivots of that
ledger, and baselines attach to the nodes by role.

Status: early. The design is in [docs/design.md](docs/design.md); the code so far is the Pydantic model of the
machine and the ledger row.

## Development

```bash
uv sync
uv run pytest
uv run ruff check src tests
```

## License

MIT, see [LICENSE](LICENSE).
