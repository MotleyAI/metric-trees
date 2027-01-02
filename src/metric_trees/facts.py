"""A period ledger and the period-start state of every account and line, as DuckDB tables with a SLayer store."""

import datetime as dt
import hashlib
import json
import re
import shutil
import warnings
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import cast, final

import duckdb
from pydantic import BaseModel, field_serializer
from slayer.async_utils import run_sync
from slayer.core.errors import AssociatedGrainWarning
from slayer.core.models import DatasourceConfig, SlayerDataset
from slayer.storage.yaml_storage import YAMLStorage

from metric_trees.items import Item, PassedThrough, Population, Shape, items, passed_causes
from metric_trees.ledger import Ledger, cohort_states, formula_value, line_value
from metric_trees.models import (
    LINES_COUNT,
    PERIODS_IN_STATE,
    RESERVED_NAMES,
    CauseKind,
    Level,
    Role,
    StateMachine,
)
from metric_trees.source.contract import ACCOUNTS, META, Json
from metric_trees.source.queries import Query
from metric_trees.source.reader import Source
from metric_trees.source.run import Row, Runner, open_store
from metric_trees.steps import AccountChange, LineStep
from metric_trees.translate import Rates

DATABASE, MODEL, STORE = "facts.duckdb", "facts.json", "store"
DATASOURCE = "facts"
ACCOUNT_PERIODS, STATE_PERIODS, LINE_PERIODS = "account_periods", "state_periods", "line_periods"
COHORT_PERIODS, TAKINGS = "cohort_periods", "takings"
PRICE, QUANTITY = "price__", "quantity__"  # prefixes of a term's price and quantity columns
TOLERANCE = 1e-6
KEYS = {
    ACCOUNT_PERIODS: ["account", "period"],
    STATE_PERIODS: ["account", "period", "state"],
    LINE_PERIODS: ["account", "line", "period"],
    COHORT_PERIODS: ["account", "cohort", "period"],
    TAKINGS: ["account", "line", "period", "item"],
}
UNITS = "units"  # the stage of a split query with one row per population unit and its eligibility

_SLAYER_TYPES = {"VARCHAR": "String", "DOUBLE": "Float", "BIGINT": "Integer", "DATE": "Date", "BOOLEAN": "Boolean"}

Columns = dict[str, str]  # name → DuckDB type
Record = dict[str, object]


class Facts(BaseModel):
    """Facts written to a target directory, as saved there."""

    target: Path
    machine: StateMachine
    periods: list[dt.date]
    as_of: dt.date | None
    translated: bool
    ledger: str  # the digest of the ledger the facts were written from
    passed_through: list[PassedThrough] = []
    fields: list[str] = []  # the grouping fields on account_periods, from the source store

    @field_serializer("target")
    def _target(self, target: Path) -> str:
        return str(target)

    @classmethod
    def load(cls, target: str | Path) -> "Facts":
        return cls.model_validate_json((Path(target) / MODEL).read_text())

    @property
    def store(self) -> Path:
        """The facts' SLayer store, refused once the target holds other facts."""
        model = self.target / MODEL
        if not model.is_file() or Facts.load(self.target) != self:
            raise ValueError(f"The facts at {self.target} were replaced since: load them again")
        return self.target / STORE

    @property
    def items(self) -> list[Item]:
        return items(self.machine)


def ledger_digest(ledger: Ledger) -> str:
    """A digest of the ledger's periods, period entries, grouping, translation and as-of date."""
    rows = [(e.entity_id, e.line_id, str(e.period), e.cause, round(e.amount, 6)) for e in ledger.period_entries]
    grouping = ledger.grouping.name if ledger.grouping else None
    periods = [str(p) for p in ledger.periods]
    text = json.dumps([periods, rows, grouping, ledger.translated, str(ledger.as_of)])
    return hashlib.sha256(text.encode()).hexdigest()


