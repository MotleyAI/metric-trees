"""The ledger: every change of every line attributed to causes, closing per account and period."""

import datetime as dt
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from itertools import combinations
from math import factorial
from typing import final

from pydantic import BaseModel

from metric_trees.events import AccountInterval, EventLog, LineInterval
from metric_trees.models import (
    RESIDUAL,
    Cause,
    CauseGrouping,
    LedgerEntry,
    Movement,
    PeriodEntry,
    RateBasis,
    RollForward,
    StateMachine,
)

Key = tuple[dt.date, int]  # (date, seq): the order of steps
TABLE_SEQ = -1  # dated-table steps come before every entity step of their date
BEFORE_DAY = -2  # a key before every step of its date
ONE_DAY = dt.timedelta(days=1)


class TransitionCount(BaseModel):
    """How often a transition (once per account) or line change (once per line) happened in a period."""

    period: dt.date
    cause: str
    count: int


class StateStock(BaseModel):
    """Accounts in a state at period start."""

    period: dt.date
    state: str
    count: int


class CohortSize(BaseModel):
    """Entries into an entry-cohort transition's source state, by period of entry."""

    state: str
    entry_period: dt.date
    size: int


class CohortTransitionCount(BaseModel):
    """An entry-cohort transition's count by the period its accounts entered the source state."""

    transition: str
    entry_period: dt.date
    period: dt.date
    count: int


class Counts(BaseModel):
    transitions: list[TransitionCount] = []
    stocks: list[StateStock] = []
    cohorts: list[CohortSize] = []
    cohort_transitions: list[CohortTransitionCount] = []


class AccountPeriod(BaseModel):
    """An account's states at the start and end of a period."""

    entity_id: str
    period: dt.date
    opening_state: str
    closing_state: str
    valued_before: bool  # in a valued state at any time before the period


class Ledger(BaseModel):
    """Event-grain entries, their per-period aggregation, roll-forwards and counts."""

    log: EventLog
    causes: list[Cause]  # in display order; readers take causes from here, not from the machine
    grouping: CauseGrouping | None = None  # the grouping applied, if any
    periods: list[dt.date]
    entries: list[LedgerEntry]
    period_entries: list[PeriodEntry]
    roll_forwards: list[RollForward]
    account_periods: list[AccountPeriod]
    counts: Counts

    @property
    def machine(self) -> StateMachine:
        return self.log.machine


@final
class _History:
    """One account's intervals, queried by step key."""

    def __init__(self, *, accounts: list[AccountInterval], lines: Mapping[str, list[LineInterval]]):
        self.accounts = accounts
        self._account_keys = [(r.valid_from, r.seq) for r in accounts]
        self.lines = dict(lines)
        self._line_keys = {name: [(r.valid_from, r.seq) for r in rows] for name, rows in lines.items()}
        self._stops: dict[str, set[int]] = {}
        for name, rows in lines.items():
            starts = {r.valid_from for r in rows}
            self._stops[name] = {i for i, r in enumerate(rows) if r.valid_to is not None and r.valid_to not in starts}

    @property
    def start(self) -> dt.date:
        return self.accounts[0].valid_from

    def keys(self) -> set[Key]:
        keys = set(self._account_keys) | {k for ks in self._line_keys.values() for k in ks}
        for name, stops in self._stops.items():
            keys |= {(end, 0) for i in stops if (end := self.lines[name][i].valid_to) is not None}
        return keys

    def account_at(self, key: Key) -> AccountInterval | None:
        i = bisect_right(self._account_keys, key)
        return self.accounts[i - 1] if i else None

    def line_at(self, *, line: str, key: Key) -> LineInterval | None:
        i = bisect_right(self._line_keys[line], key)
        if not i:
            return None
        row = self.lines[line][i - 1]
        if i - 1 in self._stops[line] and row.valid_to is not None and (row.valid_to, 0) <= key:
            return None
        return row

    def lines_at(self, key: Key) -> dict[str, LineInterval]:
        present = {name: self.line_at(line=name, key=key) for name in self.lines}
        return {name: row for name, row in present.items() if row is not None}


