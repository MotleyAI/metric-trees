"""The SaaS fixture end to end: change log read through SLayer, ledger, translation into the reporting currency,
trees, grouping, baselines and display."""

import datetime as dt
import json
import os
import tempfile
from pathlib import Path

import duckdb

from metric_trees import (
    CauseGrouping,
    PreviousPeriod,
    PreviousYear,
    Scenario,
    StateMachine,
    compute_ledger,
    drivers_tree,
    evaluate,
    group_causes,
    movements_tree,
    render,
    translate_ledger,
)
from metric_trees.source import read_steps

SAAS = Path(__file__).parent / "saas"
JUNE = dt.date(2026, 6, 1)
PROVIDERS = [PreviousPeriod(), PreviousYear()]
TABLES = {
    "account_changes": ("accounts.csv", {"date": "DATE", "seq": "BIGINT", "recorded_at": "DATE"}),
    "line_changes": (
        "lines.csv",
        {"date": "DATE", "seq": "BIGINT", "stopped": "BOOLEAN", "recorded_at": "DATE", "booked_value": "DOUBLE"},
    ),
    "price": ("price.csv", {"base_fee": "DOUBLE", "seat_price": "DOUBLE"}),
    "fx_rates": ("fx_rates.csv", {"valid_from": "DATE", "recorded_at": "DATE", "rate": "DOUBLE"}),
}


def load_csvs(database: Path) -> None:
    """The fixture's CSV files as the DuckDB tables the checked-in store reads."""
    with duckdb.connect(str(database)) as con:
        for table, (name, types) in TABLES.items():
            typed = ", ".join(f"'{c}': '{t}'" for c, t in types.items())
            _ = con.execute(
                f"CREATE TABLE {table} AS SELECT * FROM read_csv('{SAAS / name}', header = true, types = {{{typed}}})"
            )


def main() -> None:
    machine = StateMachine.model_validate(json.loads((SAAS / "machine.json").read_text()))
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "saas.duckdb"
        load_csvs(database)
        os.environ["METRIC_TREES_SAAS_DB"] = str(database)
        store = SAAS / "store"
        local = compute_ledger(read_steps(storage=store, machine=machine))
        ledger = translate_ledger(ledger=local, storage=store)

    movements = movements_tree(ledger=ledger)
    print("Movements (account_net), 2026-06 against the previous period")
    print(
        render(
            evaluate(
                tree=movements.tree,
                actuals=movements.actuals,
                period=JUNE,
                providers=PROVIDERS,
                override=Scenario.PREVIOUS_PERIOD,
            )
        )
    )
    print()

    drivers = drivers_tree(ledger=ledger)
    print("Drivers, 2026-06, default baselines")
    print(render(evaluate(tree=drivers.tree, actuals=drivers.actuals, period=JUNE, providers=PROVIDERS)))
    print()

    grouping = CauseGrouping.model_validate(json.loads((SAAS / "grouping.json").read_text()))
    grouped = drivers_tree(ledger=group_causes(ledger=ledger, grouping=grouping))
    print("Drivers with causes grouped, 2026-06, default baselines")
    print(render(evaluate(tree=grouped.tree, actuals=grouped.actuals, period=JUNE, providers=PROVIDERS)))


if __name__ == "__main__":
    main()
