## Why

The exchange rate is a term of the value formula today (`… / fx_rate`, a dated lookup keyed by the account's
currency), so every line value is a reporting-currency amount from the start. A source books values in the account's
own currency, so the ledger compares a local booked value with a reporting-currency formula and books the currency
difference as `residual`. The rate belongs to translating a ledger into one currency, not to attributing its changes.

The reader also carries more than any stage needs: every read returns every attribute and the period-start states,
and the ledger keeps the whole step log so that a later cut can look attributes up in it. Rows that are in no
database go through a temporary store. Each stage should instead ask the store for what it needs, through SLayer,
when it needs it.

## What Changes

- The machine names the account attribute that holds each account's currency code. Formula, booked value,
  attribution and residual are all in that currency.
- A fixed-shape `fx_rates` dataset (`currency`, `valid_from`, `rate`, optional `recorded_at`) is part of the store
  contract when the machine names a currency. No machine declares it.
- New `translate_ledger(ledger=, storage=)`: queries each account's currency and the visible rates as of the ledger's
  date, divides every entry by the rate on its date, and books one `fx_changes` entry per account, line and period so
  that every account and period closes in the reporting currency.
- `fx_changes` is a reserved cause, role exogenous, with its own cause kind.
- `read_steps` takes an optional `through` date that extends the periods; a `through` before the last change is
  refused.
- **BREAKING** Dataset names are fixed by the contract: the `accounts=`, `lines=` and `tables=` overrides are
  removed from `read_steps`, `check_store` and `data_check`.
- **BREAKING** The ledger no longer carries the step log. It holds its results, the machine, the as-of date and
  whether it is translated. A tree cut by an attribute queries that attribute from the store, and needs `storage=`.
- **BREAKING** Period-start states are derived from the account changes in memory; the period-states query,
  `PeriodState` and `StepLog.states` are removed.
- **BREAKING** `read_rows`, `read_snapshot`, `AccountSnapshot`, `LineSnapshot` and the temporary store behind them
  are removed. Rows are loaded into a database first, as any other source.
- New transform `snapshots_to_changes`: period snapshots as a query-backed change log, with stop rows for lines
  missing from their account's next snapshot.
- **BREAKING** SLayer becomes a required dependency; the `slayer` extra and its import guard are removed.
- The CLI's `read` takes `--through`.
- The SaaS fixture moves `fx_rate` out of its formula and declares `currency`; its ground truth books `fx_changes`
  at period ends, and its goldens keep every amount.

## Capabilities

### New Capabilities
- `ledger-translation`: translating a local-currency ledger into the reporting currency, with per-period
  revaluation under `fx_changes`.

### Modified Capabilities
- `state-machine`: a currency attribute; `fx_changes` and `fx_rates` join the reserved names.
- `event-log`: the rows input and the period-snapshot input are removed.
- `slayer-source`: fixed contract names, the `fx_rates` dataset, `through`, required dependency, no period-states
  query, dataset reader scenarios on `fx_rates`.
- `ledger`: booked values in the account's currency, `through`, period-start states derived in memory, what a
  ledger carries; scenarios that used the rate as a lookup move to a generic dated table.
- `metric-tree-generation`: cuts query the store; drivers-tree scenarios on a translated ledger.
- `source-transforms`: the snapshots-to-change-log transform.
- `cause-grouping`: a scenario that relied on the rate's table step.
- `ledger-comparison`: the fixture's ground truth is compared with its translated ledger.

## Impact

- Code: `models.py`, `steps.py`, `ledger.py`, `trees.py`, a new `translate.py`, `source/contract.py`,
  `source/queries.py`, `source/reader.py`, `source/checks.py`, `source/scaffold.py`, `source/transforms.py`,
  `source/cli.py`, `source/__init__.py`, `__init__.py`; `source/rows.py` is deleted.
- Packaging: `motley-slayer` moves from the extra into the dependencies.
- Fixture: `examples/saas/machine.json`, `mapping.json`, `fx.csv` → `fx_rates.csv`, the store, `truth.csv`,
  `saas_tree.py`, goldens.
- Docs: `docs/design.md`, `docs/conventions.md`, `README.md`, `skills/map-source/SKILL.md`.
- Tests: the builders move from the rows input to stores loaded into DuckDB; new translation, snapshot and cut tests.
- Unblocks running the ledger on the mock data through SLayer.