@final
class _Valuer:
    """Line values and their attribution to changed inputs."""

    def __init__(self, *, log: EventLog):
        self.log = log
        machine = log.machine
        self.valued = machine.valued_states
        self.expression = machine.expression
        self.terms = [t.name for t in machine.input_terms]
        self.lookups = [(t.name, t.lookup) for t in machine.value_terms if t.lookup is not None]
        self.keys = [a.name for a in machine.key_attributes]
        used = {lookup.table for _, lookup in self.lookups}
        self.tables = [t for t in machine.tables if t.name in used]

    def formula(
        self,
        *,
        terms: Mapping[str, float | None],
        attributes: Mapping[str, str | None],
        dates: Mapping[str, dt.date],
        where: str,
    ) -> float:
        values = dict(terms)
        try:
            for name, lookup in self.lookups:
                row = self.log.lookup(table=lookup.table, keys=attributes, on=dates[lookup.table])
                values[name] = row[lookup.column]
            return self.expression.evaluate(values=values)
        except ValueError as e:
            raise ValueError(f"{where}: {e}") from e

    def value(self, *, account: AccountInterval | None, line: LineInterval | None, on: dt.date, where: str) -> float:
        if account is None or line is None or account.state not in self.valued:
            return 0.0
        if line.booked_value is not None:
            return line.booked_value
        return self.formula(
            terms=line.terms,
            attributes=account.attributes | line.attributes,
            dates={t.name: on for t in self.tables},
            where=where,
        )

    def split(
        self,
        *,
        before: tuple[AccountInterval, LineInterval, dt.date],
        after: tuple[AccountInterval, LineInterval, dt.date],
        where: str,
    ) -> list[tuple[str, float]]:
        """(cause, amount) for a line present before and after an in-state step."""
        (account_b, line_b, on_b), (account_a, line_a, on_a) = before, after
        attributes_b = account_b.attributes | line_b.attributes
        attributes_a = account_a.attributes | line_a.attributes
        inputs = [t for t in self.terms if line_b.terms[t] != line_a.terms[t]]
        inputs += [a for a in self.keys if attributes_b.get(a) != attributes_a.get(a)]
        if on_b != on_a:
            for table in self.tables:
                same_keys = all(attributes_b.get(k) == attributes_a.get(k) for k in table.keys)
                if (
                    table.dated
                    and same_keys
                    and self.log.lookup(table=table.name, keys=attributes_b, on=on_b)
                    != self.log.lookup(table=table.name, keys=attributes_b, on=on_a)
                ):
                    inputs.append(table.name)
        booked = line_b.booked_value is not None or line_a.booked_value is not None
        if not inputs and not booked:
            return []

        def formula(chosen: frozenset[str]) -> float:
            return self.formula(
                terms={t: (line_a if t in chosen else line_b).terms[t] for t in self.terms},
                attributes=attributes_b | {a: attributes_a.get(a) for a in self.keys if a in chosen},
                dates={t.name: on_a if t.name in chosen else on_b for t in self.tables},
                where=where,
            )

        shares = _shapley(players=inputs, value=formula)
        formula_change = formula(frozenset(inputs)) - formula(frozenset())
        change = self.value(account=account_a, line=line_a, on=on_a, where=where) - self.value(
            account=account_b, line=line_b, on=on_b, where=where
        )
        return [*shares, (RESIDUAL, change - formula_change)]


def compute_ledger(log: EventLog) -> Ledger:
    """Attribute every step of every account to causes, and close every account × period."""
    machine = log.machine
    valuer = _Valuer(log=log)
    histories = _histories(log)
    causes = {c.name: i for i, c in enumerate(machine.causes)}
    tallies = _Tallies()
    entries: list[LedgerEntry] = []
    last_date: dt.date | None = None
    for account, history in histories.items():
        keys = sorted(history.keys() | {(d, TABLE_SEQ) for d in log.table_dates if d > history.start})
        steps = _AccountSteps(account=account, history=history, valuer=valuer, causes=causes, tallies=tallies)
        entries += steps.run(keys)
        last_date = keys[-1][0] if last_date is None else max(last_date, keys[-1][0])
    periods = _periods(log=log, histories=histories, last_date=last_date)
    period_entries = aggregate_entries(entries=entries, causes=machine.causes)
    roll_forwards, account_periods, stocks = _close(
        log=log, valuer=valuer, histories=histories, periods=periods, period_entries=period_entries
    )
    return Ledger(
        log=log,
        causes=machine.causes,
        periods=periods,
        entries=entries,
        period_entries=period_entries,
        roll_forwards=roll_forwards,
        account_periods=account_periods,
        counts=_counts(machine=machine, causes=causes, tallies=tallies, stocks=stocks),
    )


