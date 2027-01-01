"""Reading a store at period grain, and the ledgers of period reads against event reads of the same store."""

from datetime import date, timedelta

import pytest
from builders import (
    APR,
    FEB,
    FEB_28,
    JAN,
    JAN_5,
    JAN_20,
    JAN_31,
    MAR,
    MAR_3,
    MAR_5,
    MAR_10,
    MAR_20,
    MAR_25,
    MAR_31,
    OLD,
    Row,
    acct,
    amounts,
    by_cause,
    lever_account,
    lever_line,
    lever_machine,
    lever_reads,
    lever_store,
    line_steps,
    list_price,
    mentions,
    read,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_steps,
    simple_line,
    simple_steps,
    small_saas_ledger,
    small_saas_steps,
    small_saas_store,
    stop,
    surcharge_machine,
    surcharge_row,
    trial_to_churned_snapshots,
)
from stores import SAAS_STORE, Place, read_csv

from metric_trees import Grain, Ledger, StateMachine, StepLog, compute_ledger
from metric_trees.source import read_steps

DAY = timedelta(days=1)
APR_30 = date(2026, 4, 30)


def period_end(day: date, grain: Grain = Grain.MONTH) -> date:
    return grain.shift(grain.start(day), 1) - DAY


def surcharge_steps(
    *, accounts: list[Row], lines: list[Row], surcharge: list[Row], machine: StateMachine | None = None
) -> StepLog:
    """The rows read at period grain under the surcharge machine, with the fixture's price table."""
    machine = machine or surcharge_machine()
    tables: dict[str, list[Row]] = {"price": [dict(r) for r in read_csv("price.csv")], "surcharge": surcharge}
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    return read(storage=store, machine=machine, as_of=None, through=None, period_steps=True)


def lever_period_steps(*, lines: list[Row], prices: list[Row]) -> StepLog:
    store = lever_store(accounts=[lever_account(on=JAN)], lines=lines, prices=prices)
    return read(storage=store, machine=lever_machine(), as_of=None, through=None, period_steps=True)


def march_rows(steps: StepLog) -> dict[tuple[str, bool], float]:
    """(tier, starting) → seat price of the `list_price` rows returned for March's step."""
    return {(c.keys["tier"], c.starting): c.columns["seat_price"] for c in steps.combinations if c.date == MAR_31}


# Period read


def test_fixture_at_period_grain():
    event, period = saas_steps(), saas_steps(period_steps=True)
    assert period.period_steps
    assert all((s.date, s.seq) == (period_end(s.date), 0) for s in period.steps)
    keys = [(s.account, s.line, s.date) for s in period.steps]
    assert len(keys) == len(set(keys))
    assert {(s.account, s.line, period_end(s.date)) for s in event.steps} <= set(keys)
    for s in period.steps:
        last = [e for e in event.steps if (e.account, e.line) == (s.account, s.line) and e.date <= s.date][-1]
        assert (s.stopped, s.terms, s.attributes, s.booked_value, s.lookups) == (
            last.stopped,
            last.terms,
            last.attributes,
            last.booked_value,
            last.lookups,
        )


def test_fixture_account_changes_at_period_grain():
    event, period = saas_steps(), saas_steps(period_steps=True)
    months = {(r.account, period_end(r.date)) for r in event.accounts}
    assert len(period.accounts) == len(months)
    for r in period.accounts:
        rows = [a for a in event.accounts if (a.account, period_end(a.date)) == (r.account, r.date)]
        assert (r.date, r.seq, r.state, r.states, r.attributes) == (
            period_end(r.date),
            0,
            rows[-1].state,
            [a.state for a in rows],
            rows[-1].attributes,
        )


