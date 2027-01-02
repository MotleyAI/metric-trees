"""The exact split of each customer-driven item of a period ledger into typed factors, by queries on its facts."""

import datetime as dt
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from decimal import Decimal
from enum import StrEnum
from typing import final

from pydantic import BaseModel, model_validator

from metric_trees.facts import (
    ACCOUNT_PERIODS,
    KEYS,
    PRICE,
    QUANTITY,
    TAKINGS,
    UNITS,
    Facts,
    population_dataset,
    run_quietly,
    unit_stage,
)
from metric_trees.items import Item, PassedThrough, Population, Shape
from metric_trees.models import NONE_SEGMENT, CauseKind, Level, Role, StateMachine
from metric_trees.source.contract import Json
from metric_trees.source.queries import Query
from metric_trees.source.run import Row, Runner, open_store, to_date

TOLERANCE = 1e-6


class FactorType(StrEnum):
    POPULATION = "population"
    ARRIVALS = "arrivals"
    INCIDENCE = "incidence"
    SELECTION = "selection"
    QUANTITY = "quantity"
    CHOICE = "choice"
    ORDERED_CHOICE = "ordered_choice"
    KNOWN_VALUE = "known_value"
    PRICE = "price"
    AMOUNT = "amount"


_ROLES = {
    FactorType.ARRIVALS: Role.ENDOGENOUS,
    FactorType.INCIDENCE: Role.ENDOGENOUS,
    FactorType.SELECTION: Role.ENDOGENOUS,
    FactorType.QUANTITY: Role.ENDOGENOUS,
    FactorType.CHOICE: Role.ENDOGENOUS,
    FactorType.ORDERED_CHOICE: Role.ENDOGENOUS,
    FactorType.PRICE: Role.CONTROLLED,
}


class Factor(BaseModel):
    """One factor of a cell; None when undefined (no takers, or an empty denominator)."""

    name: str
    type: FactorType
    value: float | None
    option: str | None = None  # a chosen option, or a destination
    origin: str | None = None
    term: str | None = None
    entry_period: dt.date | None = None

    @property
    def role(self) -> Role | None:
        return _ROLES.get(self.type)


class Cell(BaseModel):
    """An item's split in one period, group and stratum: its factors rebuild its ledger amount exactly."""

    item: str
    period: dt.date
    group: tuple[str, ...] = ()
    eligible: bool | None = None  # None: the item declares no condition
    sign: int
    shape: Shape
    population: int | None  # None: arrivals
    takers: int
    amount: float
    factors: list[Factor] = []

    @model_validator(mode="after")
    def _check(self) -> "Cell":
        rebuilt = self.sign * self.expression
        if abs(rebuilt - self.amount) > TOLERANCE * max(1.0, abs(self.amount)):
            stratum = {None: "its one stratum", True: "eligible", False: "not eligible"}[self.eligible]
            raise ValueError(
                f"The cell of {self.item!r} in {self.period}, group {list(self.group)}, {stratum}, does not close: "
                + f"sign × factors = {rebuilt}, amount {self.amount}"
            )
        return self

    def factor(self, name: str, **match: object) -> Factor | None:
        return next((f for f in self.factors if f.name == name and _matches(f, match)), None)

    @property
    def expression(self) -> float:
        """The shape's expression of the factors, before the sign; 0 without takers."""
        if self.takers == 0 or self.shape is Shape.INCIDENCE_ONLY:
            return 0.0
        if self.shape is Shape.CHOICE_BY_ORIGIN:
            return sum(
                _value(n) * _value(self.factor("incidence", origin=n.origin)) * _shared(self, origin=n.origin)
                for n in self.factors
                if n.name == "population"
            )
        head = self._takers()
        if self.shape is Shape.CHOICE_THEN_QUANTITY:
            options = [f for f in self.factors if f.name == "share"]
            total = sum(_value(s) * self._priced(s.option) for s in options)
            return head * _value(self.factor("lines")) * total
        rest = [f for f in self.factors if f.name not in ("population", "incidence", "arrivals")]
        if any(f.value == 0 for f in rest):  # the chain ends at a zero, e.g. no lines of an associated taker
            return 0.0
        return head * math.prod(_value(f) for f in rest)

    def _takers(self) -> float:
        """N × r, Σ_c N_c × r_c for cohorts, or the arrivals count."""
        arrivals = self.factor("arrivals")
        if arrivals is not None:
            return _value(arrivals)
        populations = [f for f in self.factors if f.name == "population"]
        return sum(_value(n) * _value(self.factor("incidence", entry_period=n.entry_period)) for n in populations)

    def _priced(self, option: str | None) -> float:
        terms = [f for f in self.factors if f.name == "quantity" and f.option == option]
        base = _value(self.factor("base", option=option))
        return base + sum(_value(self.factor("price", option=option, term=q.term), none=0.0) * _value(q) for q in terms)


