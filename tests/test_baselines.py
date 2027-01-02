from datetime import date
from typing import ClassVar, override

import pytest
from builders import APR, JUN, MAY, grouped_saas_ledger
from splits import fixture_factor_tree

from metric_trees import (
    Actual,
    Actuals,
    BaselineProvider,
    EvaluatedTree,
    GeneratedTree,
    Grain,
    Metric,
    MetricTree,
    Operator,
    Partition,
    PreviousPeriod,
    PreviousYear,
    Role,
    Scenario,
    drivers_tree,
    evaluate,
)

PROVIDERS = [PreviousPeriod(), PreviousYear()]


def tree(**leaf_updates: dict[str, object]) -> MetricTree:
    """net_change = a (unspecified, PP) + b (exogenous, PP) + c (endogenous, MD)."""
    leaves = {
        "a": Metric(name="a"),
        "b": Metric(name="b", role=Role.EXOGENOUS),
        "c": Metric(name="c", role=Role.ENDOGENOUS),
    }
    leaves = {n: m.model_copy(update=leaf_updates.get(n, {})) for n, m in leaves.items()}
    root = Metric.model_validate(
        {"name": "net_change", "decompositions": [{"operator": "sum", "operands": list(leaves)}]}
    )
    return MetricTree(metrics=[root, *leaves.values()])


def monthly(values: dict[str, dict[date, float]], *, periods: list[date] | None = None) -> Actuals:
    rows = [Actual(metric=m, period=p, value=v) for m, by_period in values.items() for p, v in by_period.items()]
    return Actuals(grain=Grain.MONTH, periods=periods or [APR, MAY], values=rows)


ACTUALS = monthly(
    {
        "a": {APR: 10, MAY: 15},
        "b": {APR: 20, MAY: 18},
        "c": {APR: 30, MAY: 40},
        "net_change": {APR: 60, MAY: 73},
    }
)


def test_previous_period():
    actuals = monthly({"churn": {APR: -300, MAY: -250}})
    assert PreviousPeriod().scenario is Scenario.PREVIOUS_PERIOD
    assert PreviousPeriod().baseline(actuals=actuals, metric="churn", period=MAY) == -300


def test_previous_year_monthly():
    periods = [date(2025, m, 1) for m in range(1, 13)] + [date(2026, m, 1) for m in range(1, 7)]
    actuals = Actuals(
        grain=Grain.MONTH,
        periods=periods,
        values=[Actual(metric="fx", period=date(2025, 6, 1), value=12)],
    )
    assert PreviousYear().scenario is Scenario.PREVIOUS_YEAR
    assert PreviousYear().baseline(actuals=actuals, metric="fx", period=JUN) == 12


def test_previous_year_at_quarterly_grain():
    periods = [date(2025, 1, 1), date(2025, 4, 1), date(2025, 7, 1), date(2025, 10, 1), date(2026, 1, 1), APR]
    actuals = Actuals(
        grain=Grain.QUARTER,
        periods=periods,
        values=[Actual(metric="fx", period=date(2025, 4, 1), value=50), Actual(metric="fx", period=APR, value=70)],
    )
    assert PreviousYear().baseline(actuals=actuals, metric="fx", period=APR) == 50
    assert PreviousPeriod().baseline(actuals=actuals, metric="fx", period=APR) == 0


def test_previous_period_at_yearly_grain():
    actuals = Actuals(
        grain=Grain.YEAR,
        periods=[date(2025, 1, 1), date(2026, 1, 1)],
        values=[Actual(metric="fx", period=date(2025, 1, 1), value=9)],
    )
    assert PreviousPeriod().baseline(actuals=actuals, metric="fx", period=date(2026, 1, 1)) == 9


def test_nothing_booked_in_range_is_zero():
    assert ACTUALS.get(metric="d", period=APR) == 0
    assert PreviousPeriod().baseline(actuals=ACTUALS, metric="d", period=MAY) == 0


def test_before_the_data():
    assert ACTUALS.get(metric="a", period=date(2026, 3, 1)) is None
    assert PreviousPeriod().baseline(actuals=ACTUALS, metric="a", period=APR) is None
    node = evaluate(tree=tree(), actuals=ACTUALS, period=APR, providers=PROVIDERS).node(metric="a")
    assert (node.actual, node.baseline, node.contribution) == (10, None, None)
    assert node.flags == ["no data"]


