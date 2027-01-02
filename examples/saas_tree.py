"""The SaaS fixture end to end: change log read through SLayer, ledger, translation into the reporting currency,
trees, grouping, baselines and display; then the period read, its facts, the split into factors, the trial cohorts
and the split by account size."""

import datetime as dt
import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

import duckdb

from metric_trees import (
    CauseGrouping,
    Cell,
    Ledger,
    PreviousPeriod,
    PreviousYear,
    Scenario,
    Split,
    StateMachine,
    align_ledgers,
    compute_ledger,
    drivers_tree,
    evaluate,
    group_causes,
    movements_tree,
    render,
    split,
    translate_ledger,
    write_facts,
)
from metric_trees.source import read_steps

SAAS = Path(__file__).parent / "saas"
JUNE = dt.date(2026, 6, 1)
MONTH = dt.date(2026, 3, 1)  # the month the split is shown for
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


def machine_file(name: str) -> StateMachine:
    return StateMachine.model_validate(json.loads((SAAS / name).read_text()))


def main() -> None:
    machine = machine_file("machine.json")
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "saas.duckdb"
        load_csvs(database)
        os.environ["METRIC_TREES_SAAS_DB"] = str(database)
        store = SAAS / "store"
        local = compute_ledger(read_steps(storage=store, machine=machine))
        ledger = translate_ledger(ledger=local, storage=store)
        show_trees(ledger)
        print()
        show_split(store=store, facts=Path(tmp) / "facts")


def show_trees(ledger: Ledger) -> None:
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


def show_split(*, store: Path, facts: Path) -> None:
    """The declared machine read at period grain, aligned with its event read, written as facts and split."""
    declared = machine_file("machine_declared.json")
    event = translate_ledger(ledger=compute_ledger(read_steps(storage=store, machine=declared)), storage=store)
    period = compute_ledger(read_steps(storage=store, machine=declared, period_steps=True))
    period = translate_ledger(ledger=period, storage=store)
    print("Period read against the event read: causes that differ")
    for d in align_ledgers(event=event, period=period).differences:
        print(f"  {d.period:%Y-%m}  {d.cause:<14} {d.amount:+,.2f}")
    written = write_facts(ledger=period, storage=store, target=facts)
    result = split(facts=written)
    print()
    print(f"Split into factors, {MONTH:%Y-%m}: cells with takers")
    show_cells(result)
    print()
    print(f"line_added by stratum, {MONTH:%Y-%m}")
    show_counts(c for c in result.cells if c.item == "line_added" and c.period == MONTH)
    print()
    print("Cohorts of trial: each anchored transition's takers and incidence")
    for row in result.cohort_table(anchor="trial"):
        taken = ", ".join(f"{i.transition} {i.takers} ({shown(i.incidence)})" for i in row.transitions)
        print(f"  {row.period:%Y-%m}  entered {row.entry_period:%Y-%m}, size {row.size}: {taken}")
    print()
    print(f"seats.increase by size, {MONTH:%Y-%m}")
    by_size = split(facts=written, by=["size"])
    show_counts(c for c in by_size.cells if c.item == "seats.increase" and c.period == MONTH)
    print()
    drivers = drivers_tree(ledger=period, split=result)
    print(f"Drivers with factors, {MONTH:%Y-%m}, against the previous period")
    evaluated = evaluate(
        tree=drivers.tree, actuals=drivers.actuals, period=MONTH, providers=PROVIDERS, override=Scenario.PREVIOUS_PERIOD
    )
    print(render(evaluated))


def show_counts(found: Iterable[Cell]) -> None:
    for c in found:
        group = f" [{', '.join(c.group)}]" if c.group else ""
        population = c.population if c.population is not None else "—"
        print(f"  {cell_label(c)}{group}  N {population}, T {c.takers}, amount {c.amount:+,.2f}")


def shown(value: float | None) -> str:
    return "—" if value is None else f"{value:,.4g}"


def show_cells(result: Split) -> None:
    for c in result.cells:
        if c.period == MONTH and c.takers:
            print(
                f"  {cell_label(c)}  N {c.population if c.population is not None else '—'}, T {c.takers}, "
                + f"amount {c.amount:+,.2f}"
            )
            for f in c.factors:
                where = ", ".join(str(v) for v in (f.entry_period, f.origin, f.option, f.term) if v is not None)
                print(f"      {f.name:<10} {f.type.value:<14} {shown(f.value):>10}  {where}")


def cell_label(c: Cell) -> str:
    stratum = {None: "", True: " (eligible)", False: " (not eligible)"}[c.eligible]
    return f"{c.item}{stratum}"


if __name__ == "__main__":
    main()
