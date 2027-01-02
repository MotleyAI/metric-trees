from datetime import date
from typing import cast

import pytest
from builders import anchored_machine, mentions, saas_machine, simple_machine, tied_machine
from pydantic import ValidationError
from splits import declared

from metric_trees import (
    Attribute,
    Event,
    Grain,
    Item,
    Level,
    LineChange,
    Lines,
    Lookup,
    LookupTable,
    Movement,
    RateBasis,
    Role,
    State,
    StateMachine,
    Term,
    Transition,
    items,
)
from metric_trees.ledger import cohort_states
from metric_trees.models import CHANGE_FIELDS, condition_names
from metric_trees.source.contract import ACCOUNTS, LINES, contracts, levels_fields


def test_valid_initial_state():
    assert simple_machine().initial == "lead"


@pytest.mark.parametrize(
    ("initial", "message"),
    [("ghost", "unknown"), ("active", "valued")],
)
def test_bad_initial_state_refused(initial: str, message: str):
    with pytest.raises(ValidationError, match=message):
        _ = simple_machine(initial=initial)


def test_missing_initial_state_refused():
    data = simple_machine().model_dump()
    del data["initial"]
    with pytest.raises(ValidationError, match="initial"):
        _ = StateMachine.model_validate(data)


def test_fixture_machine_is_valid():
    machine = saas_machine()
    assert machine.grain is Grain.MONTH
    assert machine.lines is not None
    assert machine.lines.migration is not None
    assert machine.lines.migration.name == "migration"


def test_expression_evaluates():
    machine = simple_machine(
        value_terms=[Term(name=n) for n in ("custom_seat", "seat_price", "seats", "discount", "rate")],
        value="(coalesce(custom_seat, seat_price) * seats) * (1 - discount) / rate",
    )
    values = {"custom_seat": None, "seat_price": 10, "seats": 4, "discount": 0.5, "rate": 2}
    assert machine.expression.evaluate(values=values) == pytest.approx(10)


def test_default_product():
    machine = simple_machine(value_terms=[Term(name="seats"), Term(name="list_price"), Term(name="fx")], value=None)
    assert machine.expression.evaluate(values={"seats": 3, "list_price": 10, "fx": 0.5}) == pytest.approx(15)


@pytest.mark.parametrize(
    ("value", "construct"),
    [
        ("seats ** 2 + base + seat_price + rate", "Pow"),
        ("max(seats, base) + seat_price + rate", "max"),
        ("seats.real + base + seat_price + rate", "Attribute"),
        ("seats if base else seat_price + rate", "IfExp"),
        ("(seats > base) + seat_price + rate", "Compare"),
        ("'seats' + base + seat_price + rate + seats", "string"),
    ],
)
def test_disallowed_syntax_refused(value: str, construct: str):
    with pytest.raises(ValidationError, match=construct):
        _ = simple_machine(value=value)


def test_unknown_term_refused():
    with pytest.raises(ValidationError, match="discount"):
        _ = simple_machine(value="(base + seat_price * seats) * (1 - discount) / rate")


def test_unused_term_refused():
    with pytest.raises(ValidationError, match="rate"):
        _ = simple_machine(value="base + seat_price * seats")


def test_lines_block():
    lines = saas_machine().lines
    assert lines is not None
    assert (lines.added.name, lines.stopped.name) == ("line_added", "line_stopped")
    assert lines.added.role is Role.ENDOGENOUS
    assert LineChange(name="x").role is Role.ENDOGENOUS


def test_no_lines_block():
    assert simple_machine().lines is None


def test_plain_string_attribute():
    attribute = simple_machine(attributes=["payment_period"]).attributes[0]
    assert attribute == Attribute(name="payment_period", role=Role.UNSPECIFIED, level=Level.ACCOUNT)


def test_attribute_level_defaults_to_line_with_lines():
    machine = saas_machine(attributes=[*saas_machine().attributes, "seat_band"])
    by_name = {a.name: a for a in machine.attributes}
    assert by_name["seat_band"].level is Level.LINE
    assert by_name["region"].level is Level.ACCOUNT
    assert by_name["tier"].role is Role.ENDOGENOUS


