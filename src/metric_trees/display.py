"""Plain-text rendering of an evaluated metric tree."""

from metric_trees.evaluate import EvaluatedTree, NodeValue
from metric_trees.models import NONE_SEGMENT
from metric_trees.tree import Metric

MISSING = "—"
HEADER = ("metric", "actual", "baseline", "contribution", "scenario", "flags")


def render(evaluated: EvaluatedTree) -> str:
    """An indented tree with actual, baseline, contribution, scenario and flags per node; segments under their node."""
    cells = [HEADER] + [
        (
            label,
            _number(n.actual),
            _number(n.baseline),
            _number(n.contribution, signed=True),
            n.scenario.value if n.scenario else MISSING,
            "; ".join(n.flags),
        )
        for label, n in _rows(evaluated)
    ]
    widths = [max(len(row[i]) for row in cells) for i in range(5)]
    lines: list[str] = []
    for name, actual, baseline, contribution, scenario, flags in cells:
        padded = [
            name.ljust(widths[0]),
            actual.rjust(widths[1]),
            baseline.rjust(widths[2]),
            contribution.rjust(widths[3]),
            scenario.ljust(widths[4]),
            flags,
        ]
        lines.append("  ".join(padded).rstrip())
    return "\n".join(lines)


def _rows(evaluated: EvaluatedTree) -> list[tuple[str, NodeValue]]:
    """(label with its tree prefix, node) in display order: each node, then its segments, then its children."""
    metrics = {m.name: m for m in evaluated.tree.metrics}
    operands = {o for m in evaluated.tree.metrics for d in m.decompositions for o in d.operands}
    segments: dict[str, list[NodeValue]] = {}
    for n in evaluated.nodes:
        if n.segment is not None:
            segments.setdefault(n.metric, []).append(n)
    rows: list[tuple[str, NodeValue]] = []

    def walk(name: str, *, label: str, indent: str) -> None:
        rows.append((label + name, evaluated.node(metric=name)))
        children = _children(metric=metrics[name], segments=segments.get(name, []))
        for i, (child, segment) in enumerate(children):
            branch, more = ("└─ ", "   ") if i == len(children) - 1 else ("├─ ", "│  ")
            if segment is not None:
                rows.append((indent + branch + child, segment))
            else:
                walk(child, label=indent + branch, indent=indent + more)

    for m in evaluated.tree.metrics:
        if m.name not in operands:
            walk(m.name, label="", indent="")
    return rows


def _children(*, metric: Metric, segments: list[NodeValue]) -> list[tuple[str, NodeValue | None]]:
    """A node's segments (with their values), then its child metrics (None: rendered as subtrees)."""
    children: list[tuple[str, NodeValue | None]] = [(n.segment or "", n) for n in sorted(segments, key=_segment_order)]
    return children + [(o, None) for d in metric.decompositions for o in d.operands]


def _segment_order(node: NodeValue) -> tuple[bool, str]:
    return node.segment == NONE_SEGMENT, node.segment or ""


def _number(value: float | None, *, signed: bool = False) -> str:
    if value is None:
        return MISSING
    value += 0.0  # no "-0.00"
    return f"{value:+,.2f}" if signed else f"{value:,.2f}"
