from collections import Counter
from datetime import date

import pytest
from builders import (
    APR,
    FEB,
    JAN,
    JUN,
    MAR,
    MAY,
    acct,
    amounts,
    anchored_funnel_machine,
    anchored_machine,
    by_cause,
    funnel_transitions,
    fx_row,
    history,
    line_steps,
    mentions,
    priced_line,
    read,
    roll_forward,
    saas_account,
    saas_grouping,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_translated,
    simple_ledger,
    simple_line,
    simple_machine,
    small_saas_ledger,
    small_saas_steps,
    small_saas_store,
    stop,
    surcharge_machine,
    surcharge_row,
    tied_machine,
    trial_rows,
    two_valued_machine,
    unanchored_rows,
    valued_run_machine,
)
from stores import read_csv

from metric_trees import (
    AccountPeriod,
    CauseKind,
    CohortSize,
    CohortTransitionCount,
    Grain,
    Ledger,
    LineChange,
    Lines,
    Movement,
    MovementRule,
    State,
    StateMachine,
    StateStock,
    StepLog,
    Transition,
    TransitionCount,
    compute_ledger,
    group_causes,
    movement_entries,
)

ACCOUNTS = ["a1", "a2", "a3", "a4", "a5", "a6"]
JAN_20 = date(2026, 1, 20)
JUL, AUG, SEP = (date(2026, m, 1) for m in range(7, 10))
LAST_STEP = date(2026, 6, 10)

Row = dict[str, object]


def price_rows(*, without: tuple[str, str] | None = None) -> list[dict[str, str]]:
    return [r for r in read_csv("price.csv") if (r["tier"], r["price_version"]) != without or r["product"] != "core"]


def surcharge_steps(*, accounts: list[Row], lines: list[Row], surcharge: list[Row]) -> StepLog:
    """The rows read under the surcharge machine, with the fixture's price table."""
    machine = surcharge_machine()
    tables: dict[str, list[Row]] = {"price": [dict(r) for r in read_csv("price.csv")], "surcharge": surcharge}
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    return read(storage=store, machine=machine, as_of=None, through=None)


def account_period(ledger: Ledger, *, account: str = "a1", period: date) -> AccountPeriod:
    return next(p for p in ledger.account_periods if (p.entity_id, p.period) == (account, period))


# Ledger contents


def test_no_steps_on_the_ledger():
    june = date(2026, 6, 1)
    ledger = saas_ledger(as_of=june)
    assert (ledger.as_of, ledger.machine, ledger.translated, ledger.period_steps) == (
        june,
        saas_machine(),
        False,
        False,
    )
    assert "steps" not in Ledger.model_fields


def test_period_read_recorded():
    local = saas_ledger(period_steps=True)
    translated = saas_translated(period_steps=True)
    grouped_ledger = group_causes(ledger=translated, grouping=saas_grouping())
    assert (local.period_steps, translated.period_steps, grouped_ledger.period_steps) == (True, True, True)


def booked_transitions(ledger: Ledger) -> list[tuple[str, date, str, date | None]]:
    return sorted((b.entity_id, b.period, b.transition, b.entry_period) for b in ledger.transitions_booked)


def booked_line_changes(ledger: Ledger) -> list[tuple[str, str, date, str]]:
    return sorted((b.entity_id, b.line_id, b.period, b.change) for b in ledger.line_changes_booked)


def test_value_less_transition_booked():
    accounts = [saas_account(on=date(2026, 1, 5), state="lead"), saas_account(on=JAN_20, state="trial")]
    ledger = small_saas_ledger(accounts=accounts, lines=[saas_line(on=date(2026, 1, 5), seats=3)])
    assert (ledger.entries, booked_transitions(ledger)) == ([], [("a1", JAN, "trial_start", None)])


def test_path_transitions_booked():
    days = (date(2026, 1, 5), date(2026, 1, 10), JAN_20)
    accounts = [saas_account(on=d, state=s) for d, s in zip(days, ("lead", "trial", "active"), strict=True)]
    ledger = small_saas_ledger(accounts=accounts, lines=[saas_line(on=days[0], seats=3)], period_steps=True)
    assert booked_transitions(ledger) == [("a1", JAN, "conversion", JAN), ("a1", JAN, "trial_start", None)]


def test_migration_legs_booked():
    lines = [saas_line(line="l1", on=JAN, seats=3), stop(line="l1", on=MAR), saas_line(line="l2", on=MAR, seats=6)]
    ledger = small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    assert [b for b in booked_line_changes(ledger) if b[2] == MAR] == [
        ("a1", "l1", MAR, "migration"),
        ("a1", "l2", MAR, "migration"),
    ]


@pytest.mark.parametrize("period_steps", [False, True], ids=["event", "period"])
def test_booked_changes_match_the_counts(period_steps: bool):
    ledger = saas_ledger(period_steps=period_steps)
    booked = Counter((b.period, b.transition) for b in ledger.transitions_booked)
    booked += Counter((b.period, b.change) for b in ledger.line_changes_booked)
    assert booked == Counter({(c.period, c.cause): c.count for c in ledger.counts.transitions})


def test_booked_changes_kept_through_translation_and_grouping():
    local = saas_ledger(period_steps=True)
    kept = [saas_translated(period_steps=True), group_causes(ledger=local, grouping=saas_grouping())]
    expected = (local.transitions_booked, local.line_changes_booked)
    assert [(k.transitions_booked, k.line_changes_booked) for k in kept] == [expected, expected]