def test_lookup_declared():
    machine = saas_machine()
    seat_price = next(t for t in machine.value_terms if t.name == "seat_price")
    assert seat_price.lookup == Lookup(table="price", column="seat_price")
    price = next(t for t in machine.tables if t.name == "price")
    assert price.keys == ["product", "tier", "price_version"]
    assert not price.dated


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"lookup": Lookup(table="prices", column="seat_price")}, "prices"),
        ({"lookup": Lookup(table="price", column="unit_price")}, "unit_price"),
    ],
)
def test_bad_lookup_refused(change: dict[str, object], message: str):
    terms = [t.model_copy(update=change) if t.name == "seat_price" else t for t in saas_machine().value_terms]
    with pytest.raises(ValidationError, match=message):
        _ = saas_machine(value_terms=terms)


def test_undeclared_lookup_key_refused():
    tables = [
        LookupTable(name="price", keys=["product", "plan"], columns=["base_fee", "seat_price"]),
        *[t for t in saas_machine().tables if t.name != "price"],
    ]
    with pytest.raises(ValidationError, match="plan"):
        _ = saas_machine(tables=tables)


def test_default_rate_basis():
    assert Transition(name="t", source="a", target="b").rate_basis is RateBasis.PERIOD_STOCK
    by_name = {t.name: t for t in saas_machine().transitions}
    assert by_name["conversion"].rate_basis is RateBasis.ENTRY_COHORT


@pytest.mark.parametrize("grain", ["month", "quarter", "year"])
def test_supported_grain(grain: str):
    assert simple_machine(grain=grain).grain is Grain(grain)


def test_unsupported_grain_refused():
    with pytest.raises(ValidationError):
        _ = simple_machine(grain="week")


def test_term_and_transition_clash_refused():
    terms = [*simple_machine().value_terms[:3], Term(name="cancel")]
    with pytest.raises(ValidationError, match="cancel"):
        _ = simple_machine(value_terms=terms, value="(base + seat_price * seats) / cancel")


@pytest.mark.parametrize("name", ["residual", "fx_changes", "net_change", "endogenous", "churn"])
def test_reserved_cause_name_refused(name: str):
    transitions = [*simple_machine().transitions, Transition(name=name, source="churned", target="trial")]
    with pytest.raises(ValidationError, match=name):
        _ = simple_machine(transitions=transitions)


def test_attribute_clash_with_line_change_refused():
    attributes = [*saas_machine().attributes, Attribute(name="line_added")]
    with pytest.raises(ValidationError, match="line_added"):
        _ = saas_machine(attributes=attributes)


def test_line_change_clash_with_table_refused():
    lines = Lines(added=LineChange(name="price"), stopped=LineChange(name="line_stopped"))
    with pytest.raises(ValidationError, match="price"):
        _ = saas_machine(lines=lines)


def test_table_named_like_the_rates_dataset_refused():
    base = saas_machine()
    rates = LookupTable(name="fx_rates", keys=["region"], columns=["rate"], dated=True)
    terms = [*base.value_terms, Term(name="regional_rate", lookup=Lookup(table="fx_rates", column="rate"))]
    tables, value = [*base.tables, rates], f"({base.value}) / regional_rate"
    with pytest.raises(ValidationError, match="fx_rates"):
        _ = saas_machine(tables=tables, value_terms=terms, value=value)


def test_table_named_like_the_levels_dataset_refused():
    base = saas_machine()
    levels = LookupTable(name="levels", keys=["region"], columns=["factor"])
    terms = [*base.value_terms, Term(name="regional_factor", lookup=Lookup(table="levels", column="factor"))]
    tables, value = [*base.tables, levels], f"({base.value}) * regional_factor"
    with pytest.raises(ValidationError, match=r"(?s)(?=.*'levels')(?=.*levels dataset)"):
        _ = saas_machine(tables=tables, value_terms=terms, value=value)


def test_currency_named():
    machine = saas_machine()
    assert machine.currency == "currency"
    assert next(a for a in machine.attributes if a.name == "currency").level is Level.ACCOUNT