def test_fixture_combinations_at_period_grain():
    rows = [c for c in saas_steps(period_steps=True).combinations if c.line == "a1-l1"]
    assert {(c.date, tuple(c.keys.values()), c.starting) for c in rows} == {
        (FEB_28, ("core", "basic", "v1"), False),
        (FEB_28, ("core", "pro", "v1"), False),
        (APR_30, ("core", "pro", "v1"), False),
        (APR_30, ("core", "pro", "v2"), False),
    }


def test_step_only_where_something_changed():
    lines = [simple_line(on=JAN), simple_line(on=APR, seats=12)]
    steps = simple_steps(accounts=[acct(on=JAN, state="active")], lines=lines, period_steps=True)
    assert line_steps(steps, line="main") == [(JAN_31, 0, False), (APR_30, 0, False)]


def test_step_from_a_table_row():
    accounts = [
        saas_account(on=JAN, state="active"),
        saas_account(account="a2", on=JAN, state="active", region="americas"),
    ]
    lines = [saas_line(on=JAN), saas_line(account="a2", on=JAN), saas_line(account="a2", line="l2", on=JAN)]
    surcharge = [
        surcharge_row(valid_from=OLD, factor=1),
        surcharge_row(region="americas", valid_from=OLD, factor=1),
        surcharge_row(region="americas", valid_from=MAR_10, factor=1.5),
    ]
    steps = surcharge_steps(accounts=accounts, lines=lines, surcharge=surcharge)
    march = [(s.account, s.line, s.lookups["surcharge"]["factor"]) for s in steps.steps if s.date == MAR_31]
    assert march == [("a2", "l1", 1.5), ("a2", "l2", 1.5)]


def test_keyless_dated_table_at_period_grain():
    machine = surcharge_machine()
    keyless = [t.model_copy(update={"keys": []}) if t.name == "surcharge" else t for t in machine.tables]
    surcharge: list[Row] = [
        {"valid_from": OLD, "factor": 1, "recorded_at": None},
        {"valid_from": MAR_10, "factor": 1.5, "recorded_at": None},
    ]
    steps = surcharge_steps(
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN)],
        surcharge=surcharge,
        machine=machine.model_copy(update={"tables": keyless}),
    )
    rows = {c.starting: c.columns["factor"] for c in steps.combinations if c.table == "surcharge" and c.date == MAR_31}
    assert rows == {True: 1, False: 1.5}


def test_states_inside_the_period():
    accounts = [saas_account(on=JAN_5, state="trial"), saas_account(on=JAN_20, state="active")]
    steps = small_saas_steps(accounts=accounts, lines=[saas_line(on=JAN_5)], period_steps=True)
    assert [(r.date, r.state, r.states) for r in steps.accounts] == [(JAN_31, "active", ["trial", "active"])]


def test_starting_and_ending_rows():
    prices = [list_price(price=10), list_price(tier="pro", price=20, valid_from=JAN)]
    prices.append(list_price(tier="pro", price=25, valid_from=MAR_10))
    lines = [lever_line(on=JAN, seats=1), lever_line(on=MAR_20, seats=1, tier="pro")]
    assert march_rows(lever_period_steps(lines=lines, prices=prices)) == {
        ("basic", True): 10,
        ("basic", False): 10,
        ("pro", True): 20,
        ("pro", False): 25,
    }


def test_first_row_inside_the_period():
    prices = [list_price(price=10), list_price(tier="pro", price=20, valid_from=MAR_10)]
    prices.append(list_price(tier="pro", price=25, valid_from=MAR_25))
    lines = [lever_line(on=JAN, seats=1), lever_line(on=MAR_20, seats=1, tier="pro")]
    rows = march_rows(lever_period_steps(lines=lines, prices=prices))
    assert (rows[("pro", True)], rows[("pro", False)]) == (20, 25)


def test_row_recorded_after_the_as_of_date():
    lines = [
        simple_line(on=JAN, seats=10),
        simple_line(on=MAR_5, seats=11),
        simple_line(on=MAR_20, seats=12, recorded_at=date(2026, 4, 15)),
    ]
    steps = simple_steps(accounts=[acct(on=JAN, state="active")], lines=lines, as_of=APR, period_steps=True)
    assert [s.terms["seats"] for s in steps.steps if s.date == MAR_31] == [11]