def _matches(factor: Factor, match: Mapping[str, object]) -> bool:
    return all(getattr(factor, k) == v for k, v in match.items())


def _shared(cell: Cell, *, origin: str | None) -> float:
    shares = [f for f in cell.factors if f.name == "share" and f.origin == origin]
    return sum(_value(s) * _value(cell.factor("gap", origin=origin, option=s.option)) for s in shares)


def _value(factor: Factor | None, *, none: float | None = None) -> float:
    if factor is None or factor.value is None:
        if none is not None:
            return none
        raise ValueError(f"Factor {factor.name if factor else None!r} is undefined in a cell with takers")
    return factor.value


class CohortIncidence(BaseModel):
    """One anchored transition's takers from a cohort in a period, and their share of the cohort."""

    transition: str
    takers: int
    incidence: float | None


class CohortRow(BaseModel):
    """An entry cohort of an anchor state in one period and group, with each anchored transition's incidence."""

    group: tuple[str, ...] = ()
    period: dt.date
    entry_period: dt.date
    size: int
    transitions: list[CohortIncidence]


class Split(BaseModel):
    """Every item's cells per period, group and stratum, and the causes passed through with their amounts."""

    facts: Facts
    by: list[str] = []
    cells: list[Cell]
    passed_through: list[PassedThrough]
    additive: list[str] = []  # the items whose cells add up to their ungrouped cell

    def adds_up(self, item: str) -> bool:
        return item in self.additive

    def cohort_table(self, *, anchor: str) -> list[CohortRow]:
        """Per group, period and entry period of the anchor's cohorts: the size and each anchored transition's
        takers and incidence, over both strata; memberships without entry are left out."""
        anchored = [i.name for i in self.facts.items if i.population is Population.COHORTS and i.anchor == anchor]
        if not anchored:
            raise ValueError(f"No transition of the split is anchored on {anchor!r}")
        sizes: dict[tuple[str, tuple[str, ...], dt.date, dt.date], float] = defaultdict(float)
        takers: dict[tuple[str, tuple[str, ...], dt.date, dt.date], float] = defaultdict(float)
        for c in self.cells:
            if c.item not in anchored:
                continue
            for n in c.factors:
                if n.name != "population" or n.entry_period is None:
                    continue
                key = (c.item, c.group, c.period, n.entry_period)
                sizes[key] += _value(n)
                takers[key] += _value(n) * _value(c.factor("incidence", entry_period=n.entry_period), none=0.0)
        cohorts = sorted({k[1:] for k in sizes})
        rows: list[CohortRow] = []
        for group, period, entry in cohorts:
            size = next(sizes[(i, group, period, entry)] for i in anchored if (i, group, period, entry) in sizes)
            taken = {i: takers.get((i, group, period, entry), 0.0) for i in anchored}
            incidences = [CohortIncidence(transition=i, takers=round(t), incidence=t / size) for i, t in taken.items()]
            rows.append(
                CohortRow(group=group, period=period, entry_period=entry, size=round(size), transitions=incidences)
            )
        return rows


def split(*, facts: Facts, by: Sequence[str] = ()) -> Split:
    """The facts' items split into typed factors per period, group of the `by` attributes and grouping fields, and
    stratum."""
    machine = facts.machine
    known = {a.name for a in machine.attributes} | set(facts.fields)
    unknown = [a for a in by if a not in known]
    if unknown:
        raise ValueError(
            f"The split cannot be grouped by {unknown}: not attributes of the machine or grouping fields of the facts"
        )
    if not facts.translated and machine.currency is not None and machine.currency not in by:
        raise ValueError(
            "The facts are in each account's own currency: translate the ledger before writing them, "
            + f"or group the split by {machine.currency!r}"
        )
    runner = Runner(store=open_store(facts.store), as_of=None)
    cells: list[Cell] = []
    for item in facts.items:
        cells += _ItemSplit(item=item, facts=facts, by=list(by), runner=runner).cells()
    if not by:
        _check_takings(cells=cells, runner=runner)
    return Split(
        facts=facts,
        by=list(by),
        cells=cells,
        passed_through=facts.passed_through,
        additive=[i.name for i in facts.items if _adds_up(item=i, levels=_levels(facts), by=by)],
    )


