"""The state machine a metric tree is generated from, and the ledger it produces."""

import datetime as dt
import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from enum import StrEnum
from typing import cast

from pydantic import BaseModel, PrivateAttr, field_validator, model_validator

from metric_trees.expression import Expression

RESIDUAL = "residual"
FX_CHANGES = "fx_changes"  # the revaluation cause of a translated ledger
FX_RATES = "fx_rates"  # the exchange-rate dataset of a machine that names a currency
LEVELS = "levels"  # the store's dataset of both levels in effect at each change point
CHANGE_FIELDS: frozenset[str] = frozenset(  # the fields the change datasets and `levels` define themselves
    {"account", "line", "date", "seq", "state", "stopped", "recorded_at", "booked_value"}
    | {"next_date", "next_seq", "line_changed"}
)
NET_CHANGE = "net_change"
NONE_SEGMENT = "(none)"  # the cut segment of a null attribute value; reserved


class Role(StrEnum):
    """Who sets a term or transition; decides which kind of baseline applies."""

    EXOGENOUS = "exogenous"  # outside force, e.g. FX; baseline: last period
    CONTROLLED = "controlled"  # company lever, e.g. list price; baseline: plan
    ENDOGENOUS = "endogenous"  # customer behaviour, e.g. churn; baseline: modelled
    UNSPECIFIED = "unspecified"  # not labelled yet; naive baseline


class Movement(StrEnum):
    """Growth-accounting class of a value change; the five sum to closing minus opening value."""

    NEW = "new"  # first entry into a valued state
    EXPANSION = "expansion"  # value up while staying valued
    CONTRACTION = "contraction"  # value down while staying valued
    CHURN = "churn"  # exit from a valued state
    REACTIVATION = "reactivation"  # re-entry into a valued state


PERIODS_IN_STATE = "periods_in_state"  # a unit's periods since it entered its state, in split conditions
LINES_COUNT = "lines"  # an account's lines at period start, in split conditions
LINE_PERIODS = "line_periods"  # the account's lines at period start, aggregated over in account-unit conditions
LINE_VALUE = "value"  # a line's value at period start, readable in a line test
RESERVED_NAMES: frozenset[str] = frozenset(
    {RESIDUAL, FX_CHANGES, NET_CHANGE, PERIODS_IN_STATE, LINES_COUNT, LINE_PERIODS, *Role, *Movement}
)


