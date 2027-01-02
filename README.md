# metric-trees

Generate metric trees from a per-entity state machine.

Declare the entity, its states and transitions, a value formula and who controls each term. From a change log read
through SLayer (or entity × period snapshots) this produces a ledger of signed changes per entity, line, period and
cause, in each entity's own currency, and translates it into one reporting currency. Metric trees are pivots of that
ledger, and baselines attach to their leaves by role.

Status: early. The design is in [docs/design.md](docs/design.md), and [docs/conventions.md](docs/conventions.md)
records which existing formats the vocabulary is taken from. The path from input to display works end to end:

| Step | Module |
|---|---|
| Machine schema, ledger rows | `metric_trees.models`, `metric_trees.expression` |
| Steps read from a change log, the ledger's input | `metric_trees.steps` |
| Reading a source through SLayer: contract datasets, scaffold, checks, transforms | `metric_trees.source` |
| Ledger, roll-forwards, counts | `metric_trees.ledger` |
| Translation into the reporting currency | `metric_trees.translate` |
| Movements and drivers trees, per-attribute cuts | `metric_trees.movements`, `metric_trees.trees` |
| Period facts: DuckDB tables with a SLayer store | `metric_trees.facts` |
| The exact split of customer-driven items into typed factors | `metric_trees.items`, `metric_trees.factors`, `metric_trees.factor_tree` |
| Baselines (previous period, previous year) and evaluation | `metric_trees.baselines`, `metric_trees.evaluate` |
| Plain-text display | `metric_trees.display` |
| Comparison with an external ground truth | `metric_trees.compare` |

## Example

`examples/saas/` holds a small generic SaaS fixture as a change log: seven accounts, a price list, exchange rates and a
hand-computed ground truth, with a mapping file and the SLayer store scaffolded from it. The example loads the CSV
files into a temporary DuckDB file, reads them through that store and translates the ledger into the reporting
currency:

```bash
uv run python examples/saas_tree.py
```

```text
Movements (account_net), 2026-06 against the previous period
metric           actual  baseline  contribution  scenario  flags
net_change       137.00    -14.00       +151.00  PP
├─ new             0.00     40.00        -40.00  PP
├─ expansion       0.00      0.00         +0.00  PP
├─ contraction   -36.00    -26.00        -10.00  PP
├─ churn           0.00    -28.00        +28.00  PP
└─ reactivation  173.00      0.00       +173.00  PP
```

The drivers tree that follows splits the same change by role and cause; leaves whose role defaults to a plan or a
model baseline are flagged until such a provider is registered.

### Translating into the reporting currency

The machine names the account attribute holding each account's currency (`"currency": "currency"`), and the formula
stays in that currency. `translate_ledger` reads the accounts' currencies and the `fx_rates` dataset (`currency`,
`valid_from`, `rate`, optionally `recorded_at`) from the store, as of the ledger's date:

```python
local = compute_ledger(read_steps(storage=store, machine=machine))
ledger = translate_ledger(ledger=local, storage=store)
```

Each entry is divided by the rate on its date, and the rest of the change in each line's translated value is booked
per period to `fx_changes`, an exogenous cause dated the period's last day. The entries of a ledger read at period
grain are divided by the period's opening rate instead. An account in the reporting currency needs a rate of 1.
Translate before grouping.

### Grouping causes

A source often changes several inputs in one business action: a custom price sets a base price and a seat price, and
the ledger books two causes. A `CauseGrouping` reads several causes as one, and `group_causes` applies it:

```python
grouping = CauseGrouping.model_validate(json.loads(Path("examples/saas/grouping.json").read_text()))
grouped = group_causes(ledger=ledger, grouping=grouping)
drivers = drivers_tree(ledger=grouped)  # one leaf per group: pricing, lost, regained
by_region = drivers_tree(ledger=grouped, cut="region", storage=store)  # a cut reads its attribute from the store
```

The result is a ledger like any other, so `compare_ledger`, both trees and `render` take it as it is. Grouping sums
the parts after attribution: entries of one group at one account, line and step become one entry, and no total
changes. A cause in no group keeps its name. A group takes the role its members share, or the one it declares when
they differ. Counts stay per transition and line change. The example's third block is the grouped drivers tree.

### Splitting items into factors

