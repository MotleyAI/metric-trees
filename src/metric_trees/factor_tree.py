"""A drivers tree's items decomposed into the factors of a split of the same ledger's facts."""

import datetime as dt
import math
from collections import defaultdict
from typing import final

from metric_trees.factors import Cell, Split
from metric_trees.factors import split as split_facts
from metric_trees.facts import ledger_digest
from metric_trees.items import Item, Population, Shape
from metric_trees.ledger import Ledger
from metric_trees.models import NONE_SEGMENT, CauseKind, Role
from metric_trees.tree import Decomposition, Metric, MetricTree, Operator

Key = tuple[dt.date, str | None]  # period, segment (None: the whole node)
Value = tuple[str, dt.date, str | None, float | None]  # metric, period, segment, actual
STRATA = {True: "eligible", False: "not_eligible"}


def check_split(*, ledger: Ledger, split: Split, cut: str | None) -> None:
    """Refuse a split of another ledger's facts, of a grouped ledger's tree, or grouped other than by the cut."""
    if ledger.grouping is not None:
        raise ValueError(f"The ledger is grouped by {ledger.grouping.name!r}: a split goes under an ungrouped tree")
    if split.facts.ledger != ledger_digest(ledger):
        raise ValueError("The split is of facts written from another ledger")
    if not split.facts.translated and ledger.machine.currency is not None:
        raise ValueError("The facts are in each account's own currency: a drivers tree needs the ledger translated")
    wanted = [] if cut is None else [cut]
    if split.by != wanted:
        expected = f"grouped by {cut!r} alone" if cut else "ungrouped"
        raise ValueError(f"The split is grouped by {split.by}, but this tree needs it {expected}")


def with_factors(
    *, tree: MetricTree, periods: list[dt.date], segments: list[str], split: Split
) -> tuple[MetricTree, list[Value], set[str]]:
    """The tree with every item's cause decomposed into its factors, the new nodes' actuals, and their names."""
    whole = split_facts(facts=split.facts) if split.by else split
    partitions = tree.metrics[0].partitions if tree.metrics else []
    builder = _Builder(split=whole, grouped=split if split.by else None, causes={m.name: m for m in tree.metrics})
    builder.build()
    decompositions = builder.decompositions()
    metrics = [
        m.model_copy(update={"decompositions": [decompositions[m.name]]}) if m.name in decompositions else m
        for m in tree.metrics
    ]
    new = [n for n in builder.order if n not in builder.causes]
    metrics += [
        Metric(
            name=name,
            role=builder.roles.get(name, Role.UNSPECIFIED),
            decompositions=[decompositions[name]] if name in decompositions else [],
            partitions=partitions,
        )
        for name in new
    ]
    found = sorted(set(segments) | ({c.group[0] for c in split.cells} if split.by else set()))
    keys: list[str | None] = [None, *found] if partitions else [None]
    values = [(n, p, s, builder.value(n, (p, s))) for n in new for p in periods for s in keys]
    return MetricTree(metrics=metrics, metric_impacts=tree.metric_impacts), values, set(new)


