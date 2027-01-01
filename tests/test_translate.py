from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

import pytest
from builders import (
    APR,
    FEB,
    JAN,
    JUN,
    MAR,
    MAY,
    Row,
    acct,
    amounts,
    by_cause,
    eur_rates,
    fx_row,
    group,
    grouped,
    mentions,
    path_translated,
    roll_forward,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_translated,
    small_saas_store,
    small_saas_translated,
    stop,
)
from stores import SAAS_STORE, read_csv

from metric_trees import (
    Cause,
    CauseKind,
    Ledger,
    Movement,
    MovementRule,
    Rates,
    Role,
    compute_ledger,
    drivers_tree,
    movement_entries,
    translate_ledger,
)
from metric_trees.source import Runner, read_steps
from metric_trees.source.queries import Query

FX = "fx_changes"
OLD = date(2025, 1, 1)
MAR_10, MAR_31, APR_30, MAY_31 = date(2026, 3, 10), date(2026, 3, 31), date(2026, 4, 30), date(2026, 5, 31)
MAR_20 = date(2026, 3, 20)


def usd_account(*, on: date = JAN, state: str = "active", account: str = "a1") -> Row:
    return saas_account(account=account, on=on, state=state, currency="USD", region="americas")


def pro_line(*, on: date, seats: float = 4, line: str = "l1") -> Row:
    """A core pro v1 line: 40 + 15 × seats, 100 at 4 seats."""
    return saas_line(line=line, on=on, seats=seats, tier="pro")


def booked(row: Row, *, value: float) -> Row:
    return row | {"booked_value": value}


def usd(*pairs: tuple[date, float]) -> list[Row]:
    """USD rate rows from each date, plus EUR at 1."""
    return [*eur_rates(), *(fx_row(valid_from=start, rate=rate) for start, rate in pairs)]


def read_local(
    *, accounts: list[Row], lines: list[Row], rates: list[Row], as_of: date | None = None
) -> tuple[Path, Ledger]:
    """A store of the rows with these rates, and its local ledger."""
    tables = {"price": read_csv("price.csv"), "fx_rates": rates}
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables)
    return store, compute_ledger(read_steps(storage=store, machine=saas_machine(), as_of=as_of))


def rate_on(*, rates: Iterable[tuple[date, float]], day: date) -> float:
    return max((start, rate) for start, rate in rates if start <= day)[1]


def last_day(ledger: Ledger, period: date) -> date:
    return ledger.machine.grain.shift(period, 1) - timedelta(days=1)


def line_closings(ledger: Ledger) -> dict[tuple[str, str, date], float]:
    """Each line's running sum of its period entries at every period's end."""
    totals: dict[tuple[str, str, date], float] = defaultdict(float)
    for e in ledger.period_entries:
        totals[(e.entity_id, e.line_id, e.period)] += e.amount
    lines = {(a, line) for a, line, _ in totals}
    closings: dict[tuple[str, str, date], float] = {}
    for account, line in lines:
        running = 0.0
        for period in ledger.periods:
            running += totals.get((account, line, period), 0.0)
            closings[(account, line, period)] = running
    return closings


def fx_entries(ledger: Ledger) -> list[tuple[str, str, date, int, float, Movement | None]]:
    return [(e.entity_id, e.line_id, e.date, e.seq, e.amount, e.movement) for e in ledger.entries if e.cause == FX]


def rolls(ledger: Ledger) -> list[tuple[str, date, float, float]]:
    return [(r.entity_id, r.period, r.opening, r.closing) for r in ledger.roll_forwards]


def labels(ledger: Ledger, *, rule: MovementRule, account: str, period: date, cause: str) -> set[Movement | None]:
    return {
        e.movement
        for e in movement_entries(ledger=ledger, rule=rule)
        if (e.entity_id, e.period, e.cause) == (account, period, cause)
    }


def totals(ledger: Ledger) -> Mapping[tuple[str, date], float]:
    sums: dict[tuple[str, date], float] = defaultdict(float)
    for e in ledger.period_entries:
        sums[(e.entity_id, e.period)] += e.amount
    return sums