def test_option_off_reads_as_without_it():
    plain = saas_steps()
    assert not plain.period_steps
    assert read_steps(storage=SAAS_STORE, machine=saas_machine(), period_steps=False) == plain


def test_period_read_round_trips():
    steps = saas_steps(period_steps=True)
    assert StepLog.model_validate_json(steps.model_dump_json()) == steps


def test_unresolved_lookup_at_period_grain():
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN, product="enterprise")]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "price", "enterprise")):
        _ = small_saas_steps(accounts=accounts, lines=lines, period_steps=True)


def test_ties_at_period_grain():
    surcharge = [
        surcharge_row(valid_from=OLD, factor=1.25),
        surcharge_row(valid_from=MAR, factor=1.1, recorded_at=APR),
        surcharge_row(valid_from=MAR, factor=1.2, recorded_at=APR),
    ]
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("surcharge", "2026-03-01")):
        _ = surcharge_steps(accounts=accounts, lines=lines, surcharge=surcharge)


# Ledgers of period reads


def test_fixture_entries_dated_at_period_end():
    ledger = saas_ledger(period_steps=True)
    assert ledger.period_steps
    assert all(e.date == period_end(e.date) for e in ledger.entries)


def lever(*lines: Row, prices: list[Row] | None = None) -> tuple[Ledger, Ledger]:
    """The event and period ledgers of one active account's lines, at a basic seat price of 10 unless given."""
    return lever_reads(accounts=[lever_account(on=JAN)], lines=lines, prices=prices or [list_price(price=10)])


def test_several_changes_of_one_input_read():
    _, period = lever(lever_line(on=JAN, seats=5), lever_line(on=MAR_3, seats=7), lever_line(on=MAR_20, seats=6))
    assert [(e.cause, e.amount, e.date) for e in period.entries if e.period == MAR] == [("seats", 10, MAR_31)]


def test_change_undone_within_the_period_read():
    event, period = lever(lever_line(on=JAN, seats=5), lever_line(on=MAR_3, seats=7), lever_line(on=MAR_20, seats=5))
    assert amounts(event, period=MAR) == [("seats", -20), ("seats", 20)]
    assert by_cause(period, period=MAR) == {}


def test_lever_valued_after_the_customers_move_read():
    prices = [list_price(price=10), list_price(price=12, valid_from=MAR_3)]
    event, period = lever(lever_line(on=JAN, seats=5), lever_line(on=MAR_20, seats=8), prices=prices)
    assert by_cause(period, date=MAR_31) == pytest.approx({"seats": 30, "list_price": 16})
    assert amounts(event, date=MAR_3) == [("list_price", pytest.approx(10))]
    assert amounts(event, date=MAR_20) == [("seats", pytest.approx(36))]


def test_only_a_table_row_changes_read():
    prices = [list_price(price=10), list_price(price=12, valid_from=MAR_10)]
    _, period = lever(lever_line(on=JAN, seats=5), prices=prices)
    assert by_cause(period, date=MAR_31) == pytest.approx({"list_price": 10})


TIER_MOVE = (lever_line(on=JAN, seats=1), lever_line(on=MAR_20, seats=1, tier="pro"))


def test_table_and_its_key_change_read():
    prices = [
        list_price(price=10),
        list_price(tier="pro", price=20),
        list_price(tier="pro", price=25, valid_from=MAR_10),
    ]
    _, period = lever(*TIER_MOVE, prices=prices)
    assert by_cause(period, period=MAR) == pytest.approx({"tier": 10, "list_price": 5})


