"""Comparing a computed ledger with an externally produced ground truth."""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable
from enum import StrEnum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, field_validator

from metric_trees.ledger import Ledger
from metric_trees.models import Movement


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


class ComparisonKey(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    account: str
    line: str | None
    date: dt.date
    seq: int | None  # None in aggregate mode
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
    atomic = mode is CompareMode.ATOMIC

    unlined = {
        (r.account, r.date, r.seq if atomic else None, renamed.get(r.cause, r.cause)) for r in rows if r.line is None
    }

    def key(*, account: str, line: str | None, day: dt.date, seq: int, cause: str) -> ComparisonKey:
        kept_seq = seq if atomic else None
        return ComparisonKey(
            account=account,
            line=None if (account, day, kept_seq, cause) in unlined else line,
            date=day,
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