# Translation input


def test_machine_without_a_currency_refused():
    machine = saas_machine(currency=None)
    store = small_saas_store(
        accounts=[saas_account(on=JAN, state="active")], lines=[saas_line(on=JAN)], machine=machine
    )
    ledger = compute_ledger(read_steps(storage=store, machine=machine))
    with pytest.raises(ValueError, match="currency"):
        _ = translate_ledger(ledger=ledger, storage=store)


def test_grouped_ledger_refused():
    ledger = grouped(saas_ledger(), group("contract", "seats", "discount", role=Role.CONTROLLED))
    with pytest.raises(ValueError, match="grouped"):
        _ = translate_ledger(ledger=ledger, storage=SAAS_STORE)


def test_translated_twice_refused():
    translated = saas_translated()
    with pytest.raises(ValueError, match="translated"):
        _ = translate_ledger(ledger=translated, storage=SAAS_STORE)


def test_currency_changes_over_an_account_life_refused():
    accounts = [saas_account(on=JAN, state="active"), usd_account(on=MAR)]
    store, ledger = read_local(accounts=accounts, lines=[saas_line(on=JAN)], rates=usd((OLD, 1.25)))
    with pytest.raises(ValueError, match=r"(?s)(?=.*a1)(?=.*EUR)(?=.*USD)"):
        _ = translate_ledger(ledger=ledger, storage=store)


def test_null_currency_refused():
    accounts = [saas_account(on=JAN, state="active", currency=None)]
    store, ledger = read_local(accounts=accounts, lines=[saas_line(on=JAN)], rates=usd((OLD, 1.25)))
    with pytest.raises(ValueError, match="a1"):
        _ = translate_ledger(ledger=ledger, storage=store)


def test_one_query(monkeypatch: pytest.MonkeyPatch):
    ledger = saas_ledger()
    returned: list[list[dict[str, object]]] = []
    run = Runner.run

    def counted(self: Runner, query: Query | list[Query]) -> list[dict[str, object]]:
        rows = run(self, query)
        returned.append(rows)
        return rows

    monkeypatch.setattr(Runner, "run", counted)
    _ = translate_ledger(ledger=ledger, storage=SAAS_STORE)
    assert len(returned) == 1
    currencies = {r["account"]: r["currency"] for r in read_csv("accounts.csv")}
    rates = read_csv("fx_rates.csv")
    expected = sorted(
        (account, code, r["valid_from"], float(r["rate"]))
        for account, code in currencies.items()
        for r in rates
        if r["currency"] == code
    )
    got = sorted((r["account"], r["currency"], str(r["valid_from"]), float(str(r["rate"]))) for r in returned[0])
    assert got == expected


def test_currency_as_of_the_ledger_date():
    accounts = [
        saas_account(on=JAN, state="active"),
        acct(
            on=MAY,
            state="active",
            attributes={"currency": "USD", "region": "emea", "payment_period": "monthly"},
            recorded_at=date(2026, 6, 15),
        ),
    ]
    lines = [saas_line(on=JAN), saas_line(on=date(2026, 5, 10), seats=3)]
    read = small_saas_translated(accounts=accounts, lines=lines, rates=usd((OLD, 2.0)), as_of=JUN)
    assert amounts(read.translated) == amounts(read.local)
    assert fx_entries(read.translated) == []


def test_rates_as_of_the_ledger_date():
    lines = [pro_line(on=JAN), pro_line(on=date(2026, 5, 10), seats=6)]
    rates = [*usd((OLD, 1.0)), fx_row(valid_from=MAY, rate=2.0, recorded_at=date(2026, 6, 15))]
    read = small_saas_translated(accounts=[usd_account()], lines=lines, rates=rates, as_of=JUN)
    assert by_cause(read.translated, period=MAY) == {"seats": 30}


# Rate in effect


