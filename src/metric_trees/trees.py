"""Metric trees generated from a ledger: movements and drivers, optionally cut by one attribute or grouping field."""

import datetime as dt
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path

from pydantic import BaseModel, PrivateAttr, model_validator

from metric_trees.factor_tree import check_split, with_factors
from metric_trees.factors import Split
from metric_trees.facts import ACCOUNT_PERIODS, Facts, ledger_digest
from metric_trees.ledger import Ledger
from metric_trees.models import NET_CHANGE, NONE_SEGMENT, Grain, Level, Movement, PeriodEntry, Role
from metric_trees.movements import MovementRule, movement_entries
from metric_trees.source.queries import attribute_changes
from metric_trees.source.run import Row, Runner, open_store, to_date, to_int, to_optional_text, to_text
from metric_trees.tree import Decomposition, Metric, MetricTree, Operator, Partition

Change = tuple[dt.date, int, bool, str | None]  # (date, seq, stopped, value) of one attribute change
Segmenter = Callable[[PeriodEntry], str]


class Actual(BaseModel):
    metric: str
    period: dt.date
    segment: str | None = None  # None: the whole node
    value: float | None  # None: undefined, e.g. a factor without takers


class Actuals(BaseModel):
    """A value per metric, period and segment; 0 inside the periods when no row is given, None for a None row."""

    grain: Grain
    periods: list[dt.date]
    values: list[Actual] = []

    _index: dict[tuple[str, dt.date, str | None], float | None] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _build(self) -> "Actuals":
        self._index = {(a.metric, a.period, a.segment): a.value for a in self.values}
        return self

    def get(self, *, metric: str, period: dt.date, segment: str | None = None) -> float | None:
        """None outside the periods or where undefined."""
        if period not in self.periods:
            return None
        return self._index.get((metric, period, segment), 0.0)


class GeneratedTree(BaseModel):
    tree: MetricTree
    actuals: Actuals


def movements_tree(
    *,
    ledger: Ledger,
    rule: MovementRule = MovementRule.ACCOUNT_NET,
    cut: str | None = None,
    storage: str | Path | None = None,
    facts: Facts | None = None,
) -> GeneratedTree:
    """net_change = new + expansion + contraction + churn + reactivation; a cut reads an attribute from `storage`, a
    grouping field from `facts`."""
    segment = _segmenter(ledger=ledger, cut=cut, storage=storage, facts=_facts(ledger=ledger, split=None, facts=facts))
    partitions = [] if cut is None else [Partition(dimension=cut)]
    leaves = [Metric(name=m.value, partitions=partitions) for m in Movement]
    root = _sum(name=NET_CHANGE, operands=[m.name for m in leaves], partitions=partitions)
    tree = MetricTree(metrics=[root, *leaves])
    entries = movement_entries(ledger=ledger, rule=rule)
    return GeneratedTree(
        tree=tree,
        actuals=_actuals(ledger=ledger, tree=tree, entries=entries, leaf=lambda e: str(e.movement), segment=segment),
    )


def drivers_tree(
    *,
    ledger: Ledger,
    split: Split | None = None,
    cut: str | None = None,
    storage: str | Path | None = None,
    facts: Facts | None = None,
) -> GeneratedTree:
    """net_change = Σ role, each role = Σ its causes, each item's cause split into the factors of `split` when
    given; a cut reads an attribute from `storage`, a grouping field from the split's facts or `facts`."""
    if split is not None:
        check_split(ledger=ledger, split=split, cut=cut)
    found = _facts(ledger=ledger, split=split, facts=facts)
    segment = _segmenter(ledger=ledger, cut=cut, storage=storage, facts=found)
    partitions = [] if cut is None else [Partition(dimension=cut)]
    causes = ledger.causes
    roles = [r for r in Role if any(c.role is r for c in causes)]
    metrics = [_sum(name=NET_CHANGE, operands=[r.value for r in roles], partitions=partitions)]
    for role in roles:
        operands = [c.name for c in causes if c.role is role]
        metrics.append(_sum(name=role.value, operands=operands, partitions=partitions, role=role))
    metrics += [Metric(name=c.name, role=c.role, partitions=partitions) for c in causes]
    tree = MetricTree(metrics=metrics)
    actuals = _actuals(ledger=ledger, tree=tree, entries=ledger.period_entries, leaf=lambda e: e.cause, segment=segment)
    if split is None:
        return GeneratedTree(tree=tree, actuals=actuals)
    segments = sorted({a.segment for a in actuals.values if a.segment is not None})
    tree, values, new = with_factors(tree=tree, periods=ledger.periods, segments=segments, split=split)
    rows = [a for a in actuals.values if a.metric not in new]
    rows += [Actual(metric=m, period=p, segment=s, value=v) for m, p, s, v in values]
    return GeneratedTree(tree=tree, actuals=Actuals(grain=actuals.grain, periods=actuals.periods, values=rows))


