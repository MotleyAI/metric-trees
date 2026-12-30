"""Dated input: account and line intervals plus lookup rows, validated against a state machine."""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping
from itertools import groupby, pairwise

from pydantic import BaseModel, PrivateAttr, model_validator

from metric_trees.models import NONE_SEGMENT, Level, LookupTable, StateMachine

ACCOUNT_FIELDS = ("account", "valid_from", "valid_to", "seq", "state", "recorded_at")
LINE_FIELDS = ("account", "line", "valid_from", "valid_to", "seq", "recorded_at", "booked_value")
LOOKUP_FIELDS = ("valid_from", "valid_to", "recorded_at")


class AccountInterval(BaseModel):
    """An account's state and attributes over [valid_from, valid_to); its start is an event."""

    account: str
    valid_from: dt.date
    valid_to: dt.date | None = None
    seq: int = 0  # order of same-day events
    state: str
    attributes: dict[str, str | None] = {}
    recorded_at: dt.date | None = None


class LineInterval(BaseModel):
    """A line's input terms and attributes over [valid_from, valid_to); a gap means the line stopped."""

    account: str
    line: str
    valid_from: dt.date
    valid_to: dt.date | None = None
    seq: int = 0
    terms: dict[str, float | None] = {}
    attributes: dict[str, str | None] = {}
    booked_value: float | None = None  # overrides the formula; the difference is booked as residual
    recorded_at: dt.date | None = None


class LookupRow(BaseModel):
    """A lookup table row; a dated row applies from valid_from until the next visible row for its keys."""

    table: str
    keys: dict[str, str]
    columns: dict[str, float]
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None  # kept as given, not used
    recorded_at: dt.date | None = None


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


_Rows = list[tuple[dt.date, dict[str, float]]]
_Slot = tuple[str, tuple[str, ...], dt.date | None]  # table, key values, valid_from (None when undated)


