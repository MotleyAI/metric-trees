"""Labelling ledger amounts as new, expansion, contraction, churn or reactivation."""

import datetime as dt
from collections import defaultdict
from enum import StrEnum

from metric_trees.ledger import Ledger
from metric_trees.models import CauseKind, Movement, PeriodEntry

ZERO = 1e-9


class MovementRule(StrEnum):
    """How amounts get a movement; each rule's movements sum to closing minus opening."""

    EVENT = "event"  # each entry's own movement
    TERM = "term"  # per account × period × cause: the transition's movement, else the sign of the sum
    ACCOUNT_NET = "account_net"  # per account × period, from the states at its start and end


def movement_entries(*, ledger: Ledger, rule: MovementRule = MovementRule.ACCOUNT_NET) -> list[PeriodEntry]:
    """Period entries labelled by `rule`; unlabelled amounts, which net to zero, are left out."""
    return [e for e in _labelled(ledger=ledger, rule=rule) if e.movement is not None]


def _labelled(*, ledger: Ledger, rule: MovementRule) -> list[PeriodEntry]:
    if rule is MovementRule.EVENT:
        totals: dict[tuple[str, str, dt.date, str, Movement | None], float] = defaultdict(float)
        for e in ledger.entries:
            totals[(e.entity_id, e.line_id, e.period, e.cause, e.movement)] += e.amount
        return [
            PeriodEntry(entity_id=account, line_id=line, period=period, cause=cause, amount=amount, movement=movement)
            for (account, line, period, cause, movement), amount in totals.items()
        ]
    if rule is MovementRule.TERM:
        labels = _term_labels(ledger)
        return [
            e.model_copy(update={"movement": labels[(e.entity_id, e.period, e.cause)]}) for e in ledger.period_entries
        ]
    labels = _account_labels(ledger)
    return [e.model_copy(update={"movement": labels[(e.entity_id, e.period)]}) for e in ledger.period_entries]


def _term_labels(ledger: Ledger) -> dict[tuple[str, dt.date, str], Movement | None]:
    transitions = {t.name: t.movement for t in ledger.machine.transitions}
    kinds = {c.name: c.kind for c in ledger.machine.causes}
    sums: dict[tuple[str, dt.date, str], float] = defaultdict(float)
    for e in ledger.period_entries:
        sums[(e.entity_id, e.period, e.cause)] += e.amount
    return {
        key: (transitions[key[2]] if kinds[key[2]] is CauseKind.TRANSITION else None) or _sign(total)
        for key, total in sums.items()
    }


def _account_labels(ledger: Ledger) -> dict[tuple[str, dt.date], Movement | None]:
    valued = ledger.machine.valued_states
    changes = {(r.entity_id, r.period): r.closing - r.opening for r in ledger.roll_forwards}
    labels: dict[tuple[str, dt.date], Movement | None] = {}
    for p in ledger.account_periods:
        key = (p.entity_id, p.period)
        opening, closing = p.opening_state in valued, p.closing_state in valued
        if not opening and closing:
            labels[key] = Movement.REACTIVATION if p.valued_before else Movement.NEW
        elif opening and not closing:
            labels[key] = Movement.CHURN
        elif opening and closing:
            labels[key] = _sign(changes[key])
        else:
            labels[key] = None
    return labels


def _sign(amount: float) -> Movement | None:
    if amount > ZERO:
        return Movement.EXPANSION
    if amount < -ZERO:
        return Movement.CONTRACTION
    return None