@final
class _Builder:
    """The factor nodes of every item, with their decompositions, roles and values."""

    def __init__(self, *, split: Split, grouped: Split | None, causes: dict[str, Metric]):
        self.split = split
        self.grouped = grouped
        self.causes = causes
        self.items = {i.name: i for i in split.facts.items}
        self.pending: dict[str, tuple[Operator, list[str], bool]] = {}
        self.roles: dict[str, Role] = {}
        self.order: list[str] = []  # every node added, in order
        self.factors: dict[tuple[str, dt.date, str | None], float | None] = {}
        self.amounts: dict[tuple[str, dt.date, str | None], float] = defaultdict(float)  # item and stratum nodes
        self.amounted: set[str] = set()  # item and stratum nodes, valued by their cells' amounts
        self.factor_nodes: set[str] = set()
        self.segmented: set[str] = set()  # items whose factors have segment values
        self.collections: set[str] = set()  # sums over options, destinations or cohorts: a member not taken is 0
        self.counts: set[str] = set()  # origin populations: 0 in a period the origin is absent
        self._memo: dict[tuple[str, Key], float | None] = {}

    def decompositions(self) -> dict[str, Decomposition]:
        return {
            name: Decomposition(operator=operator, operands=operands, negated=negated)
            for name, (operator, operands, negated) in self.pending.items()
        }

    def build(self) -> None:
        for item in self.items.values():
            if item.shape is not Shape.INCIDENCE_ONLY:
                self._item(item)

    def _item(self, item: Item) -> None:
        if item.kind is CauseKind.TERM:
            role = self.causes[item.cause].role
            self._operand(item.cause, Operator.SUM, item.name, role=role)
            self.roles[item.name] = role
        for cell in (c for c in self.split.cells if c.item == item.name):
            self._cell(item, cell, segment=None)
        if self.grouped is None:
            return
        if self.grouped.adds_up(item.name):
            self.segmented.add(item.name)
        for cell in (c for c in self.grouped.cells if c.item == item.name):
            self._cell(item, cell, segment=cell.group[0])

    def _node(self, name: str, *, role: Role = Role.UNSPECIFIED) -> None:
        if name not in self.order:
            self.order.append(name)
            _ = self.roles.setdefault(name, role)  # a factor registered before its node keeps its role

    def _operand(
        self, parent: str, operator: Operator, child: str, *, negated: bool = False, role: Role | None = None
    ) -> None:
        self._node(parent, role=role or self.roles.get(parent, Role.UNSPECIFIED))
        self._node(child)
        operands = self.pending.get(parent, (operator, [], negated))[1]
        if child not in operands:
            operands.append(child)
        self.pending[parent] = (operator, operands, negated)

    def _factor(self, name: str, *, value: float | None, role: Role | None, key: tuple[dt.date, str | None]) -> None:
        self.roles[name] = role or Role.UNSPECIFIED
        self.factor_nodes.add(name)
        self.factors[(name, *key)] = value

    def _cell(self, item: Item, cell: Cell, *, segment: str | None) -> None:
        key = (cell.period, segment)
        role = self.causes[item.cause].role
        node = item.name
        stratum = node if cell.eligible is None else f"{node}/{STRATA[cell.eligible]}"
        if item.kind is CauseKind.TERM and stratum != node:
            self._node(node, role=role)
            self.amounted.add(node)
            self.amounts[(node, *key)] += cell.amount
        if cell.eligible is not None:
            self._operand(node, Operator.SUM, stratum, role=role)
            self.roles[stratum] = role
        self.amounted.add(stratum)
        self.amounts[(stratum, *key)] += cell.amount
        negated = item.sign < 0
        if item.shape is Shape.CHOICE_BY_ORIGIN:
            self._origins(cell=cell, stratum=stratum, key=key, role=role)
            return
        for operand in self._head(item=item, cell=cell, stratum=stratum, key=key):
            self._operand(stratum, Operator.PRODUCT, operand, negated=negated)
        if item.shape is Shape.CHOICE_THEN_QUANTITY:
            self._choices(cell=cell, stratum=stratum, key=key)
            return
        for f in cell.factors:
            if f.name not in ("population", "incidence", "arrivals"):
                name = f"{stratum}/{f.name}"
                self._operand(stratum, Operator.PRODUCT, name, negated=negated)
                self._factor(name, value=f.value, role=f.role, key=key)

    def _head(self, *, item: Item, cell: Cell, stratum: str, key: tuple[dt.date, str | None]) -> list[str]:
        """The stratum's first operands: its arrivals, its population and incidence, or its cohorts' takers."""
        if item.population is None:
            name = f"{stratum}/arrivals"
            self._factor(name, value=_value(cell, "arrivals"), role=Role.ENDOGENOUS, key=key)
            return [name]
        if item.population is Population.COHORTS:
            return [self._cohort_takers(cell=cell, stratum=stratum, key=key)]
        names = [f"{stratum}/population", f"{stratum}/incidence"]
        for name in names:
            leaf = name.rsplit("/", 1)[-1]
            self._factor(name, value=_value(cell, leaf), role=_role(leaf), key=key)
        return names

    def _cohort_takers(self, *, cell: Cell, stratum: str, key: tuple[dt.date, str | None]) -> str:
        """The takers node: a sum over entry cohorts of population × incidence, the cohort without entry `(none)`."""
        takers = f"{stratum}/takers"
        self.collections.add(takers)
        for f in cell.factors:
            if f.name != "population":
                continue
            cohort = f"{stratum}/{NONE_SEGMENT if f.entry_period is None else f.entry_period}"
            self._operand(takers, Operator.SUM, cohort)
            for name in ("population", "incidence"):
                found = cell.factor(name, entry_period=f.entry_period)
                self._operand(cohort, Operator.PRODUCT, f"{cohort}/{name}")
                self._factor(f"{cohort}/{name}", value=found.value if found else None, role=_role(name), key=key)
        return takers

    def _choices(self, *, cell: Cell, stratum: str, key: tuple[dt.date, str | None]) -> None:
        lines = f"{stratum}/lines"
        self._operand(stratum, Operator.PRODUCT, lines)
        self._factor(lines, value=_value(cell, "lines"), role=Role.ENDOGENOUS, key=key)
        options = f"{stratum}/options"
        for share in (f for f in cell.factors if f.name == "share"):
            option = f"{options}/{_part(share.option)}"
            priced = f"{option}/priced"
            self._operand(stratum, Operator.PRODUCT, options)
            self._operand(options, Operator.SUM, option)
            self.collections.add(options)
            self._operand(option, Operator.PRODUCT, f"{option}/share")
            self._operand(option, Operator.PRODUCT, priced)
            self._factor(f"{option}/share", value=share.value, role=share.role, key=key)
            base = cell.factor("base", option=share.option)
            self._operand(priced, Operator.SUM, f"{option}/base")
            self._factor(f"{option}/base", value=base.value if base else None, role=Role.CONTROLLED, key=key)
            for q in (f for f in cell.factors if f.name == "quantity" and f.option == share.option):
                term = f"{option}/{q.term}"
                price = cell.factor("price", option=share.option, term=q.term)
                self._operand(priced, Operator.SUM, term)
                self._operand(term, Operator.PRODUCT, f"{term}/price")
                self._operand(term, Operator.PRODUCT, f"{term}/quantity")
                self._factor(f"{term}/price", value=price.value if price else None, role=Role.CONTROLLED, key=key)
                self._factor(f"{term}/quantity", value=q.value, role=Role.ENDOGENOUS, key=key)

    def _origins(self, *, cell: Cell, stratum: str, key: tuple[dt.date, str | None], role: Role) -> None:
        for n in (f for f in cell.factors if f.name == "population"):
            origin = f"{stratum}/{_part(n.origin)}"
            self._operand(stratum, Operator.SUM, origin)
            self.roles[origin] = role
            incidence = cell.factor("incidence", origin=n.origin)
            for name, value in (("population", n.value), ("incidence", incidence.value if incidence else None)):
                self._operand(origin, Operator.PRODUCT, f"{origin}/{name}")
                self._factor(f"{origin}/{name}", value=value, role=_role(name), key=key)
            self.counts.add(f"{origin}/population")
            moves = f"{origin}/moves"
            for share in (f for f in cell.factors if f.name == "share" and f.origin == n.origin):
                move = f"{moves}/{_part(share.option)}"
                gap = cell.factor("gap", origin=n.origin, option=share.option)
                self._operand(origin, Operator.PRODUCT, moves)
                self._operand(moves, Operator.SUM, move)
                self.collections.add(moves)
                self._operand(move, Operator.PRODUCT, f"{move}/share")
                self._operand(move, Operator.PRODUCT, f"{move}/gap")
                self._factor(f"{move}/share", value=share.value, role=share.role, key=key)
                self._factor(f"{move}/gap", value=gap.value if gap else None, role=Role.CONTROLLED, key=key)

    def value(self, name: str, key: Key) -> float | None:
        """A node's actual: its factor, its cells' amount, or the product or sum of its operands."""
        period, segment = key
        if segment is not None and name.split("/")[0] not in self.segmented:
            return None
        if name in self.factor_nodes:
            return self.factors.get((name, period, segment), 0.0 if name in self.counts else None)
        if name in self.amounted:
            return self.amounts.get((name, period, segment), 0.0)
        if (name, key) not in self._memo:
            self._memo[(name, key)] = self._combined(name, key)
        return self._memo[(name, key)]

    def _combined(self, name: str, key: Key) -> float | None:
        if name not in self.pending:  # a collection with no members in any period
            return 0.0 if name in self.collections else None
        operator, operands, negated = self.pending[name]
        parts = [self.value(o, key) for o in operands]
        defined = [p for p in parts if p is not None]
        if operator is Operator.SUM and name in self.collections:
            return sum(defined)
        if operator is Operator.SUM:
            return None if len(defined) < len(parts) else sum(defined)
        if 0 in defined:
            return 0.0
        if len(defined) < len(parts):
            return None
        product = math.prod(defined)
        return -product if negated else product


def _value(cell: Cell, name: str) -> float | None:
    found = cell.factor(name)
    return None if found is None else found.value


def _part(label: str | None) -> str:
    """A data label as one segment of a node name, with `\\` and `/` escaped."""
    return str(label).replace("\\", "\\\\").replace("/", "\\/")


def _role(name: str) -> Role:
    return Role.ENDOGENOUS if name == "incidence" else Role.UNSPECIFIED