def anchored_ledger(
    *, accounts: list[Row], lines: list[Row], machine: StateMachine | None = None, period_steps: bool = False
) -> Ledger:
    """Simple-machine rows read under the anchored machine's states and transitions."""
    machine = machine or anchored_machine()
    return simple_ledger(
        accounts=accounts,
        lines=lines,
        period_steps=period_steps,
        transition_paths=not period_steps,
        states=machine.states,
        transitions=machine.transitions,
    )


def entry_periods(ledger: Ledger, transition: str) -> list[tuple[str, date, date | None]]:
    """(account, period, entry period) of the booked transitions of that name."""
    return [b[:2] + b[3:] for b in booked_transitions(ledger) if b[2] == transition]


def test_anchor_entry_period():
    accounts, lines = trial_rows()
    assert entry_periods(anchored_ledger(accounts=accounts, lines=lines), "late_conversion") == [("t1", APR, JAN)]


def test_anchor_entered_again():
    changes = ((JAN, "trial"), (FEB, "expired"), (MAR, "trial"), (APR, "expired"), (MAY, "active"))
    ledger = anchored_ledger(
        accounts=history("a1", *changes), lines=[simple_line(on=JAN)], machine=anchored_machine(retrial=True)
    )
    assert entry_periods(ledger, "late_conversion") == [("a1", MAY, MAR)]
    assert entry_periods(ledger, "trial_expiry") == [("a1", FEB, JAN), ("a1", APR, MAR)]


def test_anchor_entered_and_transition_taken_in_one_period():
    days = (date(2026, 3, 5), date(2026, 3, 10), date(2026, 3, 20))
    changes = ((JAN, "lead"), *zip(days, ("trial", "expired", "active"), strict=True))
    ledger = anchored_ledger(accounts=history("a1", *changes), lines=[simple_line(on=JAN)], period_steps=True)
    assert entry_periods(ledger, "late_conversion") == [("a1", MAR, MAR)]
    assert [b[2] for b in booked_transitions(ledger)] == ["late_conversion", "trial_expiry", "trial_start"]


def test_no_anchor_entry():
    accounts, lines = unanchored_rows()
    ledger = anchored_ledger(accounts=accounts, lines=lines, machine=anchored_machine(direct=True))
    assert entry_periods(ledger, "late_conversion") == [("x", APR, None)]
    assert amounts(ledger) == [("late_conversion", 70)]


def test_entry_fields():
    entry = next(e for e in saas_ledger().entries if e.cause == "tier")
    assert (entry.entity_id, entry.line_id, entry.date, entry.seq, entry.period) == (
        "a1",
        "a1-l1",
        date(2026, 2, 15),
        2,
        FEB,
    )
    assert entry.amount == 60
    assert entry.movement is Movement.EXPANSION


# Steps and their order


def test_fx_before_same_day_changes():
    surcharge = [surcharge_row(valid_from=date(2025, 1, 1), factor=1), surcharge_row(valid_from=MAR, factor=2)]
    lines = [saas_line(on=JAN, seats=1), saas_line(on=MAR, seats=2)]
    steps = surcharge_steps(accounts=[saas_account(on=JAN, state="active")], lines=lines, surcharge=surcharge)
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (MAR, -1, False), (MAR, 0, False)]
    # 30 → 60 from the table, then seats at the new factor, 60 → 80.
    assert by_cause(compute_ledger(steps), date=MAR) == pytest.approx({"surcharge": 30, "seats": 20})


def test_account_and_line_change_at_one_key():
    accounts = [saas_account(on=JAN, state="trial"), saas_account(on=JAN_20, state="active")]
    lines = [saas_line(on=JAN, seats=1), saas_line(on=JAN_20, seats=3)]
    steps = small_saas_steps(accounts=accounts, lines=lines)
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (JAN_20, 0, False)]
    assert amounts(compute_ledger(steps), date=JAN_20) == [("conversion", 50)]


def test_two_dated_tables_on_one_day():
    machine = surcharge_machine()
    tables = [t.model_copy(update={"dated": True}) if t.name == "price" else t for t in machine.tables]
    machine = surcharge_machine(tables=tables)
    keys = {"product": "core", "tier": "basic", "price_version": "v1"}
    price = [
        keys | {"valid_from": date(2025, 1, 1), "base_fee": 20, "seat_price": 10},
        keys | {"valid_from": MAR, "base_fee": 30, "seat_price": 10},
    ]
    surcharge = [surcharge_row(valid_from=date(2025, 1, 1), factor=1), surcharge_row(valid_from=MAR, factor=2)]
    lines = [saas_line(on=JAN, seats=1), saas_line(on=MAR, seats=2)]
    store = small_saas_store(
        accounts=[saas_account(on=JAN, state="active")],
        lines=lines,
        tables={"price": price, "surcharge": surcharge},
        machine=machine,
    )
    steps = read(storage=store, machine=machine, as_of=None, through=None)
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (MAR, -1, False), (MAR, 0, False)]
    # 30 → 80 from the tables, split by Shapley (40 and 60 alone); then seats at the new rows, 80 → 100.
    assert by_cause(compute_ledger(steps), date=MAR) == pytest.approx({"price": 15, "surcharge": 35, "seats": 20})


