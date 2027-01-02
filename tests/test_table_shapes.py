"""Lookups and key-mix rows read for every shape of lookup table, at event and period grain."""

from datetime import date

import pytest
from builders import (
    APR,
    FEB_10,
    FEB_28,
    JAN,
    JAN_31,
    KEYLESS_ROWS,
    LATER_PRICE,
    MAR,
    MAR_5,
    MAR_10,
    MAR_20,
    MAR_31,
    MAY,
    OLD,
    SHAPE_KEYS,
    Row,
    acct,
    keyless_machine,
    lever_account,
    lever_line,
    lever_machine,
    lever_store,
    line_steps,
    list_price,
    mentions,
    read,
    rows_store,
    shape_steps,
    simple_line,
    simple_steps,
    stop,
)

from metric_trees import Grain, StepLog
from metric_trees.source import read_steps

APR_30, MAY_31 = date(2026, 4, 30), date(2026, 5, 31)

# (emea, basic), (apac, basic), (apac, pro): the keys held after the steps of JAN, MAR_5 and MAR_20.
HELD = {"line": (1, 1, 2), "account": (100, 200, 200), "mixed": (101, 201, 202), "keyless": (5, 5, 5)}

# Key values → price, of the rows at the mixes of a step's before and after keys.
EVENT_MIXES: dict[str, dict[date, dict[tuple[str, ...], float]]] = {
    "line": {MAR_20: {("basic",): 1, ("pro",): 2}},
    "account": {MAR_5: {("emea",): 100, ("apac",): 200}},
    "mixed": {
        MAR_5: {("emea", "basic"): 101, ("apac", "basic"): 201},
        MAR_20: {("apac", "basic"): 201, ("apac", "pro"): 202},
    },
    "keyless": {},
}
PERIOD_MIXES: dict[str, dict[tuple[str, ...], float]] = {
    "line": {("basic",): 1, ("pro",): 2},
    "account": {("emea",): 100, ("apac",): 200},
    "mixed": {("emea", "basic"): 101, ("emea", "pro"): 102, ("apac", "basic"): 201, ("apac", "pro"): 202},
    "keyless": {(): 5},
}
Mix = tuple[date, tuple[str, ...], float, bool]


def prices(steps: StepLog) -> list[tuple[date, int, float]]:
    return [(s.date, s.seq, s.lookups["list_price"]["seat_price"]) for s in steps.steps]


def mixes(steps: StepLog) -> list[Mix]:
    rows = [(c.date, tuple(c.keys.values()), c.columns["seat_price"], c.starting) for c in steps.combinations]
    return sorted(rows)


def later(day: date, *, dated: bool) -> float:
    """What a dated table's rows cost more from MAR_10."""
    return LATER_PRICE if dated and day >= MAR_10 else 0


@pytest.mark.parametrize("dated", [False, True], ids=["undated", "dated"])
@pytest.mark.parametrize("keys", SHAPE_KEYS)
def test_table_shape_at_event_grain(keys: str, dated: bool):
    steps = shape_steps(keys=keys, dated=dated, period_steps=False)
    first, moved, upgraded = HELD[keys]
    expected = [(JAN, 0, first), (MAR_5, 0, moved), (MAR_20, 0, upgraded + later(MAR_20, dated=dated))]
    if dated:
        expected.insert(2, (MAR_10, -1, moved + LATER_PRICE))
    assert prices(steps) == expected
    assert mixes(steps) == sorted(
        (day, values, price + later(day, dated=dated), False)
        for day, rows in EVENT_MIXES[keys].items()
        for values, price in rows.items()
    )


@pytest.mark.parametrize("dated", [False, True], ids=["undated", "dated"])
@pytest.mark.parametrize("keys", SHAPE_KEYS)
def test_table_shape_at_period_grain(keys: str, dated: bool):
    steps = shape_steps(keys=keys, dated=dated, period_steps=True)
    first, _, upgraded = HELD[keys]
    assert prices(steps) == [(JAN_31, 0, first), (MAR_31, 0, upgraded + later(MAR_31, dated=dated))]
    rows = PERIOD_MIXES[keys]
    if dated:
        expected = [(MAR_31, values, price + LATER_PRICE, False) for values, price in rows.items()]
        expected += [(MAR_31, values, price, True) for values, price in rows.items()]
    else:
        expected = [(MAR_31, values, price, False) for values, price in rows.items() if values]
    assert mixes(steps) == sorted(expected)


# Period grain