class Grain(StrEnum):
    """Calendar period length; periods are keyed by their first day."""

    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"

    @property
    def months(self) -> int:
        return {Grain.MONTH: 1, Grain.QUARTER: 3, Grain.YEAR: 12}[self]

    def start(self, day: dt.date) -> dt.date:
        """First day of the period containing `day`."""
        month = (day.month - 1) // self.months * self.months + 1
        return dt.date(day.year, month, 1)

    def end(self, day: dt.date) -> dt.date:
        """Last day of the period containing `day`."""
        return self.shift(self.start(day), 1) - dt.timedelta(days=1)

    def shift(self, period: dt.date, steps: int) -> dt.date:
        """The period `steps` periods after `period` (before, if negative)."""
        index = period.year * 12 + period.month - 1 + steps * self.months
        return dt.date(index // 12, index % 12 + 1, 1)


class Level(StrEnum):
    ACCOUNT = "account"
    LINE = "line"


class RateBasis(StrEnum):
    """What a transition's rate is measured against."""

    PERIOD_STOCK = "period_stock"  # accounts in the source state at period start
    ENTRY_COHORT = "entry_cohort"  # accounts that entered the anchor state in one period


class CauseKind(StrEnum):
    TRANSITION = "transition"
    LINE_CHANGE = "line_change"
    TERM = "term"
    ATTRIBUTE = "attribute"
    TABLE = "table"
    RESIDUAL = "residual"
    FX = "fx"
    GROUP = "group"


class State(BaseModel):
    name: str
    valued: bool = False  # the value formula applies; value is zero otherwise
    description: str = ""


class Event(BaseModel):
    """A customer event's split declarations: who can take it, and what is counted."""

    eligible: str | None = None  # a SLayer filter expression on the unit's state at period start
    unit: Level | None = None  # None: the element's default


class Transition(BaseModel):
    name: str
    source: str
    target: str
    role: Role = Role.ENDOGENOUS
    movement: Movement | None = None  # None: labelled by sign, if the transition moves value at all
    rate_basis: RateBasis = RateBasis.PERIOD_STOCK
    anchor: str | None = None  # an entry cohort's state of entry; None: the source state
    eligible: str | None = None
    unit: Level | None = None  # refused: a transition's unit is always the account
    description: str = ""

    @property
    def cohort_state(self) -> str | None:
        """The state whose entries are an entry-cohort transition's cohorts; None for another basis."""
        return (self.anchor or self.source) if self.rate_basis is RateBasis.ENTRY_COHORT else None


class Lookup(BaseModel):
    """A term read from a lookup table's column at the line's key attribute values."""

    table: str
    column: str


class Term(BaseModel):
    """One input of the per-line value expression."""

    name: str
    role: Role = Role.UNSPECIFIED
    lookup: Lookup | None = None
    increase: Event | None = None
    decrease: Event | None = None
    description: str = ""


class LineChange(BaseModel):
    name: str
    role: Role = Role.ENDOGENOUS
    eligible: str | None = None
    unit: Level | None = None
    description: str = ""


class Lines(BaseModel):
    """The line changes of an account with several lines."""

    added: LineChange
    stopped: LineChange
    migration: LineChange | None = None  # a stop and a start on one account on one date

    @property
    def changes(self) -> list[LineChange]:
        return [c for c in (self.added, self.stopped, self.migration) if c is not None]


class Attribute(BaseModel):
    """A property of an account or line outside the value terms, e.g. payment period or tier."""

    name: str
    role: Role = Role.UNSPECIFIED
    level: Level | None = None  # None: line when the machine declares lines, else account
    eligible: str | None = None
    unit: Level | None = None
    options: list[str] | None = None  # in order: an ordered choice
    description: str = ""


class LookupTable(BaseModel):
    """Values keyed by attributes, e.g. a price list by product and tier."""

    name: str
    keys: list[str]
    columns: list[str]
    dated: bool = False  # rows carry valid_from; a new row is a change caused by the table
    role: Role = Role.UNSPECIFIED
    description: str = ""


class Cause(BaseModel):
    """Something a ledger entry can be attributed to."""

    name: str
    role: Role
    kind: CauseKind
    movement: Movement | None = None  # declared; None: labelled by sign


class CauseGroup(BaseModel):
    """Ledger causes read as one cause."""

    name: str
    members: list[str]
    role: Role | None = None  # None: the role the members share
    description: str = ""

    @model_validator(mode="after")
    def _check(self) -> "CauseGroup":
        if not self.members:
            raise ValueError(f"Group '{self.name}' has no members")
        if self.name in RESERVED_NAMES:
            raise ValueError(f"Group name '{self.name}' is reserved")
        no_duplicates(kind=f"member of group '{self.name}'", names=self.members)
        return self


class CauseGrouping(BaseModel):
    """A named many-to-one mapping from ledger causes to groups; a cause in no group keeps its name."""

    name: str
    groups: list[CauseGroup] = []
    description: str = ""

    @model_validator(mode="after")
    def _check(self) -> "CauseGrouping":
        no_duplicates(kind="group", names=[g.name for g in self.groups])
        no_duplicates(kind="grouped cause", names=[m for g in self.groups for m in g.members])
        return self


class StateMachine(BaseModel):
    """Per-account lifecycle plus a per-line value expression, from which the ledger and trees follow."""

    entity: str
    grain: Grain = Grain.MONTH
    initial: str  # unvalued state every account is in before its first interval
    states: list[State]
    transitions: list[Transition]
    value_terms: list[Term]
    value: str | None = None  # None: the product of the value terms
    lines: Lines | None = None  # None: each account has one implicit line
    attributes: list[Attribute] = []
    tables: list[LookupTable] = []
    currency: str | None = None  # the account attribute holding each account's currency code

    _expression: Expression = PrivateAttr()
    _paths: dict[tuple[str, str], list[Transition] | str] = PrivateAttr(default_factory=dict)  # path or why none

    @field_validator("attributes", mode="before")
    @classmethod
    def _plain_attributes(cls, value: object) -> object:
        if isinstance(value, list):
            return [{"name": a} if isinstance(a, str) else a for a in cast(list[object], value)]
        return value

    @model_validator(mode="after")
    def _check(self) -> "StateMachine":
        no_duplicates(kind="state", names=[s.name for s in self.states])
        no_duplicates(kind="transition", names=[t.name for t in self.transitions])
        no_duplicates(kind="value term", names=[t.name for t in self.value_terms])
        no_duplicates(kind="attribute", names=[a.name for a in self.attributes])
        no_duplicates(kind="table", names=[t.name for t in self.tables])
        known = {s.name for s in self.states}
        for t in self.transitions:
            unknown = [s for s in (t.source, t.target) if s not in known]
            if unknown:
                raise ValueError(f"Transition {t.name!r} refers to unknown state(s) {unknown}")
            if t.source == t.target:
                raise ValueError(f"Transition {t.name!r} starts and ends in {t.source!r}")
        _one_transition_per_pair(self.transitions)
        self._paths = {}
        self._check_anchors(known)
        valued = {s.name for s in self.states if s.valued}
        for t in self.transitions:
            _check_movement(transition=t, valued=valued)
        if not valued:
            raise ValueError("At least one state must be valued")
        if self.initial not in known:
            raise ValueError(f"Initial state {self.initial!r} is unknown")
        if self.initial in valued:
            raise ValueError(f"Initial state {self.initial!r} must not be valued")
        if not self.value_terms:
            raise ValueError("The value formula needs at least one term")
        default_level = Level.LINE if self.lines else Level.ACCOUNT
        self.attributes = [a if a.level else a.model_copy(update={"level": default_level}) for a in self.attributes]
        self._check_lookups()
        self._check_currency()
        terms = [t.name for t in self.value_terms]
        self._expression = (
            Expression.parse(source=self.value, terms=terms) if self.value else Expression.product(terms=terms)
        )
        self._check_names()
        self._check_split()
        return self

    def _check_anchors(self, known: set[str]) -> None:
        for t in self.transitions:
            if t.anchor is None:
                continue
            what = f"Transition {t.name!r}"
            if t.rate_basis is not RateBasis.ENTRY_COHORT:
                raise ValueError(f"{what}: an anchor is declared only with the rate basis entry_cohort")
            if t.anchor not in known:
                raise ValueError(f"{what}: the anchor {t.anchor!r} is no state of the machine")
            if t.source not in _reachable(transitions=self.transitions, source=t.anchor):
                raise ValueError(
                    f"{what}: no path of declared transitions from the anchor {t.anchor!r} to {t.source!r}"
                )

    def _check_split(self) -> None:
        """The split declarations: on endogenous elements only, with units and conditions each element allows."""
        account = {a.name for a in self.attributes_at(Level.ACCOUNT)} | {PERIODS_IN_STATE, LINES_COUNT}
        line_fields = {a.name for a in self.attributes_at(Level.LINE)} | {t.name for t in self.input_terms}
        lines = {f"{LINE_PERIODS}.{n}" for n in (*line_fields, LINE_VALUE, "*")}
        allowed = {Level.ACCOUNT: account | lines, Level.LINE: account | line_fields}
        for t in self.transitions:
            if t.unit is not None:
                raise ValueError(f"Transition {t.name!r}: a transition's unit is always the account; declare none")
            event = Event(eligible=t.eligible)
            _check_event(what=f"Transition {t.name!r}", role=t.role, event=event, allowed=allowed[Level.ACCOUNT])
        self._check_line_change_events(allowed)
        self._check_attribute_events(allowed)
        self._check_term_events(allowed)

    def _check_line_change_events(self, allowed: Mapping[Level, set[str]]) -> None:
        stopped = self.lines.stopped if self.lines else None
        for change in self.lines.changes if self.lines else []:
            fixed = change is not stopped
            if fixed and change.unit is not None:
                raise ValueError(f"Line change {change.name!r}: its unit is always the account; declare none")
            event = Event(eligible=change.eligible, unit=change.unit)
            unit = Level.ACCOUNT if fixed else change.unit or Level.LINE
            _check_event(what=f"Line change {change.name!r}", role=change.role, event=event, allowed=allowed[unit])

    def _check_attribute_events(self, allowed: Mapping[Level, set[str]]) -> None:
        keyed = {k for t in self.tables for k in t.keys}
        for a in self.attributes:
            what = f"Attribute {a.name!r}"
            if a.level is Level.ACCOUNT and a.unit is Level.LINE:
                raise ValueError(f"{what}: an account attribute cannot have the unit line")
            if a.options is not None:
                if a.name not in keyed:
                    raise ValueError(f"{what}: options are declared only on an attribute a lookup table is keyed by")
                if a.role is not Role.ENDOGENOUS:
                    raise ValueError(
                        f"{what}: split declarations are made only on endogenous elements, not {a.role.value}"
                    )
                no_duplicates(kind=f"option of attribute {a.name!r}", names=a.options)
            unit = a.unit or (Level.ACCOUNT if a.level is Level.ACCOUNT else Level.LINE)
            event = Event(eligible=a.eligible, unit=a.unit)
            _check_event(what=what, role=a.role, event=event, allowed=allowed[unit])

    def _check_term_events(self, allowed: Mapping[Level, set[str]]) -> None:
        for t in self.value_terms:
            for direction, event in (("increase", t.increase), ("decrease", t.decrease)):
                if event is None:
                    continue
                what = f"Term {t.name!r} {direction}"
                if t.role is not Role.ENDOGENOUS or t.lookup is not None:
                    raise ValueError(f"{what}: declared only on an endogenous term the lines carry")
                _check_event(what=what, role=t.role, event=event, allowed=allowed[event.unit or Level.LINE])

    def _check_lookups(self) -> None:
        attributes = {a.name for a in self.attributes}
        tables = {t.name: t for t in self.tables}
        for table in self.tables:
            unknown = [k for k in table.keys if k not in attributes]
            if unknown:
                raise ValueError(f"Table {table.name!r} is keyed by undeclared attribute(s) {unknown}")
        for term in self.value_terms:
            if term.lookup is None:
                continue
            table = tables.get(term.lookup.table)
            if table is None:
                raise ValueError(f"Term {term.name!r} looks up undeclared table {term.lookup.table!r}")
            if term.lookup.column not in table.columns:
                raise ValueError(f"Term {term.name!r} looks up column {term.lookup.column!r}, not in {table.name!r}")

    def _check_currency(self) -> None:
        if self.currency is None:
            return
        attribute = next((a for a in self.attributes if a.name == self.currency), None)
        if attribute is None:
            raise ValueError(f"The currency attribute {self.currency!r} is not declared")
        if attribute.level is not Level.ACCOUNT:
            raise ValueError(f"The currency attribute {self.currency!r} must be an account attribute")

    def _check_names(self) -> None:
        names = (
            [t.name for t in self.transitions]
            + [c.name for c in (self.lines.changes if self.lines else [])]
            + [t.name for t in self.value_terms]
            + [a.name for a in self.attributes]
            + [t.name for t in self.tables]
        )
        clashes = sorted(n for n, c in Counter(names).items() if c > 1)
        if clashes:
            raise ValueError(f"Names shared between causes, terms, attributes or tables: {clashes}")
        taken = sorted(n for n in names if n in RESERVED_NAMES)
        if taken:
            raise ValueError(f"Name(s) {taken} are reserved")
        fields = [*(t.name for t in self.value_terms), *(a.name for a in self.attributes)]
        taken = sorted(n for n in fields if n in CHANGE_FIELDS)
        if taken:
            raise ValueError(f"Name(s) {taken} are fields of the change datasets or {LEVELS!r}")
        if any(t.name == FX_RATES for t in self.tables):
            raise ValueError(f"No table can be named {FX_RATES!r}, the exchange-rate dataset's name")
        if any(t.name == LEVELS for t in self.tables):
            raise ValueError(f"No table can be named {LEVELS!r}, the levels dataset's name")

    @property
    def expression(self) -> Expression:
        return self._expression

    @property
    def valued_states(self) -> set[str]:
        return {s.name for s in self.states if s.valued}

    @property
    def input_terms(self) -> list[Term]:
        """Terms carried by line rows, not looked up."""
        return [t for t in self.value_terms if t.lookup is None]

    @property
    def key_attributes(self) -> list[Attribute]:
        keys = {k for t in self.tables for k in t.keys}
        return [a for a in self.attributes if a.name in keys]

    @property
    def dated_tables(self) -> list[LookupTable]:
        return [t for t in self.tables if t.dated]

    def attributes_at(self, level: Level) -> list[Attribute]:
        return [a for a in self.attributes if a.level is level]

    def transition(self, *, source: str, target: str) -> Transition | None:
        return next((t for t in self.transitions if (t.source, t.target) == (source, target)), None)

    def path(self, *, source: str, target: str) -> list[Transition]:
        """The shortest chain of transitions from `source` to `target`, the one declared first on a tie."""
        pair = (source, target)
        if pair not in self._paths:
            self._paths[pair] = _shortest_path(transitions=self.transitions, source=source, target=target)
        found = self._paths[pair]
        if isinstance(found, str):
            raise ValueError(found)
        return found

    @property
    def causes(self) -> list[Cause]:
        """Every cause, in display order: transitions, line changes, terms, key attributes, dated tables, residual."""
        line_changes = self.lines.changes if self.lines else []
        return (
            [Cause(name=t.name, role=t.role, kind=CauseKind.TRANSITION, movement=t.movement) for t in self.transitions]
            + [Cause(name=c.name, role=c.role, kind=CauseKind.LINE_CHANGE) for c in line_changes]
            + [Cause(name=t.name, role=t.role, kind=CauseKind.TERM) for t in self.input_terms]
            + [Cause(name=a.name, role=a.role, kind=CauseKind.ATTRIBUTE) for a in self.key_attributes]
            + [Cause(name=t.name, role=t.role, kind=CauseKind.TABLE) for t in self.dated_tables]
            + [Cause(name=RESIDUAL, role=Role.UNSPECIFIED, kind=CauseKind.RESIDUAL)]
        )


class LedgerEntry(BaseModel):
    """A signed change in one line's value at one step, attributed to one cause."""

    entity_id: str
    line_id: str
    date: dt.date  # value date of the step
    seq: int = 0  # order within the date; dated-table steps come first and carry 0
    period: dt.date
    cause: str  # a name from the ledger's cause list
    amount: float
    movement: Movement | None = None  # the event rule's label


class PeriodEntry(BaseModel):
    """Ledger entries summed per account × line × period × cause."""

    entity_id: str
    line_id: str
    period: dt.date
    cause: str
    amount: float
    movement: Movement | None = None  # set by a movement rule


class RollForward(BaseModel):
    """One entity's period: opening value plus its period entries equals closing value."""

    entity_id: str
    period: dt.date
    opening: float
    closing: float
    entries: list[PeriodEntry] = []
    tolerance: float = 1e-6

    @model_validator(mode="after")
    def _check(self) -> "RollForward":
        for e in self.entries:
            if (e.entity_id, e.period) != (self.entity_id, self.period):
                raise ValueError(f"Entry for {e.entity_id!r} {e.period} is outside {self.entity_id!r} {self.period}")
        gap = self.opening + sum(e.amount for e in self.entries) - self.closing
        if abs(gap) > self.tolerance:
            raise ValueError(
                f"Roll-forward of {self.entity_id!r} {self.period} does not close: opening + entries - closing = {gap}"
            )
        return self


def _check_movement(*, transition: Transition, valued: set[str]) -> None:
    """A transition's movement must agree with whether its states are valued."""
    movement = transition.movement
    if movement is None:
        return
    if movement in (Movement.EXPANSION, Movement.CONTRACTION):
        raise ValueError(f"Transition {transition.name!r}: {movement.value} happens within a valued state")
    enters = transition.source not in valued and transition.target in valued
    leaves = transition.source in valued and transition.target not in valued
    if movement is Movement.CHURN and not leaves:
        raise ValueError(f"Transition {transition.name!r}: churn must leave a valued state for an unvalued one")
    if movement in (Movement.NEW, Movement.REACTIVATION) and not enters:
        raise ValueError(f"Transition {transition.name!r}: {movement.value} must enter a valued state")


def _one_transition_per_pair(transitions: list[Transition]) -> None:
    seen: dict[tuple[str, str], Transition] = {}
    for t in transitions:
        first = seen.setdefault((t.source, t.target), t)
        if first is not t:
            raise ValueError(
                f"Transitions {first.name!r} and {t.name!r} both go from {t.source!r} to {t.target!r}; declare one"
            )


def _reachable(*, transitions: list[Transition], source: str) -> set[str]:
    """The states reached from `source` along declared transitions, `source` included."""
    leaving: dict[str, list[str]] = defaultdict(list)
    for t in transitions:
        leaving[t.source].append(t.target)
    seen, frontier = {source}, {source}
    while frontier:
        frontier = {s for state in frontier for s in leaving[state]} - seen
        seen |= frontier
    return seen


def _shortest_path(*, transitions: list[Transition], source: str, target: str) -> list[Transition] | str:
    """Breadth-first from `source`: the shortest path to `target`, the one declared first on a tie, or why none."""
    leaving: dict[str, list[Transition]] = defaultdict(list)
    for t in transitions:
        leaving[t.source].append(t)
    paths: dict[str, list[list[Transition]]] = {source: [[]]}  # state → every shortest path reaching it
    frontier = [source]
    while frontier and target not in paths:
        reached: dict[str, list[list[Transition]]] = defaultdict(list)
        for state in frontier:
            for t in leaving[state]:
                if t.target not in paths:
                    reached[t.target] += [[*p, t] for p in paths[state]]
        paths |= reached
        frontier = list(reached)
    found = paths.get(target)
    if found is None:
        return f"no path of declared transitions from {source!r} to {target!r}"
    position = {t.name: i for i, t in enumerate(transitions)}
    return min(found, key=lambda p: [position[t.name] for t in p])


_STRING = re.compile(r"'(?:[^']|'')*'")
_NAME = re.compile(r"\b[A-Za-z_]\w*(?:\s*\.\s*(?:[A-Za-z_]\w*|\*))?(?![\w.])(?!\s*\()")
_KEYWORDS = frozenset(
    {"and", "or", "not", "in", "is", "null", "true", "false", "like", "ilike", "between", "case", "when", "then"}
    | {"else", "end", "distinct", "as", "date", "timestamp", "interval", "exists", "filter", "where"}
)


def condition_names(condition: str) -> set[str]:
    """The field names a split condition reads, `line_periods.<name>` as one: identifiers outside string literals,
    no keywords or functions."""
    text = _STRING.sub(" ", condition).replace('"', " ")
    names = (re.sub(r"\s", "", m.group(0)) for m in _NAME.finditer(text))
    return {n for n in names if n.lower() not in _KEYWORDS}


def _check_event(*, what: str, role: Role, event: Event, allowed: set[str]) -> None:
    if (event.eligible is not None or event.unit is not None) and role is not Role.ENDOGENOUS:
        raise ValueError(f"{what}: split declarations are made only on endogenous elements, not {role.value}")
    if event.eligible is None:
        return
    names = condition_names(event.eligible)
    if not any(n.startswith(f"{LINE_PERIODS}.") for n in allowed) and any(
        n.split(".")[0] == LINE_PERIODS for n in names
    ):
        raise ValueError(f"{what}: a condition counted per line cannot aggregate over {LINE_PERIODS}")
    unknown = sorted(names - allowed)
    if unknown:
        raise ValueError(f"{what}: the condition {event.eligible!r} names unknown field(s) {unknown}")


def no_duplicates(*, kind: str, names: list[str]) -> None:
    dupes = sorted(n for n, c in Counter(names).items() if c > 1)
    if dupes:
        raise ValueError(f"Duplicate {kind} name(s): {dupes}")