@pytest.mark.parametrize("name", ["money", "tier"])
def test_undeclared_or_line_level_currency_refused(name: str):
    with pytest.raises(ValidationError, match=name):
        _ = saas_machine(currency=name)


def test_no_currency():
    assert saas_machine(currency=None).currency is None
    assert simple_machine().currency is None


def test_causes_in_order_with_roles():
    causes = saas_machine().causes
    assert [c.name for c in causes] == [
        "trial_start",
        "conversion",
        "purchase",
        "cancel",
        "win_back",
        "suspend",
        "unsuspend",
        "trial_expiry",
        "late_conversion",
        "line_added",
        "line_stopped",
        "migration",
        "seats",
        "discount",
        "custom_seat_price",
        "product",
        "tier",
        "price_version",
        "residual",
    ]
    roles = {c.name: c.role for c in causes}
    assert roles["tier"] is Role.ENDOGENOUS
    assert roles["price_version"] is Role.CONTROLLED
    assert roles["residual"] is Role.UNSPECIFIED


@pytest.mark.parametrize(
    ("grain", "day", "start", "next_start"),
    [
        (Grain.MONTH, date(2026, 12, 31), date(2026, 12, 1), date(2027, 1, 1)),
        (Grain.QUARTER, date(2026, 5, 20), date(2026, 4, 1), date(2026, 7, 1)),
        (Grain.YEAR, date(2026, 5, 20), date(2026, 1, 1), date(2027, 1, 1)),
    ],
)
def test_grain_periods(grain: Grain, day: date, start: date, next_start: date):
    assert grain.start(day) == start
    assert grain.shift(start, 1) == next_start
    assert grain.shift(next_start, -1) == start


# One transition per state pair, and the path of a pair


def test_two_transitions_on_one_pair_refused():
    non_payment = Transition(name="non_payment", source="active", target="churned", movement=Movement.CHURN)
    transitions = [*saas_machine().transitions, non_payment]
    with pytest.raises(ValidationError, match=mentions("active", "churned", "cancel", "non_payment")):
        _ = saas_machine(transitions=transitions)


def path(machine: StateMachine, source: str, target: str) -> list[str]:
    return [t.name for t in machine.path(source=source, target=target)]


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        ("lead", "active", ["purchase"]),
        ("trial", "churned", ["conversion", "cancel"]),
        ("lead", "churned", ["purchase", "cancel"]),
        ("suspended", "churned", ["unsuspend", "cancel"]),
    ],
    ids=["declared-pair", "intermediate-state", "shortest-of-several", "suspended-to-churned"],
)
def test_path(source: str, target: str, expected: list[str]):
    assert path(saas_machine(), source, target) == expected


def test_path_is_a_chain_of_declared_transitions():
    transitions = saas_machine().path(source="trial", target="churned")
    assert [(t.source, t.target) for t in transitions] == [("trial", "active"), ("active", "churned")]
    assert all(t in saas_machine().transitions for t in transitions)


def test_path_ignores_the_order_transitions_are_declared_in():
    machine = saas_machine()
    reversed_machine = saas_machine(transitions=machine.transitions[::-1])
    for source, target in [("lead", "churned"), ("trial", "churned"), ("lead", "active")]:
        assert path(reversed_machine, source, target) == path(machine, source, target)


def declared_first(machine: StateMachine, *names: str) -> StateMachine:
    """The machine with these transitions declared first, in this order, and the others after them."""
    first = [next(t for t in machine.transitions if t.name == n) for n in names]
    rest = [t for t in machine.transitions if t.name not in names]
    return StateMachine.model_validate(machine.model_dump() | {"transitions": [*first, *rest]})


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        ((), ["trial_start", "conversion"]),
        (("demo_start", "demo_conversion", "trial_start", "conversion"), ["demo_start", "demo_conversion"]),
        (("trial_start", "demo_start", "demo_conversion", "conversion"), ["trial_start", "conversion"]),
    ],
    ids=["trial-first", "demo-first", "first-transition-decides"],
)
def test_tied_paths(order: tuple[str, ...], expected: list[str]):
    assert path(declared_first(tied_machine(), *order), "lead", "active") == expected


