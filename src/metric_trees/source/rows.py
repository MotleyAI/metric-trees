"""Change-log rows that are in no database, read through a temporary DuckDB file and a scaffolded store."""

import datetime as dt
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Mapping
from pathlib import Path

import duckdb
from slayer.async_utils import run_sync  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.models import DatasourceConfig  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.storage.yaml_storage import YAMLStorage  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed

from metric_trees.models import StateMachine
from metric_trees.source.contract import ACCOUNTS, LINES, Contract, FieldType, contracts
from metric_trees.source.reader import read_steps
from metric_trees.source.scaffold import DatasetMapping, SourceMapping, scaffold_datasets
from metric_trees.steps import AccountSnapshot, LineSnapshot, StepLog

DATASOURCE = "rows"
_DUCKDB_TYPES = {
    FieldType.STRING: "VARCHAR",
    FieldType.INTEGER: "BIGINT",
    FieldType.FLOAT: "DOUBLE",
    FieldType.BOOLEAN: "BOOLEAN",
    FieldType.DATE: "DATE",
}
_DEFAULTS: dict[str, object] = {"seq": 0, "stopped": False}

Row = Mapping[str, object]


def read_rows(
    *,
    machine: StateMachine,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    tables: Mapping[str, Iterable[Row]] | None = None,
    as_of: dt.date | None = None,
) -> StepLog:
    """Read flat change-log rows (e.g. `csv.DictReader`): fixed fields plus one column per term or attribute."""
    given = dict(tables or {})
    undeclared = sorted(set(given) - {t.name for t in machine.tables})
    if undeclared:
        raise ValueError(f"Rows given for undeclared table(s) {undeclared}")
    rows = {ACCOUNTS: accounts, LINES: lines} | {t.name: given.get(t.name, ()) for t in machine.tables}
    with tempfile.TemporaryDirectory(prefix="metric-trees-") as tmp:
        database, storage = Path(tmp) / "rows.duckdb", Path(tmp) / "store"
        with duckdb.connect(str(database)) as con:
            for contract in contracts(machine):
                _load(con=con, contract=contract, rows=rows[contract.name])
        store = YAMLStorage(base_dir=str(storage), embeddings=False)
        run_sync(store.save_datasource(DatasourceConfig(name=DATASOURCE, type="duckdb", database=str(database))))
        mapping = SourceMapping(
            datasource=DATASOURCE,
            datasets={
                c.name: DatasetMapping(relation=c.name, columns={f: f for f in c.fields}) for c in contracts(machine)
            },
        )
        _ = scaffold_datasets(machine=machine, mapping=mapping, storage=storage)
        return read_steps(storage=storage, machine=machine, as_of=as_of)


def read_snapshot(
    *,
    machine: StateMachine,
    accounts: Iterable[AccountSnapshot],
    lines: Iterable[LineSnapshot] = (),
    tables: Mapping[str, Iterable[Row]] | None = None,
    as_of: dt.date | None = None,
) -> StepLog:
    """Read period-end snapshots as change rows on each period's first day, with seq 0."""
    accounts, lines = list(accounts), list(lines)
    grain = machine.grain
    for s in [*accounts, *lines]:
        if grain.start(s.period) != s.period:
            raise ValueError(f"Snapshot period {s.period} of {s.account!r} is not the start of a {grain.value}")
    periods: dict[str, set[dt.date]] = defaultdict(set)
    for s in accounts:
        periods[s.account].add(s.period)
    present: dict[tuple[str, str], set[dt.date]] = defaultdict(set)
    for s in lines:
        present[(s.account, s.line)].add(s.period)
    stops = [
        {"account": account, "line": line, "date": after, "stopped": True}
        for (account, line), held in present.items()
        for period in sorted(held)
        if (after := grain.shift(period, 1)) not in held and after in periods[account]
    ]
    return read_rows(
        machine=machine,
        accounts=[{"account": s.account, "date": s.period, "state": s.state, **s.attributes} for s in accounts],
        lines=[
            {"account": s.account, "line": s.line, "date": s.period, "booked_value": s.booked_value}
            | s.terms
            | s.attributes
            for s in lines
        ]
        + stops,
        tables=tables,
        as_of=as_of,
    )


def _load(*, con: duckdb.DuckDBPyConnection, contract: Contract, rows: Iterable[Row]) -> None:
    """The rows as a table typed from the contract; empty strings are nulls."""
    fields = contract.fields
    columns = ", ".join(f'"{f}" {_DUCKDB_TYPES[t]}' for f, t in fields.items())
    _ = con.execute(f'CREATE TABLE "{contract.name}" ({columns})')
    values: list[list[object]] = []
    for i, raw in enumerate(rows):
        row = {k: None if isinstance(v, str) and v == "" else v for k, v in raw.items()}
        unknown = sorted(set(row) - set(fields))
        if unknown:
            raise ValueError(f"{contract.name} row {i}: unknown column(s) {unknown}")
        values.append([_value(row=row, field=f, kind=t) for f, t in fields.items()])
    if values:
        marks = ", ".join("?" for _ in fields)
        _ = con.executemany(f'INSERT INTO "{contract.name}" VALUES ({marks})', values)


def _value(*, row: Mapping[str, object], field: str, kind: FieldType) -> object:
    value = row.get(field)
    if value is None:
        return _DEFAULTS.get(field)
    if kind is FieldType.STRING:
        return str(value)
    return value
