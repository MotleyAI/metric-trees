"""A metric tree: metrics joined by exact decompositions and by uncertain influences."""

from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from metric_trees.models import Role, no_duplicates


class Operator(StrEnum):
    """How a metric is exactly rebuilt from its operands."""

    SUM = "sum"
    PRODUCT = "product"
    RATIO = "ratio"  # operands: numerator, denominator
    DIFFERENCE = "difference"  # operands: minuend, subtrahend


class Scenario(StrEnum):
    """What a metric's change is measured against. IBCS codes, plus two of our own."""

    ACTUAL = "AC"
    PREVIOUS_YEAR = "PY"
    PLAN = "PL"
    BUDGET = "BU"
    FORECAST = "FC"
    PREVIOUS_PERIOD = "PP"  # not IBCS
    MODELLED = "MD"  # not IBCS: the rate expected from these entities


class Direction(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"


class Confidence(StrEnum):
    HYPOTHESIZED = "hypothesized"
    CORRELATED = "correlated"
    VERIFIED = "verified"


DEFAULT_BASELINE = {
    Role.EXOGENOUS: Scenario.PREVIOUS_PERIOD,
    Role.CONTROLLED: Scenario.PLAN,
    Role.ENDOGENOUS: Scenario.MODELLED,
    Role.UNSPECIFIED: Scenario.PREVIOUS_PERIOD,
}


class Decomposition(BaseModel):
    """An identity edge set: the metric equals `operator` applied to `operands`."""

    operator: Operator
    operands: list[str]
    negated: bool = False  # the metric is minus the operator applied to its operands

    @model_validator(mode="after")
    def _check(self) -> "Decomposition":
        no_duplicates(kind="operand", names=self.operands)
        binary = self.operator in (Operator.RATIO, Operator.DIFFERENCE)
        if binary and len(self.operands) != 2:
            raise ValueError(f"A {self.operator.value} takes exactly two operands")
        if self.operator is Operator.SUM and not self.operands:
            raise ValueError("A sum takes at least one operand")
        if self.operator is not Operator.SUM and len(self.operands) < 2:
            raise ValueError(f"A {self.operator.value} takes at least two operands")
        return self


class Group(BaseModel):
    """A named set of a dimension's values, e.g. the regions making up EMEA."""

    name: str
    values: list[str]


class Partition(BaseModel):
    """An identity split of an additive metric over a dimension's values."""

    dimension: str
    groups: list[Group] = []  # empty: one child per value

    @model_validator(mode="after")
    def _check(self) -> "Partition":
        no_duplicates(kind="group", names=[g.name for g in self.groups])
        no_duplicates(kind="grouped value", names=[v for g in self.groups for v in g.values])
        return self


class Metric(BaseModel):
    """A node of the tree."""

    name: str
    role: Role = Role.UNSPECIFIED
    baseline: Scenario | None = None  # None: the role's default
    decompositions: list[Decomposition] = []  # alternatives, e.g. by movement and by driver
    partitions: list[Partition] = []
    description: str = ""

    @model_validator(mode="after")
    def _check(self) -> "Metric":
        if self.baseline is Scenario.ACTUAL:
            raise ValueError(f"Metric {self.name!r}: the actual cannot be its own baseline")
        no_duplicates(kind="partition dimension", names=[p.dimension for p in self.partitions])
        return self

    @property
    def effective_baseline(self) -> Scenario:
        return self.baseline or DEFAULT_BASELINE[self.role]


class Influence(BaseModel):
    """An influence edge: a change in `from` is believed to move `to`."""

    model_config: ClassVar[ConfigDict] = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    source: str = Field(alias="from")
    target: str = Field(alias="to")
    direction: Direction = Direction.POSITIVE
    confidence: Confidence = Confidence.HYPOTHESIZED
    lag: int = Field(default=0, ge=0)  # periods before the effect shows
    evidence: str = ""
    description: str = ""


class MetricTree(BaseModel):
    """Metrics with their identity decompositions, plus the influence edges between them."""

    metrics: list[Metric]
    metric_impacts: list[Influence] = []

    @model_validator(mode="after")
    def _check(self) -> "MetricTree":
        no_duplicates(kind="metric", names=[m.name for m in self.metrics])
        known = {m.name for m in self.metrics}
        for m in self.metrics:
            for d in m.decompositions:
                unknown = [o for o in d.operands if o not in known]
                if unknown:
                    raise ValueError(f"Metric {m.name!r} is decomposed into unknown metric(s) {unknown}")
                if m.name in d.operands:
                    raise ValueError(f"Metric {m.name!r} is an operand of its own decomposition")
        for i in self.metric_impacts:
            unknown = [n for n in (i.source, i.target) if n not in known]
            if unknown:
                raise ValueError(f"Influence {i.source!r} -> {i.target!r} refers to unknown metric(s) {unknown}")
            if i.source == i.target:
                raise ValueError(f"Influence from {i.source!r} to itself")
        no_duplicates(kind="influence", names=[f"{i.source} -> {i.target}" for i in self.metric_impacts])
        return self