class _Tallies:
    """Counts gathered while stepping through accounts."""

    def __init__(self) -> None:
        self.transitions: Counter[tuple[dt.date, str]] = Counter()
        self.cohorts: Counter[tuple[str, dt.date]] = Counter()
        self.cohort_transitions: Counter[tuple[str, dt.date, dt.date]] = Counter()


_Snapshot = tuple[AccountInterval | None, dict[str, LineInterval]]  # the account's state after a step


@final
class _AccountSteps:
    """One account's steps booked as entries, with their counts added to the tallies."""

    def __init__(
        self, *, account: str, history: _History, valuer: _Valuer, causes: Mapping[str, int], tallies: _Tallies
    ):
        self.account = account
        self.history = history
        self.valuer = valuer
        self.machine = valuer.log.machine
        self.causes = causes
        self.tallies = tallies
        self.entries: list[LedgerEntry] = []
        self.legs: dict[dt.date, list[tuple[int, str]]] = defaultdict(list)  # date → (entry index or -1, change)
        self.entered: dict[str, dt.date] = {}  # state → period the account last entered it

    def run(self, keys: list[Key]) -> list[LedgerEntry]:
        before: _Snapshot = (None, {})
        for key in keys:
            after: _Snapshot = (self.history.account_at(key), self.history.lines_at(key))
            state_b, state_a = (a.state if a else self.machine.initial for a in (before[0], after[0]))
            if state_b != state_a:
                self._transition(key=key, before=before, after=after, states=(state_b, state_a))
            elif state_a in self.valuer.valued:
                self._in_state(key=key, before=before, after=after)
            before = after
        self._line_changes()
        return self.entries

    def _transition(self, *, key: Key, before: _Snapshot, after: _Snapshot, states: tuple[str, str]) -> None:
        """The whole change of every line goes to the declared transition."""
        day = key[0]
        source, target = states
        transition = self.machine.transition(source=source, target=target)
        if transition is None:
            raise ValueError(f"Account {self.account!r} on {day}: no declared transition from {source!r} to {target!r}")
        period = self.machine.grain.start(day)
        self.tallies.transitions[(period, transition.name)] += 1
        if transition.rate_basis is RateBasis.ENTRY_COHORT:
            entry = self.entered.get(source, self.machine.grain.start(self.history.start))
            self.tallies.cohort_transitions[(transition.name, entry, period)] += 1
        if any(t.source == target and t.rate_basis is RateBasis.ENTRY_COHORT for t in self.machine.transitions):
            self.entered[target] = period
            self.tallies.cohorts[(target, period)] += 1
        on_b = _before_date(key)
        for line in sorted(before[1].keys() | after[1].keys()):
            where = f"Account {self.account!r} line {line!r} on {day}"
            amount = self.valuer.value(account=after[0], line=after[1].get(line), on=day, where=where)
            amount -= self.valuer.value(account=before[0], line=before[1].get(line), on=on_b, where=where)
            _ = self._book(key=key, line=line, cause=transition.name, amount=amount, movement=transition.movement)

    def _in_state(self, *, key: Key, before: _Snapshot, after: _Snapshot) -> None:
        """Lines added or stopped go to the line changes; other lines' changes are split over their inputs."""
        (account_b, lines_b), (account_a, lines_a) = before, after
        assert account_b is not None and account_a is not None  # a valued state is never the initial one
        day, on_b = key[0], _before_date(key)
        for line in sorted(lines_b.keys() | lines_a.keys()):
            where = f"Account {self.account!r} line {line!r} on {day}"
            line_b, line_a = lines_b.get(line), lines_a.get(line)
            if line_b is not None and line_a is not None:
                if line_b is line_a and account_b is account_a and on_b == day:
                    continue
                split = self.valuer.split(before=(account_b, line_b, on_b), after=(account_a, line_a, day), where=where)
                for cause, amount in sorted(split, key=lambda s: self.causes[s[0]]):
                    _ = self._book(key=key, line=line, cause=cause, amount=amount)
                continue
            assert self.machine.lines is not None  # implicit lines never start or stop
            if line_b is None:
                change = self.machine.lines.added.name
                amount = self.valuer.value(account=account_a, line=line_a, on=day, where=where)
            else:
                change = self.machine.lines.stopped.name
                amount = -self.valuer.value(account=account_b, line=line_b, on=on_b, where=where)
            self.legs[day].append((self._book(key=key, line=line, cause=change, amount=amount), change))

    def _book(self, *, key: Key, line: str, cause: str, amount: float, movement: Movement | None = None) -> int:
        """Append a non-zero entry, labelled by sign without a movement; its index, or -1 when nothing was booked."""
        if amount == 0:
            return -1
        day, seq = key
        self.entries.append(
            LedgerEntry(
                entity_id=self.account,
                line_id=line,
                date=day,
                seq=max(seq, 0),
                period=self.machine.grain.start(day),
                cause=cause,
                amount=amount,
                movement=movement or _sign(amount),
            )
        )
        return len(self.entries) - 1

    def _line_changes(self) -> None:
        """Count line changes, relabelling a same-date stop and start as a migration when the machine declares one."""
        lines = self.machine.lines
        if lines is None:
            return
        for day, group in self.legs.items():
            period = self.machine.grain.start(day)
            if lines.migration is None or {change for _, change in group} != {lines.added.name, lines.stopped.name}:
                for _, change in group:
                    self.tallies.transitions[(period, change)] += 1
                continue
            booked = [i for i, _ in group if i >= 0]
            movement = _sign(sum(self.entries[i].amount for i in booked))
            for i in booked:
                self.entries[i] = self.entries[i].model_copy(
                    update={"cause": lines.migration.name, "movement": movement}
                )
            self.tallies.transitions[(period, lines.migration.name)] += len(group)


