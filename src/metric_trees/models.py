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


class State(BaseModel):
    name: str
    valued: bool = False  # the value formula applies; value is zero otherwise
    description: str = ""


class Transition(BaseModel):
    name: str
    source: str
    target: str
    role: Role = Role.ENDOGENOUS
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


def _no_duplicates(*, kind: str, names: list[str]) -> None:
    dupes = sorted(n for n, c in Counter(names).items() if c > 1)
    if dupes:
        raise ValueError(f"Duplicate {kind} name(s): {dupes}")
