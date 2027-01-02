"""The items of the factor split, derived from the machine: one per customer event type."""

import datetime as dt
from enum import StrEnum

from pydantic import BaseModel

from metric_trees.models import Cause, CauseKind, Level, RateBasis, Role, StateMachine


class Shape(StrEnum):
    """How an item's amount is rebuilt from its factors."""

    CHOICE_THEN_QUANTITY = "choice_then_quantity"  # N × r × ℓ̄ × Σ_k s_k × (b̄_k + Σ_t p̄_tk × q̄_tk)
    KNOWN_VALUE = "known_value"  # −N × r × [ℓ̄ ×] v̄ × ρ
    GAP = "gap"  # N × r × ḡ
    INCIDENCE_ONLY = "incidence_only"  # no value moves
    QUANTITY = "quantity"  # ±N × r × [ℓ̄ ×] q̄ × p̄ × ρ
    CHOICE_BY_ORIGIN = "choice_by_origin"  # Σ_j N_j × r_j × Σ_k s_jk × ḡ_jk


class Population(StrEnum):
    """Who could take an item."""

    STATE = "state"  # accounts in the transition's source state during the period
    COHORTS = "cohorts"  # the anchor state's entry cohorts, and the source state's accounts that never entered it
    LINES = "lines"  # lines of accounts in a valued state
    ACCOUNTS = "accounts"  # accounts in a valued state, with a line for a line-held item


class Item(BaseModel):
    """One customer event type of the split."""

    name: str
    cause: str  # the ledger cause its amounts are booked to
    kind: CauseKind
    unit: Level
    sign: int
    shape: Shape
    population: Population | None  # None: arrivals, with no population
    source: str | None = None  # a transition's source state
    anchor: str | None = None  # an entry-cohort transition's anchor state
    condition: str | None = None  # the declared eligibility condition

    @property
    def metric(self) -> str:
        """The name of its eligibility metric on its population's dataset."""
        return "eligible__" + self.name.replace(".", "__")


class PassedThrough(BaseModel):
    """A cause that is no item, with its exact amount in one period."""

    cause: str
    role: Role
    period: dt.date
    amount: float


_TRANSITION_SHAPES = {
    (False, True): (Shape.CHOICE_THEN_QUANTITY, 1),
    (True, False): (Shape.KNOWN_VALUE, -1),
    (True, True): (Shape.GAP, 1),
    (False, False): (Shape.INCIDENCE_ONLY, 1),
}


def items(machine: StateMachine) -> list[Item]:
    """The machine's items in cause order: endogenous transitions, line changes, terms (by direction) and key
    attributes."""
    return _transitions(machine) + _line_changes(machine) + _terms(machine) + _attributes(machine)


def _transitions(machine: StateMachine) -> list[Item]:
    valued = machine.valued_states
    out: list[Item] = []
    for t in machine.transitions:
        if t.role is not Role.ENDOGENOUS:
            continue
        shape, sign = _TRANSITION_SHAPES[(t.source in valued, t.target in valued)]
        population = None
        if t.source != machine.initial:
            population = Population.COHORTS if t.rate_basis is RateBasis.ENTRY_COHORT else Population.STATE
        out.append(
            Item(
                name=t.name,
                cause=t.name,
                kind=CauseKind.TRANSITION,
                unit=Level.ACCOUNT,
                sign=sign,
                shape=shape,
                population=population,
                source=t.source,
                anchor=t.cohort_state,
                condition=t.eligible,
            )
        )
    return out


def _line_changes(machine: StateMachine) -> list[Item]:
    lines = machine.lines
    if lines is None:
        return []
    changes = [
        (lines.added, Level.ACCOUNT, 1, Shape.CHOICE_THEN_QUANTITY),
        (lines.stopped, lines.stopped.unit or Level.LINE, -1, Shape.KNOWN_VALUE),
        (lines.migration, Level.ACCOUNT, 1, Shape.GAP),
    ]
    return [
        Item(
            name=change.name,
            cause=change.name,
            kind=CauseKind.LINE_CHANGE,
            unit=unit,
            sign=sign,
            shape=shape,
            population=_held(unit),
            condition=change.eligible,
        )
        for change, unit, sign, shape in changes
        if change is not None and change.role is Role.ENDOGENOUS
    ]


def _terms(machine: StateMachine) -> list[Item]:
    out: list[Item] = []
    for term in machine.input_terms:
        if term.role is not Role.ENDOGENOUS:
            continue
        for direction, sign, event in (("increase", 1, term.increase), ("decrease", -1, term.decrease)):
            unit = (event.unit if event else None) or Level.LINE
            out.append(
                Item(
                    name=f"{term.name}.{direction}",
                    cause=term.name,
                    kind=CauseKind.TERM,
                    unit=unit,
                    sign=sign,
                    shape=Shape.QUANTITY,
                    population=_held(unit),
                    condition=event.eligible if event else None,
                )
            )
    return out


def _attributes(machine: StateMachine) -> list[Item]:
    out: list[Item] = []
    for attribute in machine.key_attributes:
        if attribute.role is not Role.ENDOGENOUS:
            continue
        unit = attribute.unit or (Level.ACCOUNT if attribute.level is Level.ACCOUNT else Level.LINE)
        out.append(
            Item(
                name=attribute.name,
                cause=attribute.name,
                kind=CauseKind.ATTRIBUTE,
                unit=unit,
                sign=1,
                shape=Shape.CHOICE_BY_ORIGIN,
                population=_held(unit),
                condition=attribute.eligible,
            )
        )
    return out


def _held(unit: Level) -> Population:
    return Population.LINES if unit is Level.LINE else Population.ACCOUNTS


def passed_causes(*, causes: list[Cause], machine: StateMachine) -> list[Cause]:
    """The causes that are no item, in the ledger's order."""
    split = {i.cause for i in items(machine)}
    return [c for c in causes if c.name not in split]