def _before_date(key: Key) -> dt.date:
    """The lookup date before a step: the previous day for a dated-table step, else the step's own date."""
    day, seq = key
    return day - ONE_DAY if seq == TABLE_SEQ else day


def _shapley(*, players: list[str], value: Callable[[frozenset[str]], float]) -> list[tuple[str, float]]:
    """Exact Shapley values of `value` over `players`."""
    cache: dict[frozenset[str], float] = {}

    def v(coalition: frozenset[str]) -> float:
        if coalition not in cache:
            cache[coalition] = value(coalition)
        return cache[coalition]

    n = len(players)
    shares: list[tuple[str, float]] = []
    for player in players:
        others = [p for p in players if p != player]
        total = 0.0
        for size in range(n):
            weight = factorial(size) * factorial(n - size - 1) / factorial(n)
            for combo in combinations(others, size):
                coalition = frozenset(combo)
                total += weight * (v(coalition | {player}) - v(coalition))
        shares.append((player, total))
    return shares


def _histories(log: EventLog) -> dict[str, _History]:
    accounts: dict[str, list[AccountInterval]] = defaultdict(list)
    for r in log.accounts:
        accounts[r.account].append(r)
    lines: dict[str, dict[str, list[LineInterval]]] = defaultdict(lambda: defaultdict(list))
    for r in log.lines:
        lines[r.account][r.line].append(r)
    return {name: _History(accounts=rows, lines=lines[name]) for name, rows in accounts.items()}


def _periods(*, log: EventLog, histories: Mapping[str, _History], last_date: dt.date | None) -> list[dt.date]:
    if not histories or last_date is None:
        return []
    grain = log.machine.grain
    period, last = grain.start(min(h.start for h in histories.values())), grain.start(last_date)
    periods: list[dt.date] = []
    while period <= last:
        periods.append(period)
        period = grain.shift(period, 1)
    return periods