def test_table_change_for_other_keys():
    surcharge = [
        surcharge_row(valid_from=date(2025, 1, 1), factor=1),
        surcharge_row(region="americas", valid_from=date(2025, 1, 1), factor=1),
        surcharge_row(region="americas", valid_from=MAR, factor=2),
    ]
    lines = [saas_line(on=JAN, seats=1), saas_line(on=APR, seats=2)]
    steps = surcharge_steps(accounts=[saas_account(on=JAN, state="active")], lines=lines, surcharge=surcharge)
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (APR, 0, False)]
    assert by_cause(compute_ledger(steps), date=MAR) == {}


# Transitions


def test_conversion_with_two_lines():
    accounts = [
        saas_account(on=JAN, state="trial"),
        saas_account(on=FEB, state="active"),
        saas_account(on=MAR, state="churned"),
    ]
    lines = [saas_line(line="l1", on=JAN, seats=1), saas_line(line="l2", on=JAN, seats=5)]
    ledger = small_saas_ledger(accounts=accounts, lines=lines)
    conversion = sorted((e.line_id, e.amount, e.movement) for e in ledger.entries if e.cause == "conversion")
    assert conversion == [("l1", 30, Movement.NEW), ("l2", 70, Movement.NEW)]
    assert roll_forward(ledger, account="a1", period=FEB).closing == 100
    assert roll_forward(ledger, account="a1", period=MAR).closing == 0
    assert by_cause(ledger, entity_id="a1", date=MAR) == {"cancel": -100}


def test_undeclared_pair_refused():
    accounts = [acct(on=JAN, state="trial"), acct(on=FEB, state="churned")]
    lines = [simple_line(on=JAN)]
    with pytest.raises(ValueError, match=r"(?s)a1.*2026-02-01.*trial.*churned"):
        _ = simple_ledger(accounts=accounts, lines=lines)


def test_value_less_transition():
    ledger = simple_ledger(accounts=[acct(on=JAN, state="trial")], lines=[simple_line(on=JAN)])
    assert ledger.entries == []
    assert TransitionCount(period=JAN, cause="trial_start", count=1) in ledger.counts.transitions


def test_first_change_is_a_transition_from_initial():
    ledger = simple_ledger(accounts=[acct(on=JAN, state="active")], lines=[simple_line(on=JAN)])
    assert amounts(ledger, entity_id="a1") == [("purchase", 200)]


def test_value_moving_transition_without_movement_labelled_by_sign():
    machine = simple_machine()
    states = [*machine.states, State(name="vip", valued=True)]
    transitions = [*machine.transitions, Transition(name="upgrade", source="active", target="vip")]
    accounts = [acct(on=JAN, state="active"), acct(on=FEB, state="vip")]
    lines = [simple_line(on=JAN), simple_line(on=FEB, seats=12)]
    ledger = simple_ledger(accounts=accounts, lines=lines, states=states, transitions=transitions)
    upgrade = [e for e in ledger.entries if e.cause == "upgrade"]
    assert [(e.amount, e.movement) for e in upgrade] == [(20, Movement.EXPANSION)]


# In-state changes


def test_single_term():
    ledger = simple_ledger(
        accounts=[acct(on=JAN, state="active")], lines=[simple_line(on=JAN), simple_line(on=FEB, seats=12)]
    )
    assert amounts(ledger, date=FEB) == [("seats", 20)]


def test_unordered_two_term_step():
    lines = [simple_line(on=JAN), simple_line(on=FEB, seats=12, rate=1.25)]
    ledger = simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines)
    assert by_cause(ledger, date=FEB) == pytest.approx({"seats": 20, "rate": -44})


def test_same_changes_sequenced():
    lines = [simple_line(on=JAN), simple_line(on=FEB, seq=1, seats=12), simple_line(on=FEB, seq=2, seats=12, rate=1.25)]
    ledger = simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines)
    assert amounts(ledger, date=FEB, seq=1) == [("seats", 20)]
    assert amounts(ledger, date=FEB, seq=2) == [("rate", pytest.approx(-44))]


def test_shapley_over_three_inputs_sums_to_change():
    lines = [simple_line(on=JAN), simple_line(on=FEB, seats=12, rate=1.25, base=150)]
    split = by_cause(simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines), date=FEB)
    assert set(split) == {"seats", "rate", "base"}
    assert sum(split.values()) == pytest.approx((150 + 120) / 1.25 - 200)


def test_tier_versus_price_version():
    ledger = saas_ledger()
    assert amounts(ledger, entity_id="a1", date=date(2026, 2, 15), seq=1) == [("seats", 30)]
    assert amounts(ledger, entity_id="a1", date=date(2026, 2, 15), seq=2) == [("tier", 60)]
    assert amounts(ledger, entity_id="a1", date=APR) == [("price_version", 34)]


def test_two_keys_of_one_table_in_one_step():
    lines = [saas_line(on=JAN), saas_line(on=FEB, product="suite", tier="pro")]
    suite_basic = {"product": "suite", "tier": "basic", "price_version": "v1", "base_fee": "15", "seat_price": "8"}
    tables = {"price": [*price_rows(), suite_basic]}
    ledger = small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines, tables=tables)
    # core basic 30, core pro 55, suite basic 23, suite pro 40
    assert by_cause(ledger, date=FEB) == pytest.approx({"tier": 21, "product": -11})


def test_missing_combination():
    lines = [saas_line(on=JAN), saas_line(on=FEB, tier="pro", price_version="v2")]
    tables = {"price": price_rows(without=("pro", "v1"))}
    ledger = small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines, tables=tables)
    # (pro, v1) valued at the ending row (pro, v2): tier 30 → 68, price_version nothing.
    assert by_cause(ledger, date=FEB) == pytest.approx({"tier": 38})