def lever_period(
    *, lines: list[Row], prices: list[Row], accounts: list[Row] | None = None, grain: Grain = Grain.MONTH
) -> StepLog:
    machine = lever_machine(grain=grain)
    store = rows_store(
        machine=machine, accounts=accounts or [lever_account(on=OLD)], lines=lines, tables={"list_price": prices}
    )
    return read(storage=store, machine=machine, as_of=None, through=None, period_steps=True)


def test_several_rows_on_one_date_at_period_grain():
    accounts = [
        acct(on=JAN, state="active", attributes={"region": "emea"}),
        acct(on=MAR_5, seq=0, state="active", attributes={"region": "apac"}),
        acct(on=MAR_5, seq=1, state="active", attributes={"region": "latam"}),
    ]
    lines = [simple_line(on=JAN, seats=10), *(simple_line(on=MAR_5, seq=i, seats=11 + i) for i in range(3))]
    steps = simple_steps(accounts=accounts, lines=lines, period_steps=True)
    assert [(s.date, s.terms["seats"], s.attributes["region"]) for s in steps.steps] == [
        (JAN_31, 10, "emea"),
        (MAR_31, 13, "latam"),
    ]
    assert [(a.date, a.attributes["region"]) for a in steps.accounts] == [(JAN_31, "emea"), (MAR_31, "latam")]


def test_quarter_grain():
    jun_30, sep_30 = date(2026, 6, 30), date(2026, 9, 30)
    prices = [
        list_price(price=10),
        list_price(price=12, valid_from=FEB_10),
        list_price(price=14, valid_from=jun_30),
        list_price(price=16, valid_from=date(2026, 7, 1)),
    ]
    lines = [lever_line(on=JAN, seats=1), lever_line(on=MAY, seats=2)]
    steps = lever_period(lines=lines, prices=prices, grain=Grain.QUARTER)
    assert prices_and_seats(steps) == [(MAR_31, 1, 12), (jun_30, 2, 14), (sep_30, 2, 16)]
    assert mixes(steps) == [
        (jun_30, ("core", "basic", "v1"), 12, True),
        (jun_30, ("core", "basic", "v1"), 14, False),
        (sep_30, ("core", "basic", "v1"), 14, True),
        (sep_30, ("core", "basic", "v1"), 16, False),
    ]


def test_year_grain():
    ends = [date(y, 12, 31) for y in (2025, 2026, 2027)]
    prices = [
        list_price(price=10),
        list_price(price=12, valid_from=ends[0]),
        list_price(price=16, valid_from=date(2027, 1, 1)),
    ]
    lines = [lever_line(on=date(2025, 3, 1), seats=1), lever_line(on=MAY, seats=2)]
    steps = lever_period(lines=lines, prices=prices, grain=Grain.YEAR)
    assert prices_and_seats(steps) == [(ends[0], 1, 12), (ends[1], 2, 12), (ends[2], 2, 16)]
    assert mixes(steps) == [
        (ends[1], ("core", "basic", "v1"), 12, False),
        (ends[1], ("core", "basic", "v1"), 12, True),
        (ends[2], ("core", "basic", "v1"), 12, True),
        (ends[2], ("core", "basic", "v1"), 16, False),
    ]


def prices_and_seats(steps: StepLog) -> list[tuple[date, float | None, float]]:
    return [(s.date, s.terms["seats"], s.lookups["list_price"]["seat_price"]) for s in steps.steps]


@pytest.mark.parametrize("year", [2026, 2028], ids=["feb_28", "feb_29"])
def test_period_ending_in_february(year: int):
    last = date(year, 3, 1) - (MAR - FEB_28)
    march = date(year, 3, 1)
    prices = [list_price(price=10), list_price(price=12, valid_from=last), list_price(price=14, valid_from=march)]
    lines = [lever_line(on=date(year, 2, 10), seats=1), lever_line(on=last, seats=2)]
    steps = lever_period(lines=lines, prices=prices)
    assert prices_and_seats(steps) == [(last, 2, 12), (date(year, 3, 31), 2, 14)]


def test_row_ending_on_a_period_start():
    prices = [list_price(price=10), list_price(price=12, valid_from=MAR)]
    lines = [lever_line(on=JAN, seats=1), lever_line(on=FEB_10, seats=2)]
    steps = lever_period(lines=lines, prices=prices)
    assert prices_and_seats(steps) == [(JAN_31, 1, 10), (FEB_28, 2, 10), (MAR_31, 2, 12)]
    assert [m for m in mixes(steps) if m[0] == MAR_31] == [
        (MAR_31, ("core", "basic", "v1"), 10, True),
        (MAR_31, ("core", "basic", "v1"), 12, False),
    ]


