"""The generic SaaS fixture end to end: event log, ledger, trees, grouping, baselines and display, for June 2026."""

import csv
import datetime as dt
import json
from pathlib import Path

from metric_trees import (
    CauseGrouping,
    EventLog,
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
)

SAAS = Path(__file__).parent / "saas"
JUNE = dt.date(2026, 6, 1)
PROVIDERS = [PreviousPeriod(), PreviousYear()]


def read_csv(name: str) -> list[dict[str, str]]:
    with (SAAS / name).open(newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    machine = StateMachine.model_validate(json.loads((SAAS / "machine.json").read_text()))
    log = EventLog.from_rows(
        machine=machine,
        accounts=read_csv("accounts.csv"),
        lines=read_csv("lines.csv"),
        tables={"price": read_csv("price.csv"), "fx": read_csv("fx.csv")},
    )
    ledger = compute_ledger(log)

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