def test_key_of_a_dated_table_changes():
    feb_15 = date(2026, 2, 15)
    accounts = [saas_account(on=JAN, state="active"), saas_account(on=feb_15, state="active", region="americas")]
    lines = [saas_line(on=JAN, seats=1), saas_line(on=feb_15, seats=2)]
    surcharge = [
        surcharge_row(valid_from=date(2025, 1, 1), factor=1),
        surcharge_row(region="americas", valid_from=date(2025, 1, 1), factor=1),
        surcharge_row(region="americas", valid_from=FEB, factor=1.25),
    ]
    ledger = compute_ledger(surcharge_steps(accounts=accounts, lines=lines, surcharge=surcharge))
    # Seats at the emea row, 30 → 40; region at the new seats, 40 → 40 × 1.25 = 50.
    assert by_cause(ledger, date=feb_15) == pytest.approx({"seats": 10, "region": 10})


def test_lookup_resolves_in_value():
    ledger = small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=[saas_line(on=JAN, tier="pro")])
    assert amounts(ledger, entity_id="a1") == [("purchase", 55)]


def test_unordered_term_and_discount_in_fixture():
    assert by_cause(saas_ledger(), entity_id="a3", date=date(2026, 4, 10)) == pytest.approx(
        {"seats": 20, "discount": -22.5}
    )


def test_line_added_and_stopped():
    ledger = saas_ledger()
    assert amounts(ledger, line_id="a4-l4", cause="line_stopped") == [("line_stopped", -20)]
    assert amounts(ledger, line_id="a4-l4", cause="line_added") == [("line_added", 20)]
    movements = {e.cause: e.movement for e in ledger.entries if e.line_id == "a4-l4"}
    assert movements["line_stopped"] is Movement.CONTRACTION
    assert movements["line_added"] is Movement.EXPANSION


def test_line_added_and_stopped_worth_40_and_25():
    lines = [
        saas_line(line="l1", on=JAN, seats=0.5),
        saas_line(line="l2", on=FEB, seats=2),
        stop(line="l1", on=MAR),
    ]
    ledger = small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    assert amounts(ledger, date=FEB) == [("line_added", 40)]
    assert amounts(ledger, date=MAR) == [("line_stopped", -25)]


def test_licence_upgrade():
    lines = [saas_line(line="l1", on=JAN, seats=3), stop(line="l1", on=MAR), saas_line(line="l2", on=MAR, seats=6)]
    ledger = small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    assert sorted((e.line_id, e.cause, e.amount) for e in ledger.entries if e.date == MAR) == [
        ("l1", "migration", -50),
        ("l2", "migration", 80),
    ]


def test_same_day_stop_and_start_without_migration():
    lines = [saas_line(line="l1", on=JAN, seats=3), stop(line="l1", on=MAR), saas_line(line="l2", on=MAR, seats=6)]
    no_migration = Lines(added=LineChange(name="line_added"), stopped=LineChange(name="line_stopped"))
    machine = saas_machine(lines=no_migration)
    store = small_saas_store(accounts=[saas_account(on=JAN, state="active")], lines=lines, machine=machine)
    ledger = compute_ledger(read(storage=store, machine=machine, as_of=None, through=None))
    assert sorted((e.line_id, e.cause, e.amount) for e in ledger.entries if e.date == MAR) == [
        ("l1", "line_stopped", -50),
        ("l2", "line_added", 80),
    ]


def test_unequal_multi_leg_migration():
    entries = [e for e in saas_ledger().entries if e.entity_id == "a4" and e.date == MAR]
    assert sorted((e.line_id, e.cause, e.amount) for e in entries) == [
        ("a4-l1", "migration", -30),
        ("a4-l2", "migration", -40),
        ("a4-l3", "migration", 60),
    ]
    assert sum(e.amount for e in entries) == -10
    assert {e.movement for e in entries} == {Movement.CONTRACTION}


def test_booked_value_in_a_foreign_currency():
    accounts = [saas_account(on=JAN, state="active", currency="USD", region="americas")]
    lines = [saas_line(on=JAN, seats=1) | {"booked_value": 30}, saas_line(on=MAR, seats=2) | {"booked_value": 40}]
    rates = [fx_row(valid_from=date(2025, 1, 1), rate=1.25), fx_row(valid_from=MAR, rate=1.0)]
    ledger = small_saas_ledger(accounts=accounts, lines=lines, tables={"price": price_rows(), "fx_rates": rates})
    assert by_cause(ledger) == {"purchase": 30, "seats": 10}


def test_in_state_residual():
    assert by_cause(saas_ledger(), entity_id="a5", date=date(2026, 2, 10)) == {"seats": 20, "residual": 7}


def test_booked_value_at_conversion():
    assert amounts(saas_ledger(), entity_id="a5", date=date(2026, 1, 15)) == [("purchase", 118)]


def test_suspension_books_every_line_to_the_transition():
    ledger = saas_ledger()
    assert sorted((e.line_id, e.amount) for e in ledger.entries if e.cause == "suspend" and e.entity_id == "a4") == [
        ("a4-l3", -60),
        ("a4-l4", -20),
    ]


def test_unvalued_state_books_nothing():
    lines = [simple_line(on=JAN), simple_line(on=FEB, seats=12)]
    assert simple_ledger(accounts=[acct(on=JAN, state="trial")], lines=lines).entries == []