def test_no_path():
    machine = saas_machine()
    with pytest.raises(ValueError, match=mentions("churned", "trial")):
        _ = machine.path(source="churned", target="trial")


# Declarations for the split into factors


def split_machine(**changes: dict[str, object]) -> StateMachine:
    return declared(saas_machine(), **changes)


def split_item(machine: StateMachine, name: str) -> Item:
    return next(i for i in items(machine) if i.name == name)


def test_split_defaults():
    machine = saas_machine()
    increase, decrease = split_item(machine, "seats.increase"), split_item(machine, "seats.decrease")
    assert (increase.unit, increase.condition, decrease.unit, decrease.condition) == (
        Level.LINE,
        None,
        Level.LINE,
        None,
    )


def test_condition_on_a_direction():
    machine = split_machine(seats={"decrease": {"eligible": "seats > 1"}})
    condition = (split_item(machine, "seats.decrease").condition, split_item(machine, "seats.increase").condition)
    assert condition == ("seats > 1", None)


def test_declared_direction_on_the_term():
    terms = split_machine(seats={"decrease": {"eligible": "seats > 1"}}).value_terms
    seats = next(t for t in terms if t.name == "seats")
    assert seats.decrease == Event(eligible="seats > 1")


@pytest.mark.parametrize(
    ("changes", "names"),
    [
        ({"cancel": {"eligible": "plan = 'x'"}}, ["cancel", "plan"]),
        ({"cancel": {"eligible": "seats > 1"}}, ["cancel", "seats"]),
        ({"seats": {"decrease": {"eligible": "seat_price > 5"}}}, ["seats", "seat_price"]),
        ({"discount": {"increase": {}}}, ["discount"]),
        ({"line_added": {"unit": "line"}}, ["line_added"]),
        ({"migration": {"unit": "account"}}, ["migration"]),
        ({"cancel": {"unit": "account"}}, ["cancel"]),
        ({"region": {"unit": "line"}}, ["region"]),
        ({"region": {"options": ["emea", "americas"]}}, ["region"]),
        ({"tier": {"options": ["basic", "pro", "basic"]}}, ["tier", "basic"]),
        ({"price_version": {"options": ["v1", "v2"]}}, ["price_version", "controlled"]),
        ({"price_version": {"eligible": "lines > 1"}}, ["price_version"]),
    ],
    ids=[
        "unknown-name",
        "line-field-in-account-unit",
        "lookup-term",
        "lever",
        "unit-of-added",
        "unit-of-migration",
        "unit-of-transition",
        "line-unit-on-account-attribute",
        "options-on-plain-attribute",
        "repeated-option",
        "options-on-controlled-attribute",
        "condition-on-lever-attribute",
    ],
)
def test_split_declaration_refused(changes: dict[str, dict[str, object]], names: list[str]):
    with pytest.raises(ValidationError, match=mentions(*names)):
        _ = split_machine(**changes)


def test_condition_on_a_controlled_transition_refused():
    controlled = {"role": Role.CONTROLLED}
    transitions = [t.model_copy(update=controlled) if t.name == "cancel" else t for t in saas_machine().transitions]
    machine = saas_machine(transitions=transitions)
    with pytest.raises(ValidationError, match="cancel"):
        _ = declared(machine, cancel={"eligible": "lines > 1"})


def test_allowed_names_in_conditions():
    machine = split_machine(
        cancel={"eligible": "payment_period <> 'annual' OR periods_in_state % 12 = 0"},
        win_back={"eligible": "periods_in_state <= 12 AND lines = 0"},
        seats={"decrease": {"eligible": "seats > 1 AND tier <> 'basic' AND region = 'emea'"}},
        line_stopped={"unit": "account", "eligible": "lines > 1"},
    )
    assert split_item(machine, "line_stopped").unit is Level.ACCOUNT


def test_ordered_options():
    tier = next(a for a in split_machine(tier={"options": ["basic", "pro"]}).attributes if a.name == "tier")
    assert tier.options == ["basic", "pro"]


