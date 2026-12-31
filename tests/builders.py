"""Fixture loaders, change-log row helpers and small machines shared by the tests."""

import atexit
import json
import re
import shutil
import tempfile
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import cast

import duckdb
from pydantic import BaseModel
from slayer.async_utils import run_sync  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.models import DatasourceConfig  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.storage.yaml_storage import YAMLStorage  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from stores import LINE_KEYS, LINE_LEVELS, SAAS, SAAS_STORE, empty_store, read_csv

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
from metric_trees.source import DatasetMapping, SourceMapping, read_steps, scaffold_datasets
from metric_trees.source.contract import FieldType, contracts

JAN, FEB, MAR, APR, MAY, JUN = (date(2026, m, 1) for m in range(1, 7))

Row = dict[str, object]


def saas_machine(**updates: object) -> StateMachine:
    return StateMachine.model_validate(json.loads((SAAS / "machine.json").read_text()) | updates)


def saas_mapping() -> SourceMapping:
    return SourceMapping.model_validate_json((SAAS / "mapping.json").read_text())


def saas_tables() -> dict[str, list[dict[str, str]]]:
    return {"price": read_csv("price.csv"), "fx_rates": read_csv("fx_rates.csv")}


_ROWS_ROOT = Path(tempfile.mkdtemp(prefix="metric-trees-tests-"))
_ = atexit.register(shutil.rmtree, _ROWS_ROOT, ignore_errors=True)
_DUCKDB_TYPES = {
    FieldType.STRING: "VARCHAR",
    FieldType.INTEGER: "BIGINT",
    FieldType.FLOAT: "DOUBLE",
    FieldType.BOOLEAN: "BOOLEAN",
    FieldType.DATE: "DATE",
}
_DEFAULTS: dict[str, object] = {"seq": 0, "stopped": False}


def rows_store(
    *,
    machine: StateMachine,
    accounts: Iterable[Mapping[str, object]],
    lines: Iterable[Mapping[str, object]],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
) -> Path:
    """Rows loaded into a fresh DuckDB file, typed by the machine's contract, under a store scaffolded over it; empty
    strings are nulls, and `seq` and `stopped` default to 0 and false."""
    given = dict(tables or {})
    needed = contracts(machine)
    undeclared = sorted(set(given) - {c.name for c in needed})
    if undeclared:
        raise ValueError(f"Rows given for undeclared table(s) {undeclared}")
    rows = {"account_changes": accounts, "line_changes": lines} | given
    place = Path(tempfile.mkdtemp(dir=_ROWS_ROOT))
    database = place / "rows.duckdb"
    with duckdb.connect(str(database)) as con:
        for contract in needed:
            fields = contract.fields
            columns = ", ".join(f'"{f}" {_DUCKDB_TYPES[k]}' for f, k in fields.items())
            _ = con.execute(f'CREATE TABLE "{contract.name}" ({columns})')
            values: list[list[object]] = []
            for i, raw in enumerate(rows.get(contract.name, ())):
                row = {k: None if v == "" else v for k, v in raw.items()}
                unknown = sorted(set(row) - set(fields))
                if unknown:
                    raise ValueError(f"{contract.name} row {i}: unknown column(s) {unknown}")
                values.append([_value(row.get(f), field=f, kind=k) for f, k in fields.items()])
            if values:
                _ = con.executemany(f'INSERT INTO "{contract.name}" VALUES ({", ".join("?" for _ in fields)})', values)
    store = place / "store"
    run_sync(
        YAMLStorage(base_dir=str(store), embeddings=False).save_datasource(
            DatasourceConfig(name="rows", type="duckdb", database=str(database))
        )
    )
    mapping = SourceMapping(
        datasource="rows",
        datasets={c.name: DatasetMapping(relation=c.name, columns={f: f for f in c.fields}) for c in needed},
    )
    _ = scaffold_datasets(machine=machine, mapping=mapping, storage=store)
    return store


def _value(value: object, *, field: str, kind: FieldType) -> object:
    if value is None:
        return _DEFAULTS.get(field)
    return str(value) if kind is FieldType.STRING else value


def read(*, storage: Path, machine: StateMachine, as_of: date | None, through: date | None) -> StepLog:
    """`read_steps`, passing `through` only when given."""
    if through is None:
        return read_steps(storage=storage, machine=machine, as_of=as_of)
    return read_steps(storage=storage, machine=machine, as_of=as_of, through=through)


def saas_rows_store(**machine_updates: object) -> Path:
    """The fixture's CSV rows under a store of their own, for machine variants the checked-in store cannot serve."""
    machine = saas_machine(**machine_updates)
    return small_saas_store(
        accounts=read_csv("accounts.csv"), lines=read_csv("lines.csv"), tables=None, machine=machine
    )


_STEPS: dict[tuple[date | None, date | None, str], StepLog] = {}
_STORES: dict[str, Path] = {}


def saas_steps(*, as_of: date | None = None, through: date | None = None, **machine_updates: object) -> StepLog:
    """The fixture read through its checked-in store, or through a store of its own when machine updates change the
    contract; cached per as_of, through and updates."""
    updates = repr(sorted(machine_updates.items()))
    key = (as_of, through, updates)
    if key not in _STEPS:
        machine = saas_machine(**machine_updates)
        store = SAAS_STORE
        if contracts(machine) != contracts(saas_machine()):
            if updates not in _STORES:
                _STORES[updates] = saas_rows_store(**machine_updates)
            store = _STORES[updates]
        _STEPS[key] = read(storage=store, machine=machine, as_of=as_of, through=through)
    return _STEPS[key]


