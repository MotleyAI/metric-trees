"""The ledger: every change of every line attributed to causes, closing per account and period."""

import datetime as dt
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from itertools import combinations
from math import factorial
from typing import final

from pydantic import BaseModel

from metric_trees.models import (
    RESIDUAL,
    Cause,
    CauseGrouping,
    LedgerEntry,
    LookupTable,
    Movement,
    PeriodEntry,
    RateBasis,
    RollForward,
    StateMachine,
    Transition,
)
from metric_trees.steps import AccountChange, Key, LineStep, StepLog

BEFORE_DAY = -2  # a key before every step of its date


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

    machine: StateMachine
    as_of: dt.date | None = None  # the as-of date of the read; later stages query the store as of it
    causes: list[Cause]  # in display order; readers take causes from here, not from the machine
    grouping: CauseGrouping | None = None  # the grouping applied, if any
    translated: bool = False  # in the reporting currency rather than each account's own
    periods: list[dt.date]
    entries: list[LedgerEntry]
    period_entries: list[PeriodEntry]
    roll_forwards: list[RollForward]
    account_periods: list[AccountPeriod]
    counts: Counts


@final
class _History:
    """One account's changes and line steps, queried by step key."""

    def __init__(self, *, accounts: list[AccountChange], lines: Mapping[str, list[LineStep]]):
        self.accounts = accounts
        self._account_keys = [r.key for r in accounts]
        self.lines = dict(lines)
        self._line_keys = {name: [s.key for s in steps] for name, steps in lines.items()}

    @property
    def start(self) -> dt.date:
        return self.accounts[0].date

    def keys(self) -> set[Key]:
        return set(self._account_keys) | {k for keys in self._line_keys.values() for k in keys}

    def state_at(self, key: Key) -> str | None:
        i = bisect_right(self._account_keys, key)
        return self.accounts[i - 1].state if i else None

    def line_at(self, *, line: str, key: Key) -> LineStep | None:
        """The line's levels after every step up to `key`; None while it is not present."""
        i = bisect_right(self._line_keys[line], key)
        step = self.lines[line][i - 1] if i else None
        return None if step is None or step.stopped else step

    def lines_at(self, key: Key) -> dict[str, LineStep]:
        present = {name: self.line_at(line=name, key=key) for name in self.lines}
        return {name: step for name, step in present.items() if step is not None}


@final
class _Valuer:
    """Line values and their attribution to changed inputs."""

    def __init__(self, *, steps: StepLog):
        self.steps = steps
        machine = steps.machine
        self.valued = machine.valued_states
        self.expression = machine.expression
        self.terms = [t.name for t in machine.input_terms]
        self.lookups = [(t.name, t.lookup) for t in machine.value_terms if t.lookup is not None]
        self.keys = [a.name for a in machine.key_attributes]
        self.tables = machine.tables

    def formula(
        self, *, terms: Mapping[str, float | None], lookups: Mapping[str, Mapping[str, float]], where: str
    ) -> float:
        values = dict(terms)
        try:
            for name, lookup in self.lookups:
                values[name] = lookups[lookup.table][lookup.column]
            return self.expression.evaluate(values=values)
        except ValueError as e:
            raise ValueError(f"{where}: {e}") from e

    def value(self, *, state: str | None, line: LineStep | None, where: str) -> float:
        if line is None or state not in self.valued:
            return 0.0
        if line.booked_value is not None:
            return line.booked_value
        return self.formula(terms=line.terms, lookups=line.lookups, where=where)

    def split(self, *, state: str, before: LineStep, after: LineStep, where: str) -> list[tuple[str, float]]:
        """(cause, amount) for a line present before and after an in-state step."""
        changed = {t.name: _changed_keys(table=t, before=before, after=after) for t in self.tables}
        inputs = self._inputs(before=before, after=after, changed=changed)
        booked = before.booked_value is not None or after.booked_value is not None
        if not inputs and not booked:
            return []

        def formula(chosen: frozenset[str]) -> float:
            terms = {t: (after if t in chosen else before).terms[t] for t in self.terms}
            lookups = self._lookups(before=before, after=after, changed=changed, chosen=chosen)
            return self.formula(terms=terms, lookups=lookups, where=where)

        shares = _shapley(players=inputs, value=formula)
        formula_change = formula(frozenset(inputs)) - formula(frozenset())
        change = self.value(state=state, line=after, where=where) - self.value(state=state, line=before, where=where)
        return [*shares, (RESIDUAL, change - formula_change)]

    def _inputs(self, *, before: LineStep, after: LineStep, changed: Mapping[str, list[str]]) -> list[str]:
        """Changed terms, changed key attributes, and dated tables whose row changed under unchanged keys."""
        inputs = [t for t in self.terms if before.terms[t] != after.terms[t]]
        inputs += [a for a in self.keys if before.attributes.get(a) != after.attributes.get(a)]
        return inputs + [
            t.name
            for t in self.tables
            if t.dated and not changed[t.name] and before.lookups[t.name] != after.lookups[t.name]
        ]

    def _lookups(
        self, *, before: LineStep, after: LineStep, changed: Mapping[str, list[str]], chosen: frozenset[str]
    ) -> dict[str, dict[str, float]]:
        """Each table's columns for a coalition: a combination row where its keys changed, else before or after."""
        out: dict[str, dict[str, float]] = {}
        for table in self.tables:
            if changed[table.name]:
                values = tuple(str((after if k in chosen else before).attributes.get(k)) for k in table.keys)
                rows = self.steps.combination_rows[(after.account, after.line, after.key, table.name)]
                out[table.name] = rows[values]
            else:
                out[table.name] = (after if table.name in chosen else before).lookups[table.name]
        return out


