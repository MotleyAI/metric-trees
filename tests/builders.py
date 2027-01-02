"""Fixture loaders, change-log row helpers and small machines shared by the tests."""

import atexit
import json
import re
import shutil
import tempfile
from collections.abc import Iterable, Mapping
from datetime import date
from itertools import product
from pathlib import Path
from typing import cast

import duckdb
from pydantic import BaseModel
from slayer.async_utils import run_sync
from slayer.core.models import DatasourceConfig
from slayer.storage.yaml_storage import YAMLStorage
from stores import (
    LINE_KEYS,
    LINE_LEVELS,
    SAAS,
    SAAS_STORE,
    Place,
    empty_store,
    read_csv,
    save_dataset,
    table_dataset,
)

import metric_trees
from metric_trees import (
    AccountChange,
    Attribute,
    Combination,
    Grain,
    Ledger,
    Level,
    LineChange,
    Lines,
    LineStep,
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


def read(
    *,
    storage: Path,
    machine: StateMachine,
    as_of: date | None,
    through: date | None,
    transition_paths: bool = False,
    period_steps: bool = False,
) -> StepLog:
    """`read_steps`, passing `through`, `transition_paths` and `period_steps` only when given."""
    if period_steps:
        return read_steps(
            storage=storage,
            machine=machine,
            as_of=as_of,
            through=through,
            transition_paths=transition_paths,
            period_steps=True,
        )
    if transition_paths:
        return read_steps(storage=storage, machine=machine, as_of=as_of, through=through, transition_paths=True)
    if through is None:
        return read_steps(storage=storage, machine=machine, as_of=as_of)
    return read_steps(storage=storage, machine=machine, as_of=as_of, through=through)


def saas_rows_store(**machine_updates: object) -> Path:
    """The fixture's CSV rows under a store of their own, for machine variants the checked-in store cannot serve."""
    machine = saas_machine(**machine_updates)
    return small_saas_store(
        accounts=read_csv("accounts.csv"), lines=read_csv("lines.csv"), tables=None, machine=machine
    )


_STEPS: dict[tuple[date | None, date | None, bool, bool, str], StepLog] = {}
_STORES: dict[str, Path] = {}


def saas_steps(
    *,
    as_of: date | None = None,
    through: date | None = None,
    transition_paths: bool = False,
    period_steps: bool = False,
    **machine_updates: object,
) -> StepLog:
    """The fixture read through its checked-in store, or through a store of its own when machine updates change the
    contract; cached per as_of, through, transition_paths, period_steps and updates."""
    updates = repr(sorted(machine_updates.items()))
    key = (as_of, through, transition_paths, period_steps, updates)
    if key not in _STEPS:
        machine = saas_machine(**machine_updates)
        store = SAAS_STORE
        if contracts(machine) != contracts(saas_machine()):
            if updates not in _STORES:
                _STORES[updates] = saas_rows_store(**machine_updates)
            store = _STORES[updates]
        _STEPS[key] = read(
            storage=store,
            machine=machine,
            as_of=as_of,
            through=through,
            transition_paths=transition_paths,
            period_steps=period_steps,
        )
    return _STEPS[key]


_LEDGERS: dict[tuple[date | None, date | None, bool, bool, str], Ledger] = {}


def saas_ledger(
    *,
    as_of: date | None = None,
    through: date | None = None,
    transition_paths: bool = False,
    period_steps: bool = False,
    **machine_updates: object,
) -> Ledger:
    """The fixture's ledger in each account's currency, cached like `saas_steps`."""
    key = (as_of, through, transition_paths, period_steps, repr(sorted(machine_updates.items())))
    if key not in _LEDGERS:
        steps = saas_steps(
            as_of=as_of,
            through=through,
            transition_paths=transition_paths,
            period_steps=period_steps,
            **machine_updates,
        )
        _LEDGERS[key] = compute_ledger(steps)
    return _LEDGERS[key]


_TRANSLATED: dict[tuple[date | None, bool], Ledger] = {}


def saas_translated(*, as_of: date | None = None, period_steps: bool = False) -> Ledger:
    """The fixture's ledger translated into the reporting currency through its checked-in store."""
    key = (as_of, period_steps)
    if key not in _TRANSLATED:
        local = saas_ledger(as_of=as_of, period_steps=period_steps)
        _TRANSLATED[key] = metric_trees.translate_ledger(ledger=local, storage=SAAS_STORE)
    return _TRANSLATED[key]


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
    transition_paths: bool = False,
    period_steps: bool = False,
    **updates: object,
) -> StepLog:
    machine = simple_machine(**updates)
    store = rows_store(machine=machine, accounts=accounts, lines=lines)
    return read(
        storage=store,
        machine=machine,
        as_of=as_of,
        through=through,
        transition_paths=transition_paths,
        period_steps=period_steps,
    )


