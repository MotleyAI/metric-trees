"""Fixture loaders, change-log row helpers and small machines shared by the tests."""

import json
import re
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import cast

from stores import LINE_KEYS, LINE_LEVELS, SAAS, empty_store, read_csv

import metric_trees
from metric_trees import (
    Ledger,
    Lookup,
    LookupTable,
    Movement,
    RateBasis,
    Role,
    RollForward,
    State,
    StateMachine,
    StepLog,
    Term,
    Transition,
    TruthRow,
    compute_ledger,
)
from metric_trees.source import SourceMapping, read_rows, scaffold_datasets

JAN, FEB, MAR, APR, MAY, JUN = (date(2026, m, 1) for m in range(1, 7))

Row = dict[str, object]


def saas_machine(**updates: object) -> StateMachine:
    return StateMachine.model_validate(json.loads((SAAS / "machine.json").read_text()) | updates)


def saas_mapping() -> SourceMapping:
    return SourceMapping.model_validate_json((SAAS / "mapping.json").read_text())


def saas_tables() -> dict[str, list[dict[str, str]]]:
    return {"price": read_csv("price.csv"), "fx": read_csv("fx.csv")}


_STEPS: dict[tuple[date | None, str], StepLog] = {}


def saas_steps(*, as_of: date | None = None, **machine_updates: object) -> StepLog:
    """The fixture's CSVs through the rows input, cached per as_of and machine updates."""
    key = (as_of, repr(sorted(machine_updates.items())))
    if key not in _STEPS:
        _STEPS[key] = read_rows(
            machine=saas_machine(**machine_updates),
            accounts=read_csv("accounts.csv"),
            lines=read_csv("lines.csv"),
            tables=saas_tables(),
            as_of=as_of,
        )
    return _STEPS[key]


_LEDGERS: dict[tuple[date | None, str], Ledger] = {}


def saas_ledger(*, as_of: date | None = None, **machine_updates: object) -> Ledger:
    """The fixture's ledger, cached like `saas_steps`."""
    key = (as_of, repr(sorted(machine_updates.items())))
    if key not in _LEDGERS:
        _LEDGERS[key] = compute_ledger(saas_steps(as_of=as_of, **machine_updates))
    return _LEDGERS[key]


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


def keyless_machine() -> StateMachine:
    """The simple machine with base and seat price from an undated keyless table, and rate from a dated one."""
    return simple_machine(
        value_terms=[
            Term(name="base", role=Role.CONTROLLED, lookup=Lookup(table="list_price", column="base")),
            Term(name="seat_price", role=Role.CONTROLLED, lookup=Lookup(table="list_price", column="seat_price")),
            Term(name="seats", role=Role.ENDOGENOUS),
            Term(name="rate", role=Role.EXOGENOUS, lookup=Lookup(table="rate_index", column="rate")),
        ],
        tables=[
            LookupTable(name="list_price", keys=[], columns=["base", "seat_price"]),
            LookupTable(name="rate_index", keys=[], columns=["rate"], dated=True),
        ],
    )


KEYLESS_ROWS: dict[str, list[Row]] = {
    "account_changes": [{"account": "a1", "date": JAN, "seq": 0, "state": "active", "region": "emea"}],
    "line_changes": [
        {"account": "a1", "line": "main", "date": JAN, "seq": 0, "stopped": False, "seats": 10},
        {"account": "a1", "line": "main", "date": MAY, "seq": 0, "stopped": False, "seats": 12},
    ],
    "list_price": [{"base": 100, "seat_price": 10}],
    "rate_index": [{"valid_from": date(2025, 1, 1), "rate": 1.0}, {"valid_from": MAR, "rate": 2.0}],
}
KEYLESS_BY_CAUSE = {"purchase": 200, "rate_index": -100, "seats": 10}  # (100 + 10 × seats) / rate


def acct(
    *,
    account: str = "a1",
    on: date,
    state: str,
    seq: int = 0,
    attributes: Mapping[str, str | None] | None = None,
    recorded_at: date | None = None,
) -> Row:
    """An account change row."""
    return {
        "account": account,
        "date": on,
        "seq": seq,
        "state": state,
        "recorded_at": recorded_at,
        **(attributes or {}),
    }


def simple_line(
    *,
    account: str = "a1",
    line: str = "main",
    on: date,
    seq: int = 0,
    seats: float | None = 10,
    rate: float = 1.0,
    base: float = 100,
    seat_price: float = 10,
    recorded_at: date | None = None,
) -> Row:
    """A line change row of the simple machine."""
    return {
        "account": account,
        "line": line,
        "date": on,
        "seq": seq,
        "stopped": False,
        "recorded_at": recorded_at,
        "base": base,
        "seat_price": seat_price,
        "seats": seats,
        "rate": rate,
    }


def stop(*, account: str = "a1", line: str = "main", on: date, seq: int = 0, recorded_at: date | None = None) -> Row:
    """A line stop row."""
    return {"account": account, "line": line, "date": on, "seq": seq, "stopped": True, "recorded_at": recorded_at}


