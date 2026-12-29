"""The state machine a metric tree is generated from, and the ledger it produces."""

from collections import Counter
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, model_validator


class Role(StrEnum):
    """Who sets a term or transition; decides which kind of baseline applies."""

    EXOGENOUS = "exogenous"  # outside force, e.g. FX; baseline: last period
    CONTROLLED = "controlled"  # company lever, e.g. list price; baseline: plan
    ENDOGENOUS = "endogenous"  # customer behaviour, e.g. churn; baseline: modelled
    UNSPECIFIED = "unspecified"  # not labelled yet; naive baseline


class Movement(StrEnum):
    """Growth-accounting class of a value change; the five sum to closing minus opening value."""

    NEW = "new"  # first entry into a valued state
    EXPANSION = "expansion"  # value up while staying valued
    CONTRACTION = "contraction"  # value down while staying valued
    CHURN = "churn"  # exit from a valued state
    REACTIVATION = "reactivation"  # re-entry into a valued state


class State(BaseModel):
    name: str
    valued: bool = False  # the value formula applies; value is zero otherwise
    description: str = ""


class Transition(BaseModel):
    name: str
    source: str
    target: str
    role: Role = Role.ENDOGENOUS
    movement: Movement | None = None  # None when the transition moves no value, e.g. lead to trial
    description: str = ""


class Term(BaseModel):
    """One factor of the per-entity value formula."""

    name: str
    role: Role = Role.UNSPECIFIED
    description: str = ""


class StateMachine(BaseModel):
    """Per-entity lifecycle plus a value formula, from which the ledger and trees follow."""

    entity: str
    grain: str = "month"
    states: list[State]
    transitions: list[Transition]
    value_terms: list[Term]  # value = product of the terms, in a valued state
    attributes: list[str] = []  # state properties outside the formula, e.g. payment period

    @model_validator(mode="after")
    def _check(self) -> "StateMachine":
        _no_duplicates(kind="state", names=[s.name for s in self.states])
        _no_duplicates(kind="transition", names=[t.name for t in self.transitions])
        _no_duplicates(kind="value term", names=[t.name for t in self.value_terms])
        known = {s.name for s in self.states}
        for t in self.transitions:
            unknown = [s for s in (t.source, t.target) if s not in known]
            if unknown:
                raise ValueError(f"Transition {t.name!r} refers to unknown state(s) {unknown}")
            if t.source == t.target:
                raise ValueError(f"Transition {t.name!r} starts and ends in {t.source!r}")
        valued = {s.name for s in self.states if s.valued}
        for t in self.transitions:
            _check_movement(transition=t, valued=valued)
        if not any(s.valued for s in self.states):
            raise ValueError("At least one state must be valued")
        if not self.value_terms:
            raise ValueError("The value formula needs at least one term")
        return self


class LedgerEntry(BaseModel):
    """A signed change in one entity's value in one period, attributed to one cause."""

    entity_id: str
    period: date
    cause: str  # a transition name, or a value term name for in-state changes
    amount: float
    movement: Movement | None = None


class RollForward(BaseModel):
    """One entity's period: opening value plus its ledger entries equals closing value."""

    entity_id: str
    period: date
    opening: float
    closing: float
    entries: list[LedgerEntry] = []
    tolerance: float = 1e-6

    @model_validator(mode="after")
    def _check(self) -> "RollForward":
        for e in self.entries:
            if (e.entity_id, e.period) != (self.entity_id, self.period):
                raise ValueError(f"Entry for {e.entity_id!r} {e.period} is outside {self.entity_id!r} {self.period}")
        gap = self.opening + sum(e.amount for e in self.entries) - self.closing
        if abs(gap) > self.tolerance:
            raise ValueError(f"Roll-forward does not close: opening + entries - closing = {gap}")
        return self


def _check_movement(*, transition: Transition, valued: set[str]) -> None:
    """A transition's movement must agree with whether its states are valued."""
    movement = transition.movement
    if movement is None:
        return
    if movement in (Movement.EXPANSION, Movement.CONTRACTION):
        raise ValueError(f"Transition {transition.name!r}: {movement.value} happens within a valued state")
    enters = transition.source not in valued and transition.target in valued
    leaves = transition.source in valued and transition.target not in valued
    if movement is Movement.CHURN and not leaves:
        raise ValueError(f"Transition {transition.name!r}: churn must leave a valued state for an unvalued one")
    if movement in (Movement.NEW, Movement.REACTIVATION) and not enters:
        raise ValueError(f"Transition {transition.name!r}: {movement.value} must enter a valued state")


def _no_duplicates(*, kind: str, names: list[str]) -> None:
    dupes = sorted(n for n, c in Counter(names).items() if c > 1)
    if dupes:
        raise ValueError(f"Duplicate {kind} name(s): {dupes}")
