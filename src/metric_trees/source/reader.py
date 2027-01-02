"""Reading resolved steps from a SLayer store in embedded local mode."""

import datetime as dt
from itertools import groupby, pairwise
from pathlib import Path
from typing import final

from metric_trees.models import LookupTable, StateMachine
from metric_trees.source.checks import check_store, dataset_fields
from metric_trees.source.contract import BOOKED_VALUE, LINES
from metric_trees.source.queries import COLUMN_PREFIX, FOUND, KEY_PREFIX, Queries, Query, lookup_column
from metric_trees.source.run import (
    Row,
    Runner,
    nulls,
    open_store,
    ties,
    to_date,
    to_int,
    to_number,
    to_optional_number,
    to_optional_text,
    to_text,
)
from metric_trees.steps import AccountChange, Combination, LineStep, StepLog, expected_combinations


def read_steps(
    *,
    storage: str | Path,
    machine: StateMachine,
    as_of: dt.date | None = None,
    through: dt.date | None = None,
    transition_paths: bool = False,
    period_steps: bool = False,
) -> StepLog:
    """The steps of the store's change log as of `as_of` (everything when None), with periods running at least to the
    one holding `through`, undeclared state pairs booked along their path of transitions when `transition_paths`, and
    one step per account, line and period when `period_steps`; refuses a non-conforming store."""
    problems = check_store(storage=storage, machine=machine)
    if problems:
        raise ValueError("The store does not conform: " + "; ".join(problems))
    source = Source(storage=storage, machine=machine, as_of=as_of)
    problems = nulls(runner=source.runner, queries=source.queries) + ties(runner=source.runner, queries=source.queries)
    if problems:
        raise ValueError("; ".join(problems))
    return source.read(through=through, transition_paths=transition_paths, period_steps=period_steps)


@final
class Source:
    """A conforming store read through one embedded SLayer client."""

    def __init__(self, *, storage: str | Path, machine: StateMachine, as_of: dt.date | None):
        store = open_store(storage)
        self.runner = Runner(store=store, as_of=as_of)
        self.machine = machine
        self.as_of = as_of
        self.queries = Queries(machine=machine, booked_value=BOOKED_VALUE in dataset_fields(store, LINES))

    def run(self, query: Query | list[Query]) -> list[Row]:
        return self.runner.run(query)

    def changes(self) -> list[AccountChange]:
        """Every account change row, in account, date and seq order."""
        return [self._account(row) for row in self.run(self.queries.account_changes())]

    def read(self, *, through: dt.date | None, transition_paths: bool = False, period_steps: bool = False) -> StepLog:
        accounts = self.changes()
        if period_steps:
            accounts = self._period_accounts(accounts)
            steps = [self._step(row, period=True) for row in self.run(self.queries.period_spine())]
        else:
            steps = [self._step(row) for row in self.run(self.queries.spine())]
        combinations: list[Combination] = []
        for table in self.machine.tables:
            if period_steps and table.dated and _present_pairs(steps):
                for starting in (False, True):
                    query = self.queries.period_combinations(table, starting=starting)
                    combinations += self._combinations(table, query=query, starting=starting)
            elif _keys_change(table=table, steps=steps):
                query = self.queries.period_combinations(table, starting=False) if period_steps else None
                combinations += self._combinations(table, query=query)
        return StepLog(
            machine=self.machine,
            as_of=self.as_of,
            through=through,
            transition_paths=transition_paths,
            period_steps=period_steps,
            accounts=accounts,
            steps=steps,
            combinations=combinations,
        )

    def _period_accounts(self, changes: list[AccountChange]) -> list[AccountChange]:
        """One change per account and period holding any of its rows: the last row's, dated at period end, with the
        states of every row of the period."""
        grain = self.machine.grain
        out: list[AccountChange] = []
        for (_, _), group in groupby(changes, key=lambda r: (r.account, grain.start(r.date))):
            rows = list(group)
            last = rows[-1]
            end = grain.end(last.date)
            out.append(last.model_copy(update={"date": end, "seq": 0, "states": [r.state for r in rows]}))
        return out

    def _account(self, row: Row) -> AccountChange:
        return AccountChange(
            account=to_text(row["account"]),
            date=to_date(row["date"]),
            seq=to_int(row["seq"]),
            state=to_text(row["state"]),
            attributes={a: to_optional_text(row[a]) for a in self.queries.account_attributes},
        )

    def _date(self, row: Row, *, period: bool) -> dt.date:
        """The row's date; a period query's period start becomes the period's last day."""
        day = to_date(row["date"])
        return self.machine.grain.end(day) if period else day

    def _step(self, row: Row, *, period: bool = False) -> LineStep:
        step = LineStep(
            account=to_text(row["account"]),
            line=to_text(row["line"]),
            date=self._date(row, period=period),
            seq=to_int(row["seq"]),
            state=to_optional_text(row["state"]),
            stopped=bool(row["stopped"]),
        )
        if step.stopped:
            return step
        attributes = [*self.queries.account_attributes, *self.queries.line_attributes]
        lookups = {
            t.name: {c: to_number(row[lookup_column(table=t.name, name=c)]) for c in t.columns}
            for t in self.machine.tables
            if row[lookup_column(table=t.name, name=FOUND)] is not None
        }
        return step.model_copy(
            update={
                "terms": {t: to_optional_number(row[t]) for t in self.queries.terms},
                "attributes": {a: to_optional_text(row[a]) for a in attributes},
                "booked_value": to_optional_number(row.get(BOOKED_VALUE)),
                "lookups": lookups,
            }
        )

    def _combinations(
        self, table: LookupTable, *, query: list[Query] | None = None, starting: bool = False
    ) -> list[Combination]:
        """The table's key-mix rows, from the event query or a given period query."""
        period = query is not None
        return [
            Combination(
                account=to_text(row["account"]),
                line=to_text(row["line"]),
                date=self._date(row, period=period),
                seq=to_int(row["seq"]),
                table=table.name,
                keys={k: to_text(row[f"{KEY_PREFIX}{k}"]) for k in table.keys},
                columns={c: to_number(row[f"{COLUMN_PREFIX}{c}"]) for c in table.columns},
                starting=starting,
            )
            for row in self.run(self.queries.combinations(table) if query is None else query)
        ]


def _present_pairs(steps: list[LineStep]) -> list[tuple[LineStep, LineStep]]:
    """Consecutive steps of one line present at both."""
    return [
        (before, after)
        for before, after in pairwise(steps)
        if (before.account, before.line) == (after.account, after.line) and not (before.stopped or after.stopped)
    ]


def _keys_change(*, table: LookupTable, steps: list[LineStep]) -> bool:
    return any(expected_combinations(table=table, before=b, after=a) for b, a in _present_pairs(steps))