def _levels(facts: Facts) -> dict[str, Level | None]:
    """The level of every grouping name: a grouping field is the account's."""
    return {a.name: a.level for a in facts.machine.attributes} | dict.fromkeys(facts.fields, Level.ACCOUNT)


def _adds_up(*, item: Item, levels: Mapping[str, Level | None], by: Sequence[str]) -> bool:
    """Its unit determines every grouping attribute, or its amounts sit on period-start lines."""
    if item.unit is Level.LINE or all(levels[a] is Level.ACCOUNT for a in by):
        return True
    return item.shape in (Shape.KNOWN_VALUE, Shape.QUANTITY, Shape.CHOICE_BY_ORIGIN)


def _check_takings(*, cells: list[Cell], runner: Runner) -> None:
    """Without a grouping, each item's cells hold all its takings."""
    query: Query = {
        "population": TAKINGS,
        "dimensions": [
            _dim(f"{TAKINGS}.period", "period"),
            _dim(f"{TAKINGS}.item", "item"),
        ],
        "metrics": [_metric(f"sum({TAKINGS}.amount)", "amount")],
    }
    split_sums: dict[tuple[dt.date, str], float] = defaultdict(float)
    for c in cells:
        split_sums[(c.period, c.item)] += c.amount
    for row in runner.run(query):
        key = (to_date(row["period"]), str(row["item"]))
        amount = _number(row["amount"])
        if abs(amount - split_sums.get(key, 0.0)) > TOLERANCE * max(1.0, abs(amount)):
            raise ValueError(
                f"Takings of {key[1]!r} in {key[0]} fall outside its population: "
                + f"{amount} taken, {split_sums.get(key, 0.0)} in its cells"
            )


Key = tuple[dt.date, bool | None, tuple[str, ...]]  # period, stratum, group


