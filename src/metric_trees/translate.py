"""Translating a ledger kept in each account's currency into the reporting currency, revaluing every period."""

import datetime as dt
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path
from typing import final

from metric_trees.ledger import Ledger, aggregate_entries
from metric_trees.models import (
    FX_CHANGES,
    FX_RATES,
    RESIDUAL,
    Cause,
    CauseKind,
    Grain,
    LedgerEntry,
    PeriodEntry,
    Role,
    RollForward,
    StateMachine,
)
from metric_trees.movements import ZERO, sign
from metric_trees.source.checks import dataset_fields
from metric_trees.source.contract import CURRENCY, RATE, RECORDED_AT, VALID_FROM
from metric_trees.source.queries import currency_rates
from metric_trees.source.run import Row, Runner, open_store, to_date, to_number, to_optional_text, to_text

FX_CAUSE = Cause(name=FX_CHANGES, role=Role.EXOGENOUS, kind=CauseKind.FX)
DAY = dt.timedelta(days=1)


def translate_ledger(*, ledger: Ledger, storage: str | Path) -> Ledger:
    """The ledger in the reporting currency: every entry divided by the rate on its date (a period read's at its
    period's opening rate), and one `fx_changes` entry per account, line and period for the rest of the change in
    translated value."""
    currency = ledger.machine.currency
    if currency is None:
        raise ValueError("The machine names no currency attribute, so its ledger cannot be translated")
    if ledger.grouping is not None:
        raise ValueError(f"The ledger is grouped by {ledger.grouping.name!r}: translate it before grouping")
    if ledger.translated:
        raise ValueError("The ledger is already translated")
    rates = Rates.read(storage=storage, machine=ledger.machine, as_of=ledger.as_of)
    grain = ledger.machine.grain
    by_account: dict[str, list[LedgerEntry]] = defaultdict(list)
    for e in ledger.entries:
        by_account[e.entity_id].append(e)
    entries: list[LedgerEntry] = []
    for local in by_account.values():
        translated = [e.model_copy(update={"amount": _entry_value(e, ledger=ledger, rates=rates)}) for e in local]
        revalued = _revaluations(local=local, translated=translated, periods=ledger.periods, grain=grain, rates=rates)
        entries += sorted([*translated, *revalued], key=lambda e: e.date)
    causes = _causes(ledger.causes)
    period_entries = aggregate_entries(entries=entries, causes=causes)
    by_period: dict[tuple[str, dt.date], list[PeriodEntry]] = defaultdict(list)
    for p in period_entries:
        by_period[(p.entity_id, p.period)].append(p)
    roll_forwards = [
        RollForward(
            entity_id=r.entity_id,
            period=r.period,
            opening=rates.value(r.opening, account=r.entity_id, day=r.period - DAY),
            closing=rates.value(r.closing, account=r.entity_id, day=grain.shift(r.period, 1) - DAY),
            entries=by_period[(r.entity_id, r.period)],
            tolerance=r.tolerance,
        )
        for r in ledger.roll_forwards
    ]
    return ledger.model_copy(
        update={
            "causes": causes,
            "translated": True,
            "entries": entries,
            "period_entries": period_entries,
            "roll_forwards": roll_forwards,
        }
    )


