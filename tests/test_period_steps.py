"""Ledgers of hand-made step logs read at period grain: one step per account, line and period."""

from datetime import date

import pytest
from builders import (
    FEB,
    FEB_28,
    JAN,
    JAN_31,
    MAR,
    MAR_20,
    MAR_31,
    amounts,
    by_cause,
    change,
    lever_machine,
    lever_mix,
    lever_step,
    mentions,
    saas_machine,
)

from metric_trees import (
    AccountChange,
    CohortSize,
    CohortTransitionCount,
    Combination,
    Ledger,
    LineStep,
    StateMachine,
    StepLog,
    compute_ledger,
)

OPENED = change(on=JAN_31, state="active", states=["active"])


def period_log(
    *,
    steps: list[LineStep],
    combinations: list[Combination] | None = None,
    accounts: list[AccountChange] | None = None,
    machine: StateMachine | None = None,
) -> StepLog:
    log = StepLog(
        machine=machine or lever_machine(),
        period_steps=True,
        accounts=accounts or [OPENED],
        steps=steps,
        combinations=combinations or [],
    )
    assert log.period_steps
    return log


def march(*, before: LineStep, after: LineStep, rows: list[tuple[str, float, bool]]) -> Ledger:
    """A line opened in January and stepped in March, with March's `list_price` rows as (tier, price, starting)."""
    combinations = [lever_mix(on=MAR_31, tier=t, price=p, starting=s) for t, p, s in rows]
    return compute_ledger(period_log(steps=[before, after], combinations=combinations))


def unchanged_price(price: float = 10) -> list[tuple[str, float, bool]]:
    return [("basic", price, True), ("basic", price, False)]


# Period steps


def test_ledger_marked_as_a_period_read():
    ledger = compute_ledger(period_log(steps=[lever_step(on=JAN_31)]))
    assert ledger.period_steps
    assert [(e.cause, e.date) for e in ledger.entries] == [("purchase", JAN_31)]


def test_event_ledger_not_marked():
    log = StepLog(machine=lever_machine(), accounts=[change(on=JAN, state="active")], steps=[lever_step(on=JAN)])
    assert not log.period_steps
    assert not compute_ledger(log).period_steps


def test_several_changes_of_one_input():
    ledger = march(before=lever_step(on=JAN_31, seats=5), after=lever_step(on=MAR_31, seats=6), rows=unchanged_price())
    assert [(e.cause, e.amount, e.date) for e in ledger.entries if e.period == MAR] == [("seats", 10, MAR_31)]


def test_change_undone_within_the_period():
    ledger = march(before=lever_step(on=JAN_31, seats=5), after=lever_step(on=MAR_31, seats=5), rows=unchanged_price())
    assert by_cause(ledger, period=MAR) == {}


def test_lever_valued_after_the_customers_move():
    ledger = march(
        before=lever_step(on=JAN_31, seats=5, price=10),
        after=lever_step(on=MAR_31, seats=8, price=12),
        rows=[("basic", 10, True), ("basic", 12, False)],
    )
    assert by_cause(ledger, date=MAR_31) == pytest.approx({"seats": 30, "list_price": 16})


def test_only_a_table_row_changes():
    ledger = march(
        before=lever_step(on=JAN_31, seats=5, price=10),
        after=lever_step(on=MAR_31, seats=5, price=12),
        rows=[("basic", 10, True), ("basic", 12, False)],
    )
    assert by_cause(ledger, period=MAR) == pytest.approx({"list_price": 10})


def test_table_and_its_key_change():
    ledger = march(
        before=lever_step(on=JAN_31, seats=1, price=10),
        after=lever_step(on=MAR_31, seats=1, tier="pro", price=25),
        rows=[("basic", 10, True), ("pro", 20, True), ("basic", 10, False), ("pro", 25, False)],
    )
    assert by_cause(ledger, period=MAR) == pytest.approx({"tier": 10, "list_price": 5})


def test_key_term_and_table_together():
    ledger = march(
        before=lever_step(on=JAN_31, seats=5, price=10),
        after=lever_step(on=MAR_31, seats=8, discount=0.5, tier="pro", price=22),
        rows=[("basic", 10, True), ("pro", 20, True), ("basic", 11, False), ("pro", 22, False)],
    )
    # tier at the starting rows and seats, 50 → 100; seats at pro, 100 → 160; then discount and the table by Shapley
    # at pro and 8 seats, 160 → 88.
    split = by_cause(ledger, period=MAR)
    assert split == pytest.approx({"tier": 50, "seats": 60, "discount": -84, "list_price": 12})
    assert sum(split.values()) == pytest.approx(88 - 50)


