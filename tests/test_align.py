"""Aligning the ledger of an event read with the ledger of a period read of one source."""

from datetime import date

import pytest
from builders import (
    APR,
    FEB,
    JAN,
    MAR,
    MAR_3,
    MAR_5,
    MAR_20,
    MAY,
    Row,
    lever_account,
    lever_line,
    lever_reads,
    list_price,
    mentions,
    saas_grouping,
    saas_ledger,
    saas_translated,
)

from metric_trees import Grain, Ledger, align_ledgers, group_causes

MAR_3_PRICES = [list_price(price=10), list_price(price=12, valid_from=MAR_3)]
MERGED = [lever_line(on=JAN, seats=5), lever_line(on=MAR_20, seats=8)]


def differences(*, event: Ledger, period: Ledger, tolerance: float = 1e-6) -> list[tuple[date, str, float]]:
    alignment = align_ledgers(event=event, period=period, tolerance=tolerance)
    return [(d.period, d.cause, d.amount) for d in alignment.differences]


def lever(*lines: Row, accounts: list[Row] | None = None, prices: list[Row] | None = None) -> tuple[Ledger, Ledger]:
    return lever_reads(
        accounts=accounts or [lever_account(on=JAN)], lines=lines, prices=prices or [list_price(price=10)]
    )


def test_one_change_per_period():
    accounts = [
        lever_account(on=date(2026, 1, 5)),
        lever_account(account="a2", on=date(2026, 1, 10), state="trial"),
        lever_account(account="a2", on=date(2026, 2, 15)),
    ]
    lines = [
        lever_line(on=date(2026, 1, 5), seats=5),
        lever_line(on=date(2026, 3, 12), seats=7),
        lever_line(on=date(2026, 4, 8), seats=7, tier="pro"),
        lever_line(account="a2", on=date(2026, 1, 10), seats=3),
    ]
    prices = [
        list_price(price=10),
        list_price(tier="pro", price=20),
        list_price(price=12, valid_from=date(2026, 5, 10)),
    ]
    event, period = lever(*lines, accounts=accounts, prices=prices)
    assert differences(event=event, period=period) == []


def test_fixture_aligns():
    local = differences(event=saas_ledger(), period=saas_ledger(period_steps=True))
    assert local == [
        (FEB, "seats", pytest.approx(15)),
        (FEB, "tier", pytest.approx(-15)),
        (MAR, "conversion", pytest.approx(20)),
        (MAR, "seats", pytest.approx(-20)),
        (MAY, "suspend", pytest.approx(80)),
        (MAY, "unsuspend", pytest.approx(-80)),
    ]
    translated = differences(event=saas_translated(), period=saas_translated(period_steps=True))
    assert translated == [
        (FEB, "seats", pytest.approx(15)),
        (FEB, "tier", pytest.approx(-15)),
        (MAR, "conversion", pytest.approx(20)),
        (MAR, "seats", pytest.approx(-26)),
        (MAR, "fx_changes", pytest.approx(6)),
        (MAY, "suspend", pytest.approx(80)),
        (MAY, "unsuspend", pytest.approx(-80)),
    ]


def test_grouped_pair_aligns():
    grouping = saas_grouping()
    event = group_causes(ledger=saas_translated(), grouping=grouping)
    period = group_causes(ledger=saas_translated(period_steps=True), grouping=grouping)
    assert (MAY, "lost", pytest.approx(80)) in differences(event=event, period=period)


def test_merged_changes():
    event, period = lever(*MERGED, prices=MAR_3_PRICES)
    assert differences(event=event, period=period) == [
        (MAR, "seats", pytest.approx(-6)),
        (MAR, "list_price", pytest.approx(6)),
    ]


def test_differences_within_the_tolerance_left_out():
    event, period = lever(*MERGED, prices=MAR_3_PRICES)
    assert differences(event=event, period=period, tolerance=10) == []


def test_netting_within_a_period():
    accounts = [
        lever_account(on=JAN),
        lever_account(on=MAR_5, state="churned"),
        lever_account(on=MAR_20),
    ]
    event, period = lever(lever_line(on=JAN, seats=10), accounts=accounts)
    assert differences(event=event, period=period) == [
        (MAR, "cancel", pytest.approx(100)),
        (MAR, "win_back", pytest.approx(-100)),
    ]


def test_different_sources():
    event, _ = lever(*MERGED)
    _, period = lever(lever_line(on=JAN, seats=5), lever_line(on=MAR_20, seats=9))
    with pytest.raises(ValueError, match=mentions("a1", "2026-03-01", "80", "90")):
        _ = align_ledgers(event=event, period=period)


def test_refusal_shows_figures_that_differ():
    event, _ = lever(lever_line(on=JAN, seats=10), prices=[list_price(price=100000.05)])
    _, period = lever(lever_line(on=JAN, seats=10), prices=[list_price(price=100000)])
    with pytest.raises(ValueError, match=mentions("1000000.5", "1000000.0")):
        _ = align_ledgers(event=event, period=period)


def test_account_in_one_ledger_only():
    event, _ = lever(*MERGED)
    _, period = lever(
        *MERGED,
        lever_line(account="a2", on=JAN, seats=1),
        accounts=[lever_account(on=JAN), lever_account(account="a2", on=JAN)],
    )
    with pytest.raises(ValueError, match=mentions("a2", "2026-01-01", "only one")):
        _ = align_ledgers(event=event, period=period)


def test_two_event_ledgers():
    event, _ = lever(*MERGED)
    with pytest.raises(ValueError, match=mentions("event", "period")):
        _ = align_ledgers(event=event, period=event)


def test_two_period_ledgers():
    _, period = lever(*MERGED)
    with pytest.raises(ValueError, match=mentions("event", "period")):
        _ = align_ledgers(event=period, period=period)


def test_one_translated():
    event, period = saas_ledger(), saas_translated(period_steps=True)
    with pytest.raises(ValueError, match="translated"):
        _ = align_ledgers(event=event, period=period)


def test_one_grouped():
    event = saas_ledger()
    period = group_causes(ledger=saas_ledger(period_steps=True), grouping=saas_grouping())
    with pytest.raises(ValueError, match="group"):
        _ = align_ledgers(event=event, period=period)


def test_different_as_of_dates():
    event, period = saas_ledger(as_of=APR), saas_ledger(period_steps=True)
    with pytest.raises(ValueError, match=r"(?i)as.of"):
        _ = align_ledgers(event=event, period=period)


def test_different_machines():
    event, period = saas_ledger(), saas_ledger(period_steps=True, grain=Grain.QUARTER)
    with pytest.raises(ValueError, match=r"(?i)machine"):
        _ = align_ledgers(event=event, period=period)


def test_different_periods():
    event, period = saas_ledger(through=date(2026, 9, 15)), saas_ledger(period_steps=True)
    with pytest.raises(ValueError, match=r"(?i)periods"):
        _ = align_ledgers(event=event, period=period)