@final
class Rates:
    """Each account's currency code and the rates of every code, from the rows of the rates query."""

    def __init__(self, *, rows: list[Row], grain: Grain):
        self.grain = grain
        self._codes: dict[str, set[str | None]] = defaultdict(set)
        found: dict[str, tuple[str, list[tuple[dt.date, float, object]]]] = {}  # code → (account, its rows)
        for row in rows:
            account, code = to_text(row["account"]), to_optional_text(row[CURRENCY])
            self._codes[account].add(code)
            if code is None or row[VALID_FROM] is None:
                continue
            first, held = found.setdefault(code, (account, []))
            if first == account:
                held.append((to_date(row[VALID_FROM]), to_number(row[RATE]), row.get(RECORDED_AT)))
        self._by_code: dict[str, tuple[list[dt.date], list[float]]] = {}
        for code, (_, held) in found.items():
            counts = Counter(d for d, _, _ in held)
            tied = sorted(d for d, n in counts.items() if n > 1)
            if tied:
                recorded = sorted({str(r) for d, _, r in held if d == tied[0] and r is not None})
                at = f" (recorded_at {', '.join(recorded)})" if recorded else ""
                raise ValueError(
                    f"{counts[tied[0]]} visible {FX_RATES!r} rows share currency {code} and valid_from {tied[0]}{at}"
                )
            held.sort(key=lambda r: r[0])
            self._by_code[code] = ([d for d, _, _ in held], [rate for _, rate, _ in held])

    @classmethod
    def read(cls, *, storage: str | Path, machine: StateMachine, as_of: dt.date | None) -> "Rates":
        """The rates of the machine's currencies in the store, as of `as_of`."""
        currency = machine.currency
        if currency is None:
            raise ValueError("The machine names no currency attribute, so it has no rates")
        store = open_store(storage)
        query = currency_rates(currency=currency, recorded_at=RECORDED_AT in dataset_fields(store, FX_RATES))
        return cls(rows=Runner(store=store, as_of=as_of).run(query), grain=machine.grain)

    def period_entry(self, amount: float, *, account: str, period: dt.date) -> float:
        """An amount of a period read's entries: at the period's opening rate, else the first rate inside it."""
        end = self.grain.shift(period, 1) - DAY
        try:
            return self.value(amount, account=account, day=period - DAY, until=end)
        except ValueError as e:
            raise ValueError(f"{e} (for the period {period})") from e

    def code(self, account: str) -> str:
        codes = self._codes.get(account, {None})
        if None in codes:
            raise ValueError(f"Account {account!r} has a null currency")
        if len(codes) > 1:
            raise ValueError(f"Account {account!r} changes currency over its life: {sorted(c for c in codes if c)}")
        (code,) = codes
        assert code is not None
        return code

    def value(self, amount: float, *, account: str, day: dt.date, until: dt.date | None = None) -> float:
        """The amount in the reporting currency at the account's rate on `day`, else at its first rate starting by
        `until` when given; no rate is needed for zero."""
        if abs(amount) <= ZERO:
            return 0.0
        code = self.code(account)
        where = f"Account {account!r} needs a {code} rate on {day}"
        if code not in self._by_code:
            raise ValueError(f"{where}, but {FX_RATES!r} holds no row for {code}")
        starts, rates = self._by_code[code]
        i = bisect_right(starts, day)
        if i == 0 and until is not None and starts[0] <= until:
            i = 1
        if i == 0:
            raise ValueError(f"{where}, before the first {FX_RATES!r} row for {code} from {starts[0]}")
        rate = rates[i - 1]
        if rate <= 0:
            raise ValueError(f"{where}, and the rate in effect is {rate}, not positive")
        return amount / rate


def _entry_value(entry: LedgerEntry, *, ledger: Ledger, rates: Rates) -> float:
    """An event read's entry at the rate on its date; a period read's by the period-entry rule."""
    if not ledger.period_steps:
        return rates.value(entry.amount, account=entry.entity_id, day=entry.date)
    return rates.period_entry(entry.amount, account=entry.entity_id, period=entry.period)


def _revaluations(
    *, local: list[LedgerEntry], translated: list[LedgerEntry], periods: list[dt.date], grain: Grain, rates: Rates
) -> list[LedgerEntry]:
    """Per line and period: translated closing − translated opening − translated entries, booked to `fx_changes`."""
    local_sums: dict[tuple[str, dt.date], float] = defaultdict(float)
    translated_sums: dict[tuple[str, dt.date], float] = defaultdict(float)
    for e, t in zip(local, translated, strict=True):
        local_sums[(e.line_id, e.period)] += e.amount
        translated_sums[(t.line_id, t.period)] += t.amount
    out: list[LedgerEntry] = []
    account = local[0].entity_id
    for line in dict.fromkeys(e.line_id for e in local):
        value = 0.0  # the line's local value after every step before the period
        for period in periods:
            end = grain.shift(period, 1) - DAY
            opening = rates.value(value, account=account, day=period - DAY)
            value += local_sums.get((line, period), 0.0)
            closing = rates.value(value, account=account, day=end)
            amount = closing - opening - translated_sums.get((line, period), 0.0)
            if abs(amount) > ZERO:
                out.append(
                    LedgerEntry(
                        entity_id=account,
                        line_id=line,
                        date=end,
                        period=period,
                        cause=FX_CHANGES,
                        amount=amount,
                        movement=sign(amount),
                    )
                )
    return out


def _causes(causes: list[Cause]) -> list[Cause]:
    """The causes with `fx_changes` immediately before `residual`."""
    names = [c.name for c in causes]
    at = names.index(RESIDUAL) if RESIDUAL in names else len(causes)
    return [*causes[:at], FX_CAUSE, *causes[at:]]
