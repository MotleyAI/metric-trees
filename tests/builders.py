"""Fixture loaders and small machines shared by the tests."""

import csv
import json
from datetime import date
from pathlib import Path

import metric_trees
from metric_trees import (
    AccountInterval,
    EventLog,
    Ledger,
    LineInterval,
    LookupRow,
    Movement,
    RateBasis,
    Role,
    RollForward,
    State,
    StateMachine,
    Term,
    Transition,
    TruthRow,
    compute_ledger,
)

SAAS = Path(__file__).parent.parent / "examples" / "saas"
JAN, FEB, MAR, APR, MAY, JUN = (date(2026, m, 1) for m in range(1, 7))


def read_csv(name: str) -> list[dict[str, str]]:
    with (SAAS / name).open(newline="") as f:
        return list(csv.DictReader(f))


def saas_machine(**updates: object) -> StateMachine:
    return StateMachine.model_validate(json.loads((SAAS / "machine.json").read_text()) | updates)


def saas_log(*, as_of: date | None = None, **machine_updates: object) -> EventLog:
    return EventLog.from_rows(
        machine=saas_machine(**machine_updates),
        accounts=read_csv("accounts.csv"),
        lines=read_csv("lines.csv"),
        tables={"price": read_csv("price.csv"), "fx": read_csv("fx.csv")},
        as_of=as_of,
    )


def saas_ledger(*, as_of: date | None = None, **machine_updates: object) -> Ledger:
    return compute_ledger(saas_log(as_of=as_of, **machine_updates))


def truth_rows() -> list[TruthRow]:
    return [TruthRow.model_validate(r) for r in read_csv("truth.csv")]


def simple_machine(**updates: object) -> StateMachine:
    """No lines, no lookups: value = (base + seat_price × seats) / rate."""
    fields: dict[str, object] = {
        "entity": "account",
        "initial": "lead",
        "states": [State(name="lead"), State(name="trial"), State(name="active", valued=True), State(name="churned")],
        "transitions": [
            Transition(name="trial_start", source="lead", target="trial"),
            Transition(
                name="conversion",
                source="trial",
                target="active",
                movement=Movement.NEW,
                rate_basis=RateBasis.ENTRY_COHORT,
            ),
            Transition(name="purchase", source="lead", target="active", movement=Movement.NEW),
            Transition(name="cancel", source="active", target="churned", movement=Movement.CHURN),
            Transition(name="win_back", source="churned", target="active", movement=Movement.REACTIVATION),
        ],
        "value_terms": [
            Term(name="base", role=Role.CONTROLLED),
            Term(name="seat_price", role=Role.CONTROLLED),
            Term(name="seats", role=Role.ENDOGENOUS),
            Term(name="rate", role=Role.EXOGENOUS),
        ],
        "value": "(base + seat_price * seats) / rate",
        "attributes": ["region"],
    }
    return StateMachine.model_validate(fields | updates)


def acct(
    *,
    account: str = "a1",
    start: date,
    state: str,
    end: date | None = None,
    seq: int = 0,
    attributes: dict[str, str | None] | None = None,
    recorded_at: date | None = None,
) -> AccountInterval:
    return AccountInterval(
        account=account,
        valid_from=start,
        valid_to=end,
        seq=seq,
        state=state,
        attributes=attributes or {},
        recorded_at=recorded_at,
    )


def simple_line(
    *,
    account: str = "a1",
    line: str = "main",
    start: date,
    end: date | None = None,
    seq: int = 0,
    seats: float = 10,
    rate: float = 1.0,
    base: float = 100,
    seat_price: float = 10,
    recorded_at: date | None = None,
) -> LineInterval:
    terms: dict[str, float | None] = {"base": base, "seat_price": seat_price, "seats": seats, "rate": rate}
    return LineInterval(
        account=account, line=line, valid_from=start, valid_to=end, seq=seq, terms=terms, recorded_at=recorded_at
    )


