from collections import defaultdict
from datetime import date

import pytest
from builders import APR, JUN, MAR, MAY, saas_ledger

from metric_trees import Movement, MovementRule, movement_entries

LEDGER = saas_ledger()


def labelled(*, rule: MovementRule, account: str, period: date) -> dict[Movement | None, float]:
    totals: dict[Movement | None, float] = defaultdict(float)
    for e in movement_entries(ledger=LEDGER, rule=rule):
        if (e.entity_id, e.period) == (account, period):
            totals[e.movement] += e.amount
    return dict(totals)


def test_default_rule_is_account_net():
    assert movement_entries(ledger=LEDGER) == movement_entries(ledger=LEDGER, rule=MovementRule.ACCOUNT_NET)


def test_first_month_expansion_is_new_under_account_net():
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a3", period=MAR) == {Movement.NEW: 70}
    assert labelled(rule=MovementRule.EVENT, account="a3", period=MAR) == {Movement.NEW: 50, Movement.EXPANSION: 20}


def test_suspension_inside_a_month():
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a4", period=MAY) == {}
    assert labelled(rule=MovementRule.EVENT, account="a4", period=MAY) == {
        Movement.CHURN: -80,
        Movement.REACTIVATION: 80,
    }


def test_return_after_a_month_at_zero():
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a5", period=APR) == {Movement.CHURN: -145}
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a5", period=MAY) == {}
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a5", period=JUN) == {Movement.REACTIVATION: 145}


def test_win_back_after_cancel_is_reactivation():
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a6", period=MAY) == {Movement.CHURN: -28}
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a6", period=JUN) == {Movement.REACTIVATION: 28}


def test_gross_per_term():
    assert labelled(rule=MovementRule.TERM, account="a3", period=APR) == pytest.approx(
        {Movement.EXPANSION: 17.5, Movement.CONTRACTION: -20}
    )
    assert labelled(rule=MovementRule.ACCOUNT_NET, account="a3", period=APR) == pytest.approx(
        {Movement.CONTRACTION: -2.5}
    )


def test_term_rule_keeps_transition_movements():
    assert labelled(rule=MovementRule.TERM, account="a4", period=MAY) == {
        Movement.CHURN: -80,
        Movement.REACTIVATION: 80,
    }


def test_migration_under_event():
    legs = [
        e
        for e in movement_entries(ledger=LEDGER, rule=MovementRule.EVENT)
        if e.entity_id == "a4" and e.period == MAR and e.cause == "migration"
    ]
    assert sorted(e.amount for e in legs) == [-40, -30, 60]
    assert {e.movement for e in legs} == {Movement.CONTRACTION}


def test_migration_under_term_follows_net_sign():
    assert labelled(rule=MovementRule.TERM, account="a4", period=MAR) == {Movement.CONTRACTION: -10}


@pytest.mark.parametrize("rule", list(MovementRule))
def test_rules_sum_to_the_change(rule: MovementRule):
    entries = movement_entries(ledger=LEDGER, rule=rule)
    for period in LEDGER.periods:
        rolls = [r for r in LEDGER.roll_forwards if r.period == period]
        change = sum(r.closing for r in rolls) - sum(r.opening for r in rolls)
        moved = sum(e.amount for e in entries if e.period == period and e.movement is not None)
        assert moved == pytest.approx(change)
        unlabelled = sum(e.amount for e in entries if e.period == period and e.movement is None)
        assert unlabelled == pytest.approx(0)