def saas_line(
    *,
    account: str = "a1",
    line: str = "l1",
    on: date,
    seq: int = 0,
    seats: float | None = 1,
    discount: float = 0,
    product: str = "core",
    tier: str = "basic",
    price_version: str = "v1",
) -> Row:
    """A line change row of the fixture machine; core basic v1 is worth (20 + 10 × seats) × (1 − discount)."""
    return {
        "account": account,
        "line": line,
        "date": on,
        "seq": seq,
        "stopped": False,
        "seats": seats,
        "discount": discount,
        "custom_seat_price": None,
        "product": product,
        "tier": tier,
        "price_version": price_version,
    }


def saas_account(
    *, account: str = "a1", on: date, state: str, seq: int = 0, currency: str | None = "EUR", region: str = "emea"
) -> Row:
    return acct(
        account=account,
        on=on,
        seq=seq,
        state=state,
        attributes={"currency": currency, "region": region, "payment_period": "monthly"},
    )


def fx_row(*, currency: str = "USD", valid_from: date, rate: float, recorded_at: date | None = None) -> Row:
    return {"currency": currency, "valid_from": valid_from, "recorded_at": recorded_at, "rate": rate}


def simple_steps(
    *, accounts: Iterable[Row], lines: Iterable[Row], as_of: date | None = None, **updates: object
) -> StepLog:
    return read_rows(machine=simple_machine(**updates), accounts=accounts, lines=lines, as_of=as_of)


def simple_ledger(
    *, accounts: Iterable[Row], lines: Iterable[Row], as_of: date | None = None, **updates: object
) -> Ledger:
    return compute_ledger(simple_steps(accounts=accounts, lines=lines, as_of=as_of, **updates))


def small_saas_steps(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
    as_of: date | None = None,
    **machine_updates: object,
) -> StepLog:
    return read_rows(
        machine=saas_machine(**machine_updates),
        accounts=accounts,
        lines=lines,
        tables=saas_tables() if tables is None else tables,
        as_of=as_of,
    )


def small_saas_ledger(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
    as_of: date | None = None,
    **machine_updates: object,
) -> Ledger:
    steps = small_saas_steps(accounts=accounts, lines=lines, tables=tables, as_of=as_of, **machine_updates)
    return compute_ledger(steps)


def scaffolded_store(
    path: Path, *, database: Path | None, mapping: SourceMapping | None = None, machine: StateMachine | None = None
) -> Path:
    _ = empty_store(path, database=database)
    _ = scaffold_datasets(machine=machine or saas_machine(), mapping=mapping or saas_mapping(), storage=path)
    return path


TRANSFORM_KINDS = {"intervals_to_changes", "changes_to_days", "changes_to_intervals"}


def days_entry(*, name: str = "line_days", dataset: str = "raw_lines", **updates: object) -> Row:
    """A change log → day level entry over the fixture's line changes, as mapping JSON."""
    entry: Row = {"name": name, "kind": "changes_to_days", "dataset": dataset, "keys": [*LINE_KEYS], "date": "date"}
    entry |= {"seq": "seq", "levels": [*LINE_LEVELS], "stopped": "stopped", "recorded_at": "recorded_at"}
    return entry | updates


def intervals_entry(*, name: str = "line_intervals", dataset: str = "raw_lines", **updates: object) -> Row:
    """A change log → intervals entry over the fixture's line changes, as mapping JSON."""
    return days_entry(name=name, dataset=dataset) | {"kind": "changes_to_intervals"} | updates


def changes_entry(*, name: str = "line_log", dataset: str = "line_intervals", **updates: object) -> Row:
    """An intervals → change log entry over `intervals_entry`'s output, as mapping JSON."""
    entry: Row = {"name": name, "kind": "intervals_to_changes", "dataset": dataset, "keys": [*LINE_KEYS]}
    return entry | {"start": "valid_from", "end": "valid_to", "levels": [*LINE_LEVELS]} | updates


def transformed_mapping(*, transforms: list[Row], lines: str | None, **columns: str) -> Row:
    """The fixture's mapping JSON with the transforms and, given `lines`, the line contract dataset over that dataset
    (the transforms' output names, `columns` replacing some)."""
    mapping = cast(Row, json.loads((SAAS / "mapping.json").read_text()))
    mapping["transforms"] = transforms
    if lines is not None:
        fields = ["account", "line", "date", "seq", "stopped", *LINE_LEVELS]
        datasets = mapping["datasets"]
        assert isinstance(datasets, dict)
        datasets["line_changes"] = {"dataset": lines, "columns": {f: f for f in fields} | columns}
    return mapping


def mentions(*parts: object) -> str:
    """A regex matching text that contains every part, in any order."""
    return "(?s)" + "".join(f"(?=.*{re.escape(str(p))})" for p in parts)


def line_steps(steps: StepLog, *, line: str) -> list[tuple[date, int, bool]]:
    """(date, seq, stopped) of a line's steps, in order."""
    return [(s.date, s.seq, s.stopped) for s in steps.steps if s.line == line]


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
        saas_line(line="l1", on=JAN),
        saas_line(line="l1", on=STEP, seats=3, tier="pro"),
        saas_line(line="l2", on=JAN, seats=5),
        saas_line(line="l2", on=STEP, seats=2 + 2e-11, tier="pro"),
        saas_line(line="l3", on=JAN),
        saas_line(line="l3", on=STEP, seats=3, tier="pro", discount=0.5),
    ]
    return small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines)
