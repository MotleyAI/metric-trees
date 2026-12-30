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
    by_cause,
    roll_forward,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_tables,
    simple_line,
    simple_machine,
    small_saas_log,
)

from metric_trees import (
    AccountInterval,
    CauseKind,
    CohortSize,
    EventLog,
    Grain,
    Ledger,
    LineChange,
    LineInterval,
    Lines,
    LookupRow,
    Movement,
    State,
    StateStock,
    Transition,
    TransitionCount,
    compute_ledger,
)

ACCOUNTS = ["a1", "a2", "a3", "a4", "a5", "a6"]


def simple_ledger(
    *,
    accounts: list[AccountInterval],
    lines: list[LineInterval],
    as_of: date | None = None,
    **machine_updates: object,
) -> Ledger:
    return compute_ledger(
        EventLog(machine=simple_machine(**machine_updates), accounts=accounts, lines=lines, as_of=as_of)
    )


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


def test_fx_before_same_day_changes():
    entries = [e for e in saas_ledger().entries if e.entity_id == "a2" and e.date == MAR]
    assert sorted((e.cause, e.seq, e.amount) for e in entries) == [("fx", 0, 20), ("seats", 0, 30)]


def test_same_day_table_changes_form_one_step_before_entity_steps():
    tables = [t.model_copy(update={"dated": True}) if t.name == "price" else t for t in saas_machine().tables]
    keys = {"product": "core", "tier": "basic", "price_version": "v1"}
    lookups = [
        LookupRow(table="price", keys=keys, columns={"base_fee": 20, "seat_price": 10}, valid_from=date(2025, 1, 1)),
        LookupRow(table="price", keys=keys, columns={"base_fee": 30, "seat_price": 10}, valid_from=MAR),
        LookupRow(table="fx", keys={"currency": "EUR"}, columns={"rate": 1}, valid_from=date(2025, 1, 1)),
        LookupRow(table="fx", keys={"currency": "EUR"}, columns={"rate": 2}, valid_from=MAR),
    ]
    log = EventLog(
        machine=saas_machine(tables=tables),
        accounts=[saas_account(start=JAN, state="active")],
        lines=[saas_line(start=JAN, end=MAR, seats=1), saas_line(start=MAR, seats=2)],
        lookups=lookups,
    )
    # 30 → 20 from the tables, split by Shapley; then seats at the new prices, 20 → 25.
    assert by_cause(compute_ledger(log), date=MAR) == pytest.approx({"price": 7.5, "fx": -17.5, "seats": 5})


def test_conversion_with_two_lines():
    accounts = [
        saas_account(start=JAN, end=FEB, state="trial"),
        saas_account(start=FEB, end=MAR, state="active"),
        saas_account(start=MAR, state="churned"),
    ]
    lines = [saas_line(line="l1", start=JAN, seats=1), saas_line(line="l2", start=JAN, seats=5)]
    ledger = compute_ledger(small_saas_log(accounts=accounts, lines=lines))
    conversion = sorted((e.line_id, e.amount, e.movement) for e in ledger.entries if e.cause == "conversion")
    assert conversion == [("l1", 30, Movement.NEW), ("l2", 70, Movement.NEW)]
    assert roll_forward(ledger, account="a1", period=FEB).closing == 100
    assert roll_forward(ledger, account="a1", period=MAR).closing == 0
    assert by_cause(ledger, entity_id="a1", date=MAR) == {"cancel": -100}


def test_undeclared_pair_refused():
    accounts = [acct(start=JAN, end=FEB, state="trial"), acct(start=FEB, state="churned")]
    lines = [simple_line(start=JAN)]
    with pytest.raises(ValueError, match=r"(?s)a1.*2026-02-01.*trial.*churned"):
        _ = simple_ledger(accounts=accounts, lines=lines)


def test_value_less_transition():
    ledger = simple_ledger(accounts=[acct(start=JAN, state="trial")], lines=[simple_line(start=JAN)])
    assert ledger.entries == []
    assert TransitionCount(period=JAN, cause="trial_start", count=1) in ledger.counts.transitions


def test_first_interval_is_a_transition_from_initial():
    ledger = simple_ledger(accounts=[acct(start=JAN, state="active")], lines=[simple_line(start=JAN)])
    assert amounts(ledger, entity_id="a1") == [("purchase", 200)]


def test_value_moving_transition_without_movement_labelled_by_sign():
    machine = simple_machine()
    states = [*machine.states, State(name="vip", valued=True)]
    transitions = [*machine.transitions, Transition(name="upgrade", source="active", target="vip")]
    accounts = [acct(start=JAN, end=FEB, state="active"), acct(start=FEB, state="vip")]
    lines = [simple_line(start=JAN, end=FEB), simple_line(start=FEB, seats=12)]
    ledger = simple_ledger(accounts=accounts, lines=lines, states=states, transitions=transitions)
    upgrade = [e for e in ledger.entries if e.cause == "upgrade"]
    assert [(e.amount, e.movement) for e in upgrade] == [(20, Movement.EXPANSION)]


