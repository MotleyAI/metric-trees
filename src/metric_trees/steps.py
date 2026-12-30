"""Resolved steps read from a change log: the ledger's input, validated against a state machine."""

import datetime as dt
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import cached_property
from itertools import groupby, pairwise, product

from pydantic import BaseModel, model_validator

from metric_trees.models import NONE_SEGMENT, Level, LookupTable, StateMachine

TABLE_SEQ = -1  # the first-of-day step of dated-table changes

Key = tuple[dt.date, int]  # (date, seq): the order of steps


class AccountChange(BaseModel):
    """An account's state and attributes from (date, seq) until its next change."""

    account: str
    date: dt.date
    seq: int = 0
    state: str
    attributes: dict[str, str | None] = {}

    @property
    def key(self) -> Key:
        return self.date, self.seq


class LineStep(BaseModel):
    """A line's levels after a step, with the lookup table columns in effect for them."""

    account: str
    line: str
    date: dt.date
    seq: int = 0  # TABLE_SEQ: dated-table changes, before every entity step of the date
    stopped: bool = False  # a stop step's other levels are ignored
    state: str | None = None  # the account's; None when the account has no change yet
    terms: dict[str, float | None] = {}
    attributes: dict[str, str | None] = {}  # account and line attributes
    booked_value: float | None = None  # overrides the formula; the difference is booked as residual
    lookups: dict[str, dict[str, float]] = {}  # table → columns; a table without a row is absent

    @property
    def key(self) -> Key:
        return self.date, self.seq

    @property
    def where(self) -> str:
        return f"Line {self.line!r} of account {self.account!r} on {self.date}"


class Combination(BaseModel):
    """A lookup table's row at a mix of a step's before and after key values."""

    account: str
    line: str
    date: dt.date
    seq: int = 0
    table: str
    keys: dict[str, str]
    columns: dict[str, float]


class PeriodState(BaseModel):
    """An account's state at a period start: at the end of the day before."""

    account: str
    period: dt.date
    state: str


class AccountSnapshot(BaseModel):
    """An account's state at the end of a period."""

    account: str
    period: dt.date
    state: str
    attributes: dict[str, str | None] = {}


class LineSnapshot(BaseModel):
    """A line's terms and attributes at the end of a period."""

    account: str
    line: str
    period: dt.date
    terms: dict[str, float | None] = {}
    attributes: dict[str, str | None] = {}
    booked_value: float | None = None