_LEDGERS: dict[tuple[date | None, date | None, str], Ledger] = {}


def saas_ledger(*, as_of: date | None = None, through: date | None = None, **machine_updates: object) -> Ledger:
    """The fixture's ledger in each account's currency, cached like `saas_steps`."""
    key = (as_of, through, repr(sorted(machine_updates.items())))
    if key not in _LEDGERS:
        _LEDGERS[key] = compute_ledger(saas_steps(as_of=as_of, through=through, **machine_updates))
    return _LEDGERS[key]


_TRANSLATED: dict[date | None, Ledger] = {}


def saas_translated(*, as_of: date | None = None) -> Ledger:
    """The fixture's ledger translated into the reporting currency through its checked-in store."""
    if as_of not in _TRANSLATED:
        _TRANSLATED[as_of] = metric_trees.translate_ledger(ledger=saas_ledger(as_of=as_of), storage=SAAS_STORE)
    return _TRANSLATED[as_of]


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


def eur_rates() -> list[Row]:
    """An EUR rate of 1 from 2025, the reporting currency's."""
    return [fx_row(currency="EUR", valid_from=date(2025, 1, 1), rate=1)]


def surcharge_machine(**updates: object) -> StateMachine:
    """The fixture's machine with its value multiplied by a dated `surcharge` table's `factor`, keyed by `region`."""
    machine = saas_machine()
    terms = [*machine.value_terms, Term(name="surcharge_factor", lookup=Lookup(table="surcharge", column="factor"))]
    surcharge = LookupTable(name="surcharge", keys=["region"], columns=["factor"], dated=True, role=Role.EXOGENOUS)
    fields: dict[str, object] = {
        "value_terms": terms,
        "value": f"({machine.value}) * surcharge_factor",
        "tables": [*machine.tables, surcharge],
    }
    return saas_machine(**(fields | updates))


def surcharge_row(*, region: str = "emea", valid_from: date, factor: float, recorded_at: date | None = None) -> Row:
    return {"region": region, "valid_from": valid_from, "factor": factor, "recorded_at": recorded_at}


def simple_steps(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    as_of: date | None = None,
    through: date | None = None,
    **updates: object,
) -> StepLog:
    machine = simple_machine(**updates)
    store = rows_store(machine=machine, accounts=accounts, lines=lines)
    return read(storage=store, machine=machine, as_of=as_of, through=through)


def simple_ledger(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    as_of: date | None = None,
    through: date | None = None,
    **updates: object,
) -> Ledger:
    return compute_ledger(simple_steps(accounts=accounts, lines=lines, as_of=as_of, through=through, **updates))


def small_saas_store(
    *,
    accounts: Iterable[Mapping[str, object]],
    lines: Iterable[Mapping[str, object]],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
    machine: StateMachine | None = None,
) -> Path:
    """The rows under a store of their own; tables default to the fixture's that the machine's contract has."""
    machine = machine or saas_machine()
    if tables is None:
        names = {c.name for c in contracts(machine)}
        tables = {name: rows for name, rows in saas_tables().items() if name in names}
    return rows_store(machine=machine, accounts=accounts, lines=lines, tables=tables)


def small_saas_steps(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
    as_of: date | None = None,
    through: date | None = None,
    **machine_updates: object,
) -> StepLog:
    machine = saas_machine(**machine_updates)
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    return read(storage=store, machine=machine, as_of=as_of, through=through)


def small_saas_ledger(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
    as_of: date | None = None,
    through: date | None = None,
    **machine_updates: object,
) -> Ledger:
    steps = small_saas_steps(
        accounts=accounts, lines=lines, tables=tables, as_of=as_of, through=through, **machine_updates
    )
    return compute_ledger(steps)


class Translated(BaseModel):
    """A store, the ledger read from it and that ledger translated."""

    store: Path
    local: Ledger
    translated: Ledger


def small_saas_translated(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    rates: Iterable[Row],
    as_of: date | None = None,
    through: date | None = None,
    machine: StateMachine | None = None,
) -> Translated:
    """The rows read with the fixture's price table and these `fx_rates` rows, then translated."""
    machine = machine or saas_machine()
    tables = {"price": read_csv("price.csv"), "fx_rates": [*rates]}
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    local = compute_ledger(read(storage=store, machine=machine, as_of=as_of, through=through))
    translated = metric_trees.translate_ledger(ledger=local, storage=store)
    return Translated(store=store, local=local, translated=translated)


def scaffolded_store(
    path: Path, *, database: Path | None, mapping: SourceMapping | None = None, machine: StateMachine | None = None
) -> Path:
    _ = empty_store(path, database=database)
    _ = scaffold_datasets(machine=machine or saas_machine(), mapping=mapping or saas_mapping(), storage=path)
    return path


TRANSFORM_KINDS = {"intervals_to_changes", "changes_to_days", "changes_to_intervals", "snapshots_to_changes"}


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