def _changed_keys(*, table: LookupTable, before: LineStep, after: LineStep) -> list[str]:
    return [k for k in table.keys if before.attributes.get(k) != after.attributes.get(k)]


def compute_ledger(steps: StepLog) -> Ledger:
    """Attribute every step of every account to causes, and close every account × period."""
    machine = steps.machine
    valuer = _Valuer(steps=steps)
    histories = _histories(steps)
    causes = {c.name: i for i, c in enumerate(machine.causes)}
    tallies = _Tallies()
    entries: list[LedgerEntry] = []
    valued_from: dict[str, dt.date | None] = {}
    for account, history in histories.items():
        account_steps = _AccountSteps(account=account, history=history, valuer=valuer, causes=causes, tallies=tallies)
        entries += account_steps.run(sorted(history.keys()))
        valued_from[account] = account_steps.valued_from
    last_date = steps.last_date if steps.through is None else steps.through
    periods = _periods(machine=machine, histories=histories, last_date=last_date)
    period_entries = aggregate_entries(entries=entries, causes=machine.causes)
    roll_forwards, account_periods, stocks = _close(
        machine=machine,
        valuer=valuer,
        histories=histories,
        valued_from=valued_from,
        periods=periods,
        period_entries=period_entries,
    )
    return Ledger(
        machine=machine,
        as_of=steps.as_of,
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


_Snapshot = tuple[str, dict[str, LineStep]]  # the account's state and present lines after a step


@final
class _AccountSteps:
    """One account's steps booked as entries, with their counts added to the tallies."""

    def __init__(
        self, *, account: str, history: _History, valuer: _Valuer, causes: Mapping[str, int], tallies: _Tallies
    ):
        self.account = account
        self.history = history
        self.valuer = valuer
        self.machine = valuer.steps.machine
        self.causes = causes
        self.tallies = tallies
        self.entries: list[LedgerEntry] = []
        self.legs: dict[dt.date, list[tuple[int, str]]] = defaultdict(list)  # date → (entry index or -1, change)
        self.entered: dict[str, dt.date] = {}  # state → period the account last entered it
        self.valued_from: dt.date | None = None  # first date in a valued state, passed through or recorded

    def run(self, keys: list[Key]) -> list[LedgerEntry]:
        before: _Snapshot = (self.machine.initial, {})
        for key in keys:
            after: _Snapshot = (self.history.state_at(key) or self.machine.initial, self.history.lines_at(key))
            state_b, state_a = before[0], after[0]
            if state_b != state_a:
                self._transition(key=key, before=before, after=after, states=(state_b, state_a))
            elif state_a in self.valuer.valued:
                self._in_state(key=key, before=before, after=after)
            if state_a in self.valuer.valued:
                self.valued_from = self.valued_from or key[0]
            before = after
        self._line_changes()
        return self.entries

    def _transition(self, *, key: Key, before: _Snapshot, after: _Snapshot, states: tuple[str, str]) -> None:
        """Book along the pair's path, cut at its unvalued states; a stretch's change goes to its last transition."""
        day = key[0]
        source, target = states
        path = self._path(day=day, source=source, target=target)
        period = self.machine.grain.start(day)
        for transition in path:
            self._count(transition=transition, period=period)
        if any(t.target in self.valuer.valued for t in path[:-1]):
            self.valued_from = self.valued_from or day
        lines = sorted(before[1].keys() | after[1].keys())
        start = {line: self._value(state=source, snapshot=before, line=line, day=day) for line in lines}
        end = {line: self._value(state=target, snapshot=after, line=line, day=day) for line in lines}
        stretches = _stretches(path=path, valued=self.valuer.valued)
        for i, stretch in enumerate(stretches):
            last = stretch[-1]
            for line in lines:
                amount = (end[line] if i == len(stretches) - 1 else 0.0) - (start[line] if i == 0 else 0.0)
                _ = self._book(key=key, line=line, cause=last.name, amount=amount, movement=last.movement)

    def _path(self, *, day: dt.date, source: str, target: str) -> list[Transition]:
        """The declared transition of the pair, or its path when the read accepts transition paths."""
        where = f"Account {self.account!r} on {day}"
        if not self.valuer.steps.transition_paths:
            transition = self.machine.transition(source=source, target=target)
            if transition is None:
                raise ValueError(f"{where}: no declared transition from {source!r} to {target!r}")
            return [transition]
        try:
            return self.machine.path(source=source, target=target)
        except ValueError as e:
            raise ValueError(f"{where}: {e}") from e

    def _count(self, *, transition: Transition, period: dt.date) -> None:
        """The transition and its entry-cohort tallies, as if it were its own step."""
        self.tallies.transitions[(period, transition.name)] += 1
        if transition.rate_basis is RateBasis.ENTRY_COHORT:
            entry = self.entered.get(transition.source, self.machine.grain.start(self.history.start))
            self.tallies.cohort_transitions[(transition.name, entry, period)] += 1
        target = transition.target
        if any(t.source == target and t.rate_basis is RateBasis.ENTRY_COHORT for t in self.machine.transitions):
            self.entered[target] = period
            self.tallies.cohorts[(target, period)] += 1

    def _value(self, *, state: str, snapshot: _Snapshot, line: str, day: dt.date) -> float:
        where = f"Account {self.account!r} line {line!r} on {day}"
        return self.valuer.value(state=state, line=snapshot[1].get(line), where=where)

    def _in_state(self, *, key: Key, before: _Snapshot, after: _Snapshot) -> None:
        """Lines added or stopped go to the line changes; other lines' changes are split over their inputs."""
        (state, lines_b), (_, lines_a) = before, after
        day = key[0]
        for line in sorted(lines_b.keys() | lines_a.keys()):
            where = f"Account {self.account!r} line {line!r} on {day}"
            line_b, line_a = lines_b.get(line), lines_a.get(line)
            if line_b is not None and line_a is not None:
                if line_b is line_a:
                    continue
                split = self.valuer.split(state=state, before=line_b, after=line_a, where=where)
                for cause, amount in sorted(split, key=lambda s: self.causes[s[0]]):
                    _ = self._book(key=key, line=line, cause=cause, amount=amount)
                continue
            assert self.machine.lines is not None  # implicit lines never start or stop
            if line_b is None:
                change = self.machine.lines.added.name
                amount = self.valuer.value(state=state, line=line_a, where=where)
            else:
                change = self.machine.lines.stopped.name
                amount = -self.valuer.value(state=state, line=line_b, where=where)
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


def _stretches(*, path: list[Transition], valued: set[str]) -> list[list[Transition]]:
    """The path cut at its intermediate unvalued states."""
    stretches: list[list[Transition]] = [[]]
    for transition in path:
        if stretches[-1] and stretches[-1][-1].target not in valued:
            stretches.append([])
        stretches[-1].append(transition)
    return stretches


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


def _histories(steps: StepLog) -> dict[str, _History]:
    lines: dict[str, dict[str, list[LineStep]]] = defaultdict(dict)
    for (account, line), rows in steps.line_steps.items():
        lines[account][line] = rows
    return {
        account: _History(accounts=rows, lines=lines.get(account, {}))
        for account, rows in steps.account_changes.items()
    }


def _periods(*, machine: StateMachine, histories: Mapping[str, _History], last_date: dt.date | None) -> list[dt.date]:
    if not histories or last_date is None:
        return []
    grain = machine.grain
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
    machine: StateMachine,
    valuer: _Valuer,
    histories: Mapping[str, _History],
    valued_from: Mapping[str, dt.date | None],
    periods: list[dt.date],
    period_entries: list[PeriodEntry],
) -> tuple[list[RollForward], list[AccountPeriod], Counter[tuple[dt.date, str]]]:
    """Roll-forwards, opening and closing states, and stocks at period start, for every account × period."""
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
        state = history.state_at(key) or machine.initial
        where = f"Account {account!r} before {day}"
        lines = history.lines_at(key).values()
        return sum(valuer.value(state=state, line=line, where=where) for line in lines), state

    for account, history in histories.items():
        first_valued = valued_from[account]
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
                    valued_before=first_valued is not None and first_valued < period,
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
