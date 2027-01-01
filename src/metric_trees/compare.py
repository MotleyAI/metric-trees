"""Comparing a computed ledger with an externally produced ground truth, and an event ledger with a period ledger."""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, field_validator

from metric_trees.ledger import Ledger
from metric_trees.models import Movement, RollForward


class TruthRow(BaseModel):
    """One true change, e.g. from a simulator."""

    account: str
    line: str | None = None  # None: compared with the account's entries summed over lines
    date: dt.date
    seq: int = 0
    cause: str
    amount: float
    movement: Movement | None = None

    @field_validator("line", "movement", mode="before")
    @classmethod
    def _empty_is_null(cls, value: object) -> object:
        return None if value == "" else value


class CauseMapping(BaseModel):
    truth: str
    ledger: str


class CompareMode(StrEnum):
    ATOMIC = "atomic"  # per (account, line, date, seq, cause)
    AGGREGATE = "aggregate"  # per (account, line, date, cause), summed over seq
    PERIOD = "period"  # per (account, line, period of the ledger's grain, cause), summed over dates and seq


class ComparisonKey(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    account: str
    line: str | None
    date: dt.date  # the period's start in period mode
    seq: int | None  # None in aggregate and period mode
    cause: str


class Mismatch(BaseModel):
    key: ComparisonKey
    truth: float
    ledger: float


class Comparison(BaseModel):
    mismatches: list[Mismatch] = []
    only_in_truth: list[ComparisonKey] = []
    only_in_ledger: list[ComparisonKey] = []
    truth_total: float = 0.0
    ledger_total: float = 0.0


def compare_ledger(
    *,
    ledger: Ledger,
    truth: Iterable[TruthRow],
    mode: CompareMode = CompareMode.ATOMIC,
    cause_map: Iterable[CauseMapping] = (),
    tolerance: float = 1e-6,
) -> Comparison:
    """Mismatched amounts beyond `tolerance`, and keys on only one side; truth causes renamed by `cause_map`."""
    rows = [r for r in truth if r.amount != 0]
    renamed = {m.truth: m.ledger for m in cause_map}

    def when(day: dt.date, seq: int) -> tuple[dt.date, int | None]:
        if mode is CompareMode.PERIOD:
            return ledger.machine.grain.start(day), None
        return day, seq if mode is CompareMode.ATOMIC else None

    unlined = {(r.account, *when(r.date, r.seq), renamed.get(r.cause, r.cause)) for r in rows if r.line is None}

    def key(*, account: str, line: str | None, day: dt.date, seq: int, cause: str) -> ComparisonKey:
        kept_day, kept_seq = when(day, seq)
        return ComparisonKey(
            account=account,
            line=None if (account, kept_day, kept_seq, cause) in unlined else line,
            date=kept_day,
            seq=kept_seq,
            cause=cause,
        )

    expected: dict[ComparisonKey, float] = defaultdict(float)
    for r in rows:
        cause = renamed.get(r.cause, r.cause)
        expected[key(account=r.account, line=r.line, day=r.date, seq=r.seq, cause=cause)] += r.amount
    actual: dict[ComparisonKey, float] = defaultdict(float)
    for e in ledger.entries:
        actual[key(account=e.entity_id, line=e.line_id, day=e.date, seq=e.seq, cause=e.cause)] += e.amount

    return Comparison(
        mismatches=[
            Mismatch(key=k, truth=expected[k], ledger=actual[k])
            for k in sorted(expected.keys() & actual.keys(), key=_order)
            if abs(expected[k] - actual[k]) > tolerance
        ],
        only_in_truth=sorted(expected.keys() - actual.keys(), key=_order),
        only_in_ledger=sorted(actual.keys() - expected.keys(), key=_order),
        truth_total=sum(r.amount for r in rows),
        ledger_total=sum(e.amount for e in ledger.entries),
    )


def _order(key: ComparisonKey) -> tuple[str, str, dt.date, int, str]:
    return key.account, key.line or "", key.date, key.seq or 0, key.cause


class CauseDifference(BaseModel):
    """A period ledger's amount minus an event ledger's, for one period and cause, over all accounts and lines."""

    period: dt.date
    cause: str
    amount: float


class Alignment(BaseModel):
    differences: list[CauseDifference] = []


def align_ledgers(*, event: Ledger, period: Ledger, tolerance: float = 1e-6) -> Alignment:
    """The per-cause differences of a period read's ledger from an event read's of one source, beyond `tolerance`;
    refuses ledgers not read alike, or whose openings, closings or total changes differ per account and period."""
    if event.period_steps or not period.period_steps:
        raise ValueError("Aligning needs one event ledger and one period ledger, in that order")
    for what, ours, theirs in [
        ("translated", event.translated, period.translated),
        ("grouping", event.grouping, period.grouping),
        ("machine", event.machine, period.machine),
        ("as-of date", event.as_of, period.as_of),
        ("periods", event.periods, period.periods),
    ]:
        if ours != theirs:
            raise ValueError(f"The event and period ledgers differ in {what}: {_short(ours)} and {_short(theirs)}")
    _check_rolls(event=event.roll_forwards, period=period.roll_forwards, tolerance=tolerance)
    totals: dict[tuple[dt.date, str], float] = defaultdict(float)
    for e in period.period_entries:
        totals[(e.period, e.cause)] += e.amount
    for e in event.period_entries:
        totals[(e.period, e.cause)] -= e.amount
    order = {c.name: i for i, c in enumerate(event.causes)}
    return Alignment(
        differences=[
            CauseDifference(period=p, cause=c, amount=totals[(p, c)])
            for p, c in sorted(totals, key=lambda k: (k[0], order[k[1]]))
            if abs(totals[(p, c)]) > tolerance
        ]
    )


def _check_rolls(*, event: list[RollForward], period: list[RollForward], tolerance: float) -> None:
    """The same accounts and periods, with openings, closings and total changes within `tolerance`."""
    ours = {(r.entity_id, r.period): r for r in event}
    theirs = {(r.entity_id, r.period): r for r in period}
    only = sorted(ours.keys() ^ theirs.keys())
    if only:
        raise ValueError(f"Account {only[0][0]!r} in {only[0][1]} is in only one of the event and period ledgers")
    for key in sorted(ours):
        a, b = ours[key], theirs[key]
        for what, x, y in [
            ("opening", a.opening, b.opening),
            ("closing", a.closing, b.closing),
            ("total change", sum(e.amount for e in a.entries), sum(e.amount for e in b.entries)),
        ]:
            if abs(x - y) > tolerance:
                raise ValueError(
                    f"Account {key[0]!r} in {key[1]}: the event ledger's {what} is {x:g}, the period ledger's {y:g}"
                )


def _short(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 80 else text[:77] + "..."