def test_stop_then_reactivation_in_a_later_period():
    accounts = [lever_account(on=JAN), lever_account(on=APR, region="apac")]
    lines = [lever_line(on=JAN, seats=5), stop(on=MAR_5, line="l1"), lever_line(on=MAY, seats=3, tier="pro")]
    prices = [list_price(price=10), list_price(tier="pro", price=20)]
    steps = lever_period(lines=lines, prices=prices, accounts=accounts)
    assert line_steps(steps, line="l1") == [(JAN_31, 0, False), (MAR_31, 0, True), (MAY_31, 0, False)]
    back = steps.steps[-1]
    assert (back.terms["seats"], back.attributes["region"], back.lookups) == (
        3,
        "apac",
        {"list_price": {"seat_price": 20}},
    )


def test_stop_then_reactivation_within_a_period():
    lines = [lever_line(on=JAN, seats=5), stop(on=MAR_5, line="l1"), lever_line(on=MAR_20, seats=3)]
    steps = lever_period(lines=lines, prices=[list_price(price=10)], accounts=[lever_account(on=JAN)])
    assert line_steps(steps, line="l1") == [(JAN_31, 0, False), (MAR_31, 0, False)]
    assert steps.steps[-1].terms["seats"] == 3


def test_stop_later_account_change_and_reactivation():
    apr_10 = date(2026, 4, 10)
    accounts = [lever_account(on=JAN), lever_account(on=MAR_20, state="churned"), lever_account(on=apr_10)]
    lines = [lever_line(on=JAN, seats=5), stop(on=MAR_5, line="l1"), lever_line(on=apr_10, seats=3)]
    store = lever_store(accounts=accounts, lines=lines, prices=[list_price(price=10)])
    event = read(storage=store, machine=lever_machine(), as_of=None, through=None)
    assert [(s.date, s.stopped, s.state) for s in event.steps] == [
        (JAN, False, "active"),
        (MAR_5, True, "active"),
        (apr_10, False, "active"),
    ]
    period = lever_period(lines=lines, prices=[list_price(price=10)], accounts=accounts)
    assert [(s.date, s.stopped, s.state) for s in period.steps] == [
        (JAN_31, False, "active"),
        (MAR_31, True, "churned"),
        (APR_30, False, "active"),
    ]
    assert period.steps[-1].terms["seats"] == 3


@pytest.mark.parametrize("period_steps", [False, True], ids=["event", "period"])
def test_line_and_account_rows_sharing_a_point(period_steps: bool):
    accounts = [lever_account(on=JAN), lever_account(on=MAR_5, region="apac")]
    lines = [lever_line(on=JAN, seats=5), lever_line(on=MAR_5, seats=6)]
    store = lever_store(accounts=accounts, lines=lines, prices=[list_price(price=10)])
    steps = read(storage=store, machine=lever_machine(), as_of=None, through=None, period_steps=period_steps)
    last = MAR_31 if period_steps else MAR_5
    assert [(s.date, s.terms["seats"], s.attributes["region"]) for s in steps.steps] == [
        (JAN_31 if period_steps else JAN, 5, "emea"),
        (last, 6, "apac"),
    ]


def test_dated_row_in_effect_at_period_end():
    jan_20 = date(2026, 1, 20)
    prices = [list_price(price=10), list_price(price=12, valid_from=jan_20)]
    steps = lever_period(lines=[lever_line(on=JAN, seats=1)], prices=prices)
    assert prices_and_seats(steps) == [(JAN_31, 1, 12)]


@pytest.mark.parametrize("period_steps", [False, True], ids=["event", "period"])
def test_stopped_row_with_an_unresolved_lookup(period_steps: bool):
    lines = [lever_line(on=JAN, seats=5), stop(on=MAR_5, line="l1")]
    store = lever_store(accounts=[lever_account(on=JAN)], lines=lines, prices=[list_price(price=10)])
    steps = read(storage=store, machine=lever_machine(), as_of=None, through=None, period_steps=period_steps)
    stopped = steps.steps[-1]
    assert (stopped.date, stopped.stopped, stopped.lookups) == (MAR_31 if period_steps else MAR_5, True, {})


# Ties


@pytest.mark.parametrize("period_steps", [False, True], ids=["event", "period"])
def test_keyless_undated_table_with_two_rows(period_steps: bool):
    rows, machine = KEYLESS_ROWS, keyless_machine()
    tables = {"list_price": [*rows["list_price"], {"base": 120, "seat_price": 12}], "rate_index": rows["rate_index"]}
    store = rows_store(machine=machine, accounts=rows["account_changes"], lines=rows["line_changes"], tables=tables)
    with pytest.raises(ValueError, match=mentions("2", "list_price")):
        _ = read_steps(storage=store, machine=machine, period_steps=period_steps)