def test_migration_on_different_days():
    steps = [
        lever_step(on=JAN_31, seats=5),
        lever_step(on=MAR_31, stopped=True),
        lever_step(line="l2", on=MAR_31, seats=8),
    ]
    ledger = compute_ledger(period_log(steps=steps))
    assert sorted((e.line_id, e.cause, e.amount, e.date) for e in ledger.entries if e.period == MAR) == [
        ("l1", "migration", -50, MAR_31),
        ("l2", "migration", 80, MAR_31),
    ]


def test_mid_period_line_step_refused():
    steps = [lever_step(on=JAN_31), lever_step(on=MAR_20, seats=6)]
    with pytest.raises(ValueError, match=mentions("l1", "a1", "2026-03-20")):
        _ = period_log(steps=steps)


def test_mid_period_account_change_refused():
    accounts, steps = [OPENED, change(on=MAR_20, state="churned", states=["churned"])], [lever_step(on=JAN_31)]
    with pytest.raises(ValueError, match=mentions("a1", "2026-03-20")):
        _ = period_log(steps=steps, accounts=accounts)


def test_period_step_with_a_seq_refused():
    steps = [lever_step(on=JAN_31), lever_step(on=MAR_31, seats=6).model_copy(update={"seq": 1})]
    with pytest.raises(ValueError, match=mentions("l1", "a1", "2026-03-31")):
        _ = period_log(steps=steps)


# Period step state path


def fixture_step(*, on: date, seats: float) -> LineStep:
    """A fixture-machine core basic v1 line, worth 20 + 10 × seats."""
    return LineStep(
        account="a1",
        line="l1",
        date=on,
        terms={"seats": seats, "discount": 0, "custom_seat_price": None},
        attributes={"product": "core", "tier": "basic", "price_version": "v1"},
        lookups={"price": {"base_fee": 20, "seat_price": 10}},
    )


def fixture_change(*, on: date, state: str, states: list[str]) -> AccountChange:
    return change(on=on, state=state, states=states, currency="EUR", region="emea", payment_period="monthly")


def fixture_ledger(*, accounts: list[AccountChange], steps: list[LineStep]) -> Ledger:
    return compute_ledger(period_log(accounts=accounts, steps=steps, machine=saas_machine()))


def counted(ledger: Ledger, *, period: date) -> dict[str, int]:
    return {c.cause: c.count for c in ledger.counts.transitions if c.period == period}


def test_trial_and_conversion_in_one_month():
    ledger = fixture_ledger(
        accounts=[fixture_change(on=JAN_31, state="active", states=["trial", "active"])],
        steps=[fixture_step(on=JAN_31, seats=3)],
    )
    assert [(e.cause, e.amount, e.date) for e in ledger.entries] == [("conversion", 50, JAN_31)]
    assert counted(ledger, period=JAN) == {"trial_start": 1, "conversion": 1}
    assert CohortSize(state="trial", entry_period=JAN, size=1) in ledger.counts.cohorts
    assert ledger.counts.cohort_transitions == [
        CohortTransitionCount(transition="conversion", entry_period=JAN, period=JAN, count=1)
    ]


def test_churn_and_win_back_in_one_month():
    ledger = fixture_ledger(
        accounts=[
            fixture_change(on=JAN_31, state="active", states=["active"]),
            fixture_change(on=MAR_31, state="active", states=["churned", "active"]),
        ],
        steps=[fixture_step(on=JAN_31, seats=5), fixture_step(on=MAR_31, seats=8)],
    )
    assert counted(ledger, period=MAR) == {}
    assert amounts(ledger, period=MAR) == [("seats", 30)]


def test_loop_inside_a_path():
    ledger = fixture_ledger(
        accounts=[fixture_change(on=JAN_31, state="active", states=["trial", "active", "churned", "active"])],
        steps=[fixture_step(on=JAN_31, seats=3)],
    )
    assert amounts(ledger) == [("conversion", 50)]
    assert counted(ledger, period=JAN) == {"trial_start": 1, "conversion": 1}


