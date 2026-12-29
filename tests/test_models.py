import pytest
from pydantic import ValidationError

from metric_trees import Role, State, StateMachine, Term, Transition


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
            Transition(name="conversion", source="trial", target="active"),
            Transition(name="churn", source="active", target="churned"),
            Transition(name="reactivation", source="churned", target="active"),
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
