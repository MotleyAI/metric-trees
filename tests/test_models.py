from datetime import date

import pytest
from pydantic import ValidationError

from metric_trees import Grain, Movement, PeriodEntry, Role, RollForward, State, StateMachine, Term, Transition


def saas_machine(**overrides: object) -> StateMachine:
    fields: dict[str, object] = {
        "entity": "account",
        "initial": "lead",
        "states": [
            State(name="lead"),
            State(name="trial"),
            State(name="active", valued=True),
            State(name="churned"),
        ],
        "transitions": [
            Transition(name="trial_start", source="lead", target="trial"),
            Transition(name="conversion", source="trial", target="active", movement=Movement.NEW),
            Transition(name="cancel", source="active", target="churned", movement=Movement.CHURN),
            Transition(name="win_back", source="churned", target="active", movement=Movement.REACTIVATION),
        ],
        "value_terms": [
            Term(name="seats", role=Role.ENDOGENOUS),
            Term(name="list_price", role=Role.CONTROLLED),
            Term(name="fx", role=Role.EXOGENOUS),
        ],
        "attributes": ["payment_period"],
    }
    return StateMachine.model_validate(fields | overrides)


def test_valid_machine():
    machine = saas_machine()
    assert [s.name for s in machine.states if s.valued] == ["active"]
    assert machine.transitions[0].role is Role.ENDOGENOUS
    assert Term(name="x").role is Role.UNSPECIFIED


def test_duplicate_state_refused():
    states = [State(name="active", valued=True), State(name="active")]
    with pytest.raises(ValidationError, match="Duplicate state name"):
        _ = saas_machine(states=states)


def test_duplicate_term_refused():
    terms = [Term(name="seats"), Term(name="seats")]
    with pytest.raises(ValidationError, match="Duplicate value term name"):
        _ = saas_machine(value_terms=terms)


def test_unknown_state_refused():
    transitions = [Transition(name="cancel", source="active", target="gone")]
    with pytest.raises(ValidationError, match="unknown state"):
        _ = saas_machine(transitions=transitions)


def test_self_transition_refused():
    transitions = [Transition(name="stay", source="active", target="active")]
    with pytest.raises(ValidationError, match="starts and ends"):
        _ = saas_machine(transitions=transitions)


def test_needs_a_valued_state():
    states = [State(name="lead"), State(name="trial"), State(name="active"), State(name="churned")]
    with pytest.raises(ValidationError, match="valued"):
        _ = saas_machine(states=states)


def test_needs_a_value_term():
    with pytest.raises(ValidationError, match="at least one term"):
        _ = saas_machine(value_terms=[])


def test_transition_movements():
    machine = saas_machine()
    assert [t.movement for t in machine.transitions] == [None, Movement.NEW, Movement.CHURN, Movement.REACTIVATION]


@pytest.mark.parametrize(
    ("source", "target", "movement", "message"),
    [
        ("lead", "trial", Movement.NEW, "must enter a valued state"),
        ("active", "churned", Movement.REACTIVATION, "must enter a valued state"),
        ("trial", "active", Movement.CHURN, "must leave a valued state"),
        ("trial", "active", Movement.EXPANSION, "within a valued state"),
        ("active", "churned", Movement.CONTRACTION, "within a valued state"),
    ],
)
def test_movement_must_match_states(source: str, target: str, movement: Movement, message: str):
    transitions = [Transition(name="t", source=source, target=target, movement=movement)]
    with pytest.raises(ValidationError, match=message):
        _ = saas_machine(transitions=transitions)


def entry(**overrides: object) -> PeriodEntry:
    fields: dict[str, object] = {
        "entity_id": "a1",
        "line_id": "l1",
        "period": date(2026, 1, 1),
        "cause": "seats",
        "amount": 30.0,
    }
    return PeriodEntry.model_validate(fields | overrides)


def test_roll_forward_closes():
    entries = [entry(), entry(cause="fx", amount=-5.0)]
    roll = RollForward(entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=125.0, entries=entries)
    assert [e.cause for e in roll.entries] == ["seats", "fx"]


def test_roll_forward_without_entries():
    _ = RollForward(entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=100.0)


def test_roll_forward_gap_refused():
    entries = [entry()]
    period = date(2026, 1, 1)
    with pytest.raises(ValidationError, match="does not close"):
        _ = RollForward(entity_id="a1", period=period, opening=100.0, closing=120.0, entries=entries)


def test_roll_forward_tolerance():
    _ = RollForward(
        entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=130.4, entries=[entry()], tolerance=0.5
    )


@pytest.mark.parametrize("overrides", [{"entity_id": "a2"}, {"period": date(2026, 2, 1)}])
def test_roll_forward_foreign_entry_refused(overrides: dict[str, object]):
    entries = [entry(**overrides)]
    period = date(2026, 1, 1)
    with pytest.raises(ValidationError, match="is outside"):
        _ = RollForward(entity_id="a1", period=period, opening=100.0, closing=130.0, entries=entries)


@pytest.mark.parametrize(
    ("grain", "day", "end"),
    [
        (Grain.MONTH, date(2026, 2, 10), date(2026, 2, 28)),
        (Grain.MONTH, date(2026, 12, 31), date(2026, 12, 31)),
        (Grain.QUARTER, date(2026, 4, 1), date(2026, 6, 30)),
        (Grain.YEAR, date(2026, 3, 5), date(2026, 12, 31)),
    ],
)
def test_period_end(grain: Grain, day: date, end: date):
    assert grain.end(day) == end