class StepLog(BaseModel):
    """Account changes, line steps, Shapley combinations and period-start states, as read as of `as_of`."""

    machine: StateMachine
    as_of: dt.date | None = None
    accounts: list[AccountChange] = []
    steps: list[LineStep] = []
    combinations: list[Combination] = []
    states: list[PeriodState] = []

    @model_validator(mode="after")
    def _check(self) -> "StepLog":
        self.accounts = sorted(self.accounts, key=lambda r: (r.account, r.key))
        self.steps = sorted(self.steps, key=lambda s: (s.account, s.line, s.key))
        self.combinations = sorted(
            self.combinations, key=lambda c: (c.account, c.line, c.date, c.seq, c.table, tuple(c.keys.values()))
        )
        self.states = sorted(self.states, key=lambda s: (s.account, s.period))
        self._check_accounts()
        self._check_steps()
        if self.machine.lines is None:
            self._check_implicit_lines()
        self._check_combinations()
        return self

    @cached_property
    def account_changes(self) -> dict[str, list[AccountChange]]:
        return _grouped(self.accounts, key=lambda r: r.account)

    @cached_property
    def line_steps(self) -> dict[tuple[str, str], list[LineStep]]:
        return _grouped(self.steps, key=lambda s: (s.account, s.line))

    @cached_property
    def combination_rows(self) -> dict[tuple[str, str, Key, str], dict[tuple[str, ...], dict[str, float]]]:
        """(account, line, step key, table) → key values → columns."""
        rows: dict[tuple[str, str, Key, str], dict[tuple[str, ...], dict[str, float]]] = defaultdict(dict)
        for c in self.combinations:
            rows[(c.account, c.line, (c.date, c.seq), c.table)][tuple(c.keys.values())] = c.columns
        return dict(rows)

    @cached_property
    def period_states(self) -> dict[tuple[str, dt.date], str]:
        return {(s.account, s.period): s.state for s in self.states}

    def attribute_at(self, *, account: str, line: str, attribute: str, period: dt.date) -> str | None:
        """An account's or line's attribute value at period start, else its first value in the period."""
        level = next(a.level for a in self.machine.attributes if a.name == attribute)
        if level is Level.ACCOUNT:
            rows = self.account_changes.get(account, [])
            if not rows:
                return None
            row = _at_start(rows=rows, period=period)
            return row.attributes.get(attribute)
        steps = self.line_steps.get((account, line), [])
        before = [s for s in steps if s.date < period]
        if before and not before[-1].stopped:
            return before[-1].attributes.get(attribute)
        present = [s for s in steps if not s.stopped]
        step = next((s for s in present if s.date >= period), None)
        step = step or next((s for s in reversed(present) if s.date < period), None)
        return None if step is None else step.attributes.get(attribute)

    def _check_accounts(self) -> None:
        states = {s.name for s in self.machine.states}
        attributes = {a.name for a in self.machine.attributes_at(Level.ACCOUNT)}
        for r in self.accounts:
            where = f"Account {r.account!r} on {r.date}"
            if r.state not in states:
                raise ValueError(f"{where}: unknown state {r.state!r}")
            _refuse(where=where, problem="unknown account attribute(s)", names=set(r.attributes) - attributes)
            _refuse_reserved(where=where, attributes=r.attributes)
        for (account, key), group in groupby(self.accounts, key=lambda r: (r.account, r.key)):
            if len(list(group)) > 1:
                raise ValueError(f"Account {account!r} has repeated changes on {key[0]} with seq {key[1]}")

    def _check_steps(self) -> None:
        firsts = {account: rows[0].date for account, rows in self.account_changes.items()}
        for (account, line, key), group in groupby(self.steps, key=lambda s: (s.account, s.line, s.key)):
            if len(list(group)) > 1:
                raise ValueError(f"Line {line!r} of account {account!r} has a repeated step on {key[0]} seq {key[1]}")
        for (account, line), steps in self.line_steps.items():
            where = f"Line {line!r} of account {account!r}"
            if account not in firsts:
                raise ValueError(f"{where}: the account has no changes")
            if steps[0].date < firsts[account]:
                raise ValueError(
                    f"{where} on {steps[0].date}: dated before its account's first change on {firsts[account]}"
                )
            self._check_line(steps)

    def _check_line(self, steps: list[LineStep]) -> None:
        """A stop only while the line is present, and the levels of every present step."""
        present = False
        for s in steps:
            if s.stopped and not present:
                raise ValueError(f"{s.where}: stop of a line that is not present")
            present = not s.stopped
            if present:
                self._check_levels(s)

    def _check_levels(self, step: LineStep) -> None:
        """A present line's terms, attributes and lookups."""
        terms = {t.name for t in self.machine.input_terms}
        nullable = self.machine.expression.nullable
        where = step.where
        _refuse(where=where, problem="unknown or looked-up term(s)", names=set(step.terms) - terms)
        _refuse(where=where, problem="missing term(s)", names=terms - set(step.terms))
        nulls = {t for t, v in step.terms.items() if v is None and t not in nullable}
        _refuse(where=where, problem="null term(s) read outside coalesce", names=nulls)
        attributes = {a.name for a in self.machine.attributes}
        _refuse(where=where, problem="unknown attribute(s)", names=set(step.attributes) - attributes)
        _refuse_reserved(where=where, attributes=step.attributes)
        for table in self.machine.tables:
            if table.name not in step.lookups:
                keys = {k: step.attributes.get(k) for k in table.keys}
                raise ValueError(f"{where}: no {table.name!r} row for {keys}")

    def _check_implicit_lines(self) -> None:
        lineless = sorted(set(self.account_changes) - {account for account, _ in self.line_steps})
        if lineless:
            raise ValueError(f"Account(s) {lineless} have no line; a machine without lines needs one per account")
        lines: dict[str, list[str]] = defaultdict(list)
        for account, line in self.line_steps:
            lines[account].append(line)
        for account, names in lines.items():
            if len(names) > 1:
                raise ValueError(f"Account {account!r} has lines {sorted(names)}, but the machine declares no lines")
            steps = self.line_steps[(account, names[0])]
            if steps[0].key != self.account_changes[account][0].key or any(s.stopped for s in steps):
                raise ValueError(
                    f"Line {names[0]!r} of account {account!r} starts late or stops, "
                    + "but the machine declares no lines, so line changes cannot occur"
                )

    def _check_combinations(self) -> None:
        counts: dict[tuple[str, str, Key, str], Counter[tuple[str, ...]]] = defaultdict(Counter)
        for c in self.combinations:
            counts[(c.account, c.line, (c.date, c.seq), c.table)][tuple(c.keys.values())] += 1
        expected: set[tuple[str, str, Key, str]] = set()
        for after, table, tuples in self._key_changes():
            slot = (after.account, after.line, after.key, table.name)
            expected.add(slot)
            _check_slot(step=after, table=table, tuples=tuples, rows=counts.get(slot, Counter()))
        for c in self.combinations:
            if (c.account, c.line, (c.date, c.seq), c.table) not in expected:
                raise ValueError(
                    f"Line {c.line!r} of account {c.account!r} on {c.date}: "
                    + f"a {c.table!r} combination row for a step whose {c.table!r} keys do not change"
                )

    def _key_changes(self) -> Iterator[tuple[LineStep, LookupTable, list[tuple[str, ...]]]]:
        """(step, table, expected key tuples) for every step of a present line that changes a table's keys."""
        for steps in self.line_steps.values():
            for before, after in pairwise(steps):
                if before.stopped or after.stopped:
                    continue
                for table in self.machine.tables:
                    tuples = expected_combinations(table=table, before=before, after=after)
                    if tuples:
                        yield after, table, tuples