def write_facts(*, ledger: Ledger, storage: str | Path, target: str | Path) -> Facts:
    """Write the period ledger's facts and their store into `target`, replacing facts already there."""
    if not ledger.period_steps:
        raise ValueError("The facts need a period read: compute the ledger from read_steps(..., period_steps=True)")
    if ledger.grouping is not None:
        raise ValueError(f"The ledger is grouped by {ledger.grouping.name!r}: write the facts before grouping")
    machine = ledger.machine
    _check_machine(machine)
    rates = Rates.read(storage=storage, machine=machine, as_of=ledger.as_of) if ledger.translated else None
    source = Source(storage=storage, machine=machine, as_of=ledger.as_of)
    grouping = _grouping_fields(storage)
    through = ledger.periods[-1] if ledger.periods else None
    builder = _Builder(
        ledger=ledger,
        changes=source.changes(),
        lines=source.read(through=through, period_steps=True).line_steps,
        rates=rates,
    )
    tables = builder.tables()
    _check_grouping_fields(fields=grouping, machine=machine, tables=tables)
    root = Path(target)
    root.mkdir(parents=True, exist_ok=True)
    for old in (root / DATABASE, root / MODEL):
        old.unlink(missing_ok=True)
    shutil.rmtree(root / STORE, ignore_errors=True)
    _write_tables(database=root / DATABASE, tables=tables)
    columns = {name: columns for name, (columns, _) in tables.items()}
    _write_store(root=root, machine=machine, columns=columns, grouping=grouping)
    facts = Facts(
        target=root,
        machine=machine,
        periods=ledger.periods,
        as_of=ledger.as_of,
        translated=ledger.translated,
        ledger=ledger_digest(ledger),
        passed_through=_passed_through(ledger),
        fields=[str(f["name"]) for f in grouping],
    )
    _check_grouping_reads(facts=facts, store=root / STORE)  # the model is saved only once the checks pass
    _check_conditions(facts=facts, store=root / STORE)
    _ = (root / MODEL).write_text(facts.model_dump_json(indent=2))
    return facts


def _check_machine(machine: StateMachine) -> None:
    """Refuse an endogenous term read only inside coalesce, and names that clash with the facts' own columns."""
    nullable = sorted(t for t in _quantity_terms(machine) if t in machine.expression.nullable)
    if nullable:
        raise ValueError(f"The facts cannot price endogenous term(s) {nullable}, read only inside coalesce")
    lines = {"account", "line", "period", "state", "entered", "value", PERIODS_IN_STATE, LINES_COUNT}
    takings = {"item", "amount", "at_start", "cohort", "source", "entry_period", "age", "destination", "base"}
    names = [(a.name, lines | takings) for a in machine.attributes] + [(t.name, lines) for t in machine.input_terms]
    clashes = sorted(n for n, own in names if n in own or n.startswith((PRICE, QUANTITY)))
    if clashes:
        raise ValueError(f"Attribute or term name(s) {clashes} clash with the facts' own columns")


def _quantity_terms(machine: StateMachine) -> list[str]:
    """The endogenous terms the lines carry: the quantities of the split."""
    return [t.name for t in machine.input_terms if t.role is Role.ENDOGENOUS]


def _passed_through(ledger: Ledger) -> list[PassedThrough]:
    passed = {c.name: c for c in passed_causes(causes=ledger.causes, machine=ledger.machine)}
    sums: dict[tuple[str, dt.date], float] = defaultdict(float)
    for e in ledger.period_entries:
        if e.cause in passed:
            sums[(e.cause, e.period)] += e.amount
    return [
        PassedThrough(cause=c.name, role=c.role, period=p, amount=sums.get((c.name, p), 0.0))
        for p in ledger.periods
        for c in passed.values()
    ]


class _Start(BaseModel):
    """An account at a period's start."""

    state: str
    attributes: dict[str, str | None]
    periods_in_state: int | None
    lines: dict[str, LineStep]