@final
class _ItemSplit:
    """One item's queries and cells."""

    def __init__(self, *, item: Item, facts: Facts, by: list[str], runner: Runner):
        machine = facts.machine
        self.item = item
        self.machine = machine
        self.by = by
        self.runner = runner
        self.periods = facts.periods
        self.fields = set(facts.fields)
        self.root = population_dataset(item) if item.population is not None else ACCOUNT_PERIODS
        self.takings = f"{self.root}.{TAKINGS}"
        line_unit = item.unit is Level.LINE
        self.lines = self.root if line_unit else f"{self.root}.line_periods"
        if item.population in (Population.COHORTS, Population.STATE):
            self.lines = f"{self.root}.{ACCOUNT_PERIODS}.line_periods"
        through_lines = not line_unit and item.population is not Population.COHORTS
        self.line_takings = f"{self.lines}.{TAKINGS}" if through_lines else None
        self.levels = _levels(facts)
        self.quantities = [t.name for t in machine.input_terms if t.role is Role.ENDOGENOUS]
        self.choice = [a.name for a in machine.key_attributes if a.role is Role.ENDOGENOUS]

    # Query parts

    def _dimensions(self) -> list[Json]:
        dims: list[Json] = [_dim(f"{self.root}.period", "period")]
        if self.item.condition is not None:
            dims.append(_dim(f"{self.root}.{UNITS}.eligible", "stratum"))
        for i, attribute in enumerate(self.by):
            held = self.root if self.levels[attribute] is Level.ACCOUNT or self.item.unit is Level.LINE else self.lines
            if attribute in self.fields and self.root != ACCOUNT_PERIODS:
                held = f"{self.root}.{ACCOUNT_PERIODS}"
            dims.append(_dim(f"{held}.{attribute}", f"g{i}"))
        return dims

    def _filters(self) -> list[Json]:
        population = self.item.population
        if population is None:
            return []
        if population is Population.COHORTS:
            root, source = self.root, self.item.source
            return [f"{root}.state = '{self.item.anchor}' AND ({root}.source IS NULL OR {root}.source = '{source}')"]
        if population is Population.STATE:
            return [f"{self.root}.state = '{self.item.source}'"]
        valued = ", ".join(f"'{s}'" for s in sorted(self.machine.valued_states))
        filters: list[Json] = [f"{self.root}.state IN ({valued})"]
        line_held = self.item.kind is not CauseKind.LINE_CHANGE or self.item.name == _stopped(self.machine)
        if population is Population.ACCOUNTS and line_held:
            filters.append(f"{self.root}.lines > 0")
        return filters

    def _taken(self, path: str, *conditions: str) -> str:
        return " AND ".join([f"{path}.item = '{self.item.name}'", *conditions])

    def _paths(self) -> list[tuple[str, tuple[str, ...]]]:
        """(takings path, extra conditions): through the period-start lines, then the account for the rest."""
        if self.line_takings is None:
            return [(self.takings, ())]
        return [(self.line_takings, ()), (self.takings, (f"NOT {self.takings}.at_start",))]

    def _metrics(self, name: str, aggregate: str, expression: str, *conditions: str) -> list[Json]:
        """One metric per takings path, aliased `<name>_<i>`, summed afterwards."""
        out: list[Json] = []
        for i, (path, extra) in enumerate(self._paths()):
            where = self._taken(path, *extra, *(c.format(t=path) for c in conditions))
            out.append(_metric(f"{aggregate}({expression.format(t=path)}) FILTER (WHERE {where})", f"{name}_{i}"))
        return out

    def _takers_metric(self) -> Json:
        if self.item.unit is Level.LINE:
            return _metric(f"count({self.takings}.*) FILTER (WHERE {self._taken(self.takings)})", "t")
        return _metric(f"count_distinct({self.takings}.account) FILTER (WHERE {self._taken(self.takings)})", "t")

    def _run(self, *, extra: list[Json], metrics: list[Json]) -> list[Row]:
        query: Query = {
            "population": self.root,
            "dimensions": [*self._dimensions(), *extra],
            "metrics": metrics,
            "filters": self._filters(),
        }
        if self.item.condition is None:
            return run_quietly(self.runner, query)
        keys: list[Json] = list(KEYS[self.root])
        units: Json = {"name": UNITS, "to": UNITS, "from_columns": keys, "to_columns": keys}
        query["extensions"] = [{"dataset": self.root, "relationships": [units]}]
        return run_quietly(self.runner, [unit_stage(self.item, filters=self._filters()), query])

    def _key(self, row: Row) -> Key:
        stratum = row.get("stratum")
        group = tuple(NONE_SEGMENT if row[f"g{i}"] is None else str(row[f"g{i}"]) for i in range(len(self.by)))
        return to_date(row["period"]), None if self.item.condition is None else bool(stratum), group

    # Cells

    def cells(self) -> list["Cell"]:
        item = self.item
        metrics = [_metric(f"count({self.root}.*)", "n"), self._takers_metric()]
        metrics += self._metrics("a", "sum", "{t}.amount")
        metrics += self._metrics("l", "count", "{t}.line", "{t}.line IS NOT NULL")
        if item.shape is Shape.KNOWN_VALUE:
            metrics += [
                _metric(f"sum({self.lines}.value)", "v"),
                _metric(f"count({self.lines}.*)", "nl"),
            ]
        if item.shape is Shape.QUANTITY:
            term = item.cause
            metrics += [
                _metric(f"sum({self.lines}.{PRICE}{term})", "p"),
                _metric(f"count({self.lines}.*)", "nl"),
            ]
            metrics += self._metrics("q", "sum", f"{{t}}.{QUANTITY}{term}")
        rows = {self._key(r): r for r in self._run(extra=[], metrics=metrics)}
        extras = self._extras()
        strata: list[bool | None] = [None] if item.condition is None else [True, False]
        out: list[Cell] = []
        for period in self.periods:
            groups = {k[2] for k in rows if k[0] == period}
            if item.population is None:
                groups = {k[2] for k, r in rows.items() if k[0] == period and _number(r["t"])}
            if not self.by:
                groups = {()}
            for group in sorted(groups):
                for stratum in strata:
                    key = (period, stratum, group)
                    out.append(self._cell(key=key, row=rows.get(key, {}), extras=extras))
        return out

    def _extras(self) -> dict[str, dict[Key, list[Row]]]:
        """The per-entry-period, per-option and per-origin rows, by cell."""
        shape = self.item.shape
        found: dict[str, dict[Key, list[Row]]] = {}
        if self.item.population is Population.COHORTS:
            metrics = [_metric(f"count({self.root}.*)", "n"), self._takers_metric()]
            found["cohorts"] = self._grouped(extra=[_dim(f"{self.root}.entry_period", "c")], metrics=metrics)
        if shape is Shape.CHOICE_THEN_QUANTITY:
            found["options"] = self._options()
        if shape is Shape.CHOICE_BY_ORIGIN:
            found["origins"], found["moves"] = self._origins()
        return found

    def _grouped(self, *, extra: list[Json], metrics: list[Json]) -> dict[Key, list[Row]]:
        out: dict[Key, list[Row]] = defaultdict(list)
        for row in self._run(extra=extra, metrics=metrics):
            out[self._key(row)].append(row)
        return out

    def _options(self) -> dict[Key, list[Row]]:
        """Per option: lines, base, and each quantity term's quantity and price times quantity, summed over paths."""
        out: dict[Key, list[Row]] = defaultdict(list)
        for path, extra in self._paths():
            conditions = (*extra, f"{path}.line IS NOT NULL")
            where = self._taken(path, *conditions)
            metrics = [
                _metric(f"count({path}.*) FILTER (WHERE {where})", "l"),
                _metric(f"sum({path}.base) FILTER (WHERE {where})", "b"),
            ]
            for i, t in enumerate(self.quantities):
                metrics += [
                    _metric(f"sum({path}.{QUANTITY}{t}) FILTER (WHERE {where})", f"q{i}"),
                    _metric(f"sum({path}.{PRICE}{t} * {path}.{QUANTITY}{t}) FILTER (WHERE {where})", f"pq{i}"),
                ]
            dims: list[Json] = [_dim(f"{path}.{k}", f"o{i}") for i, k in enumerate(self.choice)]
            for row in self._run(extra=dims, metrics=metrics):
                if _number(row["l"]):
                    out[self._key(row)].append(row)
        return out

    def _origins(self) -> tuple[dict[Key, list[Row]], dict[Key, list[Row]]]:
        """Per origin its population and takers, and per origin and destination the takers and amount."""
        attribute = self.item.cause
        line_unit = self.item.unit is Level.LINE
        path = self.takings if line_unit else f"{self.lines}.{TAKINGS}"
        origin = _dim(f"{self.lines}.{attribute}", "j")
        taken = self._taken(path)
        count = f"count({path}.*)" if line_unit else f"count_distinct({path}.account)"
        origins = self._grouped(
            extra=[origin],
            metrics=[
                _metric(f"count({self.root}.*)", "n"),
                _metric(f"{count} FILTER (WHERE {taken})", "t"),
            ],
        )
        moves: dict[Key, list[Row]] = defaultdict(list)
        metrics = [
            _metric(f"{count} FILTER (WHERE {taken})", "t"),
            _metric(f"sum({path}.amount) FILTER (WHERE {taken})", "a"),
        ]
        for row in self._run(extra=[origin, _dim(f"{path}.destination", "k")], metrics=metrics):
            if _number(row["t"]):
                moves[self._key(row)].append(row)
        return origins, moves

    def _cell(self, *, key: Key, row: Row, extras: Mapping[str, Mapping[Key, list[Row]]]) -> Cell:
        item = self.item
        period, stratum, group = key
        n, t = int(_number(row.get("n"))), int(_number(row.get("t")))
        amount = _summed(row, "a")
        lines = _summed(row, "l")
        factors: list[Factor] = []
        population: int | None = n
        if item.population is None:
            factors.append(Factor(name="arrivals", type=FactorType.ARRIVALS, value=t))
            population = None
        elif item.population is Population.COHORTS:
            for c in sorted(extras["cohorts"].get(key, []), key=lambda r: str(r["c"])):
                n_c, t_c = _number(c["n"]), _number(c["t"])
                entry = None if c["c"] is None else to_date(c["c"])
                factors += [
                    Factor(name="population", type=FactorType.POPULATION, value=n_c, entry_period=entry),
                    Factor(name="incidence", type=FactorType.INCIDENCE, value=_ratio(t_c, n_c), entry_period=entry),
                ]
        elif item.shape is not Shape.CHOICE_BY_ORIGIN:
            factors += [
                Factor(name="population", type=FactorType.POPULATION, value=n),
                Factor(name="incidence", type=FactorType.INCIDENCE, value=_ratio(t, n)),
            ]
        factors += self._shape_factors(row=row, key=key, extras=extras, takers=t, amount=amount, lines=lines)
        return Cell(
            item=item.name,
            period=period,
            group=group,
            eligible=stratum,
            sign=item.sign,
            shape=item.shape,
            population=population,
            takers=t,
            amount=amount,
            factors=factors,
        )

    def _shape_factors(
        self,
        *,
        row: Row,
        key: Key,
        extras: Mapping[str, Mapping[Key, list[Row]]],
        takers: int,
        amount: float,
        lines: float,
    ) -> list[Factor]:
        item = self.item
        lines_factor = Factor(name="lines", type=FactorType.QUANTITY, value=_ratio(lines, takers))
        if item.shape is Shape.KNOWN_VALUE:
            return self._known_value(row=row, takers=takers, amount=amount, lines=lines, lines_factor=lines_factor)
        if item.shape is Shape.QUANTITY:
            return self._quantity(row=row, takers=takers, amount=amount, lines=lines, lines_factor=lines_factor)
        if item.shape is Shape.GAP:
            return [Factor(name="gap", type=FactorType.AMOUNT, value=_ratio(amount, takers))]
        if item.shape is Shape.CHOICE_THEN_QUANTITY:
            return [lines_factor, *self._choices(rows=extras["options"].get(key, []), lines=lines)]
        if item.shape is Shape.CHOICE_BY_ORIGIN:
            return self._moves(origins=extras["origins"].get(key, []), moves=extras["moves"].get(key, []))
        return []

    def _per_line(self, lines_factor: Factor) -> list[Factor]:
        """Lines per taker, for an account-unit item whose takings are per line."""
        item = self.item
        return [lines_factor] if item.unit is Level.ACCOUNT and item.kind is not CauseKind.TRANSITION else []

    def _known_value(self, *, row: Row, takers: int, amount: float, lines: float, lines_factor: Factor) -> list[Factor]:
        on_lines = self.item.kind is CauseKind.LINE_CHANGE
        average = _ratio(_number(row.get("v")), _number(row.get("nl" if on_lines else "n")))
        own = _ratio(self.item.sign * amount, lines if on_lines else takers)
        return self._per_line(lines_factor) + _selected(
            name="value", kind=FactorType.KNOWN_VALUE, average=average, own=own, takers=takers
        )

    def _quantity(self, *, row: Row, takers: int, amount: float, lines: float, lines_factor: Factor) -> list[Factor]:
        term, quantity = self.item.cause, _summed(row, "q")
        held = lines if self.item.unit is Level.ACCOUNT else takers
        out = self._per_line(lines_factor)
        out.append(Factor(name="quantity", type=FactorType.QUANTITY, value=_ratio(quantity, held), term=term))
        average = _ratio(_number(row.get("p")), _number(row.get("nl")))
        own = _ratio(self.item.sign * amount, quantity)
        return out + _selected(name="price", kind=FactorType.PRICE, average=average, own=own, takers=takers, term=term)

    def _ordered(self) -> bool:
        attributes = {a.name: a for a in self.machine.attributes}
        if self.item.shape is Shape.CHOICE_BY_ORIGIN:
            return attributes[self.item.cause].options is not None
        return len(self.choice) == 1 and attributes[self.choice[0]].options is not None

    def _check_options(self, attribute: str, values: list[str | None]) -> None:
        options = next(a.options for a in self.machine.attributes if a.name == attribute)
        if options is None:
            return
        undeclared = sorted({v for v in values if v is not None and v not in options})
        if undeclared:
            raise ValueError(f"Attribute {attribute!r} takes value(s) {undeclared}, not among its options {options}")

    def _choices(self, *, rows: list[Row], lines: float) -> list[Factor]:
        kind = FactorType.ORDERED_CHOICE if self._ordered() else FactorType.CHOICE
        merged: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for row in rows:
            values = [None if row[f"o{i}"] is None else str(row[f"o{i}"]) for i in range(len(self.choice))]
            if kind is FactorType.ORDERED_CHOICE:
                self._check_options(self.choice[0], values)
            option = _joined(values)
            sums = ["l", "b", *(f"q{i}" for i in range(len(self.quantities)))]
            for name in [*sums, *(f"pq{i}" for i in range(len(self.quantities)))]:
                merged[option][name] += _number(row[name])
        out: list[Factor] = []
        for option, sums in sorted(merged.items()):
            count = sums["l"]
            out += [
                Factor(name="share", type=kind, value=_ratio(count, lines), option=option),
                Factor(name="base", type=FactorType.PRICE, value=_ratio(sums["b"], count), option=option),
            ]
            for i, t in enumerate(self.quantities):
                quantity = sums[f"q{i}"]
                out += [
                    Factor(
                        name="quantity", type=FactorType.QUANTITY, value=_ratio(quantity, count), option=option, term=t
                    ),
                    Factor(
                        name="price",
                        type=FactorType.PRICE,
                        value=_ratio(sums[f"pq{i}"], quantity),
                        option=option,
                        term=t,
                    ),
                ]
        return out

    def _moves(self, *, origins: list[Row], moves: list[Row]) -> list[Factor]:
        attribute = self.item.cause
        kind = FactorType.ORDERED_CHOICE if self._ordered() else FactorType.CHOICE
        self._check_options(attribute, [_text(r["j"]) for r in origins] + [_text(r["k"]) for r in moves])
        takers = {_label(r["j"]): _number(r["t"]) for r in origins}
        out: list[Factor] = []
        for r in sorted(origins, key=lambda r: _label(r["j"])):
            origin = _label(r["j"])
            if not _number(r["n"]):
                continue
            n, t = _number(r["n"]), _number(r["t"])
            out += [
                Factor(name="population", type=FactorType.POPULATION, value=n, origin=origin),
                Factor(name="incidence", type=FactorType.INCIDENCE, value=_ratio(t, n), origin=origin),
            ]
            for m in sorted((m for m in moves if _label(m["j"]) == origin), key=lambda m: _label(m["k"])):
                destination = _label(m["k"])
                t_k, a_k = _number(m["t"]), _number(m["a"])
                out += [
                    Factor(
                        name="share", type=kind, value=_ratio(t_k, takers[origin]), origin=origin, option=destination
                    ),
                    Factor(
                        name="gap", type=FactorType.PRICE, value=_ratio(a_k, t_k), origin=origin, option=destination
                    ),
                ]
        return out