Each customer-driven item of a period ledger splits exactly into typed factors: population, incidence, selection,
choice, quantity and price, multiplying back to its amount. The machine declares who can act and what is counted
(`examples/saas/machine_declared.json` is the fixture's machine with such declarations). `write_facts` writes the
ledger and the period-start state of every account and line to a DuckDB file with a SLayer store, and `split`
queries it:

```python
machine = StateMachine.model_validate(json.loads(Path("examples/saas/machine_declared.json").read_text()))
period = compute_ledger(read_steps(storage=store, machine=machine, period_steps=True))
ledger = translate_ledger(ledger=period, storage=store)
facts = write_facts(ledger=ledger, storage=store, target="facts")
result = split(facts=facts)  # split(facts=facts, by=["region"]) groups the cells; "size" is a grouping field
drivers = drivers_tree(ledger=ledger, split=result)  # each item's cause is the product of its factors
```

`align_ledgers(event=..., period=...)` says how far the period read's causes differ from the event read's. The
example's fourth to ninth blocks show the alignment, one month's cells, the strata of a condition on the account's
lines, the trial cohorts shared by three transitions, a split by account size and the drivers tree with factors;
[docs/factors.md](docs/factors.md) describes the factor types, the shapes, the declarations and the facts.

## Reading a source

Map the source's tables to the contract datasets with the `skills/map-source` skill, or by hand:

```bash
metric-trees scaffold --machine machine.json --mapping mapping.json --store store
metric-trees levels --machine machine.json --store store  # a store written earlier, or after the machine changed
metric-trees check --machine machine.json --store store --data
metric-trees read --machine machine.json --store store --through 2026-12-31
metric-trees read --machine machine.json --store store --period-steps
```

`read_steps(storage=..., machine=..., as_of=None, through=None, transition_paths=False, period_steps=False)` returns
the `StepLog` that `compute_ledger` takes; `through` runs the periods at least to the one holding that date, and an
earlier date changes nothing. `transition_paths`
(`--transition-paths`) is for sources such as period snapshots that can skip states: a state change no transition
declares is booked along the shortest path of declared transitions, where the plain read refuses it.
`period_steps` (`--period-steps`) reads one step per account, line and period, dated the period's last day with the
levels in effect at its end; changes within a period net, and the states passed through inside it are kept.
The scaffold also writes `levels`, the dataset of both levels in effect at each change point of a line, with one
stored relationship per lookup table; the reader reads levels and lookups through it. `metric-trees levels` (or
`scaffold_levels`) writes it into an existing store from the machine alone. The
contract dataset names are fixed, so a second machine
over the same database gets a store of its own. Rows that are in no database are loaded into one first (for CSV
files, DuckDB's `read_csv`), as the example does. The fixture's store reads its DuckDB file from
`${METRIC_TREES_SAAS_DB}`, which SLayer 2.7 resolves on every read of the store, `check` included.

`align_ledgers(event=..., period=...)` compares the ledgers of an event read and a period read of one store: it
refuses them when an account's opening, closing or total change differs in any period, and returns the per-cause
differences per period that netting and merged changes make:

```python
event = compute_ledger(read_steps(storage=store, machine=machine))
period = compute_ledger(read_steps(storage=store, machine=machine, period_steps=True))
for d in align_ledgers(event=event, period=period).differences:
    print(d.period, d.cause, d.amount)
```

`read_dataset(storage=..., dataset=..., as_of=None, fields=None)` returns the rows of any dataset in the store, keyed
by field name, with no machine involved; `open_store` and `Runner` run other queries the same way.

### Reshaping a source

A source that holds state intervals, period snapshots or several changes per day is reshaped by a transform: an
entry in the mapping's `transforms` list, which `scaffold` writes as a query-backed dataset before the contract
datasets. Nothing is materialised, and a contract dataset or a later transform can read a transform's output by name.

| Kind | Reads | Gives |
|---|---|---|
| `intervals_to_changes` | intervals with a start and an exclusive end | a change row per start, and a stop row where an interval ends and none starts |
| `changes_to_days` | a change log | the last row per key and day |
| `changes_to_intervals` | a change log | intervals, merged while the levels stay equal, with a range key |
| `snapshots_to_changes` | snapshots, optionally `within` a parent's snapshots | a change row per snapshot row and, within a parent, a stop row on the parent's next snapshot date when the row's keys have none then |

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