def expected_combinations(*, table: LookupTable, before: LineStep, after: LineStep) -> list[tuple[str, ...]]:
    """Every mix of the before and after values of a table's changed keys; empty when none changed."""
    changed = [k for k in table.keys if before.attributes.get(k) != after.attributes.get(k)]
    if not changed:
        return []
    choices = [
        sorted({str(before.attributes.get(k)), str(after.attributes.get(k))})
        if k in changed
        else [str(after.attributes.get(k))]
        for k in table.keys
    ]
    return list(product(*choices))


def _check_slot(
    *, step: LineStep, table: LookupTable, tuples: list[tuple[str, ...]], rows: Counter[tuple[str, ...]]
) -> None:
    for values in tuples:
        count = rows.get(values, 0)
        if count != 1:
            keys = dict(zip(table.keys, values, strict=True))
            found = "no" if count == 0 else f"{count}"
            raise ValueError(f"{step.where}: {found} {table.name!r} row(s) for {keys}, a mix of before and after keys")


def _at_start(*, rows: list[AccountChange], period: dt.date) -> AccountChange:
    """The change in effect at period start, else the first one in the period."""
    before = [r for r in rows if r.date < period]
    return before[-1] if before else rows[0]


def _grouped[R, K](rows: Iterable[R], *, key: Callable[[R], K]) -> dict[K, list[R]]:
    grouped: dict[K, list[R]] = defaultdict(list)
    for r in rows:
        grouped[key(r)].append(r)
    return dict(grouped)


def _refuse(*, where: str, problem: str, names: set[str]) -> None:
    if names:
        raise ValueError(f"{where}: {problem} {sorted(names)}")


def _refuse_reserved(*, where: str, attributes: Mapping[str, str | None]) -> None:
    names = {a for a, v in attributes.items() if v == NONE_SEGMENT}
    _refuse(where=where, problem=f"attribute(s) set to the reserved value {NONE_SEGMENT!r}", names=names)
