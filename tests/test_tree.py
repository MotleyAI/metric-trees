import pytest
from pydantic import ValidationError

from metric_trees import (
    DEFAULT_BASELINE,
    Confidence,
    Decomposition,
    Direction,
    Group,
    Influence,
    Metric,
    MetricTree,
    Operator,
    Partition,
    Role,
    Scenario,
)

# The shape a YAML document parses to.
SAAS_TREE = {
    "metrics": [
        {
            "name": "net_new_revenue",
            "decompositions": [
                {"operator": "sum", "operands": ["new", "expansion", "contraction", "churn", "reactivation"]}
            ],
            "partitions": [
                {"dimension": "region", "groups": [{"name": "emea", "values": ["uk", "de"]}]},
                {"dimension": "tier"},
            ],
        },
        {"name": "new", "decompositions": [{"operator": "product", "operands": ["conversions", "entry_value"]}]},
        {"name": "conversions", "role": "endogenous"},
        {"name": "entry_value", "decompositions": [{"operator": "product", "operands": ["entry_seats", "net_price"]}]},
        {"name": "entry_seats", "role": "endogenous"},
        {"name": "net_price", "decompositions": [{"operator": "product", "operands": ["list_price", "fx"]}]},
        {"name": "list_price", "role": "controlled"},
        {"name": "fx", "role": "exogenous", "baseline": "PY"},
        {"name": "expansion"},
        {"name": "contraction"},
        {"name": "churn", "role": "endogenous"},
        {"name": "reactivation"},
    ],
    "metric_impacts": [
        {
            "from": "list_price",
            "to": "churn",
            "direction": "positive",
            "confidence": "correlated",
            "lag": 1,
            "evidence": "Exposed versus unexposed accounts, before and after the increase",
        }
    ],
}


def tree(**overrides: object) -> MetricTree:
    return MetricTree.model_validate(SAAS_TREE | overrides)


def test_valid_tree():
    t = tree()
    root = t.metrics[0]
    assert root.decompositions[0].operator is Operator.SUM
    assert root.partitions[0].groups == [Group(name="emea", values=["uk", "de"])]
    assert root.partitions[1].groups == []
    impact = t.metric_impacts[0]
    assert (impact.source, impact.target, impact.lag) == ("list_price", "churn", 1)
    assert impact.confidence is Confidence.CORRELATED


def test_round_trip_keeps_from_and_to():
    dumped = tree().model_dump(mode="json")
    assert dumped["metric_impacts"][0]["from"] == "list_price"
    assert dumped["metric_impacts"][0]["to"] == "churn"
    assert MetricTree.model_validate(dumped) == tree()


def test_influence_defaults_and_field_names():
    impact = Influence(source="a", target="b")  # pyright: ignore[reportCallIssue]  # populate_by_name accepts field names
    assert impact.direction is Direction.POSITIVE
    assert impact.confidence is Confidence.HYPOTHESIZED
    assert impact.lag == 0


def test_baseline_follows_role_unless_set():
    by_name = {m.name: m for m in tree().metrics}
    assert by_name["list_price"].effective_baseline is Scenario.PLAN
    assert by_name["churn"].effective_baseline is Scenario.MODELLED
    assert by_name["expansion"].effective_baseline is Scenario.PREVIOUS_PERIOD
    assert by_name["fx"].effective_baseline is Scenario.PREVIOUS_YEAR
    assert DEFAULT_BASELINE[Role.EXOGENOUS] is Scenario.PREVIOUS_PERIOD
    assert set(DEFAULT_BASELINE) == set(Role)


def test_actual_as_baseline_refused():
    with pytest.raises(ValidationError, match="its own baseline"):
        _ = Metric(name="fx", baseline=Scenario.ACTUAL)


