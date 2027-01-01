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
    states: list[str] = []  # period read: the states of the period's rows, in order, ending in `state`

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
    starting: bool = False  # a period step's dated-table row in effect at period start; else the one at its end


Slot = tuple[str, str, Key, str]  # (account, line, step key, table)


class StepLog(BaseModel):
    """Account changes, line steps and key-mix rows, as read as of `as_of`, with periods at least to `through`."""

    machine: StateMachine
    as_of: dt.date | None = None
    through: dt.date | None = None  # None: the periods end with the last step's
    transition_paths: bool = False  # an undeclared state pair is booked along its path of transitions
    period_steps: bool = False  # read at period grain: one step per account, line and period, at the period's end
    accounts: list[AccountChange] = []
    steps: list[LineStep] = []
    combinations: list[Combination] = []

    @model_validator(mode="after")
    def _check(self) -> "StepLog":
        self.accounts = sorted(self.accounts, key=lambda r: (r.account, r.key))
        self.steps = sorted(self.steps, key=lambda s: (s.account, s.line, s.key))
        self.combinations = sorted(
            self.combinations, key=lambda c: (c.account, c.line, c.date, c.seq, c.table, tuple(c.keys.values()))
        )
        self._check_accounts()
        self._check_steps()
        if self.machine.lines is None:
            self._check_implicit_lines()
        self._check_combinations()
        return self

    @property
    def last_date(self) -> dt.date | None:
        """The date of the last account change or line step."""
        return max([*(r.date for r in self.accounts), *(s.date for s in self.steps)], default=None)

    @cached_property
    def account_changes(self) -> dict[str, list[AccountChange]]:
        return _grouped(self.accounts, key=lambda r: r.account)

    @cached_property
    def line_steps(self) -> dict[tuple[str, str], list[LineStep]]:
        return _grouped(self.steps, key=lambda s: (s.account, s.line))

    @cached_property
    def combination_rows(self) -> dict[tuple[Slot, bool], dict[tuple[str, ...], dict[str, float]]]:
        """((account, line, step key, table), starting) → key values → columns."""
        rows: dict[tuple[Slot, bool], dict[tuple[str, ...], dict[str, float]]] = defaultdict(dict)
        for c in self.combinations:
            rows[(_slot(c), c.starting)][tuple(c.keys.values())] = c.columns
        return dict(rows)

    def _check_accounts(self) -> None:
        states = {s.name for s in self.machine.states}
        attributes = {a.name for a in self.machine.attributes_at(Level.ACCOUNT)}
        for r in self.accounts:
            where = f"Account {r.account!r} on {r.date}"
            if r.state not in states:
                raise ValueError(f"{where}: unknown state {r.state!r}")
            _refuse(where=where, problem="unknown account attribute(s)", names=set(r.attributes) - attributes)
            _refuse_reserved(where=where, attributes=r.attributes)
            self._check_states(change=r, where=where, known=states)
        for (account, key), group in groupby(self.accounts, key=lambda r: (r.account, r.key)):
            if len(list(group)) > 1:
                raise ValueError(f"Account {account!r} has repeated changes on {key[0]} with seq {key[1]}")

    def _check_states(self, *, change: AccountChange, where: str, known: set[str]) -> None:
        """A period read's change ends its states in its state and is dated at period end; an event read's has none."""
        if not self.period_steps:
            if change.states:
                raise ValueError(f"{where}: states {change.states} carried outside a period read")
            return
        self._check_period_key(where=where, day=change.date, seq=change.seq)
        if not change.states or change.states[-1] != change.state:
            raise ValueError(f"{where}: the period's states {change.states} do not end in its state {change.state!r}")
        _refuse(where=where, problem="unknown state(s)", names=set(change.states) - known)

    def _check_period_key(self, *, where: str, day: dt.date, seq: int) -> None:
        grain = self.machine.grain
        if (day, seq) != (grain.end(day), 0):
            raise ValueError(f"{where}: a period read's step must be dated the period's last day with seq 0")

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
            if self.period_steps:
                self._check_period_key(where=s.where, day=s.date, seq=s.seq)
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
        """At most one row per mix, only for a before/after mix of a step that needs one; starting rows only for dated
        tables of a period read."""
        counts: dict[Slot, Counter[tuple[tuple[str, ...], bool]]] = defaultdict(Counter)
        for c in self.combinations:
            where = f"Line {c.line!r} of account {c.account!r} on {c.date}"
            if c.starting and not (self.period_steps and c.table in {t.name for t in self.machine.dated_tables}):
                raise ValueError(f"{where}: a starting {c.table!r} row outside a period read's dated table")
            counts[_slot(c)][(tuple(c.keys.values()), c.starting)] += 1
        expected: dict[Slot, list[tuple[str, ...]]] = {}
        for after, table, tuples in self._mixes():
            slot = (after.account, after.line, after.key, table.name)
            expected[slot] = tuples
            _check_slot(step=after, table=table, rows=counts.get(slot, Counter()))
        for c in self.combinations:
            tuples = expected.get(_slot(c))
            if tuples is None:
                raise ValueError(
                    f"Line {c.line!r} of account {c.account!r} on {c.date}: "
                    + f"a {c.table!r} combination row for a step whose {c.table!r} keys do not change"
                )
            if tuple(c.keys.values()) not in tuples:
                raise ValueError(
                    f"Line {c.line!r} of account {c.account!r} on {c.date}: "
                    + f"a {c.table!r} row for {c.keys}, not a mix of the step's before and after keys"
                )

    def _mixes(self) -> Iterator[tuple[LineStep, LookupTable, list[tuple[str, ...]]]]:
        """(step, table, key mixes) for every step of a present line that changes a table's keys, and in a period read
        for every such step and dated table."""
        pairs = [
            (b, a) for steps in self.line_steps.values() for b, a in pairwise(steps) if not (b.stopped or a.stopped)
        ]
        for before, after in pairs:
            for table in self.machine.tables:
                tuples = expected_combinations(table=table, before=before, after=after)
                if not tuples and self.period_steps and table.dated:
                    tuples = [tuple(str(after.attributes.get(k)) for k in table.keys)]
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


def _check_slot(*, step: LineStep, table: LookupTable, rows: Counter[tuple[tuple[str, ...], bool]]) -> None:
    """No repeated row; a mix without one is valued when the step is."""
    for (values, starting), count in rows.items():
        if count > 1:
            keys = dict(zip(table.keys, values, strict=True))
            which = " starting" if starting else ""
            raise ValueError(
                f"{step.where}: {count}{which} {table.name!r} rows for {keys}, a mix of before and after keys"
            )


def _slot(c: Combination) -> Slot:
    return c.account, c.line, (c.date, c.seq), c.table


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