@pytest.mark.parametrize("name", ["lines", "periods_in_state", "line_periods"])
def test_reserved_derived_names(name: str):
    attributes = [*saas_machine().attributes, Attribute(name=name, level=Level.ACCOUNT)]
    with pytest.raises(ValidationError, match=mentions(name, "reserved")):
        _ = saas_machine(attributes=attributes)


@pytest.mark.parametrize("name", sorted(CHANGE_FIELDS))
def test_account_attribute_named_like_a_change_field(name: str):
    attributes = [*saas_machine().attributes, Attribute(name=name, level=Level.ACCOUNT)]
    with pytest.raises(ValidationError, match=mentions(name, "levels")):
        _ = saas_machine(attributes=attributes)


def test_line_attribute_named_like_a_change_field():
    attributes = [*saas_machine().attributes, Attribute(name="next_seq", level=Level.LINE)]
    with pytest.raises(ValidationError, match=mentions("next_seq", "levels")):
        _ = saas_machine(attributes=attributes)


def test_term_named_like_a_change_field():
    terms = [*simple_machine().value_terms[:3], Term(name="line_changed")]
    with pytest.raises(ValidationError, match=mentions("line_changed", "levels")):
        _ = simple_machine(value_terms=terms, value="(base + seat_price * seats) / line_changed")


def test_change_fields_are_the_datasets_own():
    machine = saas_machine()
    given = {t.name for t in machine.value_terms} | {a.name for a in machine.attributes}
    found = {c.name: c.fields for c in contracts(machine)}
    own = set(found[ACCOUNTS]) | set(found[LINES]) | set(levels_fields(machine, booked_value=True))
    assert own - given == CHANGE_FIELDS


# Conditions on the account's lines

ANY_LINE_WITH_SEATS = "count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0"
ADDON_WORTH_SOMETHING = (
    "count(line_periods.*) FILTER (WHERE line_periods.product = 'addon' AND line_periods.value > 0) > 0"
)


@pytest.mark.parametrize(
    ("item", "changes"),
    [
        ("line_added", {"line_added": {"eligible": "count_distinct(line_periods.product) < 3"}}),
        ("cancel", {"cancel": {"eligible": f"payment_period <> 'annual' AND {ANY_LINE_WITH_SEATS}"}}),
        ("seats.decrease", {"seats": {"decrease": {"unit": "account", "eligible": ANY_LINE_WITH_SEATS}}}),
        ("line_stopped", {"line_stopped": {"unit": "account", "eligible": ANY_LINE_WITH_SEATS}}),
        ("tier", {"tier": {"unit": "account", "eligible": "max(line_periods.tier) = 'pro'"}}),
        (
            "migration",
            {"migration": {"eligible": "count(line_periods.*) FILTER (WHERE line_periods.discount > 0) = 0"}},
        ),
        ("migration", {"migration": {"eligible": ADDON_WORTH_SOMETHING}}),
    ],
    ids=[
        "added-line",
        "beside-an-account-attribute",
        "term-direction",
        "stopped-line",
        "attribute",
        "controlled-term",
        "line-value",
    ],
)
def test_line_test_in_an_account_unit_condition(item: str, changes: dict[str, dict[str, object]]):
    machine = split_machine(**changes)
    element = next(iter(changes.values()))
    nested = [cast(dict[str, object], e) for e in element.values() if isinstance(e, dict)]
    expected = element.get("eligible") or next(e["eligible"] for e in nested)
    assert (split_item(machine, item).unit, split_item(machine, item).condition) == (Level.ACCOUNT, expected)


@pytest.mark.parametrize(
    ("changes", "names"),
    [
        ({"cancel": {"eligible": "max(line_periods.plan) = 'x'"}}, ["cancel", "line_periods.plan"]),
        ({"cancel": {"eligible": "max(line_periods.seat_price) > 5"}}, ["cancel", "line_periods.seat_price"]),
        ({"cancel": {"eligible": "max(line_periods.region) = 'emea'"}}, ["cancel", "line_periods.region"]),
        ({"seats": {"decrease": {"eligible": "count(line_periods.*) > 1"}}}, ["seats", "line_periods"]),
        ({"line_stopped": {"eligible": ANY_LINE_WITH_SEATS}}, ["line_stopped", "line_periods"]),
    ],
    ids=["unknown-line-field", "lookup-term", "account-attribute", "line-unit-term", "line-unit-stopped-line"],
)
def test_line_test_refused(changes: dict[str, dict[str, object]], names: list[str]):
    with pytest.raises(ValidationError, match=mentions(*names)):
        _ = split_machine(**changes)