def test_segment_baseline():
    actuals = Actuals(
        grain=Grain.MONTH,
        periods=[APR, MAY],
        values=[Actual(metric="a", period=APR, segment="emea", value=4)],
    )
    assert PreviousPeriod().baseline(actuals=actuals, metric="a", period=MAY, segment="emea") == 4
    assert PreviousPeriod().baseline(actuals=actuals, metric="a", period=MAY, segment="americas") == 0


def test_custom_provider():
    class FlatPlan(BaselineProvider):
        scenario: ClassVar[Scenario] = Scenario.PLAN

        @override
        def baseline(self, *, actuals: Actuals, metric: str, period: date, segment: str | None = None) -> float | None:
            return 100.0

    evaluated = evaluate(
        tree=tree(c={"baseline": Scenario.PLAN}),
        actuals=ACTUALS,
        period=MAY,
        providers=[*PROVIDERS, FlatPlan()],
    )
    node = evaluated.node(metric="c")
    assert (node.scenario, node.baseline, node.contribution) == (Scenario.PLAN, 100, -60)


def test_no_provider():
    node = evaluate(tree=tree(), actuals=ACTUALS, period=MAY, providers=PROVIDERS).node(metric="c")
    assert (node.scenario, node.baseline, node.contribution) == (Scenario.MODELLED, None, None)
    assert node.actual == 40
    assert node.flags == ["no provider: MD"]


def test_override_one_scenario():
    evaluated = evaluate(
        tree=tree(), actuals=ACTUALS, period=MAY, providers=PROVIDERS, override=Scenario.PREVIOUS_PERIOD
    )
    for name, baseline in [("a", 10), ("b", 20), ("c", 30)]:
        node = evaluated.node(metric=name)
        assert (node.scenario, node.baseline, node.flags) == (Scenario.PREVIOUS_PERIOD, baseline, [])
    root = evaluated.node(metric="net_change")
    assert (root.actual, root.baseline, root.contribution) == (73, 60, 13)


def test_override_per_leaf():
    class FlatModel(BaselineProvider):
        scenario: ClassVar[Scenario] = Scenario.MODELLED

        @override
        def baseline(self, *, actuals: Actuals, metric: str, period: date, segment: str | None = None) -> float | None:
            return 35.0

    evaluated = evaluate(
        tree=tree(),
        actuals=ACTUALS,
        period=MAY,
        providers=[*PROVIDERS, FlatModel()],
        override={"a": Scenario.MODELLED},
    )
    assert evaluated.node(metric="a").baseline == 35
    assert evaluated.node(metric="b").scenario is Scenario.PREVIOUS_PERIOD
    assert evaluated.node(metric="c").baseline == 35


def test_mixed_leaves_add_up():
    actuals = monthly(
        {"a": {APR: 10, MAY: 15}, "b": {date(2025, 5, 1): 5, APR: 20, MAY: 18}, "net_change": {APR: 30, MAY: 33}},
        periods=[date(2025, m, 1) for m in range(5, 13)] + [date(2026, m, 1) for m in range(1, 6)],
    )
    two_leaves = MetricTree(
        metrics=[
            Metric.model_validate(
                {"name": "net_change", "decompositions": [{"operator": "sum", "operands": ["a", "b"]}]}
            ),
            Metric(name="a"),
            Metric(name="b", baseline=Scenario.PREVIOUS_YEAR),
        ]
    )
    evaluated = evaluate(tree=two_leaves, actuals=actuals, period=MAY, providers=PROVIDERS)
    a, b, root = (evaluated.node(metric=n) for n in ["a", "b", "net_change"])
    assert (a.baseline, b.baseline) == (10, 5)
    assert root.baseline == 15
    assert a.contribution is not None
    assert b.contribution is not None
    assert root.contribution == a.contribution + b.contribution == 18
    assert root.scenario is None


def test_uniform_scenario_shown_on_parent():
    evaluated = evaluate(
        tree=tree(), actuals=ACTUALS, period=MAY, providers=PROVIDERS, override=Scenario.PREVIOUS_PERIOD
    )
    assert evaluated.node(metric="net_change").scenario is Scenario.PREVIOUS_PERIOD


def test_missing_leaf_propagates():
    root = evaluate(tree=tree(), actuals=ACTUALS, period=MAY, providers=PROVIDERS).node(metric="net_change")
    assert (root.actual, root.baseline, root.contribution) == (73, None, None)
    assert root.flags == ["1 leaf without baseline"]