def test_rate_on_the_day_it_starts():
    day = date(2026, 1, 10)
    lines = [saas_line(on=day), saas_line(on=date(2026, 2, 28), seats=2), saas_line(on=MAR, seats=3)]
    rates = usd((JAN, 1.25), (MAR, 1.0))
    read = small_saas_translated(accounts=[usd_account(on=day)], lines=lines, rates=rates)
    assert amounts(read.translated, cause="seats", date=date(2026, 2, 28)) == [("seats", pytest.approx(8))]
    assert amounts(read.translated, cause="seats", date=MAR) == [("seats", pytest.approx(10))]


def test_no_rate_yet_refused():
    day = date(2026, 1, 10)
    store, ledger = read_local(accounts=[usd_account(on=day)], lines=[saas_line(on=day)], rates=usd((FEB, 1.25)))
    with pytest.raises(ValueError, match=r"(?s)(?=.*a1)(?=.*USD)(?=.*2026-01-10)"):
        _ = translate_ledger(ledger=ledger, storage=store)


def test_currency_with_no_rates_refused():
    accounts = [saas_account(on=MAR_10, state="active", currency="GBP")]
    store, ledger = read_local(accounts=accounts, lines=[saas_line(on=MAR_10)], rates=usd((OLD, 1.25)))
    with pytest.raises(ValueError, match=r"(?s)(?=.*a1)(?=.*GBP)(?=.*2026-03-10)"):
        _ = translate_ledger(ledger=ledger, storage=store)


@pytest.mark.parametrize("rate", [0.0, -1.1])
def test_zero_or_negative_rate_refused(rate: float):
    day = date(2026, 1, 10)
    store, ledger = read_local(accounts=[usd_account(on=day)], lines=[saas_line(on=day)], rates=usd((OLD, rate)))
    with pytest.raises(ValueError, match=r"(?s)(?=.*a1)(?=.*USD)(?=.*2026-01-10)"):
        _ = translate_ledger(ledger=ledger, storage=store)


def test_reporting_currency_account_is_unchanged():
    accounts = [saas_account(on=JAN, state="active"), saas_account(on=MAY, state="suspended")]
    lines = [saas_line(on=JAN, seats=2), saas_line(on=MAR_10, seats=5), saas_line(line="l2", on=APR, seats=1)]
    read = small_saas_translated(accounts=accounts, lines=lines, rates=eur_rates())
    assert read.translated.entries == read.local.entries
    assert read.translated.period_entries == read.local.period_entries
    assert read.translated.roll_forwards == read.local.roll_forwards


# Translated entries


def test_entry_at_its_date_rate():
    lines = [pro_line(on=JAN), pro_line(on=MAR_10, seats=6)]
    read = small_saas_translated(accounts=[usd_account()], lines=lines, rates=usd((OLD, 1.25), (MAR, 1.0)))
    (local,) = [e for e in read.local.entries if (e.date, e.cause) == (MAR_10, "seats")]
    (translated,) = [e for e in read.translated.entries if (e.date, e.cause) == (MAR_10, "seats")]
    assert translated.amount == pytest.approx(30)
    assert translated.model_copy(update={"amount": local.amount}) == local


def test_residual_translated():
    day = date(2026, 2, 10)
    lines = [booked(saas_line(on=JAN, seats=2), value=100), booked(saas_line(on=day, seats=2), value=105)]
    read = small_saas_translated(accounts=[usd_account()], lines=lines, rates=usd((OLD, 1.25)))
    assert [(e.date, e.seq, e.amount) for e in read.translated.entries if e.cause == "residual"] == [
        (day, 0, pytest.approx(4))
    ]


def test_booked_value_under_a_rate_change():
    lines = [booked(saas_line(on=JAN, seats=2), value=100)]
    rates = usd((OLD, 1.25), (date(2026, 3, 15), 1.0))
    read = small_saas_translated(accounts=[usd_account()], lines=lines, rates=rates, through=MAR_31)
    assert by_cause(read.local, period=MAR) == {}
    assert by_cause(read.translated, period=MAR) == {FX: pytest.approx(20)}


# Revaluation per period


