## 1. Fixture and test helpers (pr-tests)

- [ ] 1.1 Fixture: take the `fx_rate` term and the `fx` table out of `examples/saas/machine.json`, add `"currency": "currency"`; rename `fx.csv` to `fx_rates.csv`; map `fx_rates` in `mapping.json`; change the two `fx` rows of `truth.csv` to `fx_changes` on 2026-03-31 (+20, expansion) and 2026-05-31 (−26, contraction). Do not regenerate the store or goldens yet (2.9). Verify: `machine.json` loads as a `StateMachine` once 2.1 lands.
- [ ] 1.2 `tests/stores.py` / `tests/builders.py`: replace the rows input with a test-only helper that loads rows into a fresh DuckDB file and scaffolds a store over it (design 28); keep the builders' signatures where possible; `saas_steps` / `saas_ledger` read the fixture through the checked-in store; add `saas_translated()`. Verify: the helper is used by no `src/` code.

## 2. Failing tests (pr-tests)

- [ ] 2.1 `tests/test_state_machine.py`: currency attribute (named, undeclared, line-level, none); `fx_changes` reserved; a table named `fx_rates` refused.
- [ ] 2.2 `tests/test_translate.py` (new): every scenario of `specs/ledger-translation`, including design 21's per-line rebuild cases (migration, stop and re-add, suspend and reactivate, booked values on those steps, a line with no entries) asserting per-line translated openings equal the previous closings; design 22's consumer test (drivers tree, `event` / `term` / `account_net`, grouping with a transition and a non-transition co-member); the `fx_rates` tie refusal.
- [ ] 2.3 `tests/test_ledger.py`: the modified `ledger` scenarios — period-start states derived (the three scenarios), ledger contents, `through` (later date, inside the last period, before the last step), booked value in a foreign currency, no currency cause, the dated-table scenarios on a generic table keyed by `region`. Remove the FX-as-lookup cases that rely on the fixture's `fx` table and rebuild them on a generic dated table.
- [ ] 2.4 `tests/test_source.py`, `tests/test_read_dataset.py`, `tests/test_scaffold.py`, `tests/test_cli.py`: fixed names (`Renamed datasets` refusal), `fx_rates` conformance and missing-dataset scenarios, no rates on steps and no step from a rate change, `Tied rates`, `Latest recorded rate`, scaffolded `fx_rates` equal to the checked-in one, dataset reader scenarios on `fx_rates`, `read --through`. Remove tests of the period-states query and of the name overrides.
- [ ] 2.5 `tests/test_transforms.py` (and `tests/shapes.py` for the Python reference): every scenario of the `Snapshots to change log` requirement, including `Fixture through snapshots`; port today's `read_snapshot` tests in `tests/test_steps.py` to the transform where they still apply and remove the rest.
- [ ] 2.6 `tests/test_trees.py`: cut through the store (equal to today's segments), cut without a store refused, cut as of the ledger's date, cut of a translated ledger, drivers tree of the local ledger with no `exogenous` node, drivers tree of the translated ledger.
- [ ] 2.7 `tests/test_grouping.py`, `tests/test_compare.py`: `A table step and an entity step at one key` on a generic dated table; `Fixture agrees` against the translated ledger.
- [ ] 2.8 `tests/test_extra.py`: replace the base-install and missing-extra tests with `Reader imports`.
- [ ] 2.9 Verify: the new and changed tests collect and fail only for the missing implementation; commit at the reset point.

## 3. Implementation (pr-implement)

- [ ] 3.1 `pyproject.toml`: `motley-slayer` into `dependencies`, remove the `slayer` extra; `source/__init__.py` drops the import guard. Verify: `uv sync` and `tests/test_extra.py`.
- [ ] 3.2 `models.py`: `StateMachine.currency` with its checks; `fx_changes` reserved; `fx_rates` refused as a table name; `CauseKind.FX`. Verify: `tests/test_state_machine.py`.
- [ ] 3.3 `source/contract.py`, `checks.py`, `scaffold.py`, `run.py`: fixed names; the `fx_rates` contract (latest recorded row per currency and start, no end, no range key); its conformance, ties and nulls. Verify: `tests/test_scaffold.py`, the conformance tests in `tests/test_source.py`.
- [ ] 3.4 `source/queries.py`, `reader.py`, `steps.py`: drop the day-ends query, `PeriodState`, `StepLog.states` and the name overrides; `through` on `read_steps` and `StepLog`. Verify: `tests/test_source.py`, `tests/test_steps.py`.
- [ ] 3.5 `ledger.py`: period-start states from the account changes; periods to `through`; `Ledger` gains `machine`, `as_of`, `translated` and loses `steps`. Verify: `tests/test_ledger.py`.
- [ ] 3.6 `translate.py` (new): `translate_ledger` per `specs/ledger-translation` and design 4, 12, 13, 26, 27, 29. Verify: `tests/test_translate.py`.
- [ ] 3.7 `trees.py`: cuts query the store for their attribute; `storage=` argument. Verify: `tests/test_trees.py`, `tests/test_baselines.py`, `tests/test_display.py`.
- [ ] 3.8 `source/transforms.py`: `SnapshotsToChanges` and `snapshots_to_changes`; `within` validation in `check_entry` and the scaffold. Delete `source/rows.py`. Verify: `tests/test_transforms.py`.
- [ ] 3.9 `source/cli.py`: `read --through`, summary from the `StepLog` it read. Exports in `metric_trees/__init__.py` and `source/__init__.py` per design 20. Verify: `tests/test_cli.py`.
- [ ] 3.10 Re-scaffold `examples/saas/store` from the fixture's mapping; `examples/saas_tree.py` loads `fx_rates.csv` and translates before building trees. Regenerate the goldens and review the diff: only `fx` → `fx_changes` and the removed `currency` leaf may change; any changed amount is a defect. Verify: `tests/test_example.py`, `tests/test_display.py`.
- [ ] 3.11 Docs: `docs/design.md` (formula without FX, translation after the ledger, per-period revaluation, stages that query what they need, no rows input), `docs/conventions.md`, `README.md` (install without the extra, `translate_ledger`, `through`, cuts with `storage`), `skills/map-source/SKILL.md` (`fx_rates`, rate of 1, divided, `snapshots_to_changes`). Verify: `tests/test_cli.py` skill tests.
- [ ] 3.12 `uv run ruff check src tests examples`, `uv run ruff format`, the type check, and the local test scope pass.
