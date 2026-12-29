"""Metric trees generated from a ledger: movements and drivers, optionally cut by one attribute."""

import datetime as dt
from collections import defaultdict
from collections.abc import Callable, Iterable

from pydantic import BaseModel, PrivateAttr, model_validator

from metric_trees.events import AccountInterval, LineInterval
from metric_trees.ledger import Ledger
from metric_trees.models import NET_CHANGE, Grain, Level, Movement, PeriodEntry, Role
from metric_trees.movements import MovementRule, movement_entries
from metric_trees.tree import Decomposition, Metric, MetricTree, Operator, Partition

NONE_SEGMENT = "(none)"


class Actual(BaseModel):
    metric: str
    period: dt.date
    segment: str | None = None  # None: the whole node
    value: float


class Actuals(BaseModel):
    """A value per metric, period and segment; 0 inside the periods when no row is given."""

    grain: Grain
    periods: list[dt.date]
    values: list[Actual] = []

    _index: dict[tuple[str, dt.date, str | None], float] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _build(self) -> "Actuals":
        self._index = {(a.metric, a.period, a.segment): a.value for a in self.values}
        return self

    def get(self, *, metric: str, period: dt.date, segment: str | None = None) -> float | None:
        """None outside the periods."""
        if period not in self.periods:
            return None
        return self._index.get((metric, period, segment), 0.0)


class GeneratedTree(BaseModel):
    tree: MetricTree
    actuals: Actuals


def movements_tree(
    *, ledger: Ledger, rule: MovementRule = MovementRule.ACCOUNT_NET, cut: str | None = None
) -> GeneratedTree:
    """net_change = new + expansion + contraction + churn + reactivation."""
    partitions = _partitions(ledger=ledger, cut=cut)
    leaves = [Metric(name=m.value, partitions=partitions) for m in Movement]
    root = _sum(name=NET_CHANGE, operands=[m.name for m in leaves], partitions=partitions)
    tree = MetricTree(metrics=[root, *leaves])
    entries = movement_entries(ledger=ledger, rule=rule)
    return GeneratedTree(
        tree=tree,
        actuals=_actuals(ledger=ledger, tree=tree, entries=entries, leaf=lambda e: str(e.movement), cut=cut),
    )


def drivers_tree(*, ledger: Ledger, cut: str | None = None) -> GeneratedTree:
    """net_change = Σ role, each role = Σ its causes."""
    partitions = _partitions(ledger=ledger, cut=cut)
    causes = ledger.machine.causes
    roles = [r for r in Role if any(c.role is r for c in causes)]
    metrics = [_sum(name=NET_CHANGE, operands=[r.value for r in roles], partitions=partitions)]
    for role in roles:
        operands = [c.name for c in causes if c.role is role]
        metrics.append(_sum(name=role.value, operands=operands, partitions=partitions, role=role))
    metrics += [Metric(name=c.name, role=c.role, partitions=partitions) for c in causes]
    tree = MetricTree(metrics=metrics)
    return GeneratedTree(
        tree=tree,
        actuals=_actuals(ledger=ledger, tree=tree, entries=ledger.period_entries, leaf=lambda e: e.cause, cut=cut),
    )


def _sum(*, name: str, operands: list[str], partitions: list[Partition], role: Role = Role.UNSPECIFIED) -> Metric:
    return Metric(
        name=name,
        role=role,
        decompositions=[Decomposition(operator=Operator.SUM, operands=operands)],
        partitions=partitions,
    )


def _partitions(*, ledger: Ledger, cut: str | None) -> list[Partition]:
    if cut is None:
        return []
    if cut not in {a.name for a in ledger.machine.attributes}:
        raise ValueError(f"Cannot cut by {cut!r}: not an attribute of the machine")
    return [Partition(dimension=cut)]


def _actuals(
    *,
    ledger: Ledger,
    tree: MetricTree,
    entries: Iterable[PeriodEntry],
    leaf: Callable[[PeriodEntry], str],
    cut: str | None,
) -> Actuals:
    """Leaf sums per period and segment, zero-filled, with every parent the sum of its children."""
    segment = _segmenter(ledger=ledger, cut=cut) if cut else None
    sums: dict[tuple[str, dt.date, str | None], float] = defaultdict(float)
    segments: set[str] = set()
    for e in entries:
        sums[(leaf(e), e.period, None)] += e.amount
        if segment is not None:
            s = segment(e)
            segments.add(s)
            sums[(leaf(e), e.period, s)] += e.amount
    by_name = {m.name: m for m in tree.metrics}
    keys = [None, *sorted(segments)]
    values: dict[tuple[str, dt.date, str | None], float] = {}

    def total(name: str, period: dt.date, s: str | None) -> float:
        key = (name, period, s)
        if key not in values:
            decompositions = by_name[name].decompositions
            if decompositions:
                values[key] = sum(total(o, period, s) for o in decompositions[0].operands)
            else:
                values[key] = sums.get(key, 0.0)
        return values[key]

    rows = [
        Actual(metric=m.name, period=p, segment=s, value=total(m.name, p, s))
        for m in tree.metrics
        for p in ledger.periods
        for s in keys
    ]
    return Actuals(grain=ledger.machine.grain, periods=ledger.periods, values=rows)


def _segmenter(*, ledger: Ledger, cut: str) -> Callable[[PeriodEntry], str]:
    """An entry's segment: its account's or line's attribute value at period start, or first value in the period."""
    level = next(a.level for a in ledger.machine.attributes if a.name == cut)
    accounts: dict[str, list[AccountInterval]] = defaultdict(list)
    for r in ledger.log.accounts:
        accounts[r.account].append(r)
    lines: dict[tuple[str, str], list[LineInterval]] = defaultdict(list)
    for r in ledger.log.lines:
        lines[(r.account, r.line)].append(r)
    cache: dict[tuple[str, str, dt.date], str] = {}

    def segment(e: PeriodEntry) -> str:
        key = (e.entity_id, e.line_id, e.period)
        if key not in cache:
            if level is Level.ACCOUNT:
                row: AccountInterval | LineInterval = _at_start(rows=accounts[e.entity_id], period=e.period)
            else:
                row = _at_start(rows=lines[(e.entity_id, e.line_id)], period=e.period)
            value = row.attributes.get(cut)
            cache[key] = NONE_SEGMENT if value is None else value
        return cache[key]

    return segment


def _at_start[R: (AccountInterval, LineInterval)](*, rows: list[R], period: dt.date) -> R:
    """The row in effect at period start, else the first row starting in the period."""
    before = [r for r in rows if r.valid_from < period]
    if before and (before[-1].valid_to is None or before[-1].valid_to >= period):
        return before[-1]
    return next((r for r in rows if r.valid_from >= period), before[-1] if before else rows[0])