def test_rate_falls_at_the_start_of_march():
    lines = [pro_line(on=JAN), pro_line(on=MAR_10, seats=6)]
    read = small_saas_translated(accounts=[usd_account()], lines=lines, rates=usd((OLD, 1.25), (MAR, 1.0)))
    assert by_cause(read.translated, period=MAR) == {"seats": pytest.approx(30), FX: pytest.approx(20)}
    assert fx_entries(read.translated) == [("a1", "l1", MAR_31, 0, pytest.approx(20), Movement.EXPANSION)]
    roll = roll_forward(read.translated, account="a1", period=MAR)
    assert (roll.opening, roll.closing) == (pytest.approx(80), pytest.approx(130))


def test_several_rate_changes_in_one_period():
    rates = usd((OLD, 1.0), (date(2026, 4, 5), 1.25), (date(2026, 4, 20), 2.0))
    read = small_saas_translated(accounts=[usd_account()], lines=[pro_line(on=JAN)], rates=rates, through=APR_30)
    assert fx_entries(read.translated) == [("a1", "l1", APR_30, 0, pytest.approx(-50), Movement.CONTRACTION)]


def test_line_stopped_mid_period():
    lines = [pro_line(on=JAN), stop(line="l1", on=MAR_10)]
    read = small_saas_translated(accounts=[usd_account()], lines=lines, rates=usd((OLD, 1.25), (MAR, 1.0)))
    assert roll_forward(read.translated, account="a1", period=FEB).closing == pytest.approx(80)
    assert by_cause(read.translated, period=MAR) == {"line_stopped": pytest.approx(-100), FX: pytest.approx(20)}
    assert roll_forward(read.translated, account="a1", period=MAR).closing == pytest.approx(0)


RATES_21 = [(OLD, 1.25), (date(2026, 2, 15), 1.0), (date(2026, 4, 10), 2.0), (date(2026, 5, 12), 1.6)]


def test_migration_stop_re_add_and_unvalued_state():
    accounts = [
        usd_account(),
        usd_account(on=date(2026, 5, 5), state="suspended"),
        usd_account(on=date(2026, 5, 20)),
    ]
    lines = [
        saas_line(line="l1", on=JAN),
        stop(line="l1", on=MAR),
        pro_line(line="l4", on=MAR, seats=1),
        saas_line(line="l2", on=JAN, seats=2),
        stop(line="l2", on=FEB),
        saas_line(line="l2", on=APR, seats=2),
        booked(saas_line(line="l3", on=JAN, seats=3), value=55),
        booked(saas_line(line="l3", on=MAR_10, seats=4), value=70),
        booked(saas_line(line="l3", on=date(2026, 5, 10), seats=4), value=75),
        booked(saas_line(line="l3", on=date(2026, 5, 20), seats=5), value=80),
    ]
    rates = usd(*RATES_21)
    read = small_saas_translated(accounts=accounts, lines=lines, rates=rates)
    causes = {e.cause for e in read.local.entries}
    assert {"migration", "line_stopped", "line_added", "suspend", "unsuspend", "residual"} <= causes
    local, translated = line_closings(read.local), line_closings(read.translated)
    assert set(translated) == set(local)
    for (account, line, period), value in local.items():
        rate = rate_on(rates=RATES_21, day=last_day(read.translated, period))
        assert translated[(account, line, period)] == pytest.approx(value / rate), (line, period)
    for before, after in pairwise(read.translated.periods):
        previous = roll_forward(read.translated, account="a1", period=before)
        assert roll_forward(read.translated, account="a1", period=after).opening == pytest.approx(previous.closing)
    for period in read.translated.periods:
        rate = rate_on(rates=RATES_21, day=last_day(read.translated, period))
        lines_total = sum(v for (_, _, p), v in local.items() if p == period)
        assert roll_forward(read.translated, account="a1", period=period).closing == pytest.approx(lines_total / rate)


def test_rate_move_after_through_in_the_last_period():
    jun_20, jun_30 = date(2026, 6, 20), date(2026, 6, 30)
    rates = usd((OLD, 1.0), (jun_20, 1.25))
    read = small_saas_translated(
        accounts=[usd_account()], lines=[pro_line(on=JAN)], rates=rates, through=date(2026, 6, 15)
    )
    assert read.translated.periods[-1] == JUN
    assert fx_entries(read.translated) == [("a1", "l1", jun_30, 0, pytest.approx(-20), Movement.CONTRACTION)]