# Periods and roll-forwards


def test_change_on_first_day():
    ledger = saas_ledger()
    stopped = next(e for e in ledger.entries if e.cause == "line_stopped")
    assert (stopped.date, stopped.period) == (FEB, FEB)
    assert roll_forward(ledger, account="a4", period=JAN).closing == 90
    assert roll_forward(ledger, account="a4", period=FEB).opening == 90


@pytest.mark.parametrize("period_steps", [False, True], ids=["event", "period"])
@pytest.mark.parametrize(
    ("grain", "periods"),
    [
        (Grain.MONTH, [JAN, FEB, MAR, APR, MAY, JUN]),
        (Grain.QUARTER, [JAN, APR]),
        (Grain.YEAR, [JAN]),
    ],
)
def test_every_account_period_closes(grain: Grain, periods: list[date], period_steps: bool):
    ledger = saas_ledger(grain=grain, period_steps=period_steps)
    assert ledger.period_steps is period_steps
    assert ledger.periods == periods
    for account in ACCOUNTS:
        for period in periods:
            roll = roll_forward(ledger, account=account, period=period)
            assert roll.opening + sum(e.amount for e in roll.entries) == pytest.approx(roll.closing)
    total = sum(roll_forward(ledger, account=a, period=periods[-1]).closing for a in ACCOUNTS)
    assert total == pytest.approx(608.5)  # a2 closes at 130 in its own currency


def test_through_a_later_date():
    ledger = saas_ledger(through=date(2026, 9, 15))
    assert ledger.periods == [JAN, FEB, MAR, APR, MAY, JUN, JUL, AUG, SEP]
    assert not [p for p in ledger.period_entries if p.period >= JUL]
    for account in ACCOUNTS:
        june = roll_forward(ledger, account=account, period=JUN).closing
        for period in (JUL, AUG, SEP):
            roll = roll_forward(ledger, account=account, period=period)
            assert (roll.opening, roll.closing) == (june, june)


def test_through_inside_the_last_period():
    assert saas_ledger(through=LAST_STEP).periods == saas_ledger().periods


def test_through_before_the_last_step():
    assert saas_ledger(through=date(2026, 3, 31)) == saas_ledger()


def test_through_before_the_last_step_of_a_period_read():
    assert saas_ledger(through=date(2026, 3, 31), period_steps=True) == saas_ledger(period_steps=True)


def test_quarter_boundaries():
    ledger = saas_ledger(grain=Grain.QUARTER)
    assert roll_forward(ledger, account="a1", period=JAN).closing == 160
    assert roll_forward(ledger, account="a1", period=APR).opening == 160
    assert roll_forward(ledger, account="a1", period=APR).closing == 158
    price_version = next(e for e in ledger.entries if e.cause == "price_version")
    seats_in_march = next(e for e in ledger.entries if e.entity_id == "a3" and e.date == date(2026, 3, 20))
    assert (price_version.period, seats_in_march.period) == (APR, JAN)


def test_year_boundaries():
    ledger = saas_ledger(grain=Grain.YEAR)
    roll = roll_forward(ledger, account="a1", period=JAN)
    assert (roll.opening, roll.closing) == (0, 158)
    assert {e.period for e in ledger.entries} == {JAN}


def test_period_entry_aggregation():
    lines = [
        simple_line(on=JAN),
        simple_line(on=date(2026, 3, 5), seats=12),
        simple_line(on=date(2026, 3, 20), seats=11),
    ]
    ledger = simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines)
    march = [p for p in ledger.period_entries if p.period == MAR]
    assert [(p.entity_id, p.line_id, p.cause, p.amount) for p in march] == [("a1", "main", "seats", 10)]


def test_period_entries_per_line():
    january = [p for p in saas_ledger().period_entries if p.entity_id == "a4" and p.period == JAN]
    assert sorted((p.line_id, p.cause, p.amount) for p in january) == [
        ("a4-l1", "purchase", 30),
        ("a4-l2", "purchase", 40),
        ("a4-l4", "purchase", 20),
    ]


def test_roll_forwards_hold_period_entries():
    roll = roll_forward(saas_ledger(), account="a5", period=FEB)
    assert sorted((e.cause, e.amount) for e in roll.entries) == [("residual", 7), ("seats", 20)]
    assert (roll.opening, roll.closing) == (118, 145)


def test_future_decrease():
    lines = [simple_line(on=JAN), simple_line(on=MAY, seats=8, recorded_at=date(2026, 3, 15))]
    ledger = simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines, as_of=date(2026, 3, 31))
    cut = next(e for e in ledger.entries if e.cause == "seats")
    assert (cut.date, cut.period, cut.amount) == (MAY, MAY, -20)


def test_scheduled_decrease_in_fixture():
    cut = [e for e in saas_ledger(as_of=date(2026, 4, 30)).entries if e.entity_id == "a1" and e.date == JUN]
    assert [(e.cause, e.period, e.amount) for e in cut] == [("seats", JUN, -36)]


# Counts


def test_transitions_counted_once_per_account():
    accounts = [saas_account(on=JAN, state="trial"), saas_account(on=FEB, state="active")]
    lines = [saas_line(line="l1", on=JAN), saas_line(line="l2", on=JAN, seats=5)]
    counts = small_saas_ledger(accounts=accounts, lines=lines).counts
    assert TransitionCount(period=FEB, cause="conversion", count=1) in counts.transitions
    assert TransitionCount(period=JAN, cause="trial_start", count=1) in counts.transitions