def simple_ledger(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    as_of: date | None = None,
    through: date | None = None,
    transition_paths: bool = False,
    period_steps: bool = False,
    **updates: object,
) -> Ledger:
    steps = simple_steps(
        accounts=accounts,
        lines=lines,
        as_of=as_of,
        through=through,
        transition_paths=transition_paths,
        period_steps=period_steps,
        **updates,
    )
    return compute_ledger(steps)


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
    transition_paths: bool = False,
    period_steps: bool = False,
    **machine_updates: object,
) -> StepLog:
    machine = saas_machine(**machine_updates)
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    return read(
        storage=store,
        machine=machine,
        as_of=as_of,
        through=through,
        transition_paths=transition_paths,
        period_steps=period_steps,
    )


def small_saas_ledger(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
    as_of: date | None = None,
    through: date | None = None,
    transition_paths: bool = False,
    period_steps: bool = False,
    **machine_updates: object,
) -> Ledger:
    steps = small_saas_steps(
        accounts=accounts,
        lines=lines,
        tables=tables,
        as_of=as_of,
        through=through,
        transition_paths=transition_paths,
        period_steps=period_steps,
        **machine_updates,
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
    transition_paths: bool = False,
    period_steps: bool = False,
) -> Translated:
    """The rows read with the fixture's price table and these `fx_rates` rows, then translated."""
    machine = machine or saas_machine()
    tables = {"price": read_csv("price.csv"), "fx_rates": [*rates]}
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    steps = read(
        storage=store,
        machine=machine,
        as_of=as_of,
        through=through,
        transition_paths=transition_paths,
        period_steps=period_steps,
    )
    local = compute_ledger(steps)
    translated = metric_trees.translate_ledger(ledger=local, storage=store)
    return Translated(store=store, local=local, translated=translated)


def scaffolded_store(
    path: Path, *, database: Path | None, mapping: SourceMapping | None = None, machine: StateMachine | None = None
) -> Path:
    _ = empty_store(path, database=database)
    _ = scaffold_datasets(machine=machine or saas_machine(), mapping=mapping or saas_mapping(), storage=path)
    return path


def dataset_backed_store(path: Path, *, machine: StateMachine, rows: dict[str, list[Row]]) -> Path:
    """Each contract dataset's rows as a `src_<name>` table of `src_<field>` columns, a `raw_<name>` dataset renaming
    them to `raw_<field>`, and the contract scaffolded over those datasets."""
    database = path / "source.duckdb"
    datasets: dict[str, DatasetMapping] = {}
    store = empty_store(path / "store", database=database)
    with duckdb.connect(str(database)) as con:
        for contract in contracts(machine):
            fields = list(contract.fields)
            declared = ", ".join(f"src_{f} {_DUCKDB_TYPES[k]}" for f, k in contract.fields.items())
            _ = con.execute(f"CREATE TABLE src_{contract.name} ({declared})")
            values = [[row.get(f) for f in fields] for row in rows.get(contract.name, [])]
            if values:
                marks = ", ".join("?" for _ in fields)
                _ = con.executemany(f"INSERT INTO src_{contract.name} VALUES ({marks})", values)
            select = ", ".join(f"src_{f} AS raw_{f}" for f in fields)
            save_dataset(
                store,
                {
                    "name": f"raw_{contract.name}",
                    "data_source": "saas",
                    "source": f"SELECT {select} FROM src_{contract.name}",
                    "fields": [{"name": f"raw_{f}"} for f in fields],
                },
            )
            datasets[contract.name] = DatasetMapping(
                dataset=f"raw_{contract.name}", columns={f: f"raw_{f}" for f in fields}
            )
    _ = scaffold_datasets(machine=machine, mapping=SourceMapping(datasource="saas", datasets=datasets), storage=store)
    return store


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


