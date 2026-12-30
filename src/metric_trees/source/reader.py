"""Reading resolved steps from a SLayer store in embedded local mode."""

import datetime as dt
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal
from itertools import pairwise
from pathlib import Path
from typing import final

from metric_trees.models import LookupTable, StateMachine
from metric_trees.source.checks import check_store, dataset_fields
from metric_trees.source.contract import ACCOUNTS, BOOKED_VALUE, LINES, dataset_names
from metric_trees.source.queries import COLUMN_PREFIX, FOUND, KEY_PREFIX, Queries, Query, lookup_column
from metric_trees.source.run import Row, Runner, nulls, open_store, ties
from metric_trees.steps import AccountChange, Combination, LineStep, PeriodState, StepLog, expected_combinations


def read_steps(
    *,
    storage: str | Path,
    machine: StateMachine,
    as_of: dt.date | None = None,
    accounts: str = ACCOUNTS,
    lines: str = LINES,
    tables: Mapping[str, str] | None = None,
) -> StepLog:
    """The steps of the store's change log as of `as_of` (everything when None); refuses a non-conforming store."""
    names = dataset_names(machine=machine, accounts=accounts, lines=lines, tables=tables)
    problems = check_store(storage=storage, machine=machine, accounts=accounts, lines=lines, tables=tables)
    if problems:
        raise ValueError("The store does not conform: " + "; ".join(problems))
    source = Source(storage=storage, machine=machine, names=names, as_of=as_of)
    problems = nulls(runner=source.runner, queries=source.queries) + ties(runner=source.runner, queries=source.queries)
    if problems:
        raise ValueError("; ".join(problems))
    return source.read()


@final
class Source:
    """A conforming store read through one embedded SLayer client."""

    def __init__(self, *, storage: str | Path, machine: StateMachine, names: dict[str, str], as_of: dt.date | None):
        store = open_store(storage)
        self.runner = Runner(store=store, as_of=as_of)
        self.machine = machine
        self.as_of = as_of
        booked = BOOKED_VALUE in dataset_fields(store, names[LINES])
        self.queries = Queries(machine=machine, names=names, booked_value=booked)

    def run(self, query: Query | list[Query]) -> list[Row]:
        return self.runner.run(query)

    def read(self) -> StepLog:
        accounts = [self._account(row) for row in self.run(self.queries.account_changes())]
        steps = [self._step(row) for row in self.run(self.queries.spine())]
        combinations = [
            c
            for table in self.machine.tables
            if _keys_change(table=table, steps=steps)
            for c in self._combinations(table)
        ]
        return StepLog(
            machine=self.machine,
            as_of=self.as_of,
            accounts=accounts,
            steps=steps,
            combinations=combinations,
            states=self._states(accounts=accounts, steps=steps),
        )

    def _account(self, row: Row) -> AccountChange:
        return AccountChange(
            account=_text(row["account"]),
            date=_date(row["date"]),
            seq=_int(row["seq"]),
            state=_text(row["state"]),
            attributes={a: _optional_text(row[a]) for a in self.queries.account_attributes},
        )

    def _step(self, row: Row) -> LineStep:
        step = LineStep(
            account=_text(row["account"]),
            line=_text(row["line"]),
            date=_date(row["date"]),
            seq=_int(row["seq"]),
            state=_optional_text(row["state"]),
            stopped=bool(row["stopped"]),
        )
        if step.stopped:
            return step
        attributes = [*self.queries.account_attributes, *self.queries.line_attributes]
        lookups = {
            t.name: {c: _number(row[lookup_column(table=t.name, name=c)]) for c in t.columns}
            for t in self.machine.tables
            if row[lookup_column(table=t.name, name=FOUND)] is not None
        }
        return step.model_copy(
            update={
                "terms": {t: _optional_number(row[t]) for t in self.queries.terms},
                "attributes": {a: _optional_text(row[a]) for a in attributes},
                "booked_value": _optional_number(row.get(BOOKED_VALUE)),
                "lookups": lookups,
            }
        )

    def _combinations(self, table: LookupTable) -> list[Combination]:
        return [
            Combination(
                account=_text(row["account"]),
                line=_text(row["line"]),
                date=_date(row["date"]),
                seq=_int(row["seq"]),
                table=table.name,
                keys={k: _text(row[f"{KEY_PREFIX}{k}"]) for k in table.keys},
                columns={c: _number(row[f"{COLUMN_PREFIX}{c}"]) for c in table.columns},
            )
            for row in self.run(self.queries.combinations(table))
        ]

    def _states(self, *, accounts: list[AccountChange], steps: list[LineStep]) -> list[PeriodState]:
        """Each account's state at every period start from its first period to the one after the last step."""
        if not accounts:
            return []
        grain = self.machine.grain
        last = max([*(r.date for r in accounts), *(s.date for s in steps)])
        periods = [grain.start(min(r.date for r in accounts))]
        while periods[-1] <= grain.start(last):
            periods.append(grain.shift(periods[-1], 1))
        days: dict[str, list[tuple[dt.date, str]]] = defaultdict(list)
        for row in self.run(self.queries.day_ends()):
            days[_text(row["account"])].append((_date(row["date"]), _text(row["state"])))
        states: list[PeriodState] = []
        for account, rows in days.items():
            rows.sort()
            starts = [start for start, _ in rows]
            for period in periods:
                i = bisect_left(starts, period)  # the last day end before the period is in effect at its start
                if i:
                    states.append(PeriodState(account=account, period=period, state=rows[i - 1][1]))
        return states


def _keys_change(*, table: LookupTable, steps: list[LineStep]) -> bool:
    return any(
        before.line == after.line
        and before.account == after.account
        and not (before.stopped or after.stopped)
        and expected_combinations(table=table, before=before, after=after)
        for before, after in pairwise(steps)
    )


def _date(value: object) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value))


def _int(value: object) -> int:
    if isinstance(value, int | Decimal | str):
        return int(value)
    raise ValueError(f"Not an integer: {value!r}")


def _text(value: object) -> str:
    return str(value)


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)


def _number(value: object) -> float:
    if isinstance(value, Decimal | int | float | str):
        return float(value)
    raise ValueError(f"Not a number: {value!r}")


def _optional_number(value: object) -> float | None:
    return None if value is None else _number(value)