def test_zero_amount_needs_no_rate():
    accounts = [usd_account(on=date(2026, 1, 5), state="trial"), usd_account(on=date(2026, 2, 10))]
    read = small_saas_translated(accounts=accounts, lines=[pro_line(on=date(2026, 1, 5))], rates=usd((FEB, 1.25)))
    assert by_cause(read.translated) == {"conversion": pytest.approx(80)}


def test_near_zero_revaluation_books_nothing():
    lines = [pro_line(on=JAN), pro_line(on=date(2026, 4, 10), seats=6)]
    read = small_saas_translated(accounts=[usd_account()], lines=lines, rates=usd((OLD, 1.1)))
    assert fx_entries(read.translated) == []
    assert by_cause(read.translated, period=APR) == {"seats": pytest.approx(30 / 1.1)}


def test_line_with_no_entries_in_a_period():
    rates = usd((OLD, 1.0), (date(2026, 4, 15), 1.25))
    read = small_saas_translated(accounts=[usd_account()], lines=[pro_line(on=JAN)], rates=rates, through=APR_30)
    assert by_cause(read.translated, period=APR) == {FX: pytest.approx(-20)}
    march = roll_forward(read.translated, account="a1", period=MAR).closing
    assert roll_forward(read.translated, account="a1", period=APR).closing == pytest.approx(march * 1.0 / 1.25)


# Translated ledger


def test_translated_ledger_records_it():
    local, translated = saas_ledger(), saas_translated()
    assert (local.translated, translated.translated) == (False, True)
    assert (translated.as_of, translated.machine) == (local.as_of, local.machine)
    assert (translated.periods, translated.counts, translated.account_periods) == (
        local.periods,
        local.counts,
        local.account_periods,
    )


@pytest.mark.parametrize("rule", list(MovementRule))
def test_fixture_closes_in_the_reporting_currency(rule: MovementRule):
    ledger = saas_translated()
    labelled: dict[tuple[str, date], float] = defaultdict(float)
    for e in movement_entries(ledger=ledger, rule=rule):
        labelled[(e.entity_id, e.period)] += e.amount
    for r in ledger.roll_forwards:
        assert r.opening + sum(e.amount for e in r.entries) == pytest.approx(r.closing)
        assert labelled[(r.entity_id, r.period)] == pytest.approx(r.closing - r.opening)


def test_fixture_amounts():
    assert fx_entries(saas_translated()) == [
        ("a2", "a2-l1", MAR_31, 0, pytest.approx(20), Movement.EXPANSION),
        ("a2", "a2-l1", MAY_31, 0, pytest.approx(-26), Movement.CONTRACTION),
    ]


def test_fixture_reporting_currency_accounts_unchanged():
    local, translated = saas_ledger(), saas_translated()
    for account in ("a1", "a3", "a4", "a5", "a6"):
        assert amounts(translated, entity_id=account) == amounts(local, entity_id=account)


def test_fixture_usd_entries_at_their_rates():
    assert by_cause(saas_translated(), entity_id="a2") == {
        "conversion": pytest.approx(80),
        "seats": pytest.approx(30),
        FX: pytest.approx(-6),
    }


@pytest.mark.parametrize("co_member", ["seats", "cancel"])
def test_translate_then_group(co_member: str):
    translated = saas_translated()
    ledger = grouped(translated, group("moved", FX, co_member, role=Role.EXOGENOUS))
    assert ledger.translated
    for r in ledger.roll_forwards:
        assert r.opening + sum(e.amount for e in r.entries) == pytest.approx(r.closing)
    assert totals(ledger) == pytest.approx(totals(translated))


def test_group_with_a_transition_labelled_by_sign_under_term():
    ledger = grouped(saas_translated(), group("moved", FX, "cancel", role=Role.EXOGENOUS))
    assert labels(ledger, rule=MovementRule.TERM, account="a6", period=MAY, cause="moved") == {Movement.CONTRACTION}
    assert labels(ledger, rule=MovementRule.TERM, account="a2", period=MAR, cause="moved") == {Movement.EXPANSION}