# Machines and rows for state changes explained by a path of transitions


def funnel_transitions(machine: StateMachine) -> list[Transition]:
    """The machine's transitions without `purchase`, so lead reaches active only through trial."""
    return [t for t in machine.transitions if t.name != "purchase"]


def saas_funnel_machine() -> StateMachine:
    return saas_machine(transitions=funnel_transitions(saas_machine()))


def tied_machine() -> StateMachine:
    """The simple machine where lead reaches active only through `demo` or `trial`, both two steps long."""
    machine = simple_machine()
    demo = [
        Transition(name="demo_start", source="lead", target="demo"),
        Transition(name="demo_conversion", source="demo", target="active", movement=Movement.NEW),
    ]
    transitions = [*funnel_transitions(machine), *demo]
    return simple_machine(states=[*machine.states, State(name="demo")], transitions=transitions)


def two_valued_machine() -> StateMachine:
    """Valued `monthly` and `annual`, joined only through `churned`."""
    return simple_machine(
        states=[State(name="lead"), State(name="monthly", valued=True), State(name="annual", valued=True)]
        + [State(name="churned")],
        transitions=[
            Transition(name="purchase", source="lead", target="monthly", movement=Movement.NEW),
            Transition(name="cancel", source="monthly", target="churned", movement=Movement.CHURN),
            Transition(name="win_back", source="churned", target="annual", movement=Movement.REACTIVATION),
        ],
    )


def valued_run_machine() -> StateMachine:
    """Valued `monthly` → `annual` → `enterprise`, with no movements declared, and `annual` → `churned`."""
    valued = [State(name=n, valued=True) for n in ("monthly", "annual", "enterprise")]
    return simple_machine(
        states=[State(name="lead"), *valued, State(name="churned")],
        transitions=[
            Transition(name="purchase", source="lead", target="monthly", movement=Movement.NEW),
            Transition(name="to_annual", source="monthly", target="annual"),
            Transition(name="to_enterprise", source="annual", target="enterprise"),
            Transition(name="cancel", source="annual", target="churned", movement=Movement.CHURN),
        ],
    )


def priced_line(*, on: date, value: float, seq: int = 0) -> Row:
    """A simple-machine line worth `value`: no base, 10 per seat."""
    return simple_line(on=on, seq=seq, base=0, seats=value / 10)


JAN_5, JAN_20, FEB_10, MAR_10 = date(2026, 1, 5), date(2026, 1, 20), date(2026, 2, 10), date(2026, 3, 10)


def path_rows() -> tuple[list[Row], list[Row]]:
    """Accounts whose state changes the funnel machine explains only by paths: p1 (USD) lead → active (+30), then +10
    seats; p2 trial → churned; p3 first seen active (+40), suspended, then suspended → churned; p4 lead → churned,
    then won back (+30)."""
    accounts = [
        saas_account(account="p1", on=JAN_5, state="lead", currency="USD", region="americas"),
        saas_account(account="p1", on=JAN_20, state="active", currency="USD", region="americas"),
        saas_account(account="p2", on=JAN_5, state="trial"),
        saas_account(account="p2", on=FEB_10, state="churned"),
        saas_account(account="p3", on=JAN_5, state="active"),
        saas_account(account="p3", on=FEB_10, state="suspended"),
        saas_account(account="p3", on=MAR_10, state="churned"),
        saas_account(account="p4", on=JAN_5, state="lead"),
        saas_account(account="p4", on=JAN_20, state="churned"),
        saas_account(account="p4", on=MAR_10, state="active"),
    ]
    lines = [
        saas_line(account="p1", on=JAN_5, seats=1),
        saas_line(account="p1", on=FEB_10, seats=2),
        saas_line(account="p2", on=JAN_5, seats=3),
        saas_line(account="p3", on=JAN_5, seats=2),
        saas_line(account="p4", on=JAN_5, seats=1),
    ]
    return accounts, lines