def test_line_changes_counted_per_line():
    counts = saas_ledger().counts
    assert TransitionCount(period=MAR, cause="migration", count=3) in counts.transitions
    assert TransitionCount(period=FEB, cause="line_stopped", count=1) in counts.transitions


def test_stock_at_period_start():
    stocks = saas_ledger().counts.stocks
    assert StateStock(period=FEB, state="active", count=4) in stocks
    assert StateStock(period=FEB, state="trial", count=1) in stocks
    assert StateStock(period=JUN, state="suspended", count=1) in stocks


def test_stock_from_a_change_mid_period():
    accounts = [saas_account(on=JAN_20, state="active"), saas_account(on=date(2026, 5, 5), state="suspended")]
    lines = [saas_line(on=JAN_20), saas_line(on=date(2026, 6, 10), seats=2)]
    stocks = small_saas_ledger(accounts=accounts, lines=lines).counts.stocks
    assert [(s.period, s.state) for s in stocks] == [(p, "active") for p in (FEB, MAR, APR, MAY)] + [(JUN, "suspended")]


def test_state_change_on_the_first_day():
    accounts = [saas_account(on=date(2026, 1, 10), state="trial"), saas_account(on=FEB, state="active")]
    ledger = small_saas_ledger(accounts=accounts, lines=[saas_line(on=date(2026, 1, 10))])
    february = account_period(ledger, period=FEB)
    assert (february.opening_state, february.closing_state) == ("trial", "active")
    assert StateStock(period=FEB, state="trial", count=1) in ledger.counts.stocks


def test_several_changes_on_the_day_before():
    jan_31 = date(2026, 1, 31)
    accounts = [
        saas_account(on=date(2026, 1, 5), state="trial"),
        saas_account(on=jan_31, state="active"),
        saas_account(on=jan_31, seq=1, state="suspended"),
    ]
    lines = [saas_line(on=date(2026, 1, 5)), saas_line(on=date(2026, 2, 10), seats=2)]
    ledger = small_saas_ledger(accounts=accounts, lines=lines)
    assert account_period(ledger, period=FEB).opening_state == "suspended"
    assert StateStock(period=FEB, state="suspended", count=1) in ledger.counts.stocks


def test_conversion_cohort():
    accounts: list[dict[str, object]] = []
    lines: list[dict[str, object]] = []
    for account, trial, converted in [
        ("a1", date(2026, 1, 5), date(2026, 1, 20)),
        ("a2", date(2026, 1, 10), date(2026, 1, 25)),
        ("a3", date(2026, 1, 15), date(2026, 2, 10)),
    ]:
        accounts += [
            acct(account=account, on=trial, state="trial"),
            acct(account=account, on=converted, state="active"),
        ]
        lines.append(simple_line(account=account, on=trial))
    counts = simple_ledger(accounts=accounts, lines=lines).counts
    assert CohortSize(state="trial", entry_period=JAN, size=3) in counts.cohorts
    conversions = sorted(
        (c.entry_period, c.period, c.count) for c in counts.cohort_transitions if c.transition == "conversion"
    )
    assert conversions == [(JAN, JAN, 2), (JAN, FEB, 1)]


def cohort_counts(ledger: Ledger, transition: str) -> list[tuple[date | None, date, int]]:
    """(entry period, period, count) of an entry-cohort transition."""
    return [(c.entry_period, c.period, c.count) for c in ledger.counts.cohort_transitions if c.transition == transition]


def test_anchored_cohort():
    accounts, lines = trial_rows()
    ledger = anchored_ledger(accounts=accounts, lines=lines)
    assert ledger.counts.cohorts == [CohortSize(state="trial", entry_period=JAN, size=3)]
    assert cohort_counts(ledger, "late_conversion") == [(JAN, APR, 1)]
    assert cohort_counts(ledger, "trial_expiry") == [(JAN, FEB, 2)]


def test_count_without_an_anchor_entry():
    accounts, lines = unanchored_rows()
    ledger = anchored_ledger(accounts=accounts, lines=lines, machine=anchored_machine(direct=True))
    assert (ledger.counts.cohorts, cohort_counts(ledger, "late_conversion")) == ([], [(None, APR, 1)])


def test_counts_with_and_without_an_anchor_entry():
    entered, entered_lines = trial_rows()
    without, other_lines = unanchored_rows()
    ledger = anchored_ledger(
        accounts=[*entered, *without], lines=[*entered_lines, *other_lines], machine=anchored_machine(direct=True)
    )
    assert sorted(cohort_counts(ledger, "late_conversion"), key=str) == [(None, APR, 1), (JAN, APR, 1)]


def test_no_cohorts_for_period_stock_transitions():
    cohort = {c.transition for c in saas_ledger().counts.cohort_transitions}
    assert cohort == {"conversion", "trial_expiry", "late_conversion"}


def test_non_finite_value_names_account_line_and_date():
    accounts, lines = [acct(on=JAN, state="active")], [simple_line(on=JAN, rate=0)]
    with pytest.raises(ValueError, match=r"(?s)a1.*main.*2026-01-01"):
        _ = simple_ledger(accounts=accounts, lines=lines)


def test_no_lines_machine_refuses_line_change():
    accounts, lines = [acct(on=JAN, state="active")], [simple_line(on=JAN), stop(on=MAR)]
    with pytest.raises(ValueError, match="main"):
        _ = simple_ledger(accounts=accounts, lines=lines)