def test_missing_leaves_counted():
    evaluated = evaluate(tree=tree(b={"role": Role.CONTROLLED}), actuals=ACTUALS, period=MAY, providers=PROVIDERS)
    assert evaluated.node(metric="net_change").flags == ["2 leaves without baseline"]
    assert evaluated.node(metric="b").flags == ["no provider: PL"]


def test_partitioned_leaf_scenario_applies_to_segments():
    region = [Partition(dimension="region")]
    partitioned = MetricTree(
        metrics=[
            Metric.model_validate(
                {
                    "name": "net_change",
                    "decompositions": [{"operator": "sum", "operands": ["a", "b"]}],
                    "partitions": [{"dimension": "region"}],
                }
            ),
            Metric(name="a", partitions=region),
            Metric(name="b", partitions=region, baseline=Scenario.PREVIOUS_YEAR),
        ]
    )
    rows = [
        ("a", APR, "emea", 4),
        ("a", APR, "americas", 6),
        ("a", MAY, "emea", 5),
        ("a", MAY, "americas", 10),
        ("b", MAY, "emea", 1),
    ]
    values = [Actual(metric=m, period=p, segment=s, value=v) for m, p, s, v in rows]
    totals = {("a", APR): 10, ("a", MAY): 15, ("b", MAY): 1}
    values += [Actual(metric=m, period=p, value=v) for (m, p), v in totals.items()]
    values += [Actual(metric="net_change", period=APR, value=10), Actual(metric="net_change", period=MAY, value=16)]
    values += [
        Actual(metric="net_change", period=p, segment=s, value=v)
        for p, s, v in [(APR, "emea", 4), (APR, "americas", 6), (MAY, "emea", 6), (MAY, "americas", 10)]
    ]
    actuals = Actuals(grain=Grain.MONTH, periods=[APR, MAY], values=values)
    evaluated = evaluate(tree=partitioned, actuals=actuals, period=MAY, providers=PROVIDERS)
    a_emea = evaluated.node(metric="a", segment="emea")
    assert (a_emea.scenario, a_emea.baseline, a_emea.contribution) == (Scenario.PREVIOUS_PERIOD, 4, 1)
    b_emea = evaluated.node(metric="b", segment="emea")
    assert (b_emea.scenario, b_emea.baseline, b_emea.flags) == (Scenario.PREVIOUS_YEAR, None, ["no data"])
    root_americas = evaluated.node(metric="net_change", segment="americas")
    assert (root_americas.actual, root_americas.baseline) == (10, None)
    assert root_americas.flags == ["1 leaf without baseline"]


def test_segment_roll_up():
    region = [Partition(dimension="region")]
    partitioned = MetricTree(
        metrics=[
            Metric.model_validate(
                {
                    "name": "net_change",
                    "decompositions": [{"operator": "sum", "operands": ["a", "b"]}],
                    "partitions": [{"dimension": "region"}],
                }
            ),
            Metric(name="a", partitions=region),
            Metric(name="b", partitions=region),
        ]
    )
    rows = [("a", APR, "emea", 4), ("a", MAY, "emea", 5), ("b", APR, "emea", 2), ("b", MAY, "emea", 1)]
    values = [Actual(metric=m, period=p, segment=s, value=v) for m, p, s, v in rows]
    values += [Actual(metric=m, period=p, value=v) for m, p, _, v in rows]
    values += [Actual(metric="net_change", period=APR, value=6), Actual(metric="net_change", period=MAY, value=6)]
    values += [
        Actual(metric="net_change", period=APR, segment="emea", value=6),
        Actual(metric="net_change", period=MAY, segment="emea", value=6),
    ]
    actuals = Actuals(grain=Grain.MONTH, periods=[APR, MAY], values=values)
    root = evaluate(tree=partitioned, actuals=actuals, period=MAY, providers=PROVIDERS).node(
        metric="net_change", segment="emea"
    )
    assert (root.actual, root.baseline, root.contribution) == (6, 6, 0)


def test_baseline_on_a_parent_refused():
    metrics = tree().metrics
    metrics[0] = metrics[0].model_copy(update={"baseline": Scenario.PREVIOUS_YEAR})
    parent_baseline = MetricTree(metrics=metrics)
    with pytest.raises(ValueError, match="net_change"):
        _ = evaluate(tree=parent_baseline, actuals=ACTUALS, period=MAY, providers=PROVIDERS)