def test_single_term():
    lines = [simple_line(start=JAN, end=FEB), simple_line(start=FEB, seats=12)]
    ledger = simple_ledger(accounts=[acct(start=JAN, state="active")], lines=lines)
    assert amounts(ledger, date=FEB) == [("seats", 20)]


def test_unordered_two_term_step():
    lines = [simple_line(start=JAN, end=FEB), simple_line(start=FEB, seats=12, rate=1.25)]
    ledger = simple_ledger(accounts=[acct(start=JAN, state="active")], lines=lines)
    assert by_cause(ledger, date=FEB) == pytest.approx({"seats": 18, "rate": -42})


def test_same_changes_sequenced():
    lines = [
        simple_line(start=JAN, end=FEB),
        simple_line(start=FEB, end=FEB, seq=1, seats=12),
        simple_line(start=FEB, seq=2, seats=12, rate=1.25),
    ]
    ledger = simple_ledger(accounts=[acct(start=JAN, state="active")], lines=lines)
    assert amounts(ledger, date=FEB, seq=1) == [("seats", 20)]
    assert amounts(ledger, date=FEB, seq=2) == [("rate", pytest.approx(-44))]


def test_shapley_over_three_inputs_sums_to_change():
    lines = [simple_line(start=JAN, end=FEB), simple_line(start=FEB, seats=12, rate=1.25, base=150)]
    ledger = simple_ledger(accounts=[acct(start=JAN, state="active")], lines=lines)
    split = by_cause(ledger, date=FEB)
    assert set(split) == {"seats", "rate", "base"}
    assert sum(split.values()) == pytest.approx((150 + 120) / 1.25 - 200)


def test_tier_versus_price_version():
    ledger = saas_ledger()
    assert amounts(ledger, entity_id="a1", date=date(2026, 2, 15), seq=1) == [("seats", 30)]
    assert amounts(ledger, entity_id="a1", date=date(2026, 2, 15), seq=2) == [("tier", 60)]
    assert amounts(ledger, entity_id="a1", date=APR) == [("price_version", 34)]


def test_lookup_resolves_in_value():
    lines = [saas_line(start=JAN, tier="pro")]
    ledger = compute_ledger(small_saas_log(accounts=[saas_account(start=JAN, state="active")], lines=lines))
    assert amounts(ledger, entity_id="a1") == [("purchase", 55)]


def test_unordered_term_and_discount_in_fixture():
    assert by_cause(saas_ledger(), entity_id="a3", date=date(2026, 4, 10)) == pytest.approx(
        {"seats": 17.5, "discount": -20}
    )


def test_line_added_and_stopped():
    ledger = saas_ledger()
    assert amounts(ledger, line_id="a4-l4", cause="line_stopped") == [("line_stopped", -20)]
    assert amounts(ledger, line_id="a4-l4", cause="line_added") == [("line_added", 20)]
    movements = {e.cause: e.movement for e in ledger.entries if e.line_id == "a4-l4"}
    assert movements["line_stopped"] is Movement.CONTRACTION
    assert movements["line_added"] is Movement.EXPANSION


def test_licence_upgrade():
    lines = [saas_line(line="l1", start=JAN, end=MAR, seats=3), saas_line(line="l2", start=MAR, seats=6)]
    ledger = compute_ledger(small_saas_log(accounts=[saas_account(start=JAN, state="active")], lines=lines))
    assert sorted((e.line_id, e.cause, e.amount) for e in ledger.entries if e.date == MAR) == [
        ("l1", "migration", -50),
        ("l2", "migration", 80),
    ]