def path_ledger() -> Ledger:
    """`path_rows` read under the funnel machine with transition paths accepted."""
    accounts, lines = path_rows()
    return small_saas_ledger(
        accounts=accounts, lines=lines, transition_paths=True, transitions=funnel_transitions(saas_machine())
    )


def path_translated() -> Translated:
    """`path_ledger` translated, the USD rate falling from 1.25 to 1 in February."""
    accounts, lines = path_rows()
    rates = [*eur_rates(), fx_row(valid_from=date(2025, 1, 1), rate=1.25), fx_row(valid_from=FEB, rate=1.0)]
    return small_saas_translated(
        accounts=accounts, lines=lines, rates=rates, machine=saas_funnel_machine(), transition_paths=True
    )


# Period snapshots mapped through `snapshots_to_changes`


def snapshot_columns(machine: StateMachine) -> tuple[dict[str, str], dict[str, str]]:
    """Column → DuckDB type of the account and line snapshot tables: the change log's fields without seq, stopped
    and recorded_at."""
    accounts, lines = contracts(machine)[:2]
    generated = {"seq", "stopped", "recorded_at"}
    return (
        {f: _DUCKDB_TYPES[t] for f, t in accounts.fields.items() if f not in generated},
        {f: _DUCKDB_TYPES[t] for f, t in lines.fields.items() if f not in generated},
    )


def snapshot_levels(machine: StateMachine) -> tuple[list[str], list[str]]:
    """The levels of the account and line snapshot entries."""
    account_columns, line_columns = snapshot_columns(machine)
    return (
        [c for c in account_columns if c not in ("account", "date")],
        [c for c in line_columns if c not in ("account", "line", "date")],
    )


def snapshot_entries(machine: StateMachine, *, within: Mapping[str, object] | None = None) -> list[Row]:
    """The account snapshot entry, and the line snapshot entry within the account snapshots."""
    account_levels, line_levels = snapshot_levels(machine)
    kind = "snapshots_to_changes"
    account: Row = {"name": "account_log", "kind": kind, "dataset": "account_snaps", "keys": ["account"]}
    line: Row = {"name": "line_log", "kind": kind, "dataset": "line_snaps", "keys": ["account", "line"]}
    line["within"] = {"dataset": "account_snaps", "keys": ["account"], "date": "date"} | dict(within or {})
    return [account | {"date": "date", "levels": account_levels}, line | {"date": "date", "levels": line_levels}]


def snapshot_mapping(machine: StateMachine, *, within: Mapping[str, object] | None = None) -> SourceMapping:
    """The fixture's mapping with the change log contract datasets over the snapshot transforms."""
    account_levels, line_levels = snapshot_levels(machine)
    mapping = cast(dict[str, object], json.loads((SAAS / "mapping.json").read_text()))
    datasets = cast(dict[str, object], mapping["datasets"])
    mapping["transforms"] = snapshot_entries(machine, within=within)
    account_fields = ["account", "date", "seq", *account_levels]
    line_fields = ["account", "line", "date", "seq", "stopped", *line_levels]
    datasets["account_changes"] = {"dataset": "account_log", "columns": {f: f for f in account_fields}}
    datasets["line_changes"] = {"dataset": "line_log", "columns": {f: f for f in line_fields}}
    return SourceMapping.model_validate(mapping)


def snapshot_store(
    place: Place,
    *,
    machine: StateMachine,
    accounts: Iterable[Mapping[str, object]],
    lines: Iterable[Mapping[str, object]],
) -> None:
    """Load the snapshot rows and scaffold the machine's contract over the snapshot transforms."""
    account_columns, line_columns = snapshot_columns(machine)
    table_dataset(place.store, database=place.database, name="account_snaps", columns=account_columns, rows=accounts)
    table_dataset(place.store, database=place.database, name="line_snaps", columns=line_columns, rows=lines)
    _ = scaffold_datasets(machine=machine, mapping=snapshot_mapping(machine), storage=place.store)