def test_undeclared_pair_expanded_before_the_loop_is_removed():
    ledger = fixture_ledger(
        accounts=[fixture_change(on=JAN_31, state="active", states=["churned", "active"])],
        steps=[fixture_step(on=JAN_31, seats=3)],
    )
    # lead → churned expands to purchase, cancel; the return to active then drops cancel and win_back.
    assert [(e.cause, e.amount, e.date) for e in ledger.entries] == [("purchase", 50, JAN_31)]
    assert counted(ledger, period=JAN) == {"purchase": 1}


def test_absent_starting_mix_valued_at_the_ending_row():
    ledger = compute_ledger(
        period_log(
            steps=[
                lever_step(on=JAN_31, seats=1, price=10),
                lever_step(on=MAR_31, seats=1, tier="pro", price_version="v2", price=20),
            ],
            combinations=[
                lever_mix(on=MAR_31, price=10, starting=True),
                lever_mix(on=MAR_31, price=10),
                lever_mix(on=MAR_31, tier="pro", price_version="v2", price=20, starting=True),
                lever_mix(on=MAR_31, tier="pro", price_version="v2", price=20),
            ],
        )
    )
    assert by_cause(ledger, period=MAR) == pytest.approx({"tier": 10})


def test_one_state_per_period():
    ledger = fixture_ledger(
        accounts=[
            fixture_change(on=JAN_31, state="trial", states=["trial"]),
            fixture_change(on=FEB_28, state="churned", states=["churned"]),
        ],
        steps=[fixture_step(on=JAN_31, seats=3)],
    )
    assert ledger.entries == []
    assert counted(ledger, period=FEB) == {"conversion": 1, "cancel": 1}


def test_no_path_between_carried_states_refused():
    accounts = [
        fixture_change(on=JAN_31, state="active", states=["active"]),
        fixture_change(on=FEB_28, state="trial", states=["churned", "trial"]),
    ]
    steps = [fixture_step(on=JAN_31, seats=3)]
    with pytest.raises(ValueError, match=mentions("a1", "2026-02-28", "churned", "trial")):
        _ = fixture_ledger(accounts=accounts, steps=steps)


def test_states_on_an_event_log_refused():
    machine, accounts = lever_machine(), [change(on=JAN, state="active", states=["active"])]
    steps = [lever_step(on=JAN)]
    with pytest.raises(ValueError, match=mentions("a1", "2026-01-01")):
        _ = StepLog(machine=machine, accounts=accounts, steps=steps)


def test_states_not_ending_in_the_state_refused():
    accounts, steps = [change(on=JAN_31, state="active", states=["trial"])], [lever_step(on=JAN_31)]
    with pytest.raises(ValueError, match=mentions("a1", "2026-01-31")):
        _ = period_log(accounts=accounts, steps=steps)


def test_period_log_round_trips():
    log = period_log(
        steps=[lever_step(on=JAN_31), lever_step(on=MAR_31, seats=6)],
        combinations=[lever_mix(on=MAR_31, price=10, starting=True), lever_mix(on=MAR_31, price=10)],
    )
    assert StepLog.model_validate_json(log.model_dump_json()) == log
    assert sorted(c.starting for c in log.combinations) == [False, True]


def test_starting_row_on_an_event_log_refused():
    machine, accounts = lever_machine(), [change(on=JAN, state="active")]
    steps = [lever_step(on=JAN), lever_step(on=FEB, tier="pro", price=20)]
    rows = [lever_mix(on=FEB, price=10, starting=True), lever_mix(on=FEB, tier="pro", price=20)]
    with pytest.raises(ValueError, match=mentions("l1", "a1", "2026-02-01", "list_price", "starting")):
        _ = StepLog(machine=machine, accounts=accounts, steps=steps, combinations=rows)


def test_row_not_a_mix_of_the_step_refused():
    steps = [lever_step(on=JAN_31), lever_step(on=MAR_31, seats=6)]
    rows = [lever_mix(on=MAR_31, tier="enterprise", price=10)]
    with pytest.raises(ValueError, match=mentions("l1", "a1", "2026-03-31", "list_price", "enterprise")):
        _ = period_log(steps=steps, combinations=rows)


def test_unknown_carried_state_refused():
    accounts, steps = [change(on=JAN_31, state="active", states=["paused", "active"])], [lever_step(on=JAN_31)]
    with pytest.raises(ValueError, match=mentions("a1", "2026-01-31", "paused")):
        _ = period_log(accounts=accounts, steps=steps)