def test_cause_list():
    ledger = saas_ledger()
    assert ledger.causes == ledger.machine.causes
    causes = {c.name: c for c in ledger.causes}
    assert (causes["cancel"].kind, causes["cancel"].movement) == (CauseKind.TRANSITION, Movement.CHURN)
    assert (causes["conversion"].movement, causes["trial_start"].movement) == (Movement.NEW, None)
    assert (causes["seats"].kind, causes["seats"].movement) == (CauseKind.TERM, None)
    assert all(c.movement is None for c in ledger.causes if c.kind is not CauseKind.TRANSITION)
    assert ledger.grouping is None


def test_no_currency_cause():
    names = {c.name for c in saas_ledger().causes}
    assert not names & {"fx_changes", "currency"}


# Path steps


def path_ledger(*, accounts: list[Row], lines: list[Row], machine: StateMachine) -> Ledger:
    """Simple-machine rows read with transition paths accepted under the machine's states and transitions."""
    return simple_ledger(
        accounts=accounts, lines=lines, transition_paths=True, states=machine.states, transitions=machine.transitions
    )


def path_entries(ledger: Ledger, *, period: date) -> list[tuple[str, float, Movement | None]]:
    """(cause, amount, movement) of a period's entries, in ledger order."""
    return [(e.cause, e.amount, e.movement) for e in ledger.entries if e.period == period]


def test_one_value_moving_transition():
    accounts = [saas_account(on=JAN, state="lead"), saas_account(on=FEB, state="active")]
    lines = [saas_line(line="l1", on=JAN, seats=1), saas_line(line="l2", on=JAN, seats=5)]
    funnel = funnel_transitions(saas_machine())
    ledger = small_saas_ledger(accounts=accounts, lines=lines, transition_paths=True, transitions=funnel)
    assert sorted((e.line_id, e.cause, e.amount, e.movement, e.date, e.period) for e in ledger.entries) == [
        ("l1", "conversion", 30, Movement.NEW, FEB, FEB),
        ("l2", "conversion", 70, Movement.NEW, FEB, FEB),
    ]


def test_declared_pair_wins():
    accounts = [saas_account(on=JAN, state="lead"), saas_account(on=FEB, state="active")]
    lines = [saas_line(line="l1", on=JAN, seats=1), saas_line(line="l2", on=JAN, seats=5)]
    ledger = small_saas_ledger(accounts=accounts, lines=lines, transition_paths=True)
    assert amounts(ledger) == [("purchase", 30), ("purchase", 70)]
    assert ledger.entries == small_saas_ledger(accounts=accounts, lines=lines).entries


def test_declared_pairs_book_as_without_paths():
    paths, plain = saas_ledger(transition_paths=True), saas_ledger()
    assert (paths.entries, paths.roll_forwards, paths.account_periods, paths.counts) == (
        plain.entries,
        plain.roll_forwards,
        plain.account_periods,
        plain.counts,
    )


def trial_to_churned() -> Ledger:
    """A fixture account in trial in January and churned in February, its line worth 50 throughout."""
    accounts = [saas_account(on=JAN, state="trial"), saas_account(on=FEB, state="churned")]
    lines = [saas_line(on=JAN, seats=3), saas_line(on=FEB, seats=3)]
    return small_saas_ledger(accounts=accounts, lines=lines, transition_paths=True)


def test_through_a_valued_state_between_unvalued_ones():
    assert trial_to_churned().entries == []


def test_leave_and_re_enter():
    feb_10 = date(2026, 2, 10)
    accounts = [acct(on=JAN, state="monthly"), acct(on=feb_10, seq=1, state="annual")]
    lines = [priced_line(on=JAN, value=100), priced_line(on=feb_10, seq=1, value=300)]
    ledger = path_ledger(accounts=accounts, lines=lines, machine=two_valued_machine())
    assert path_entries(ledger, period=FEB) == [
        ("cancel", -100, Movement.CHURN),
        ("win_back", 300, Movement.REACTIVATION),
    ]
    assert {(e.date, e.seq, e.period) for e in ledger.entries if e.period == FEB} == {(feb_10, 1, FEB)}


def test_run_through_an_intermediate_valued_state():
    accounts = [acct(on=JAN, state="monthly"), acct(on=FEB, state="enterprise")]
    lines = [priced_line(on=JAN, value=100), priced_line(on=FEB, value=300)]
    ledger = path_ledger(accounts=accounts, lines=lines, machine=valued_run_machine())
    assert path_entries(ledger, period=FEB) == [("to_enterprise", 200, Movement.EXPANSION)]


def test_leaving_through_an_intermediate_valued_state():
    accounts = [acct(on=JAN, state="monthly"), acct(on=FEB, state="churned")]
    ledger = path_ledger(accounts=accounts, lines=[priced_line(on=JAN, value=100)], machine=valued_run_machine())
    assert path_entries(ledger, period=FEB) == [("cancel", -100, Movement.CHURN)]


def test_booked_value_on_a_path_step():
    accounts = [saas_account(on=JAN, state="lead"), saas_account(on=FEB, state="active")]
    lines = [saas_line(on=JAN, seats=8) | {"booked_value": 105}]
    funnel = funnel_transitions(saas_machine())
    ledger = small_saas_ledger(accounts=accounts, lines=lines, transition_paths=True, transitions=funnel)
    assert amounts(ledger) == [("conversion", 105)]


