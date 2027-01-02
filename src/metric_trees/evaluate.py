"""Evaluating a metric tree for one period: leaf baselines from providers, rolled up through sums; a node decomposed
otherwise is a leaf of the roll-up, and the nodes below it are evaluated on their own."""

import datetime as dt
from collections.abc import Iterable, Mapping
from typing import final

from pydantic import BaseModel

from metric_trees.baselines import BaselineProvider
from metric_trees.tree import Metric, MetricTree, Operator, Scenario
from metric_trees.trees import Actuals


class NodeValue(BaseModel):
    metric: str
    segment: str | None = None
    actual: float | None
    baseline: float | None
    contribution: float | None  # actual − baseline
    scenario: Scenario | None  # None on a parent whose leaves use different scenarios
    flags: list[str] = []


class EvaluatedTree(BaseModel):
    tree: MetricTree
    period: dt.date
    nodes: list[NodeValue]

    def node(self, *, metric: str, segment: str | None = None) -> NodeValue:
        found = next((n for n in self.nodes if (n.metric, n.segment) == (metric, segment)), None)
        if found is None:
            raise KeyError(f"No node {metric!r} segment {segment!r}")
        return found


class _Rolled(BaseModel):
    value: NodeValue
    missing: int  # leaves without a baseline
    scenarios: set[Scenario]


def evaluate(
    *,
    tree: MetricTree,
    actuals: Actuals,
    period: dt.date,
    providers: Iterable[BaselineProvider],
    override: Scenario | Mapping[str, Scenario] | None = None,
) -> EvaluatedTree:
    """Every node's actual, baseline and contribution; baselines are set on leaves and summed up."""
    for m in tree.metrics:
        _check_evaluable(m)
    _check_acyclic(tree)
    evaluator = _Evaluator(tree=tree, actuals=actuals, period=period, providers=providers, override=override)
    segments = sorted({a.segment for a in actuals.values if a.segment is not None})
    below = _below_non_sums(tree)
    nodes: list[NodeValue] = []
    for m in tree.metrics:
        keys = [None, *segments] if m.partitions else [None]
        for segment in keys:
            if m.name in below:
                nodes.append(evaluator.below(name=m.name, segment=segment))
            else:
                nodes.append(evaluator.roll(name=m.name, segment=segment).value)
    return EvaluatedTree(tree=tree, period=period, nodes=nodes)


def _check_evaluable(metric: Metric) -> None:
    if len(metric.decompositions) > 1:
        raise ValueError(f"Metric {metric.name!r}: only one decomposition per metric can be evaluated")
    if _summed(metric) and metric.baseline is not None:
        raise ValueError(f"Metric {metric.name!r} has children, so it cannot set a baseline; set it on its leaves")


def _summed(metric: Metric) -> bool:
    return bool(metric.decompositions) and metric.decompositions[0].operator is Operator.SUM


def _below_non_sums(tree: MetricTree) -> set[str]:
    """Every node below a node decomposed by anything but a sum, unless a roll-up also sums it."""
    children = {m.name: [o for d in m.decompositions for o in d.operands] for m in tree.metrics}
    below = _reached(
        children, [o for m in tree.metrics if m.decompositions and not _summed(m) for o in children[m.name]]
    )
    summed = {m.name: children[m.name] if _summed(m) else [] for m in tree.metrics}
    rolled = _reached(summed, [o for m in tree.metrics if m.name not in below for o in summed[m.name]])
    return below - rolled


def _reached(children: Mapping[str, list[str]], start: list[str]) -> set[str]:
    found: set[str] = set()
    stack = list(start)
    while stack:
        name = stack.pop()
        if name not in found:
            found.add(name)
            stack += children[name]
    return found


def _check_acyclic(tree: MetricTree) -> None:
    children = {m.name: [o for d in m.decompositions for o in d.operands] for m in tree.metrics}
    done: set[str] = set()

    def visit(name: str, path: list[str]) -> None:
        if name in path:
            cycle = " -> ".join(path[path.index(name) :] + [name])
            raise ValueError(f"Decomposition cycle {cycle} cannot be evaluated")
        if name not in done:
            for child in children[name]:
                visit(child, [*path, name])
            done.add(name)

    for m in tree.metrics:
        visit(m.name, [])


@final
class _Evaluator:
    """Leaf baselines from providers, summed up through the tree, memoised per node and segment."""

    def __init__(
        self,
        *,
        tree: MetricTree,
        actuals: Actuals,
        period: dt.date,
        providers: Iterable[BaselineProvider],
        override: Scenario | Mapping[str, Scenario] | None,
    ):
        self.metrics = {m.name: m for m in tree.metrics}
        self.actuals = actuals
        self.period = period
        self.registry = {p.scenario: p for p in providers}
        self.override = override
        self.rolled: dict[tuple[str, str | None], _Rolled] = {}

    def roll(self, *, name: str, segment: str | None) -> _Rolled:
        key = (name, segment)
        if key not in self.rolled:
            metric = self.metrics[name]
            self.rolled[key] = self._parent(metric, segment) if _summed(metric) else self._leaf(metric, segment)
        return self.rolled[key]

    def below(self, *, name: str, segment: str | None) -> NodeValue:
        """A node below a non-sum node: its actual and its own provider's baseline, with no contribution."""
        return self._leaf(self.metrics[name], segment).value.model_copy(update={"contribution": None})

    def _scenario(self, metric: Metric) -> Scenario:
        if isinstance(self.override, Scenario):
            return self.override
        if self.override is not None and metric.name in self.override:
            return self.override[metric.name]
        return metric.effective_baseline

    def _actual(self, metric: Metric, segment: str | None) -> float | None:
        return self.actuals.get(metric=metric.name, period=self.period, segment=segment)

    def _leaf(self, metric: Metric, segment: str | None) -> _Rolled:
        scenario = self._scenario(metric)
        provider = self.registry.get(scenario)
        baseline = None
        if provider is None:
            flags = [f"no provider: {scenario.value}"]
        else:
            baseline = provider.baseline(actuals=self.actuals, metric=metric.name, period=self.period, segment=segment)
            flags = [] if baseline is not None else ["no data"]
        value = _node(
            metric=metric.name,
            segment=segment,
            actual=self._actual(metric, segment),
            baseline=baseline,
            scenario=scenario,
            flags=flags,
        )
        return _Rolled(value=value, missing=int(baseline is None), scenarios={scenario})

    def _parent(self, metric: Metric, segment: str | None) -> _Rolled:
        children = [self.roll(name=o, segment=segment) for o in metric.decompositions[0].operands]
        missing = sum(c.missing for c in children)
        scenarios = {s for c in children for s in c.scenarios}
        baseline, flags = None, []
        if missing:
            flags = [f"{missing} {'leaf' if missing == 1 else 'leaves'} without baseline"]
        else:
            baseline = sum(c.value.baseline or 0.0 for c in children)
        value = _node(
            metric=metric.name,
            segment=segment,
            actual=self._actual(metric, segment),
            baseline=baseline,
            scenario=next(iter(scenarios)) if len(scenarios) == 1 else None,
            flags=flags,
        )
        return _Rolled(value=value, missing=missing, scenarios=scenarios)


def _node(
    *,
    metric: str,
    segment: str | None,
    actual: float | None,
    baseline: float | None,
    scenario: Scenario | None,
    flags: list[str],
) -> NodeValue:
    contribution = None if actual is None or baseline is None else actual - baseline
    return NodeValue(
        metric=metric,
        segment=segment,
        actual=actual,
        baseline=baseline,
        contribution=contribution,
        scenario=scenario,
        flags=flags,
    )