def _dim(field: str, alias: str) -> Json:
    return {"field": field, "alias": alias}


def _metric(metric: str, alias: str) -> Json:
    return {"metric": metric, "alias": alias}


def _stopped(machine: StateMachine) -> str | None:
    return machine.lines.stopped.name if machine.lines else None


def _selected(
    *, name: str, kind: FactorType, average: float | None, own: float | None, takers: int, term: str | None = None
) -> list[Factor]:
    """A population average and its selection ratio, or the takers' own average when the population's is 0."""
    if takers and average == 0:
        return [Factor(name=name, type=kind, value=own, term=term)]
    selection = None if own is None or not average else own / average
    return [
        Factor(name=name, type=kind, value=average, term=term),
        Factor(name="selection", type=FactorType.SELECTION, value=selection, term=term),
    ]


def _summed(row: Row, name: str) -> float:
    return sum(_number(v) for k, v in row.items() if k.startswith(f"{name}_") and k[len(name) + 1 :].isdigit())


def _ratio(numerator: float, denominator: float) -> float | None:
    return None if not denominator else numerator / denominator


def _number(value: object) -> float:
    if value is None:
        return 0.0
    if isinstance(value, Decimal | int | float):
        return float(value)
    raise ValueError(f"Not a number: {value!r}")


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _label(value: object) -> str:
    return NONE_SEGMENT if value is None else str(value)


def _joined(values: Sequence[str | None]) -> str:
    """A choice's option label: its values joined by `|`, with `\\` and `|` inside a value escaped."""
    return "|".join(_label(v).replace("\\", "\\\\").replace("|", "\\|") for v in values)
