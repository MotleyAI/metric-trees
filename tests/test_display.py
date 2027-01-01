import ast
import sys
from pathlib import Path

from builders import JUN, MAR, saas_grouping, saas_translated
from splits import fixture_factor_tree

import metric_trees.display
from metric_trees import (
    EvaluatedTree,
    Metric,
    MetricTree,
    NodeValue,
    Partition,
    PreviousPeriod,
    PreviousYear,
    Scenario,
    drivers_tree,
    evaluate,
    group_causes,
    render,
)
from metric_trees.display import MISSING

GOLDEN = Path(__file__).parent / "golden"
PP, MD = Scenario.PREVIOUS_PERIOD, Scenario.MODELLED


def sum_tree(root: str, children: list[str], *, cut: str | None = None) -> MetricTree:
    partitions = [Partition(dimension=cut)] if cut else []
    parent = Metric.model_validate(
        {"name": root, "decompositions": [{"operator": "sum", "operands": children}], "partitions": partitions}
    )
    return MetricTree(metrics=[parent, *(Metric(name=c, partitions=partitions) for c in children)])


def node(
    metric: str,
    actual: float | None,
    baseline: float | None,
    contribution: float | None,
    *,
    scenario: Scenario | None = PP,
    flags: list[str] | None = None,
    segment: str | None = None,
) -> NodeValue:
    return NodeValue(
        metric=metric,
        segment=segment,
        actual=actual,
        baseline=baseline,
        contribution=contribution,
        scenario=scenario,
        flags=flags or [],
    )


def golden(name: str) -> str:
    return (GOLDEN / f"{name}.txt").read_text().rstrip("\n")


def test_movements_tree():
    movements = ["new", "expansion", "contraction", "churn", "reactivation"]
    evaluated = EvaluatedTree(
        tree=sum_tree("net_change", movements),
        period=JUN,
        nodes=[
            node("net_change", 137, -54, 191),
            node("new", 0, 0, 0),
            node("expansion", 0, 0, 0),
            node("contraction", -36, -26, -10),
            node("churn", 0, -28, 28),
            node("reactivation", 173, 0, 173),
        ],
    )
    assert render(evaluated) == golden("movements")


def test_missing_baseline():
    evaluated = EvaluatedTree(
        tree=sum_tree("net_change", ["seats", "churn"]),
        period=JUN,
        nodes=[
            node("net_change", 1234567.5, None, None, scenario=None, flags=["1 leaf without baseline"]),
            node("seats", 1234000, 1000, 1233000),
            node("churn", 567.5, None, None, scenario=MD, flags=["no provider: MD"]),
        ],
    )
    text = render(evaluated)
    assert text == golden("missing")
    churn = next(line for line in text.splitlines() if "churn" in line)
    assert churn.count("—") == 2
    assert churn.endswith("no provider: MD")


def test_cut():
    rows = [
        ("net_change", None, 100, 80, 20),
        ("net_change", "americas", 60, 50, 10),
        ("net_change", "emea", 30, 25, 5),
        ("net_change", "(none)", 10, 5, 5),
        ("new", None, 120, 90, 30),
        ("new", "emea", 50, 30, 20),
        ("new", "americas", 70, 60, 10),
        ("churn", None, -20, -10, -10),
        ("churn", "(none)", 10, 5, 5),
        ("churn", "americas", -10, -10, 0),
        ("churn", "emea", -20, -5, -15),
    ]
    evaluated = EvaluatedTree(
        tree=sum_tree("net_change", ["new", "churn"], cut="region"),
        period=JUN,
        nodes=[node(m, a, b, c, segment=s) for m, s, a, b, c in rows],
    )
    assert render(evaluated) == golden("cut")


def test_uses_only_the_standard_library():
    source = Path(metric_trees.display.__file__).read_text()
    imported: set[str] = set()
    for statement in ast.walk(ast.parse(source)):
        if isinstance(statement, ast.Import):
            imported |= {a.name.split(".")[0] for a in statement.names}
        elif isinstance(statement, ast.ImportFrom) and statement.level == 0 and statement.module:
            imported.add(statement.module.split(".")[0])
    assert imported - {"metric_trees", "__future__"} <= set(sys.stdlib_module_names)


def test_grouped_drivers_tree():
    drivers = drivers_tree(ledger=group_causes(ledger=saas_translated(), grouping=saas_grouping()))
    evaluated = evaluate(
        tree=drivers.tree, actuals=drivers.actuals, period=JUN, providers=[PreviousPeriod(), PreviousYear()]
    )
    text = render(evaluated)
    assert text == golden("grouped")
    labels = [line.split("─ ")[-1].split()[0] for line in text.splitlines()[1:]]
    assert [labels.count(name) for name in ("pricing", "lost", "regained")] == [1, 1, 1]
    assert not {"discount", "custom_seat_price", "price_version", "cancel", "suspend", "win_back", "unsuspend"} & set(
        labels
    )


def test_drivers_tree_with_factors(tmp_path: Path):
    """golden/factors.txt is the implementation's rendered output, written once it runs."""
    generated = fixture_factor_tree(tmp_path)
    evaluated = evaluate(
        tree=generated.tree, actuals=generated.actuals, period=MAR, providers=[PreviousPeriod(), PreviousYear()]
    )
    text = render(evaluated)
    labels = [line.lstrip("│├└─ ") for line in text.splitlines()]
    selection = next(line for line in labels if line.startswith("cancel/selection "))
    assert (selection.split()[1], text) == (MISSING, golden("factors"))