class EventLog(BaseModel):
    """The rows visible as of `as_of` (all rows when None), sorted and validated against the machine."""

    machine: StateMachine
    accounts: list[AccountInterval] = []
    lines: list[LineInterval] = []
    lookups: list[LookupRow] = []
    as_of: dt.date | None = None

    _index: dict[tuple[str, tuple[str | None, ...]], _Rows] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> "EventLog":
        if self.as_of is not None:
            self.accounts = [r for r in self.accounts if _visible(recorded_at=r.recorded_at, as_of=self.as_of)]
            self.lines = [r for r in self.lines if _visible(recorded_at=r.recorded_at, as_of=self.as_of)]
            self.lookups = [r for r in self.lookups if _visible(recorded_at=r.recorded_at, as_of=self.as_of)]
        self.accounts = sorted(self.accounts, key=lambda r: (r.account, r.valid_from, r.seq))
        self.lines = sorted(self.lines, key=lambda r: (r.account, r.line, r.valid_from, r.seq))
        self.lookups = self._resolve_lookups()
        self._check_accounts()
        self._check_lines()
        self._check_lookups_resolve()
        return self

    def lookup(self, *, table: str, keys: Mapping[str, str | None], on: dt.date | None = None) -> dict[str, float]:
        """The table's columns at `keys`, as of `on` for a dated table."""
        definition = next(t for t in self.machine.tables if t.name == table)
        wanted = {k: keys.get(k) for k in definition.keys}
        rows = self._index.get((table, tuple(wanted.values())))
        if rows and definition.dated:
            if on is None:
                raise ValueError(f"Table {table!r} is dated, so a lookup needs a date")
            rows = [r for r in rows if r[0] <= on]
        if not rows:
            when = f" on {on}" if definition.dated else ""
            raise ValueError(f"No {table!r} row for {wanted}{when}")
        return rows[-1][1]

    @property
    def table_dates(self) -> list[dt.date]:
        """Dates on which a dated table has a new visible row."""
        dated = {t.name for t in self.machine.dated_tables}
        return sorted({r.valid_from for r in self.lookups if r.table in dated and r.valid_from is not None})

    @classmethod
    def from_rows(
        cls,
        *,
        machine: StateMachine,
        accounts: Iterable[Mapping[str, object]],
        lines: Iterable[Mapping[str, object]],
        tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
        as_of: dt.date | None = None,
    ) -> "EventLog":
        """Build from flat rows (e.g. `csv.DictReader`): fixed fields plus one column per term or attribute."""
        account_attributes = [a.name for a in machine.attributes_at(Level.ACCOUNT)]
        line_attributes = [a.name for a in machine.attributes_at(Level.LINE)]
        terms = [t.name for t in machine.input_terms]
        account_rows: list[AccountInterval] = []
        for i, raw in enumerate(accounts):
            row = _clean(raw)
            _known_columns(kind="account", index=i, row=row, known={*ACCOUNT_FIELDS, *account_attributes})
            attributes = {a: _text(row[a]) for a in account_attributes if a in row}
            account_rows.append(
                AccountInterval.model_validate(_fields(row=row, names=ACCOUNT_FIELDS) | {"attributes": attributes})
            )
        line_rows: list[LineInterval] = []
        for i, raw in enumerate(lines):
            row = _clean(raw)
            _known_columns(kind="line", index=i, row=row, known={*LINE_FIELDS, *terms, *line_attributes})
            extra = {
                "terms": {t: row[t] for t in terms if t in row},
                "attributes": {a: _text(row[a]) for a in line_attributes if a in row},
            }
            line_rows.append(LineInterval.model_validate(_fields(row=row, names=LINE_FIELDS) | extra))
        lookup_rows: list[LookupRow] = []
        definitions = {t.name: t for t in machine.tables}
        for name, rows in (tables or {}).items():
            table = definitions.get(name)
            if table is None:
                raise ValueError(f"Rows given for undeclared table {name!r}")
            for i, raw in enumerate(rows):
                row = _clean(raw)
                _known_columns(kind=f"{name!r}", index=i, row=row, known={*LOOKUP_FIELDS, *table.keys, *table.columns})
                fields: dict[str, object] = {
                    "table": name,
                    "keys": {k: _text(row.get(k)) for k in table.keys},
                    "columns": {c: row.get(c) for c in table.columns},
                }
                lookup_rows.append(LookupRow.model_validate(fields | _fields(row=row, names=LOOKUP_FIELDS)))
        return cls(machine=machine, accounts=account_rows, lines=line_rows, lookups=lookup_rows, as_of=as_of)

    @classmethod
    def from_snapshot(
        cls,
        *,
        machine: StateMachine,
        accounts: Iterable[AccountSnapshot],
        lines: Iterable[LineSnapshot] = (),
        lookups: Iterable[LookupRow] = (),
        as_of: dt.date | None = None,
    ) -> "EventLog":
        """Each period-end row becomes an interval from the period's first day, seq 0."""
        accounts, lines = list(accounts), list(lines)
        grain = machine.grain
        for s in [*accounts, *lines]:
            if grain.start(s.period) != s.period:
                raise ValueError(f"Snapshot period {s.period} of {s.account!r} is not the start of a {grain.value}")
        last: dict[str, dt.date] = {}
        for s in accounts:
            last[s.account] = max(last.get(s.account, s.period), s.period)

        def end(*, account: str, period: dt.date) -> dt.date | None:
            return None if period >= last.get(account, period) else grain.shift(period, 1)

        return cls(
            machine=machine,
            accounts=[
                AccountInterval(
                    account=s.account,
                    valid_from=s.period,
                    valid_to=end(account=s.account, period=s.period),
                    state=s.state,
                    attributes=s.attributes,
                )
                for s in accounts
            ],
            lines=[
                LineInterval(
                    account=s.account,
                    line=s.line,
                    valid_from=s.period,
                    valid_to=end(account=s.account, period=s.period),
                    terms=s.terms,
                    attributes=s.attributes,
                    booked_value=s.booked_value,
                )
                for s in lines
            ],
            lookups=list(lookups),
            as_of=as_of,
        )

    def _resolve_lookups(self) -> list[LookupRow]:
        tables = {t.name: t for t in self.machine.tables}
        chosen: dict[_Slot, LookupRow] = {}
        for row in self.lookups:
            table = _check_lookup_row(row=row, tables=tables)
            valid_from = row.valid_from if table.dated else None
            slot = (row.table, tuple(row.keys[k] for k in table.keys), valid_from)
            current = chosen.get(slot)
            if current is not None and current.recorded_at == row.recorded_at:
                raise ValueError(
                    f"Two {row.table!r} rows for {row.keys} from {valid_from} share recorded_at {row.recorded_at}"
                )
            if current is None or _recorded(row) > _recorded(current):
                chosen[slot] = row
        index: dict[tuple[str, tuple[str | None, ...]], _Rows] = defaultdict(list)
        for (table, keys, valid_from), row in sorted(chosen.items(), key=lambda item: _slot_order(item[0])):
            index[(table, keys)].append((valid_from or dt.date.min, row.columns))
        self._index = dict(index)
        return [chosen[slot] for slot in sorted(chosen, key=_slot_order)]

    def _check_accounts(self) -> None:
        states = {s.name for s in self.machine.states}
        attributes = {a.name for a in self.machine.attributes_at(Level.ACCOUNT)}
        for r in self.accounts:
            where = f"Account {r.account!r} from {r.valid_from}"
            if r.state not in states:
                raise ValueError(f"{where}: unknown state {r.state!r}")
            _refuse(where=where, problem="unknown account attribute(s)", names=set(r.attributes) - attributes)
            _refuse_reserved(where=where, attributes=r.attributes)
            _check_order(where=where, interval=r)
        for account, group in groupby(self.accounts, key=lambda r: r.account):
            _check_contiguous(account=account, rows=list(group))

    def _check_lines(self) -> None:
        starts = {r.account: r.valid_from for r in reversed(self.accounts)}
        terms = {t.name for t in self.machine.input_terms}
        nullable = self.machine.expression.nullable
        attributes = {a.name for a in self.machine.attributes_at(Level.LINE)}
        for r in self.lines:
            where = f"Line {r.line!r} of account {r.account!r} from {r.valid_from}"
            if r.account not in starts:
                raise ValueError(f"{where}: the account has no intervals")
            if r.valid_from < starts[r.account]:
                raise ValueError(f"{where}: starts before the account's first interval on {starts[r.account]}")
            _refuse(where=where, problem="unknown or looked-up term(s)", names=set(r.terms) - terms)
            _refuse(where=where, problem="missing term(s)", names=terms - set(r.terms))
            nulls = {t for t, v in r.terms.items() if v is None and t not in nullable}
            _refuse(where=where, problem="null term(s) read outside coalesce", names=nulls)
            _refuse(where=where, problem="unknown line attribute(s)", names=set(r.attributes) - attributes)
            _refuse_reserved(where=where, attributes=r.attributes)
            _check_order(where=where, interval=r)
        for (account, line), group in groupby(self.lines, key=lambda r: (r.account, r.line)):
            if any(b.valid_to is None or b.valid_to > a.valid_from for b, a in pairwise(group)):
                raise ValueError(f"Line {line!r} of account {account!r} has overlapping intervals")
        if self.machine.lines is None:
            self._check_implicit_lines(starts=starts)

    def _check_implicit_lines(self, *, starts: dict[str, dt.date]) -> None:
        lineless = sorted(set(starts) - {r.account for r in self.lines})
        if lineless:
            raise ValueError(f"Account(s) {lineless} have no line; a machine without lines needs one per account")
        for account, group in groupby(self.lines, key=lambda r: r.account):
            rows = list(group)
            names = sorted({r.line for r in rows})
            if len(names) > 1:
                raise ValueError(f"Account {account!r} has lines {names}, but the machine declares no lines")
            contiguous = all(before.valid_to == after.valid_from for before, after in pairwise(rows))
            if rows[0].valid_from != starts[account] or not contiguous or rows[-1].valid_to is not None:
                raise ValueError(
                    f"Line {names[0]!r} of account {account!r} starts late or stops, "
                    + "but the machine declares no lines, so line changes cannot occur"
                )

    def _check_lookups_resolve(self) -> None:
        tables = sorted({t.lookup.table for t in self.machine.value_terms if t.lookup})
        if not tables:
            return
        accounts: dict[str, list[AccountInterval]] = defaultdict(list)
        for r in self.accounts:
            accounts[r.account].append(r)
        for line in self.lines:
            for account in accounts[line.account]:
                if not _overlap(
                    a=(account.valid_from, account.valid_to),
                    b=(line.valid_from, line.valid_to),
                ):
                    continue
                keys = account.attributes | line.attributes
                on = max(account.valid_from, line.valid_from)
                for table in tables:
                    try:
                        _ = self.lookup(table=table, keys=keys, on=on)
                    except ValueError as e:
                        raise ValueError(f"Line {line.line!r} of account {line.account!r} on {on}: {e}") from e


