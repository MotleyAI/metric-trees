# CLAUDE.md

Generates metric trees from a per-entity state machine. Design: `docs/design.md`.

- Public repo: no customer names, figures or schemas. Examples use a generic SaaS business.
- `uv run` for everything: `uv run pytest` (`uv run pytest -n 0` to debug one test), `uv run ruff check src tests examples`,
  `uv run ruff format src tests examples`.
- `uv run lefthook install` once per clone, for the commit hook that lints and formats staged Python files.
- Pydantic v2 models, never dataclasses. Keyword arguments for functions with more than one parameter.
- Every change to `src/` gets tests in `tests/`.