def test_no_path_refused():
    accounts = [
        saas_account(on=JAN, state="active"),
        saas_account(on=FEB, state="churned"),
        saas_account(on=MAR, state="trial"),
    ]
    steps = small_saas_steps(accounts=accounts, lines=[saas_line(on=JAN)], transition_paths=True)
    with pytest.raises(ValueError, match=mentions("a1", "2026-03-01", "churned", "trial")):
        _ = compute_ledger(steps)


def test_tied_paths():
    accounts = [acct(on=JAN, state="lead"), acct(on=FEB, state="active")]
    ledger = path_ledger(accounts=accounts, lines=[priced_line(on=JAN, value=200)], machine=tied_machine())
    assert path_entries(ledger, period=FEB) == [("conversion", 200, Movement.NEW)]
    assert booked_transitions(ledger) == [("a1", FEB, "conversion", FEB), ("a1", FEB, "trial_start", None)]


def lead_to_annual(*, period_steps: bool) -> Ledger:
    """An account in lead from January with a line worth 200, in `annual` by March under `valued_run_machine`: on
    Mar 5 to `monthly` and Mar 20 to `annual` read at period grain, else in one event step on Mar 1."""
    accounts = [acct(on=JAN, state="lead")]
    if period_steps:
        accounts += [acct(on=date(2026, 3, 5), state="monthly"), acct(on=date(2026, 3, 20), state="annual")]
    else:
        accounts.append(acct(on=MAR, state="annual"))
    machine = valued_run_machine()
    return simple_ledger(
        accounts=accounts,
        lines=[priced_line(on=JAN, value=200)],
        transition_paths=True,
        period_steps=period_steps,
        states=machine.states,
        transitions=machine.transitions,
    )


@pytest.mark.parametrize("period_steps", [True, False], ids=["within-one-period", "one-event-step"])
def test_entry_then_a_move(period_steps: bool):
    ledger = lead_to_annual(period_steps=period_steps)
    assert path_entries(ledger, period=MAR) == [("purchase", 200, Movement.NEW)]
    assert [b[1:3] for b in booked_transitions(ledger)] == [(MAR, "purchase"), (MAR, "to_annual")]


# Path step counts


def test_conversion_counted_at_age_0():
    accounts = [acct(on=date(2026, 1, 5), state="lead"), acct(on=JAN_20, state="active")]
    ledger = simple_ledger(
        accounts=accounts,
        lines=[simple_line(on=date(2026, 1, 5))],
        transition_paths=True,
        transitions=funnel_transitions(simple_machine()),
    )
    counts = ledger.counts
    assert TransitionCount(period=JAN, cause="trial_start", count=1) in counts.transitions
    assert TransitionCount(period=JAN, cause="conversion", count=1) in counts.transitions
    assert CohortSize(state="trial", entry_period=JAN, size=1) in counts.cohorts
    assert counts.cohort_transitions == [
        CohortTransitionCount(transition="conversion", entry_period=JAN, period=JAN, count=1)
    ]
    assert amounts(ledger) == [("conversion", 200)]


def test_nothing_booked_both_counted():
    counts = trial_to_churned().counts
    assert TransitionCount(period=FEB, cause="conversion", count=1) in counts.transitions
    assert TransitionCount(period=FEB, cause="cancel", count=1) in counts.transitions
    assert counts.cohort_transitions == [
        CohortTransitionCount(transition="conversion", entry_period=JAN, period=FEB, count=1)
    ]


def test_suspended_to_churned():
    accounts = [
        saas_account(on=JAN, state="active"),
        saas_account(on=FEB, state="suspended"),
        saas_account(on=MAR, state="churned"),
    ]
    ledger = small_saas_ledger(accounts=accounts, lines=[saas_line(on=JAN)], transition_paths=True)
    assert by_cause(ledger, date=MAR) == {}
    march = {c.cause: c.count for c in ledger.counts.transitions if c.period == MAR}
    assert march == {"unsuspend": 1, "cancel": 1}


def test_reactivation_after_a_path_through_a_valued_state():
    accounts = [
        saas_account(on=date(2026, 1, 5), state="lead"),
        saas_account(on=JAN_20, state="churned"),
        saas_account(on=date(2026, 3, 10), state="active"),
    ]
    ledger = small_saas_ledger(accounts=accounts, lines=[saas_line(on=date(2026, 1, 5))], transition_paths=True)
    assert by_cause(ledger, period=JAN) == {}
    assert [account_period(ledger, period=p).valued_before for p in (JAN, FEB, MAR)] == [False, True, True]
    march = [e for e in movement_entries(ledger=ledger, rule=MovementRule.ACCOUNT_NET) if e.period == MAR]
    assert [(e.cause, e.amount, e.movement) for e in march] == [("win_back", 30, Movement.REACTIVATION)]


def test_anchored_transition_on_a_path():
    accounts = history("a1", (date(2026, 1, 5), "lead"), (JAN_20, "active"))
    ledger = anchored_ledger(
        accounts=accounts, lines=[simple_line(on=date(2026, 1, 5))], machine=anchored_funnel_machine()
    )
    counted = {c.cause: c.count for c in ledger.counts.transitions if c.period == JAN}
    assert counted == {"trial_start": 1, "trial_expiry": 1, "late_conversion": 1}
    assert ledger.counts.cohorts == [CohortSize(state="trial", entry_period=JAN, size=1)]
    assert cohort_counts(ledger, "late_conversion") == [(JAN, JAN, 1)]
    assert amounts(ledger) == [("late_conversion", 200)]