def test_cause_order():
    local, translated = saas_ledger(), saas_translated()
    fx = Cause(name=FX, role=Role.EXOGENOUS, kind=CauseKind.FX)
    assert translated.causes == [*local.causes[:-1], fx, local.causes[-1]]
    assert local.causes[-1].name == "residual"


# fx_changes through every consumer


def test_drivers_tree_of_the_translated_fixture():
    drivers = drivers_tree(ledger=saas_translated())
    exogenous = next(m for m in drivers.tree.metrics if m.name == "exogenous")
    assert exogenous.decompositions[0].operands == [FX]
    assert drivers.actuals.get(metric=FX, period=MAR) == pytest.approx(20)
    assert drivers.actuals.get(metric="exogenous", period=MAY) == pytest.approx(-26)


@pytest.mark.parametrize(
    ("rule", "march", "may"),
    [
        (MovementRule.EVENT, Movement.EXPANSION, Movement.CONTRACTION),
        (MovementRule.TERM, Movement.EXPANSION, Movement.CONTRACTION),
        (MovementRule.ACCOUNT_NET, Movement.EXPANSION, Movement.CONTRACTION),
    ],
)
def test_fx_changes_under_each_movement_rule(rule: MovementRule, march: Movement, may: Movement):
    ledger = saas_translated()
    assert labels(ledger, rule=rule, account="a2", period=MAR, cause=FX) == {march}
    assert labels(ledger, rule=rule, account="a2", period=MAY, cause=FX) == {may}


# Ties


def test_tied_rates_refused():
    tie = fx_row(valid_from=OLD, rate=1.25)
    store, ledger = read_local(accounts=[usd_account()], lines=[saas_line(on=JAN)], rates=[*eur_rates(), tie, tie])
    with pytest.raises(ValueError, match=r"(?s)(?=.*fx_rates)(?=.*USD)(?=.*2025-01-01)"):
        _ = translate_ledger(ledger=ledger, storage=store)


@pytest.mark.parametrize("rule", list(MovementRule))
def test_ledger_with_path_steps_translated(rule: MovementRule):
    result = path_translated()
    ledger = result.translated
    assert len(ledger.roll_forwards) == len(result.local.roll_forwards)
    labelled: dict[tuple[str, date], float] = defaultdict(float)
    for e in movement_entries(ledger=ledger, rule=rule):
        labelled[(e.entity_id, e.period)] += e.amount
    for r in ledger.roll_forwards:
        assert r.opening + sum(e.amount for e in r.entries) == pytest.approx(r.closing)
        assert labelled[(r.entity_id, r.period)] == pytest.approx(r.closing - r.opening)
    assert by_cause(ledger, entity_id="p1", cause="conversion") == {"conversion": pytest.approx(24)}
    assert by_cause(ledger, entity_id="p4") == by_cause(result.local, entity_id="p4")


# Period-read ledgers at the opening rate


def test_period_entry_at_the_opening_rate():
    lines = [pro_line(on=JAN), pro_line(on=MAR_20, seats=6)]
    rates = usd((OLD, 1.25), (MAR_10, 1.0))
    period = small_saas_translated(accounts=[usd_account()], lines=lines, rates=rates, period_steps=True)
    assert by_cause(period.translated, date=MAR_31) == {"seats": pytest.approx(24), FX: pytest.approx(26)}
    roll = roll_forward(period.translated, account="a1", period=MAR)
    assert (roll.opening, roll.closing) == (pytest.approx(80), pytest.approx(130))
    event = small_saas_translated(accounts=[usd_account()], lines=lines, rates=rates)
    assert by_cause(event.translated, period=MAR) == {"seats": pytest.approx(30), FX: pytest.approx(20)}