@pytest.mark.parametrize(
    ("operator", "operands", "message"),
    [
        (Operator.RATIO, ["a", "b", "c"], "exactly two"),
        (Operator.DIFFERENCE, ["a"], "exactly two"),
        (Operator.PRODUCT, [], "at least two"),
        (Operator.SUM, ["a", "a"], "Duplicate operand"),
    ],
)
def test_bad_operands_refused(operator: Operator, operands: list[str], message: str):
    with pytest.raises(ValidationError, match=message):
        _ = Decomposition(operator=operator, operands=operands)


def test_one_operand_sum_allowed():
    assert Decomposition(operator=Operator.SUM, operands=["fx"]).operands == ["fx"]


def test_ratio_and_difference_take_two():
    assert Decomposition(operator=Operator.RATIO, operands=["revenue", "orders"]).operands == ["revenue", "orders"]
    _ = Decomposition(operator=Operator.DIFFERENCE, operands=["revenue", "cost"])


def test_duplicate_group_refused():
    groups = [Group(name="emea", values=["uk"]), Group(name="emea", values=["de"])]
    with pytest.raises(ValidationError, match="Duplicate group"):
        _ = Partition(dimension="region", groups=groups)


def test_value_in_two_groups_refused():
    groups = [Group(name="emea", values=["uk"]), Group(name="north", values=["uk"])]
    with pytest.raises(ValidationError, match="Duplicate grouped value"):
        _ = Partition(dimension="region", groups=groups)


def test_dimension_partitioned_twice_refused():
    partitions = [Partition(dimension="region"), Partition(dimension="region")]
    with pytest.raises(ValidationError, match="Duplicate partition dimension"):
        _ = Metric(name="revenue", partitions=partitions)


def test_duplicate_metric_refused():
    metrics = [Metric(name="a"), Metric(name="a")]
    with pytest.raises(ValidationError, match="Duplicate metric"):
        _ = MetricTree(metrics=metrics)


def test_unknown_operand_refused():
    with pytest.raises(ValidationError, match="unknown metric"):
        _ = tree(
            metrics=[{"name": "a", "decompositions": [{"operator": "sum", "operands": ["b", "c"]}]}, {"name": "b"}]
        )


def test_self_operand_refused():
    with pytest.raises(ValidationError, match="its own decomposition"):
        _ = tree(
            metrics=[{"name": "a", "decompositions": [{"operator": "sum", "operands": ["a", "b"]}]}, {"name": "b"}]
        )


def test_alternative_decompositions_allowed():
    metrics = [
        {
            "name": "revenue",
            "decompositions": [
                {"operator": "product", "operands": ["orders", "aov"]},
                {"operator": "sum", "operands": ["new_revenue", "repeat_revenue"]},
            ],
        },
        {"name": "aov", "decompositions": [{"operator": "ratio", "operands": ["revenue", "orders"]}]},
        {"name": "orders"},
        {"name": "new_revenue"},
        {"name": "repeat_revenue"},
    ]
    assert len(MetricTree.model_validate({"metrics": metrics}).metrics[0].decompositions) == 2


@pytest.mark.parametrize(
    ("impact", "message"),
    [
        ({"from": "list_price", "to": "nps"}, "unknown metric"),
        ({"from": "churn", "to": "churn"}, "to itself"),
        ({"from": "list_price", "to": "churn", "lag": -1}, "greater than or equal to 0"),
    ],
)
def test_bad_influence_refused(impact: dict[str, object], message: str):
    with pytest.raises(ValidationError, match=message):
        _ = tree(metric_impacts=[impact])


def test_duplicate_influence_refused():
    impact = {"from": "list_price", "to": "churn"}
    with pytest.raises(ValidationError, match="Duplicate influence"):
        _ = tree(metric_impacts=[impact, impact])


def test_decomposition_not_negated_by_default():
    assert Decomposition(operator=Operator.PRODUCT, operands=["a", "b"]).negated is False


def test_negated_product():
    found = Decomposition.model_validate({"operator": "product", "operands": ["a", "b"], "negated": True})
    assert (found.operator, found.negated) == (Operator.PRODUCT, True)
