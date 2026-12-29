from datetime import date

import pytest
from pydantic import ValidationError

from metric_trees import LedgerEntry, Movement, Role, RollForward, State, StateMachine, Term, Transition


def saas_machine(**overrides) -> StateMachine:
    fields = {
        "entity": "account",
        "states": [
            State(name="lead"),
            State(name="trial"),
            State(name="active", valued=True),
            State(name="churned"),
        ],
        "transitions": [
            Transition(name="trial_start", source="lead", target="trial"),
            Transition(name="conversion", source="trial", target="active", movement=Movement.NEW),
            Transition(name="churn", source="active", target="churned", movement=Movement.CHURN),
            Transition(name="reactivation", source="churned", target="active", movement=Movement.REACTIVATION),
        ],
        "value_terms": [
            Term(name="seats", role=Role.ENDOGENOUS),
            Term(name="list_price", role=Role.CONTROLLED),
            Term(name="fx", role=Role.EXOGENOUS),
        ],
        "attributes": ["payment_period"],
    }
    return StateMachine(**(fields | overrides))


def test_valid_machine():
    machine = saas_machine()
    assert [s.name for s in machine.states if s.valued] == ["active"]
    assert machine.transitions[0].role is Role.ENDOGENOUS
    assert Term(name="x").role is Role.UNSPECIFIED


def test_duplicate_state_refused():
    with pytest.raises(ValidationError, match="Duplicate state name"):
        saas_machine(states=[State(name="active", valued=True), State(name="active")])


def test_duplicate_term_refused():
    with pytest.raises(ValidationError, match="Duplicate value term name"):
        saas_machine(value_terms=[Term(name="seats"), Term(name="seats")])


def test_unknown_state_refused():
    with pytest.raises(ValidationError, match="unknown state"):
        saas_machine(transitions=[Transition(name="churn", source="active", target="gone")])


def test_self_transition_refused():
    with pytest.raises(ValidationError, match="starts and ends"):
        saas_machine(transitions=[Transition(name="stay", source="active", target="active")])


def test_needs_a_valued_state():
    with pytest.raises(ValidationError, match="valued"):
        saas_machine(states=[State(name="lead"), State(name="trial"), State(name="active"), State(name="churned")])


def test_needs_a_value_term():
    with pytest.raises(ValidationError, match="at least one term"):
        saas_machine(value_terms=[])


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
def test_movement_must_match_states(source, target, movement, message):
    with pytest.raises(ValidationError, match=message):
        saas_machine(transitions=[Transition(name="t", source=source, target=target, movement=movement)])


def entry(**overrides) -> LedgerEntry:
    fields = {"entity_id": "a1", "period": date(2026, 1, 1), "cause": "seats", "amount": 30.0}
    return LedgerEntry(**(fields | overrides))


def test_roll_forward_closes():
    entries = [entry(movement=Movement.EXPANSION), entry(cause="fx", amount=-5.0)]
    roll = RollForward(entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=125.0, entries=entries)
    assert roll.entries[0].movement is Movement.EXPANSION
    assert roll.entries[1].movement is None


def test_roll_forward_without_entries():
    RollForward(entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=100.0)


def test_roll_forward_gap_refused():
    with pytest.raises(ValidationError, match="does not close"):
        RollForward(entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=120.0, entries=[entry()])


def test_roll_forward_tolerance():
    RollForward(entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=130.4, entries=[entry()], tolerance=0.5)


@pytest.mark.parametrize("overrides", [{"entity_id": "a2"}, {"period": date(2026, 2, 1)}])
def test_roll_forward_foreign_entry_refused(overrides):
    with pytest.raises(ValidationError, match="is outside"):
        RollForward(entity_id="a1", period=date(2026, 1, 1), opening=100.0, closing=130.0, entries=[entry(**overrides)])