def saas_snapshot_accounts(*dates: date, account: str = "a1", state: str = "active") -> list[Row]:
    attributes: Row = {"currency": "EUR", "region": "emea", "payment_period": "monthly"}
    return [{"account": account, "date": d, "state": state} | attributes for d in dates]


def saas_snapshot_line(on: date, *, seats: float = 1, account: str = "a1") -> Row:
    terms: Row = {"seats": seats, "discount": 0, "custom_seat_price": None}
    return (
        {"account": account, "line": "l1", "date": on}
        | terms
        | {"product": "core", "tier": "basic", "price_version": "v1"}
    )


JAN_31, FEB_28 = date(2026, 1, 31), date(2026, 2, 28)


def trial_to_churned_snapshots(place: Place) -> None:
    """Fixture-machine snapshots of `a1`: trial on Jan 31, churned on Feb 28, its line worth 50 on both."""
    accounts = [*saas_snapshot_accounts(JAN_31, state="trial"), *saas_snapshot_accounts(FEB_28, state="churned")]
    lines = [saas_snapshot_line(JAN_31, seats=3), saas_snapshot_line(FEB_28, seats=3)]
    snapshot_store(place, machine=saas_machine(), accounts=accounts, lines=lines)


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


# A machine whose lines are priced by a lookup table, for ordered attribution and period reads


OLD = date(2025, 1, 1)
MAR_31 = date(2026, 3, 31)
MAR_3, MAR_5, MAR_20, MAR_25 = date(2026, 3, 3), date(2026, 3, 5), date(2026, 3, 20), date(2026, 3, 25)
LEVER_KEYS = ("product", "tier", "price_version")


def lever_machine(*, dated: bool = True, **updates: object) -> StateMachine:
    """The simple machine's states with declared lines worth seat_price × seats × (1 − discount), the seat price from a
    `list_price` table keyed by product and tier (endogenous) and price_version (controlled)."""
    lines = Lines(
        added=LineChange(name="line_added"),
        stopped=LineChange(name="line_stopped"),
        migration=LineChange(name="migration"),
    )
    fields: dict[str, object] = {
        "lines": lines,
        "value_terms": [
            Term(name="seats", role=Role.ENDOGENOUS),
            Term(name="discount", role=Role.CONTROLLED),
            Term(name="seat_price", lookup=Lookup(table="list_price", column="seat_price")),
        ],
        "value": "seat_price * seats * (1 - discount)",
        "attributes": [
            Attribute(name="region", level=Level.ACCOUNT),
            Attribute(name="product", role=Role.ENDOGENOUS),
            Attribute(name="tier", role=Role.ENDOGENOUS),
            Attribute(name="price_version", role=Role.CONTROLLED),
        ],
        "tables": [
            LookupTable(
                name="list_price", keys=[*LEVER_KEYS], columns=["seat_price"], dated=dated, role=Role.CONTROLLED
            )
        ],
    }
    return simple_machine(**(fields | updates))


def lever_account(*, account: str = "a1", on: date, state: str = "active", region: str = "emea") -> Row:
    return acct(account=account, on=on, state=state, attributes={"region": region})


def lever_line(
    *,
    account: str = "a1",
    line: str = "l1",
    on: date,
    seats: float = 5,
    discount: float = 0,
    product: str = "core",
    tier: str = "basic",
    price_version: str = "v1",
    recorded_at: date | None = None,
) -> Row:
    """A line change row of the lever machine."""
    return {
        "account": account,
        "line": line,
        "date": on,
        "seq": 0,
        "stopped": False,
        "recorded_at": recorded_at,
        "seats": seats,
        "discount": discount,
        "product": product,
        "tier": tier,
        "price_version": price_version,
    }


def list_price(
    *,
    price: float,
    tier: str = "basic",
    valid_from: date | None = OLD,
    product: str = "core",
    price_version: str = "v1",
) -> Row:
    """A `list_price` row; undated when `valid_from` is None."""
    row: Row = {"product": product, "tier": tier, "price_version": price_version, "seat_price": price}
    return row if valid_from is None else row | {"valid_from": valid_from}