def _check_lookup_row(*, row: LookupRow, tables: Mapping[str, LookupTable]) -> LookupTable:
    table = tables.get(row.table)
    if table is None:
        raise ValueError(f"Lookup row for undeclared table {row.table!r}")
    if set(row.keys) != set(table.keys):
        raise ValueError(f"Lookup row for {row.table!r} has keys {sorted(row.keys)}, expected {table.keys}")
    if set(row.columns) != set(table.columns):
        raise ValueError(f"Lookup row for {row.table!r} has columns {sorted(row.columns)}, expected {table.columns}")
    if table.dated and row.valid_from is None:
        raise ValueError(f"Lookup row for dated table {row.table!r} at {row.keys} has no valid_from")
    return table


def _check_contiguous(*, account: str, rows: list[AccountInterval]) -> None:
    """Each interval starts where the previous one ends, and the last is open."""
    for before, after in pairwise(rows):
        if before.valid_to is None or before.valid_to > after.valid_from:
            raise ValueError(f"Account {account!r} has overlapping intervals from {after.valid_from}")
        if before.valid_to < after.valid_from:
            raise ValueError(f"Account {account!r} has a gap from {before.valid_to} to {after.valid_from}")
    if rows[-1].valid_to is not None:
        raise ValueError(f"Account {account!r} ends on {rows[-1].valid_to}; its last interval must be open")