def test_same_day_stop_and_start_without_migration():
    lines = [saas_line(line="l1", start=JAN, end=MAR, seats=3), saas_line(line="l2", start=MAR, seats=6)]
    no_migration = Lines(added=LineChange(name="line_added"), stopped=LineChange(name="line_stopped"))
    log = EventLog(
        machine=saas_machine(lines=no_migration),
        accounts=[saas_account(start=JAN, state="active")],
        lines=lines,
        lookups=saas_tables(),
    )
    assert sorted((e.line_id, e.cause, e.amount) for e in compute_ledger(log).entries if e.date == MAR) == [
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
    accounts = [acct(start=JAN, state="trial")]
    lines = [simple_line(start=JAN, end=FEB), simple_line(start=FEB, seats=12)]
    assert simple_ledger(accounts=accounts, lines=lines).entries == []


def test_change_on_first_day():
    ledger = saas_ledger()
    stop = next(e for e in ledger.entries if e.cause == "line_stopped")
    assert (stop.date, stop.period) == (FEB, FEB)
    assert roll_forward(ledger, account="a4", period=JAN).closing == 90
    assert roll_forward(ledger, account="a4", period=FEB).opening == 90


@pytest.mark.parametrize(
    ("grain", "periods"),
    [
        (Grain.MONTH, [JAN, FEB, MAR, APR, MAY, JUN]),
        (Grain.QUARTER, [JAN, APR]),
        (Grain.YEAR, [JAN]),
    ],
)
def test_every_account_period_closes(grain: Grain, periods: list[date]):
    ledger = saas_ledger(grain=grain)
    assert ledger.periods == periods
    for account in ACCOUNTS:
        for period in periods:
            roll = roll_forward(ledger, account=account, period=period)
            assert roll.opening + sum(e.amount for e in roll.entries) == pytest.approx(roll.closing)
    total = sum(roll_forward(ledger, account=a, period=periods[-1]).closing for a in ACCOUNTS)
    assert total == pytest.approx(582.5)


def test_quarter_boundaries():
    ledger = saas_ledger(grain=Grain.QUARTER)
    q2 = APR
    assert roll_forward(ledger, account="a1", period=JAN).closing == 160
    assert roll_forward(ledger, account="a1", period=q2).opening == 160
    assert roll_forward(ledger, account="a1", period=q2).closing == 158
    price_version = next(e for e in ledger.entries if e.cause == "price_version")
    seats_in_march = next(e for e in ledger.entries if e.entity_id == "a3" and e.date == date(2026, 3, 20))
    assert (price_version.period, seats_in_march.period) == (q2, JAN)


def test_year_boundaries():
    ledger = saas_ledger(grain=Grain.YEAR)
    roll = roll_forward(ledger, account="a1", period=JAN)
    assert (roll.opening, roll.closing) == (0, 158)
    assert {e.period for e in ledger.entries} == {JAN}


def test_period_entry_aggregation():
    lines = [
        simple_line(start=JAN, end=date(2026, 3, 5)),
        simple_line(start=date(2026, 3, 5), end=date(2026, 3, 20), seats=12),
        simple_line(start=date(2026, 3, 20), seats=11),
    ]
    ledger = simple_ledger(accounts=[acct(start=JAN, state="active")], lines=lines)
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
    lines = [
        simple_line(start=JAN, end=MAY),
        simple_line(start=MAY, seats=8, recorded_at=date(2026, 3, 15)),
    ]
    ledger = simple_ledger(accounts=[acct(start=JAN, state="active")], lines=lines, as_of=date(2026, 3, 31))
    cut = next(e for e in ledger.entries if e.cause == "seats")
    assert (cut.date, cut.period, cut.amount) == (MAY, MAY, -20)


def test_scheduled_decrease_in_fixture():
    cut = [e for e in saas_ledger(as_of=date(2026, 4, 30)).entries if e.entity_id == "a1" and e.date == JUN]
    assert [(e.cause, e.period, e.amount) for e in cut] == [("seats", JUN, -36)]


def test_transitions_counted_once_per_account():
    accounts = [saas_account(start=JAN, end=FEB, state="trial"), saas_account(start=FEB, state="active")]
    lines = [saas_line(line="l1", start=JAN), saas_line(line="l2", start=JAN, seats=5)]
    counts = compute_ledger(small_saas_log(accounts=accounts, lines=lines)).counts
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


def test_conversion_cohort():
    accounts: list[AccountInterval] = []
    lines: list[LineInterval] = []
    for account, trial, converted in [
        ("a1", date(2026, 1, 5), date(2026, 1, 20)),
        ("a2", date(2026, 1, 10), date(2026, 1, 25)),
        ("a3", date(2026, 1, 15), date(2026, 2, 10)),
    ]:
        accounts += [
            acct(account=account, start=trial, end=converted, state="trial"),
            acct(account=account, start=converted, state="active"),
        ]
        lines.append(simple_line(account=account, start=trial))
    counts = simple_ledger(accounts=accounts, lines=lines).counts
    assert CohortSize(state="trial", entry_period=JAN, size=3) in counts.cohorts
    conversions = sorted(
        (c.entry_period, c.period, c.count) for c in counts.cohort_transitions if c.transition == "conversion"
    )
    assert conversions == [(JAN, JAN, 2), (JAN, FEB, 1)]


def test_no_cohorts_for_period_stock_transitions():
    counts = saas_ledger().counts
    assert {c.transition for c in counts.cohort_transitions} == {"conversion"}


def test_non_finite_value_names_account_line_and_date():
    accounts, lines = [acct(start=JAN, state="active")], [simple_line(start=JAN, rate=0)]
    with pytest.raises(ValueError, match=r"(?s)a1.*main.*2026-01-01"):
        _ = simple_ledger(accounts=accounts, lines=lines)


def test_no_lines_machine_refuses_line_change():
    accounts, lines = [acct(start=JAN, state="active")], [simple_line(start=JAN, end=MAR)]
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