def lever_store(*, accounts: Iterable[Row], lines: Iterable[Row], prices: Iterable[Row], dated: bool = True) -> Path:
    return rows_store(machine=lever_machine(dated=dated), accounts=accounts, lines=lines, tables={"list_price": prices})


def lever_reads(
    *, accounts: Iterable[Row], lines: Iterable[Row], prices: Iterable[Row], as_of: date | None = None
) -> tuple[Ledger, Ledger]:
    """The event ledger and the period ledger of one lever store."""
    machine = lever_machine()
    store = lever_store(accounts=accounts, lines=lines, prices=prices)
    event = compute_ledger(read(storage=store, machine=machine, as_of=as_of, through=None))
    period = compute_ledger(read(storage=store, machine=machine, as_of=as_of, through=None, period_steps=True))
    return event, period


# Hand-made step logs


def lever_step(
    *,
    on: date,
    account: str = "a1",
    line: str = "l1",
    seats: float = 5,
    discount: float = 0,
    product: str = "core",
    tier: str = "basic",
    price_version: str = "v1",
    price: float = 10,
    stopped: bool = False,
) -> LineStep:
    """A lever-machine line step whose `list_price` row holds `price`."""
    if stopped:
        return LineStep(account=account, line=line, date=on, stopped=True)
    return LineStep(
        account=account,
        line=line,
        date=on,
        terms={"seats": seats, "discount": discount},
        attributes={"product": product, "tier": tier, "price_version": price_version},
        lookups={"list_price": {"seat_price": price}},
    )


def lever_mix(
    *,
    on: date,
    price: float,
    tier: str = "basic",
    product: str = "core",
    price_version: str = "v1",
    starting: bool = False,
    account: str = "a1",
    line: str = "l1",
) -> Combination:
    """A `list_price` row at a mix of a step's keys; `starting` marks a period step's starting row."""
    return Combination(
        account=account,
        line=line,
        date=on,
        table="list_price",
        keys={"product": product, "tier": tier, "price_version": price_version},
        columns={"seat_price": price},
        starting=starting,
    )


def change(
    *, on: date, state: str, states: Iterable[str] = (), account: str = "a1", **attributes: str
) -> AccountChange:
    held: dict[str, str | None] = {**attributes}
    return AccountChange(account=account, date=on, state=state, states=[*states], attributes=held)


# One lookup table in every shape: keyed or keyless, dated or undated, keys of either level or both

SHAPE_KEYS: dict[str, list[str]] = {"line": ["tier"], "account": ["region"], "mixed": ["region", "tier"], "keyless": []}
KEY_PRICES = {"emea": 100, "apac": 200, "basic": 1, "pro": 2}  # a row's price is the sum over its keys
KEYLESS_PRICE = 5
LATER_PRICE = 10  # added by the version of a dated table's rows that starts on MAR_10
KEY_VALUES = {"region": ["emea", "apac"], "tier": ["basic", "pro"]}


def shape_machine(*, keys: str, dated: bool, grain: Grain = Grain.MONTH) -> StateMachine:
    """The lever machine with `list_price` keyed by `SHAPE_KEYS[keys]`."""
    table = LookupTable(
        name="list_price", keys=SHAPE_KEYS[keys], columns=["seat_price"], dated=dated, role=Role.CONTROLLED
    )
    return lever_machine(tables=[table], grain=grain)


def shape_price(*values: str, later: bool = False) -> float:
    return (sum(KEY_PRICES[v] for v in values) if values else KEYLESS_PRICE) + (LATER_PRICE if later else 0)


def shape_prices(*, keys: str, dated: bool) -> list[Row]:
    """A row per combination of the keys' values; dated, a version from `OLD` and a dearer one from `MAR_10`."""
    names = SHAPE_KEYS[keys]
    rows: list[Row] = []
    for values in product(*(KEY_VALUES[k] for k in names)):
        held: Row = dict(zip(names, values, strict=True))
        if not dated:
            rows.append(held | {"seat_price": shape_price(*values)})
            continue
        rows.append(held | {"valid_from": OLD, "seat_price": shape_price(*values)})
        rows.append(held | {"valid_from": MAR_10, "seat_price": shape_price(*values, later=True)})
    return rows