@final
class _Builder:
    """The five tables, from the ledger, the account change rows and the period line steps."""

    def __init__(
        self,
        *,
        ledger: Ledger,
        changes: list[AccountChange],
        lines: Mapping[tuple[str, str], list[LineStep]],
        rates: Rates | None,
    ):
        self.ledger = ledger
        self.machine = ledger.machine
        self.grain = self.machine.grain
        self.periods = ledger.periods
        self.rates = rates
        self.changes: dict[str, list[AccountChange]] = defaultdict(list)
        for c in changes:
            self.changes[c.account].append(c)
        self.lines: dict[str, dict[str, list[LineStep]]] = defaultdict(dict)
        for (account, line), steps in lines.items():
            self.lines[account][line] = steps
        self.items = {i.name: i for i in items(self.machine)}
        self.quantities = _quantity_terms(self.machine)
        self.account_attributes = [a.name for a in self.machine.attributes_at(Level.ACCOUNT)]
        self.line_attributes = [a.name for a in self.machine.attributes_at(Level.LINE)]
        self.terms = [t.name for t in self.machine.input_terms]
        self.choice = [a.name for a in self.machine.key_attributes if a.role is Role.ENDOGENOUS]
        self.starts = {account: self._starts(account) for account in self.changes}

    def convert(self, amount: float, *, account: str, period: dt.date) -> float:
        if self.rates is None:
            return amount
        return self.rates.period_entry(amount, account=account, period=period)

    def tables(self) -> dict[str, tuple[Columns, list[Record]]]:
        return {
            ACCOUNT_PERIODS: (self._account_columns(), self._account_rows()),
            STATE_PERIODS: (self._state_columns(), self._state_rows()),
            LINE_PERIODS: (self._line_columns(), self._line_rows()),
            COHORT_PERIODS: (self._cohort_columns(), self._cohort_rows()),
            TAKINGS: (self._taking_columns(), self._taking_rows()),
        }

    # Period-start state

    def _starts(self, account: str) -> dict[dt.date, _Start]:
        """The account's state, attributes, age in state and present lines at each period start from its first."""
        rows = self.changes[account]
        first = self.grain.start(rows[0].date)
        entered: list[tuple[dt.date, dt.date]] = []  # (date, period entered) of each row changing the state
        previous: str | None = None
        for r in rows:
            if r.state != previous:
                entered.append((r.date, self.grain.start(r.date)))
            previous = r.state
        dates = [r.date for r in rows]
        starts: dict[dt.date, _Start] = {}
        for period in self.periods:
            if period < first:
                continue
            i = bisect_left(dates, period)
            if i == 0:
                starts[period] = _Start(
                    state=self.machine.initial, attributes=rows[0].attributes, periods_in_state=None, lines={}
                )
                continue
            since = max(p for d, p in entered if d < period)
            starts[period] = _Start(
                state=rows[i - 1].state,
                attributes=rows[i - 1].attributes,
                periods_in_state=self._between(since, period),
                lines=self._present(account=account, day=period - dt.timedelta(days=1)),
            )
        return starts

    def _between(self, first: dt.date, last: dt.date) -> int:
        return ((last.year - first.year) * 12 + last.month - first.month) // self.grain.months

    def _present(self, *, account: str, day: dt.date) -> dict[str, LineStep]:
        """The account's lines present after every step up to `day`, with their levels."""
        present: dict[str, LineStep] = {}
        for line, steps in self.lines.get(account, {}).items():
            done = [s for s in steps if s.date <= day]
            if done and not done[-1].stopped:
                present[line] = done[-1]
        return present

    def _where(self, *, account: str, line: str, period: dt.date) -> str:
        return f"Account {account!r} line {line!r} in the period {period}"

    def _value(self, *, state: str, step: LineStep, account: str, period: dt.date) -> float:
        where = self._where(account=account, line=step.line, period=period)
        return line_value(machine=self.machine, state=state, line=step, where=where)

    def _formula(self, step: LineStep, *, where: str, **terms: float) -> float:
        return formula_value(machine=self.machine, terms=step.terms | terms, lookups=step.lookups, where=where)

    def _affine(self, step: LineStep, *, where: str) -> tuple[float, dict[str, float]]:
        """The line's base and price per unit of each quantity term, refusing a value not jointly affine in them."""
        zero = dict.fromkeys(self.quantities, 0.0)
        base = self._formula(step, where=where, **zero)
        prices = {t: self._formula(step, where=where, **(zero | {t: 1.0})) - base for t in self.quantities}
        actual = self._formula(step, where=where)
        rebuilt = base + sum(p * (step.terms[t] or 0.0) for t, p in prices.items())
        if abs(actual - rebuilt) > TOLERANCE * max(1.0, abs(actual)):
            raise ValueError(f"{where}: the value is not affine in the endogenous term(s) {self.quantities} jointly")
        return base, prices

    # Tables

    def _account_columns(self) -> Columns:
        columns = {"account": "VARCHAR", "period": "DATE", "state": "VARCHAR"}
        columns |= dict.fromkeys(self.account_attributes, "VARCHAR")
        return columns | {"value": "DOUBLE", PERIODS_IN_STATE: "BIGINT", LINES_COUNT: "BIGINT"}

    def _account_rows(self) -> list[Record]:
        rows: list[Record] = []
        for account, starts in self.starts.items():
            for period, start in starts.items():
                values = [
                    self._value(state=start.state, step=s, account=account, period=period) for s in start.lines.values()
                ]
                value = sum(self.convert(v, account=account, period=period) for v in values)
                rows.append(
                    _record(
                        {"account": account, "period": period, "state": start.state},
                        {a: start.attributes.get(a) for a in self.account_attributes},
                        {"value": value, PERIODS_IN_STATE: start.periods_in_state, LINES_COUNT: len(start.lines)},
                    )
                )
        return rows

    def _state_columns(self) -> Columns:
        columns = {"account": "VARCHAR", "period": "DATE", "state": "VARCHAR", "entered": "BOOLEAN"}
        columns |= dict.fromkeys(self.account_attributes, "VARCHAR")
        return columns | {"value": "DOUBLE", PERIODS_IN_STATE: "BIGINT", LINES_COUNT: "BIGINT"}

    def _state_rows(self) -> list[Record]:
        """Each account's period-start row, then one per state its booked transitions of the period entered."""
        targets = {t.name: t.target for t in self.machine.transitions}
        entered: dict[tuple[str, dt.date], list[str]] = defaultdict(list)
        for b in self.ledger.transitions_booked:
            entered[(b.entity_id, b.period)].append(targets[b.transition])
        rows: list[Record] = []
        for start in self._account_rows():
            key = (str(start["account"]), _date(start["period"]))
            rows.append(_record(start, {"entered": False}))
            seen = {start["state"]}
            for state in entered.get(key, []):
                if state not in seen:
                    seen.add(state)
                    rows.append(_record(start, {"state": state, "entered": True, PERIODS_IN_STATE: 0}))
        return rows

    def _line_columns(self) -> Columns:
        columns = {"account": "VARCHAR", "line": "VARCHAR", "period": "DATE", "state": "VARCHAR"}
        columns |= dict.fromkeys(self.account_attributes, "VARCHAR")
        columns |= {PERIODS_IN_STATE: "BIGINT", LINES_COUNT: "BIGINT"}
        columns |= dict.fromkeys(self.line_attributes, "VARCHAR")
        columns |= dict.fromkeys(self.terms, "DOUBLE")
        return columns | {"value": "DOUBLE"} | {PRICE + t: "DOUBLE" for t in self.quantities}

    def _line_rows(self) -> list[Record]:
        rows: list[Record] = []
        for account, starts in self.starts.items():
            for period, start in starts.items():
                for line, step in sorted(start.lines.items()):
                    where = self._where(account=account, line=line, period=period)
                    prices = {t: self._formula(step, where=where, **{t: 1.0}) for t in self.quantities}
                    prices = {t: p - self._formula(step, where=where, **{t: 0.0}) for t, p in prices.items()}
                    if self.quantities:
                        _ = self._affine(step, where=where)
                    value = self._value(state=start.state, step=step, account=account, period=period)
                    rows.append(
                        _record(
                            {"account": account, "line": line, "period": period, "state": start.state},
                            {a: start.attributes.get(a) for a in self.account_attributes},
                            {PERIODS_IN_STATE: start.periods_in_state, LINES_COUNT: len(start.lines)},
                            {a: step.attributes.get(a) for a in self.line_attributes},
                            {t: step.terms.get(t) for t in self.terms},
                            {"value": self.convert(value, account=account, period=period)},
                            {PRICE + t: self.convert(p, account=account, period=period) for t, p in prices.items()},
                        )
                    )
        return rows

    def _cohort_columns(self) -> Columns:
        columns = {"account": "VARCHAR", "cohort": "VARCHAR", "state": "VARCHAR", "source": "VARCHAR"}
        columns |= {"entry_period": "DATE", "period": "DATE", "age": "BIGINT"}
        columns |= dict.fromkeys(self.account_attributes, "VARCHAR")
        return columns | {PERIODS_IN_STATE: "BIGINT", LINES_COUNT: "BIGINT"}

    def _cohort_rows(self) -> list[Record]:
        """One row per membership and period: from each entry into an anchor state on, and, per period, for an
        account in an entry-cohort transition's source state that had not yet entered its anchor."""
        entered, without = self._memberships()
        rows: list[Record] = []
        for account, anchor, entry in sorted(entered):
            starts = self.starts[account]
            at_entry = starts[entry]
            for period, start in starts.items():
                if period < entry:
                    continue
                age = self._between(entry, period)
                rows.append(
                    _record(
                        {"account": account, "cohort": cohort_key(anchor=anchor, entry=entry), "state": anchor},
                        {"source": None, "entry_period": entry, "period": period, "age": age},
                        {a: at_entry.attributes.get(a) for a in self.account_attributes},
                        {PERIODS_IN_STATE: age, LINES_COUNT: len(start.lines)},
                    )
                )
        for account, anchor, source, period in sorted(without):
            start = self.starts[account][period]
            rows.append(
                _record(
                    {"account": account, "cohort": cohort_key(anchor=anchor, source=source), "state": anchor},
                    {"source": source, "entry_period": None, "period": period, "age": None},
                    {a: start.attributes.get(a) for a in self.account_attributes},
                    {PERIODS_IN_STATE: None, LINES_COUNT: len(start.lines)},
                )
            )
        return rows

    def _memberships(self) -> tuple[set[tuple[str, str, dt.date]], set[tuple[str, str, str, dt.date]]]:
        """(account, anchor, entry period) of each entry into an anchor state, and (account, anchor, source, period)
        of each period an account is in a source state before entering its anchor."""
        anchors = cohort_states(self.machine)
        pairs = sorted({(s, t.source) for t in self.machine.transitions if (s := t.cohort_state) is not None})
        targets = {t.name: t.target for t in self.machine.transitions}
        booked: dict[tuple[str, dt.date], list[str]] = defaultdict(list)
        for b in self.ledger.transitions_booked:
            booked[(b.entity_id, b.period)].append(targets[b.transition])
        entered: set[tuple[str, str, dt.date]] = set()
        without: set[tuple[str, str, str, dt.date]] = set()
        for account, starts in self.starts.items():
            reached: set[str] = set()  # the anchors the account has entered
            for period, start in starts.items():
                for i, state in enumerate([start.state, *booked.get((account, period), [])]):
                    if i and state in anchors:
                        reached.add(state)
                        entered.add((account, state, period))
                    without |= {(account, a, s, period) for a, s in pairs if s == state and a not in reached}
        return entered, without

    def _taking_columns(self) -> Columns:
        columns = {"account": "VARCHAR", "line": "VARCHAR", "period": "DATE", "item": "VARCHAR", "amount": "DOUBLE"}
        columns |= {"at_start": "BOOLEAN", "state": "VARCHAR", "cohort": "VARCHAR", "entry_period": "DATE"}
        columns |= {"destination": "VARCHAR"}
        columns |= dict.fromkeys(self.choice, "VARCHAR")
        columns |= {"base": "DOUBLE"}
        columns |= {QUANTITY + t: "DOUBLE" for t in self.quantities}
        return columns | {PRICE + t: "DOUBLE" for t in self.quantities}

    def _taking_rows(self) -> list[Record]:
        entries: dict[tuple[str, dt.date, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for e in self.ledger.period_entries:
            entries[(e.entity_id, e.period, e.cause)][e.line_id] += e.amount
        rows: list[Record] = []
        for b in self.ledger.transitions_booked:
            item = self.items.get(b.transition)
            if item is not None:
                amounts = entries[(b.entity_id, b.period, item.cause)]
                taken = self._transition_takings(item=item, account=b.entity_id, period=b.period, amounts=amounts)
                cohort = None
                if item.anchor is not None:
                    cohort = cohort_key(anchor=item.anchor, entry=b.entry_period, source=item.source)
                joined = {"state": item.source, "cohort": cohort, "entry_period": b.entry_period}
                rows += [_record(r, joined) for r in taken]
        rows += self._line_change_takings(entries)
        by_cause = {i.cause: i for i in self.items.values() if i.kind in (CauseKind.TERM, CauseKind.ATTRIBUTE)}
        for (account, period, cause), lines in entries.items():
            if cause in by_cause:
                for line, amount in sorted(lines.items()):
                    rows.append(self._in_state(account=account, line=line, period=period, cause=cause, amount=amount))
        self._check_closure(rows)
        return rows

    def _line_change_takings(self, entries: Mapping[tuple[str, dt.date, str], Mapping[str, float]]) -> list[Record]:
        rows: list[Record] = []
        for c in self.ledger.line_changes_booked:
            item = self.items.get(c.change)
            if item is None:
                continue
            amount = entries[(c.entity_id, c.period, c.change)].get(c.line_id, 0.0)
            row = self._taking(item=item, account=c.entity_id, line=c.line_id, period=c.period, amount=amount)
            if item.shape is Shape.CHOICE_THEN_QUANTITY:
                row.update(self._entry(account=c.entity_id, line=c.line_id, period=c.period, amount=amount))
            rows.append(row)
        return rows

    def _taking(self, *, item: Item, account: str, line: str | None, period: dt.date, amount: float) -> Record:
        start = self.starts[account].get(period)
        at_start = line is not None and start is not None and line in start.lines
        return {
            "account": account,
            "line": line,
            "period": period,
            "item": item.name,
            "amount": amount,
            "at_start": at_start,
        }

    def _transition_takings(
        self, *, item: Item, account: str, period: dt.date, amounts: Mapping[str, float]
    ) -> list[Record]:
        """One taking per line the transition moves, or one without a line when it moves none or no value."""
        if item.shape is Shape.INCIDENCE_ONLY:
            return [self._taking(item=item, account=account, line=None, period=period, amount=sum(amounts.values()))]
        start = self.starts[account].get(period)
        at_start: set[str] = set(start.lines) if start else set()
        at_end = set(self._present(account=account, day=self.grain.end(period)))
        chosen = {
            Shape.CHOICE_THEN_QUANTITY: at_end,
            Shape.KNOWN_VALUE: at_start,
            Shape.GAP: at_start | at_end,
        }[item.shape]
        lines = sorted(chosen | {line for line, a in amounts.items() if a})
        if not lines:
            return [self._taking(item=item, account=account, line=None, period=period, amount=sum(amounts.values()))]
        rows: list[Record] = []
        for line in lines:
            amount = amounts.get(line, 0.0)
            row = self._taking(item=item, account=account, line=line, period=period, amount=amount)
            if item.shape is Shape.CHOICE_THEN_QUANTITY:
                row.update(self._entry(account=account, line=line, period=period, amount=amount))
            rows.append(row)
        return rows

    def _entry(self, *, account: str, line: str, period: dt.date, amount: float) -> Record:
        """An entering line's choice and quantities at period end, with a base and prices rebuilding its amount."""
        step = self._present(account=account, day=self.grain.end(period)).get(line)
        if step is None:
            return _record(
                {"base": amount},
                {QUANTITY + t: 0.0 for t in self.quantities},
                {PRICE + t: 0.0 for t in self.quantities},
            )
        where = self._where(account=account, line=line, period=period)
        base, prices = self._affine(step, where=where)
        formula = self._formula(step, where=where)
        if abs(formula) > TOLERANCE:
            scale = amount / self.convert(formula, account=account, period=period)
            base = self.convert(base, account=account, period=period) * scale
            prices = {t: self.convert(p, account=account, period=period) * scale for t, p in prices.items()}
        else:
            base, prices = amount, dict.fromkeys(self.quantities, 0.0)
        return _record(
            {a: step.attributes.get(a) for a in self.choice},
            {"base": base},
            {QUANTITY + t: step.terms[t] for t in self.quantities},
            {PRICE + t: p for t, p in prices.items()},
        )

    def _in_state(self, *, account: str, line: str, period: dt.date, cause: str, amount: float) -> Record:
        """A term's taking by direction with its quantity, or an attribute's with its destination."""
        start = self.starts[account][period].lines.get(line)
        end = self._present(account=account, day=self.grain.end(period)).get(line)
        if start is None or end is None:
            raise ValueError(f"{self._where(account=account, line=line, period=period)}: {cause!r} moved a line absent")
        attribute = self.items.get(cause)
        if attribute is not None and attribute.kind is CauseKind.ATTRIBUTE:
            row = self._taking(item=attribute, account=account, line=line, period=period, amount=amount)
            return _record(row, {"destination": end.attributes.get(cause)})
        change = (end.terms[cause] or 0.0) - (start.terms[cause] or 0.0)
        direction = "increase" if change > 0 or (change == 0 and amount >= 0) else "decrease"
        item = self.items[f"{cause}.{direction}"]
        row = self._taking(item=item, account=account, line=line, period=period, amount=amount)
        return _record(row, {QUANTITY + cause: abs(change)})

    def _check_closure(self, rows: Iterable[Record]) -> None:
        """Per period and item cause, the takings sum to the ledger's period entries."""
        causes = {i.name: i.cause for i in self.items.values()}
        taken: dict[tuple[dt.date, str], float] = defaultdict(float)
        for r in rows:
            taken[(_date(r["period"]), causes[str(r["item"])])] += _number(r["amount"])
        booked: dict[tuple[dt.date, str], float] = defaultdict(float)
        for e in self.ledger.period_entries:
            if e.cause in set(causes.values()):
                booked[(e.period, e.cause)] += e.amount
        gaps = sorted(
            (p, c, round(a - taken.get((p, c), 0.0), 6))
            for (p, c), a in booked.items()
            if abs(a - taken.get((p, c), 0.0)) > TOLERANCE * max(1.0, abs(a))
        )
        if gaps:
            raise ValueError(f"The takings do not close to the ledger: (period, cause, missing) {gaps}")


def _record(*parts: Mapping[str, object]) -> Record:
    merged: Record = {}
    for part in parts:
        merged.update(part)
    return merged


def _date(value: object) -> dt.date:
    assert isinstance(value, dt.date)
    return value


def _number(value: object) -> float:
    assert isinstance(value, int | float)
    return float(value)


def _write_tables(*, database: Path, tables: Mapping[str, tuple[Columns, list[Record]]]) -> None:
    with duckdb.connect(str(database)) as con:
        for name, (columns, rows) in tables.items():
            spec = ", ".join(f'"{c}" {t}' for c, t in columns.items())
            _ = con.execute(f'CREATE TABLE "{name}" ({spec})')
            if rows:
                marks = ", ".join("?" for _ in columns)
                values = [[r.get(c) for c in columns] for r in rows]
                _ = con.executemany(f'INSERT INTO "{name}" VALUES ({marks})', values)


def _relationship(target: str, *keys: str) -> Record:
    return {"to": target, "from_columns": list(keys), "to_columns": list(keys)}


def _write_store(*, root: Path, machine: StateMachine, columns: Mapping[str, Columns], grouping: list[Record]) -> None:
    """One dataset per table, related by their keys, with an eligibility metric per item with a condition and the
    grouping fields on account_periods."""
    store = YAMLStorage(base_dir=str(root / STORE), embeddings=False)
    run_sync(store.save_datasource(DatasourceConfig(name=DATASOURCE, type="duckdb", database=str(root / DATABASE))))
    metrics: dict[str, list[tuple[Item, Record]]] = defaultdict(list)
    for item in items(machine):
        if item.population is not None and item.condition is not None:
            metric: Record = {"name": item.metric, "expression": eligibility_expression(item)}
            metrics[population_dataset(item)].append((item, metric))
    account = _relationship(ACCOUNT_PERIODS, "account", "period")
    relationships: dict[str, list[Record]] = {
        ACCOUNT_PERIODS: [],
        STATE_PERIODS: [account],
        LINE_PERIODS: [account],
        COHORT_PERIODS: [account],
        TAKINGS: [
            account,
            _relationship(LINE_PERIODS, *KEYS[LINE_PERIODS]),
            _relationship(COHORT_PERIODS, *KEYS[COHORT_PERIODS]),
            _relationship(STATE_PERIODS, *KEYS[STATE_PERIODS]),
        ],
    }
    for name, related in relationships.items():
        fields: list[Record] = [
            {"name": c, "expression": {"sql": f'"{c}"'}, "datatype": _SLAYER_TYPES[t]} for c, t in columns[name].items()
        ]
        definition: Record = {
            "name": name,
            "source": name,
            "data_source": DATASOURCE,
            "primary_key": KEYS[name],
            "fields": fields + (grouping if name == ACCOUNT_PERIODS else []),
            "relationships": related,
        }
        _save(store=store, definition=definition, metrics=metrics[name])


def _save(*, store: YAMLStorage, definition: Record, metrics: list[tuple[Item, Record]]) -> None:
    """Save the dataset with the eligibility metrics, refusing a condition SLayer cannot parse, naming its item."""

    def save(chosen: list[Record]) -> None:
        run_sync(store.save_dataset(SlayerDataset.model_validate(definition | {"metrics": chosen})))

    try:
        save([m for _, m in metrics])
    except ValueError:
        for item, metric in metrics:
            try:
                save([metric])
            except ValueError as e:
                raise ValueError(f"The condition {item.condition!r} of {item.name!r} cannot be read: {e}") from e
        raise


def cohort_key(*, anchor: str, entry: dt.date | None = None, source: str | None = None) -> str:
    """A cohort membership's key: its anchor and entry period, or without an entry its anchor and source state."""
    return json.dumps([anchor, entry.isoformat()] if entry is not None else [anchor, None, source])


_STRING = re.compile(r"'(?:[^']|'')*'")
_LINES = re.compile(rf"(?<![\w.]){LINE_PERIODS}\s*\.")


def eligibility_expression(item: Item) -> str:
    """The item's condition as a metric of its population dataset, false where it is null."""
    assert item.condition is not None
    condition = item.condition
    if population_dataset(item) in (STATE_PERIODS, COHORT_PERIODS):
        parts = re.split(f"({_STRING.pattern})", condition)
        path = f"{ACCOUNT_PERIODS}.{LINE_PERIODS}."
        condition = "".join(p if i % 2 else _LINES.sub(path, p) for i, p in enumerate(parts))
    return f"coalesce({condition}, false)"


def population_dataset(item: Item) -> str:
    """The dataset whose rows are the item's population units."""
    if item.population is Population.COHORTS:
        return COHORT_PERIODS
    if item.population is Population.STATE:
        return STATE_PERIODS
    return LINE_PERIODS if item.unit is Level.LINE else ACCOUNT_PERIODS


def unit_stage(item: Item, *, filters: list[Json] | None = None) -> Query:
    """The stage with one row per unit of the item's population dataset and its eligibility, as `eligible`."""
    dataset = population_dataset(item)
    stage: Query = {
        "name": UNITS,
        "population": dataset,
        "dimensions": [f"{dataset}.{k}" for k in KEYS[dataset]],
        "metrics": [{"metric": f"{dataset}.{item.metric}", "alias": "eligible"}],
    }
    if filters:
        stage["filters"] = list(filters)
    return stage


def run_quietly(runner: Runner, query: Query | list[Query]) -> list[Row]:
    """Run a query whose aggregates reach the lines through an account: association is intended there."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", AssociatedGrainWarning)
        return runner.run(query)


def _check_conditions(*, facts: Facts, store: Path) -> None:
    """Run every declared condition's unit stage once, refusing one the store cannot run."""
    runner = Runner(store=open_store(store), as_of=None)
    for item in facts.items:
        if item.population is None or item.condition is None:
            continue
        try:
            _ = run_quietly(runner, unit_stage(item))
        except Exception as e:  # noqa: BLE001  # SLayer and DuckDB raise their own kinds
            raise ValueError(f"The condition {item.condition!r} of {item.name!r} cannot be read: {e}") from e


class _GroupingField(BaseModel):
    name: str
    datatype: str
    expression: str


class _PeriodFields(BaseModel):
    fields: list[_GroupingField] = []


class _Declared(BaseModel):
    """The `metric_trees` part of the account changes' meta."""

    account_periods: _PeriodFields = _PeriodFields()


def _grouping_fields(storage: str | Path) -> list[Record]:
    """The fields the source store declares for account_periods in the meta of its account changes."""
    found = run_sync(open_store(storage).get_dataset(ACCOUNTS))
    meta = cast(dict[str, object], (found.meta if found else None) or {})
    declared = _Declared.model_validate(meta.get(META) or {})
    return [f.model_dump() for f in declared.account_periods.fields]


def _check_grouping_fields(
    *, fields: list[Record], machine: StateMachine, tables: Mapping[str, tuple[Columns, list[Record]]]
) -> None:
    taken = {c for columns, _ in tables.values() for c in columns} | {a.name for a in machine.attributes}
    taken |= RESERVED_NAMES
    names = [str(f.get("name")) for f in fields]
    clashes = sorted({n for n in names if n in taken or names.count(n) > 1})
    if clashes:
        raise ValueError(
            f"Grouping field(s) {clashes} of {ACCOUNTS!r} clash with the facts' columns, the machine's attributes, "
            + "reserved names or each other"
        )


def _check_grouping_reads(*, facts: Facts, store: Path) -> None:
    """Read every grouping field once, refusing one the store cannot run."""
    runner = Runner(store=open_store(store), as_of=None)
    for name in facts.fields:
        try:
            _ = runner.run({"population": ACCOUNT_PERIODS, "dimensions": [f"{ACCOUNT_PERIODS}.{name}"]})
        except Exception as e:  # noqa: BLE001  # SLayer and DuckDB raise their own kinds
            raise ValueError(f"The grouping field {name!r} cannot be read: {e}") from e