def test_option_launched_inside_the_period():
    prices = [
        list_price(price=10),
        list_price(tier="pro", price=20, valid_from=MAR_10),
        list_price(tier="pro", price=25, valid_from=MAR_25),
    ]
    _, period = lever(*TIER_MOVE, prices=prices)
    assert by_cause(period, period=MAR) == pytest.approx({"tier": 10, "list_price": 5})


def test_key_term_and_table_together_read():
    prices = [
        list_price(price=10),
        list_price(tier="pro", price=20),
        list_price(price=11, valid_from=MAR_10),
        list_price(tier="pro", price=22, valid_from=MAR_10),
    ]
    lines = (lever_line(on=JAN, seats=5), lever_line(on=MAR_20, seats=8, discount=0.5, tier="pro"))
    _, period = lever(*lines, prices=prices)
    assert by_cause(period, period=MAR) == pytest.approx({"tier": 50, "seats": 60, "discount": -84, "list_price": 12})


def test_absent_dated_mix():
    prices = [list_price(price=10), list_price(tier="pro", price_version="v2", price=20)]
    event, period = lever(
        lever_line(on=JAN, seats=1), lever_line(on=MAR_20, seats=1, tier="pro", price_version="v2"), prices=prices
    )
    # (pro, v1) has no row in either read and is valued at the line's ending row, (pro, v2).
    assert by_cause(event, date=MAR_20) == pytest.approx({"tier": 10})
    assert by_cause(period, date=MAR_31) == pytest.approx({"tier": 10})


def test_migration_on_different_days_read():
    event, period = lever(
        lever_line(on=JAN, seats=5), stop(on=MAR_5, line="l1"), lever_line(line="l2", on=MAR_20, seats=8)
    )

    def march(ledger: Ledger) -> list[tuple[str, str, float, date]]:
        return sorted((e.line_id, e.cause, e.amount, e.date) for e in ledger.entries if e.period == MAR)

    assert march(period) == [("l1", "migration", -50, MAR_31), ("l2", "migration", 80, MAR_31)]
    assert march(event) == [("l1", "line_stopped", -50, MAR_5), ("l2", "line_added", 80, MAR_20)]


def test_line_added_and_stopped_within_a_period_read():
    _, period = lever(lever_line(on=JAN, seats=5), lever_line(line="l2", on=MAR_5, seats=3), stop(line="l2", on=MAR_20))
    assert [e for e in period.entries if e.line_id == "l2"] == []


def test_trial_and_conversion_in_one_month_read():
    accounts = [saas_account(on=JAN_5, state="trial"), saas_account(on=JAN_20, state="active")]
    ledger = small_saas_ledger(accounts=accounts, lines=[saas_line(on=JAN_5, seats=3)], period_steps=True)
    assert [(e.cause, e.amount, e.date) for e in ledger.entries] == [("conversion", 50, JAN_31)]


def test_churn_and_win_back_in_one_month_read():
    accounts = [
        saas_account(on=JAN, state="active"),
        saas_account(on=MAR_5, state="churned"),
        saas_account(on=MAR_20, state="active"),
    ]
    lines = [saas_line(on=JAN, seats=5), saas_line(on=MAR_20, seats=8)]
    ledger = small_saas_ledger(accounts=accounts, lines=lines, period_steps=True)
    assert amounts(ledger, period=MAR) == [("seats", 30)]
    assert [c for c in ledger.counts.transitions if c.period == MAR] == []


def test_one_state_per_period_read(place: Place):
    trial_to_churned_snapshots(place)
    steps = read_steps(storage=place.store, machine=saas_machine(), period_steps=True)
    assert [(r.date, r.states) for r in steps.accounts] == [(JAN_31, ["trial"]), (FEB_28, ["churned"])]
    ledger = compute_ledger(steps)
    assert ledger.entries == []
    counts = {(c.period, c.cause): c.count for c in ledger.counts.transitions}
    assert (counts[(FEB, "conversion")], counts[(FEB, "cancel")]) == (1, 1)