def _sum(*, name: str, operands: list[str], partitions: list[Partition], role: Role = Role.UNSPECIFIED) -> Metric:
    return Metric(
        name=name,
        role=role,
        decompositions=[Decomposition(operator=Operator.SUM, operands=operands)],
        partitions=partitions,
    )


def _facts(*, ledger: Ledger, split: Split | None, facts: Facts | None) -> Facts | None:
    """The split's facts, else those given; refused when they differ from the split's or are of another ledger."""
    if split is not None and facts is not None and facts != split.facts:
        raise ValueError("The facts given are not the split's: give the split alone, or the facts it was made from")
    found = split.facts if split is not None else facts
    if found is not None and found.ledger != ledger_digest(ledger):
        raise ValueError("The facts were written from another ledger")
    return found


def _segmenter(*, ledger: Ledger, cut: str | None, storage: str | Path | None, facts: Facts | None) -> Segmenter | None:
    """The segment of an entry under the cut: by an attribute from the store, or by a grouping field of the facts."""
    if cut is None:
        return None
    if cut in {a.name for a in ledger.machine.attributes}:
        if storage is None:
            raise ValueError(f"A cut by {cut!r} needs the store the ledger was read from (storage=)")
        return _attribute_segmenter(ledger=ledger, cut=cut, storage=storage)
    if facts is None:
        raise ValueError(
            f"Cannot cut by {cut!r}: not an attribute of the machine, and a cut by a grouping field needs the facts "
            + "(facts=, or a split)"
        )
    if cut not in facts.fields:
        raise ValueError(f"Cannot cut by {cut!r}: not an attribute of the machine or a grouping field of the facts")
    return _field_segmenter(facts=facts, cut=cut)


def _field_segmenter(*, facts: Facts, cut: str) -> Segmenter:
    """An entry's segment: its account's grouping field on its `account_periods` row of the period."""
    rows = Runner(store=open_store(facts.store), as_of=None).run(
        {"population": ACCOUNT_PERIODS, "dimensions": [f"{ACCOUNT_PERIODS}.{k}" for k in ("account", "period", cut)]}
    )
    found = {(to_text(r["account"]), to_date(r["period"])): to_optional_text(r[cut]) for r in rows}

    def segment(e: PeriodEntry) -> str:
        value = found.get((e.entity_id, e.period))
        return NONE_SEGMENT if value is None else value

    return segment


def _actuals(
    *,
    ledger: Ledger,
    tree: MetricTree,
    entries: Iterable[PeriodEntry],
    leaf: Callable[[PeriodEntry], str],
    segment: Segmenter | None,
) -> Actuals:
    """Leaf sums per period and segment, zero-filled, with every parent the sum of its children."""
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


def _attribute_segmenter(*, ledger: Ledger, cut: str, storage: str | Path) -> Segmenter:
    """An entry's segment: its account's or line's attribute value at period start, or first value in the period,
    read from the store as of the ledger's date."""
    account_level = next(a.level for a in ledger.machine.attributes if a.name == cut) is Level.ACCOUNT
    rows = Runner(store=open_store(storage), as_of=ledger.as_of).run(
        attribute_changes(machine=ledger.machine, attribute=cut)
    )
    changes: dict[tuple[str, str | None], list[Change]] = defaultdict(list)
    for row in rows:
        key = (to_text(row["account"]), None if account_level else to_text(row["line"]))
        changes[key].append(_change(row, attribute=cut))
    for held in changes.values():
        held.sort(key=lambda c: (c[0], c[1]))
    cache: dict[tuple[str, str, dt.date], str] = {}

    def segment(e: PeriodEntry) -> str:
        key = (e.entity_id, e.line_id, e.period)
        if key not in cache:
            held = changes.get((e.entity_id, None if account_level else e.line_id), [])
            value = _value_at(changes=held, period=e.period)
            cache[key] = NONE_SEGMENT if value is None else value
        return cache[key]

    return segment


def _change(row: Row, *, attribute: str) -> Change:
    stopped = bool(row.get("stopped") or False)
    return to_date(row["date"]), to_int(row["seq"]), stopped, to_optional_text(row[attribute])


def _value_at(*, changes: list[Change], period: dt.date) -> str | None:
    """The value in effect at period start, else the first value in the period, else the last before it."""
    before = [c for c in changes if c[0] < period]
    if before and not before[-1][2]:
        return before[-1][3]
    present = [c for c in changes if not c[2]]
    change = next((c for c in present if c[0] >= period), None)
    change = change or next((c for c in reversed(present) if c[0] < period), None)
    return None if change is None else change[3]