def aggregate_entries(*, entries: list[LedgerEntry], causes: list[Cause]) -> list[PeriodEntry]:
    """Entries summed per account × period × line × cause, in the order of `causes`."""
    position = {c.name: i for i, c in enumerate(causes)}
    totals: dict[tuple[str, dt.date, str, str], float] = defaultdict(float)
    for e in entries:
        totals[(e.entity_id, e.period, e.line_id, e.cause)] += e.amount
    order = sorted(totals, key=lambda k: (k[0], k[1], k[2], position[k[3]]))
    return [
        PeriodEntry(
            entity_id=account, line_id=line, period=period, cause=cause, amount=totals[(account, period, line, cause)]
        )
        for account, period, line, cause in order
    ]


def _close(
    *,
    log: EventLog,
    valuer: _Valuer,
    histories: Mapping[str, _History],
    periods: list[dt.date],
    period_entries: list[PeriodEntry],
) -> tuple[list[RollForward], list[AccountPeriod], Counter[tuple[dt.date, str]]]:
    """Roll-forwards, opening and closing states, and stocks at period start, for every account × period."""
    machine = log.machine
    grain = machine.grain
    by_period: dict[tuple[str, dt.date], list[PeriodEntry]] = defaultdict(list)
    for e in period_entries:
        by_period[(e.entity_id, e.period)].append(e)
    rolls: list[RollForward] = []
    states: list[AccountPeriod] = []
    stocks: Counter[tuple[dt.date, str]] = Counter()

    def at(history: _History, *, account: str, day: dt.date) -> tuple[float, str]:
        """Value and state after every step dated before `day`."""
        key = (day, BEFORE_DAY)
        row = history.account_at(key)
        where = f"Account {account!r} before {day}"
        value = sum(
            valuer.value(account=row, line=line, on=day - ONE_DAY, where=where)
            for line in history.lines_at(key).values()
        )
        return value, row.state if row else machine.initial

    for account, history in histories.items():
        for period in periods:
            end = grain.shift(period, 1)
            opening, opening_state = at(history, account=account, day=period)
            closing, closing_state = at(history, account=account, day=end)
            rolls.append(
                RollForward(
                    entity_id=account,
                    period=period,
                    opening=opening,
                    closing=closing,
                    entries=by_period[(account, period)],
                )
            )
            states.append(
                AccountPeriod(
                    entity_id=account,
                    period=period,
                    opening_state=opening_state,
                    closing_state=closing_state,
                    valued_before=any(r.valid_from < period and r.state in valuer.valued for r in history.accounts),
                )
            )
            if history.start < period:
                stocks[(period, opening_state)] += 1
    return rolls, states, stocks


def _counts(
    *,
    machine: StateMachine,
    causes: Mapping[str, int],
    tallies: _Tallies,
    stocks: Counter[tuple[dt.date, str]],
) -> Counts:
    states = {s.name: i for i, s in enumerate(machine.states)}
    return Counts(
        transitions=[
            TransitionCount(period=p, cause=c, count=n)
            for (p, c), n in sorted(tallies.transitions.items(), key=lambda i: (i[0][0], causes[i[0][1]]))
        ],
        stocks=[
            StateStock(period=p, state=s, count=n)
            for (p, s), n in sorted(stocks.items(), key=lambda i: (i[0][0], states[i[0][1]]))
        ],
        cohorts=[
            CohortSize(state=s, entry_period=p, size=n)
            for (s, p), n in sorted(tallies.cohorts.items(), key=lambda i: (states[i[0][0]], i[0][1]))
        ],
        cohort_transitions=[
            CohortTransitionCount(transition=t, entry_period=e, period=p, count=n)
            for (t, e, p), n in sorted(
                tallies.cohort_transitions.items(), key=lambda i: (causes[i[0][0]], i[0][1], i[0][2])
            )
        ],
    )


def _sign(amount: float) -> Movement | None:
    if amount > 0:
        return Movement.EXPANSION
    if amount < 0:
        return Movement.CONTRACTION
    return None