def test_line_field_read_as_one_name():
    names = condition_names(f"payment_period <> 'annual' AND {ANY_LINE_WITH_SEATS} AND max(line_periods.plan) = 'x'")
    assert {"payment_period", "line_periods.seats", "line_periods.plan"} <= names
    assert not names & {"line_periods", "seats", "plan"}


# The anchor of an entry cohort


def transition(machine: StateMachine, name: str) -> Transition:
    return next(t for t in machine.transitions if t.name == name)


def test_anchor_on_an_earlier_state():
    machine = anchored_machine()
    assert (transition(machine, "late_conversion").anchor, cohort_states(machine)) == ("trial", {"trial"})


def test_default_anchor():
    machine = simple_machine()
    assert (transition(machine, "conversion").anchor, cohort_states(machine)) == (None, {"trial"})


def test_unanchored_transition_keeps_its_source():
    machine = anchored_machine(anchor=None)
    assert (transition(machine, "late_conversion").anchor, cohort_states(machine)) == (None, {"trial", "expired"})


def test_shared_anchor():
    machine = anchored_machine()
    bases = {t.name: t.rate_basis for t in machine.transitions}
    cohort = [n for n in ("conversion", "trial_expiry", "late_conversion") if bases[n] is RateBasis.ENTRY_COHORT]
    assert (len(cohort), cohort_states(machine)) == (3, {"trial"})


def test_unknown_anchor_refused():
    with pytest.raises(ValidationError, match=mentions("late_conversion", "pilot")):
        _ = anchored_machine(anchor="pilot")


def with_transition(machine: StateMachine, name: str, **fields: object) -> StateMachine:
    """The machine with fields merged into one transition, revalidated."""
    data = machine.model_dump()
    transitions = cast(list[dict[str, object]], data["transitions"])
    data["transitions"] = [t | (fields if t["name"] == name else {}) for t in transitions]
    return StateMachine.model_validate(data)


def test_anchor_without_the_entry_cohort_basis_refused():
    machine = simple_machine()
    with pytest.raises(ValidationError, match="cancel"):
        _ = with_transition(machine, "cancel", anchor="trial")


def test_source_out_of_the_anchors_reach_refused():
    machine = simple_machine()
    with pytest.raises(ValidationError, match=mentions("conversion", "churned")):
        _ = with_transition(machine, "conversion", anchor="churned")


def test_anchor_reaching_the_source_by_a_chain():
    """`trial` reaches `churned` through `active`, two transitions away."""
    machine = with_transition(simple_machine(), "win_back", rate_basis="entry_cohort", anchor="trial")
    assert (transition(machine, "win_back").anchor, cohort_states(machine)) == ("trial", {"trial"})


def test_anchor_reaching_the_source_through_many_branching_layers():
    """Forty layers of two states each, every state leading to both of the next: 2^40 paths from `trial` to `last`."""
    layers = [[f"a{i}", f"b{i}"] for i in range(40)]
    steps = [("trial", s) for s in layers[0]]
    steps += [(s, t) for before, after in zip(layers, layers[1:], strict=False) for s in before for t in after]
    steps += [(s, "last") for s in layers[-1]]
    machine = simple_machine(
        states=[
            *simple_machine().states,
            *(State(name=s) for layer in layers for s in layer),
            State(name="last"),
        ],
        transitions=[
            *simple_machine().transitions,
            *(Transition(name=f"{s}_to_{t}", source=s, target=t) for s, t in steps),
            Transition(
                name="late",
                source="last",
                target="active",
                movement=Movement.NEW,
                rate_basis=RateBasis.ENTRY_COHORT,
                anchor="trial",
            ),
        ],
    )
    assert transition(machine, "late").anchor == "trial"