def saas_line(
    *,
    account: str = "a1",
    line: str = "l1",
    start: date,
    end: date | None = None,
    seq: int = 0,
    seats: float = 1,
    discount: float = 0,
    product: str = "core",
    tier: str = "basic",
    price_version: str = "v1",
) -> LineInterval:
    """A line of the fixture machine; core basic v1 is worth (20 + 10 × seats) × (1 − discount)."""
    return LineInterval(
        account=account,
        line=line,
        valid_from=start,
        valid_to=end,
        seq=seq,
        terms={"seats": seats, "discount": discount, "custom_seat_price": None},
        attributes={"product": product, "tier": tier, "price_version": price_version},
    )


def saas_account(
    *, account: str = "a1", start: date, state: str, end: date | None = None, seq: int = 0
) -> AccountInterval:
    return acct(
        account=account,
        start=start,
        end=end,
        seq=seq,
        state=state,
        attributes={"currency": "EUR", "region": "emea", "payment_period": "monthly"},
    )


def saas_tables() -> list[LookupRow]:
    """The fixture's price and FX rows, typed."""
    return EventLog.from_rows(
        machine=saas_machine(),
        accounts=[],
        lines=[],
        tables={"price": read_csv("price.csv"), "fx": read_csv("fx.csv")},
    ).lookups


def small_saas_log(
    *, accounts: list[AccountInterval], lines: list[LineInterval], **machine_updates: object
) -> EventLog:
    return EventLog(machine=saas_machine(**machine_updates), accounts=accounts, lines=lines, lookups=saas_tables())


def amounts(ledger: Ledger, **match: object) -> list[tuple[str, float]]:
    """Sorted (cause, amount) of the event-grain entries whose fields equal `match`."""
    return sorted((e.cause, e.amount) for e in ledger.entries if all(getattr(e, k) == v for k, v in match.items()))


def by_cause(ledger: Ledger, **match: object) -> dict[str, float]:
    """Event-grain amounts summed per cause, over the entries whose fields equal `match`."""
    totals: dict[str, float] = {}
    for cause, amount in amounts(ledger, **match):
        totals[cause] = totals.get(cause, 0.0) + amount
    return totals


def roll_forward(ledger: Ledger, *, account: str, period: date) -> RollForward:
    return next(r for r in ledger.roll_forwards if (r.entity_id, r.period) == (account, period))


# The grouping names are read off the package at call time, so this module imports before they exist.


def saas_grouping() -> "metric_trees.CauseGrouping":
    return metric_trees.CauseGrouping.model_validate(json.loads((SAAS / "grouping.json").read_text()))


def group(name: str, *members: str, role: Role | None = None) -> "metric_trees.CauseGroup":
    return metric_trees.CauseGroup(name=name, members=list(members), role=role)


def grouping(*groups: "metric_trees.CauseGroup") -> "metric_trees.CauseGrouping":
    return metric_trees.CauseGrouping(name="test", groups=list(groups))


def grouped(ledger: Ledger, *groups: "metric_trees.CauseGroup") -> Ledger:
    return metric_trees.group_causes(ledger=ledger, grouping=grouping(*groups))


def grouped_saas_ledger() -> Ledger:
    """The fixture's ledger under the example's grouping."""
    return metric_trees.group_causes(ledger=saas_ledger(), grouping=saas_grouping())


STEP = date(2026, 2, 10)


def three_line_ledger() -> Ledger:
    """One step changing seats and tier on three lines: l1 +25 and +30, l2 cancelling to 3e-10, l3 also discounted."""
    lines = [
        saas_line(line="l1", start=JAN, end=STEP),
        saas_line(line="l1", start=STEP, seats=3, tier="pro"),
        saas_line(line="l2", start=JAN, end=STEP, seats=5),
        saas_line(line="l2", start=STEP, seats=2 + 2e-11, tier="pro"),
        saas_line(line="l3", start=JAN, end=STEP),
        saas_line(line="l3", start=STEP, seats=3, tier="pro", discount=0.5),
    ]
    return compute_ledger(small_saas_log(accounts=[saas_account(start=JAN, state="active")], lines=lines))