def shape_steps(*, keys: str, dated: bool, period_steps: bool) -> StepLog:
    """An account moving from emea to apac on MAR_5, its line from basic to pro on MAR_20."""
    machine = shape_machine(keys=keys, dated=dated)
    store = rows_store(
        machine=machine,
        accounts=[lever_account(on=JAN), lever_account(on=MAR_5, region="apac")],
        lines=[lever_line(on=JAN, seats=1), lever_line(on=MAR_20, seats=1, tier="pro")],
        tables={"list_price": shape_prices(keys=keys, dated=dated)},
    )
    return read(storage=store, machine=machine, as_of=None, through=None, period_steps=period_steps)


# A cohort anchored on an earlier state


def anchored_machine(
    *,
    base: StateMachine | None = None,
    anchor: str | None = "trial",
    direct: bool = False,
    retrial: bool = False,
    late: Mapping[str, object] | None = None,
) -> StateMachine:
    """The machine (the simple one by default) with the state `expired`, `trial_expiry` (trial → expired) and
    `late_conversion` (expired → active, anchored on `anchor`, `late` merged in), both entry-cohort; `direct` adds
    `lead_expiry` (lead → expired) and `retrial` adds `retrial` (expired → trial)."""
    data: dict[str, object] = (base or simple_machine()).model_dump()
    cohort: Row = {"rate_basis": "entry_cohort"}
    conversion: Row = {"name": "late_conversion", "source": "expired", "target": "active", "movement": "new"}
    added: list[Row] = [
        {"name": "trial_expiry", "source": "trial", "target": "expired"} | cohort,
        conversion | cohort | ({} if anchor is None else {"anchor": anchor}) | dict(late or {}),
    ]
    if direct:
        added.append({"name": "lead_expiry", "source": "lead", "target": "expired"})
    if retrial:
        added.append({"name": "retrial", "source": "expired", "target": "trial"})
    data["states"] = [*cast(list[object], data["states"]), {"name": "expired"}]
    data["transitions"] = [*cast(list[object], data["transitions"]), *added]
    return StateMachine.model_validate(data)


def anchored_funnel_machine() -> StateMachine:
    """The anchored machine where lead reaches active only through trial and expired."""
    machine = anchored_machine()
    kept = [t for t in machine.transitions if t.name not in ("purchase", "conversion")]
    return StateMachine.model_validate(machine.model_dump() | {"transitions": kept})


def history(account: str, *changes: tuple[date, str], region: str = "emea") -> list[Row]:
    """Simple-machine account change rows: the account in each state from its date."""
    return [acct(account=account, on=on, state=state, attributes={"region": region}) for on, state in changes]


def trial_rows(*, last_region: str = "emea") -> tuple[list[Row], list[Row]]:
    """Three accounts starting a trial in January, each with a line worth 200: `t0` converts in January, `t1` and
    `t2` (in `last_region`) expire in February, and `t1` converts in April."""
    accounts = [
        *history("t0", (JAN_5, "trial"), (JAN_20, "active")),
        *history("t1", (JAN_5, "trial"), (FEB_10, "expired"), (date(2026, 4, 10), "active")),
        *history("t2", (JAN_5, "trial"), (FEB_10, "expired"), region=last_region),
    ]
    return accounts, [simple_line(account=a, on=JAN_5) for a in ("t0", "t1", "t2")]


def unanchored_rows(*, converts: bool = True) -> tuple[list[Row], list[Row]]:
    """`x`, with a line worth 70, that goes from lead straight to expired in March and, when `converts`, to active in
    April, never having entered trial."""
    changes = [(JAN_5, "lead"), (MAR_10, "expired"), *([(date(2026, 4, 10), "active")] if converts else [])]
    return history("x", *changes), [simple_line(account="x", on=JAN_5, base=70, seats=0)]