def product_tree(*, baseline: Scenario | None = None) -> MetricTree:
    return MetricTree.model_validate(
        {
            "metrics": [
                {
                    "name": "net_change",
                    "baseline": baseline,
                    "decompositions": [{"operator": "product", "operands": ["a", "b"]}],
                },
                {"name": "a"},
                {"name": "b"},
            ]
        }
    )


def test_product_decomposition():
    evaluated = evaluate(tree=product_tree(), actuals=ACTUALS, period=MAY, providers=PROVIDERS)
    root, a = evaluated.node(metric="net_change"), evaluated.node(metric="a")
    assert ((root.actual, root.baseline, root.contribution), (a.actual, a.baseline, a.contribution)) == (
        (73, 60, 13),
        (15, 10, None),
    )


def test_baseline_on_a_product_node():
    evaluated = evaluate(
        tree=product_tree(baseline=Scenario.PREVIOUS_YEAR), actuals=ACTUALS, period=MAY, providers=PROVIDERS
    )
    assert evaluated.node(metric="net_change").scenario is Scenario.PREVIOUS_YEAR


def test_reference_period_with_an_undefined_factor():
    rows = [Actual(metric="a", period=APR, value=None), Actual(metric="a", period=MAY, value=2)]
    actuals = Actuals(grain=Grain.MONTH, periods=[APR, MAY], values=rows)
    node = evaluate(tree=product_tree(), actuals=actuals, period=MAY, providers=PROVIDERS).node(metric="a")
    assert (node.baseline, node.flags) == (None, ["no data"])


def test_node_under_a_product_and_a_sum():
    """root = p + s, p = s × b, s = a + c: s and its operands are shown as the roll-up sums them."""
    metrics = [
        {"name": "root", "decompositions": [{"operator": "sum", "operands": ["p", "s"]}]},
        {"name": "p", "decompositions": [{"operator": "product", "operands": ["s", "b"]}]},
        {"name": "s", "decompositions": [{"operator": "sum", "operands": ["a", "c"]}]},
        {"name": "a"},
        {"name": "b"},
        {"name": "c"},
    ]
    shared = MetricTree.model_validate({"metrics": metrics})
    actuals = monthly(
        {
            "a": {APR: 1, MAY: 2},
            "b": {APR: 3, MAY: 3},
            "c": {APR: 3, MAY: 4},
            "s": {APR: 4, MAY: 6},
            "p": {APR: 12, MAY: 18},
            "root": {APR: 16, MAY: 24},
        }
    )
    evaluated = evaluate(tree=shared, actuals=actuals, period=MAY, providers=PROVIDERS)
    rows = [(n.baseline, n.contribution) for n in (evaluated.node(metric=m) for m in ("root", "p", "s", "a"))]
    assert rows == [(16, 8), (12, 6), (4, 2), (1, 1)]


@pytest.fixture(scope="module")
def factor_tree(tmp_path_factory: pytest.TempPathFactory) -> GeneratedTree:
    return fixture_factor_tree(tmp_path_factory.mktemp("facts"))


def evaluated_factors(generated: GeneratedTree, *, override: Scenario | None) -> EvaluatedTree:
    return evaluate(tree=generated.tree, actuals=generated.actuals, period=JUN, providers=PROVIDERS, override=override)


def test_product_node_as_a_leaf(factor_tree: GeneratedTree):
    evaluated = evaluated_factors(factor_tree, override=Scenario.PREVIOUS_PERIOD)
    cancel = evaluated.node(metric="cancel")
    may = factor_tree.actuals.get(metric="cancel", period=MAY)
    endogenous = evaluated.node(metric="endogenous")
    (parent,) = next(m for m in factor_tree.tree.metrics if m.name == "endogenous").decompositions
    operands = parent.operands
    assert (cancel.baseline, cancel.contribution) == (pytest.approx(may), pytest.approx(0 - (may or 0)))
    assert endogenous.baseline == pytest.approx(sum(evaluated.node(metric=o).baseline or 0 for o in operands))


def test_factor_nodes(factor_tree: GeneratedTree):
    node = evaluated_factors(factor_tree, override=Scenario.PREVIOUS_PERIOD).node(metric="cancel/incidence")
    rates = [factor_tree.actuals.get(metric="cancel/incidence", period=p) for p in (JUN, MAY)]
    assert (node.actual, node.baseline, node.contribution) == (*rates, None)