def _refuse(*, where: str, problem: str, names: set[str]) -> None:
    if names:
        raise ValueError(f"{where}: {problem} {sorted(names)}")


def _refuse_reserved(*, where: str, attributes: Mapping[str, str | None]) -> None:
    names = {a for a, v in attributes.items() if v == NONE_SEGMENT}
    _refuse(where=where, problem=f"attribute(s) set to the reserved value {NONE_SEGMENT!r}", names=names)


def _visible(*, recorded_at: dt.date | None, as_of: dt.date) -> bool:
    return recorded_at is None or recorded_at <= as_of


def _recorded(row: LookupRow) -> dt.date:
    return row.recorded_at or dt.date.min


def _slot_order(slot: _Slot) -> tuple[str, tuple[str, ...], dt.date]:
    table, keys, valid_from = slot
    return table, keys, valid_from or dt.date.min


def _check_order(*, where: str, interval: AccountInterval | LineInterval) -> None:
    if interval.valid_to is not None and interval.valid_to < interval.valid_from:
        raise ValueError(f"{where}: valid_to {interval.valid_to} is before valid_from")


def _overlap(*, a: tuple[dt.date, dt.date | None], b: tuple[dt.date, dt.date | None]) -> bool:
    """Whether two half-open intervals share a day; a zero-length interval [d, d) is the day d."""

    def covers(interval: tuple[dt.date, dt.date | None], day: dt.date) -> bool:
        start, end = interval
        return start <= day and (end is None or day < end or start == end == day)

    if a[0] == a[1]:
        return covers(b, a[0])
    if b[0] == b[1]:
        return covers(a, b[0])
    return (a[1] is None or b[0] < a[1]) and (b[1] is None or a[0] < b[1])


def _clean(row: Mapping[str, object]) -> dict[str, object]:
    """Empty strings are nulls."""
    return {k: (None if isinstance(v, str) and v == "" else v) for k, v in row.items()}


def _known_columns(*, kind: str, index: int, row: Mapping[str, object], known: set[str]) -> None:
    unknown = sorted(set(row) - known)
    if unknown:
        raise ValueError(f"{kind} row {index}: unknown column(s) {unknown}")


def _fields(*, row: Mapping[str, object], names: Iterable[str]) -> dict[str, object]:
    return {n: row[n] for n in names if row.get(n) is not None}


def _text(value: object) -> str | None:
    return None if value is None else str(value)