def test_rate_move_reaches_no_customer_item():
    local, translated = saas_ledger(period_steps=True), saas_translated(period_steps=True)
    fixture_rates = [
        (date.fromisoformat(r["valid_from"]), r["currency"], float(r["rate"])) for r in read_csv("fx_rates.csv")
    ]
    rates = {code: [(d, rate) for d, c, rate in fixture_rates if c == code] for _, code, _ in fixture_rates}
    currency = {r["account"]: r["currency"] for r in read_csv("accounts.csv")}
    expected = {
        (e.entity_id, e.line_id, e.date, e.cause): e.amount
        / rate_on(rates=rates[currency[e.entity_id]], day=e.period - timedelta(days=1))
        for e in local.entries
    }
    actual = {(e.entity_id, e.line_id, e.date, e.cause): e.amount for e in translated.entries if e.cause != FX}
    assert actual == pytest.approx(expected)


def test_first_rate_starts_inside_the_period():
    jan_10, jan_20 = date(2026, 1, 10), date(2026, 1, 20)
    rates = [*eur_rates(), fx_row(valid_from=jan_10, rate=1.25)]
    read = small_saas_translated(
        accounts=[usd_account(on=jan_20)], lines=[pro_line(on=jan_20)], rates=rates, period_steps=True
    )
    assert by_cause(read.translated, period=JAN) == {"purchase": pytest.approx(80)}


def test_period_before_the_first_rate():
    rates = [*eur_rates(), fx_row(valid_from=FEB, rate=1.25)]
    accounts, lines = [usd_account()], [pro_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("a1", "USD", "2025-12-31")):
        _ = small_saas_translated(accounts=accounts, lines=lines, rates=rates, period_steps=True)


def test_zero_valued_line_of_a_period_ledger():
    accounts = [usd_account(on=date(2026, 1, 5), state="trial"), usd_account(on=date(2026, 2, 10))]
    read = small_saas_translated(
        accounts=accounts, lines=[pro_line(on=date(2026, 1, 5))], rates=usd((FEB, 1.25)), period_steps=True
    )
    assert by_cause(read.translated) == {"conversion": pytest.approx(80)}


def test_event_entry_never_uses_the_first_rate_fallback():
    rates = [*eur_rates(), fx_row(valid_from=date(2026, 1, 20), rate=1.25)]
    day = date(2026, 1, 10)
    accounts, lines = [usd_account(on=day)], [pro_line(on=day)]
    with pytest.raises(ValueError, match=mentions("a1", "USD", "2026-01-10")):
        _ = small_saas_translated(accounts=accounts, lines=lines, rates=rates)


def test_period_read_mark_kept():
    assert saas_translated(period_steps=True).period_steps
    assert not saas_translated().period_steps


# The rate rule of a period's entries, shared with the period facts


def usd_rates(*rates: Row) -> Rates:
    store = small_saas_store(
        accounts=[saas_account(account="u1", on=JAN, state="active", currency="USD")],
        lines=[saas_line(account="u1", on=JAN)],
        tables={"price": read_csv("price.csv"), "fx_rates": [*eur_rates(), *rates]},
    )
    return Rates.read(storage=store, machine=saas_machine(), as_of=None)


def test_rates_period_entry_at_the_opening_rate():
    rates = usd_rates(fx_row(valid_from=date(2025, 1, 1), rate=1.25), fx_row(valid_from=MAR, rate=1.0))
    assert rates.period_entry(100, account="u1", period=MAR) == pytest.approx(80)


def test_rates_period_entry_at_the_first_rate_inside_the_period():
    rates = usd_rates(fx_row(valid_from=date(2026, 1, 10), rate=1.25))
    assert rates.period_entry(20, account="u1", period=JAN) == pytest.approx(16)


def test_period_entry_without_a_rate_refused():
    rates = usd_rates(fx_row(valid_from=FEB, rate=1.25))
    with pytest.raises(ValueError, match=mentions("u1", "USD", JAN)):
        _ = rates.period_entry(20, account="u1", period=JAN)


def test_zero_period_entry_needs_no_rate():
    assert usd_rates(fx_row(valid_from=FEB, rate=1.25)).period_entry(0, account="u1", period=JAN) == 0