def roll_up_leaves(tree: MetricTree) -> list[str]:
    """The leaves reached from `net_change` through sum decompositions."""
    metrics = {m.name: m for m in tree.metrics}
    leaves: list[str] = []
    stack = ["net_change"]
    while stack:
        metric = metrics[stack.pop()]
        if metric.decompositions and metric.decompositions[0].operator is Operator.SUM:
            stack += metric.decompositions[0].operands
        else:
            leaves.append(metric.name)
    return leaves


def test_factor_without_a_provider(factor_tree: GeneratedTree):
    evaluated = evaluated_factors(factor_tree, override=None)
    node, root = evaluated.node(metric="cancel/incidence"), evaluated.node(metric="net_change")
    missing = [n for n in roll_up_leaves(factor_tree.tree) if evaluated.node(metric=n).baseline is None]
    assert ((node.baseline, node.flags), root.flags) == (
        (None, ["no provider: MD"]),
        [f"{len(missing)} leaves without baseline"],
    )


def test_undefined_factor_node(factor_tree: GeneratedTree):
    node = evaluated_factors(factor_tree, override=Scenario.PREVIOUS_PERIOD).node(metric="cancel/selection")
    may = factor_tree.actuals.get(metric="cancel/selection", period=MAY)
    assert (node.actual, node.contribution, node.baseline) == (None, None, pytest.approx(may))


def test_provider_base_is_abstract():
    with pytest.raises(TypeError, match="abstract"):
        _ = BaselineProvider()  # pyright: ignore[reportAbstractUsage]  # deliberate: the base gives no baseline


def test_two_decompositions_refused():
    alternatives = MetricTree.model_validate(
        {
            "metrics": [
                {
                    "name": "net_change",
                    "decompositions": [
                        {"operator": "sum", "operands": ["a", "b"]},
                        {"operator": "sum", "operands": ["c"]},
                    ],
                },
                {"name": "a"},
                {"name": "b"},
                {"name": "c"},
            ]
        }
    )
    with pytest.raises(ValueError, match="one decomposition"):
        _ = evaluate(tree=alternatives, actuals=ACTUALS, period=MAY, providers=PROVIDERS)


def test_decomposition_cycle_refused():
    cyclic = MetricTree.model_validate(
        {
            "metrics": [
                {"name": "net_change", "decompositions": [{"operator": "sum", "operands": ["a", "c"]}]},
                {"name": "a", "decompositions": [{"operator": "sum", "operands": ["b"]}]},
                {"name": "b", "decompositions": [{"operator": "sum", "operands": ["a"]}]},
                {"name": "c"},
            ]
        }
    )
    with pytest.raises(ValueError, match="cycle a -> b -> a"):
        _ = evaluate(tree=cyclic, actuals=ACTUALS, period=MAY, providers=PROVIDERS)


def test_shared_operand_is_not_a_cycle():
    shared = MetricTree.model_validate(
        {
            "metrics": [
                {"name": "net_change", "decompositions": [{"operator": "sum", "operands": ["a", "b"]}]},
                {"name": "a", "decompositions": [{"operator": "sum", "operands": ["c"]}]},
                {"name": "b", "decompositions": [{"operator": "sum", "operands": ["c"]}]},
                {"name": "c"},
            ]
        }
    )
    evaluated = evaluate(tree=shared, actuals=ACTUALS, period=MAY, providers=PROVIDERS)
    assert evaluated.node(metric="a").metric == "a"


def test_baseline_on_a_group_leaf():
    class TwoPeriodsBack(BaselineProvider):
        scenario: ClassVar[Scenario] = Scenario.PLAN

        @override
        def baseline(self, *, actuals: Actuals, metric: str, period: date, segment: str | None = None) -> float | None:
            return actuals.get(metric=metric, period=actuals.grain.shift(period, -2), segment=segment)

    drivers = drivers_tree(ledger=grouped_saas_ledger())
    evaluated = evaluate(
        tree=drivers.tree, actuals=drivers.actuals, period=JUN, providers=[*PROVIDERS, TwoPeriodsBack()]
    )
    assert [n.metric for n in evaluated.nodes].count("pricing") == 1
    node = evaluated.node(metric="pricing")
    assert (node.scenario, node.actual, node.baseline, node.contribution) == (Scenario.PLAN, 0, 11.5, -11.5)
    controlled = evaluated.node(metric="controlled")
    assert (controlled.baseline, controlled.flags) == (11.5, [])
    lost = evaluated.node(metric="lost")
    assert (lost.scenario, lost.baseline, lost.flags) == (Scenario.MODELLED, None, ["no provider: MD"])
