"""The fixture as a DuckDB file, and SLayer store helpers; needs no metric_trees.source."""

import csv
import json
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from pathlib import Path
from typing import cast

import duckdb
from pydantic import BaseModel
from shapes import changes_to_intervals
from slayer.async_utils import run_sync
from slayer.core.enums import DataType
from slayer.core.models import DatasourceConfig, SlayerDataset
from slayer.storage.yaml_storage import YAMLStorage

SAAS = Path(__file__).parent.parent / "examples" / "saas"
SAAS_STORE = SAAS / "store"
SAAS_DB_VARIABLE = "METRIC_TREES_SAAS_DB"
_CSV_TYPES = {
    "account_changes": {"date": "DATE", "seq": "BIGINT", "recorded_at": "DATE"},
    "line_changes": {
        "date": "DATE",
        "seq": "BIGINT",
        "stopped": "BOOLEAN",
        "recorded_at": "DATE",
        "booked_value": "DOUBLE",
        "seats": "DOUBLE",
        "discount": "DOUBLE",
        "custom_seat_price": "DOUBLE",
    },
    "price": {"base_fee": "DOUBLE", "seat_price": "DOUBLE"},
    "fx_rates": {"valid_from": "DATE", "recorded_at": "DATE", "rate": "DOUBLE"},
}
_SLAYER_TYPES = {
    "VARCHAR": "String",
    "BIGINT": "Integer",
    "DOUBLE": "Float",
    "BOOLEAN": "Boolean",
    "DATE": "Date",
    "TIMESTAMP": "DateTime",
}
LINE_KEYS = ["account", "line"]
LINE_LEVELS = ["booked_value", "seats", "discount", "custom_seat_price", "product", "tier", "price_version"]
_CSV_FILES = {
    "account_changes": "accounts.csv",
    "line_changes": "lines.csv",
    "price": "price.csv",
    "fx_rates": "fx_rates.csv",
}


class Place(BaseModel):
    """A store and the DuckDB file its `saas` datasource reads."""

    store: Path
    database: Path


def read_csv(name: str) -> list[dict[str, str]]:
    with (SAAS / name).open(newline="") as f:
        return list(csv.DictReader(f))


def saas_database(path: Path, *, rename: Callable[[str], str] = lambda name: name) -> Path:
    """The fixture's CSVs as DuckDB tables `account_changes`, `line_changes`, `price` and `fx_rates`, names passed
    through `rename` (relations and columns alike)."""
    with duckdb.connect(str(path)) as con:
        for relation, name in _CSV_FILES.items():
            types = ", ".join(f"'{c}': '{t}'" for c, t in _CSV_TYPES[relation].items())
            columns = read_csv(name)[0].keys()
            select = ", ".join(f'"{c}" AS "{rename(c)}"' for c in columns)
            _ = con.execute(
                f'CREATE TABLE "{rename(relation)}" AS SELECT {select} '
                + f"FROM read_csv('{SAAS / name}', header = true, types = {{{types}}})"
            )
    return path


def empty_store(path: Path, *, database: Path | None = None) -> Path:
    """A YAML store holding only the DuckDB datasource `saas` (none when `database` is None)."""
    storage = YAMLStorage(base_dir=str(path))
    if database is not None:
        run_sync(storage.save_datasource(DatasourceConfig(name="saas", type="duckdb", database=str(database))))
    return path


def dataset(store: Path, name: str) -> SlayerDataset | None:
    return run_sync(YAMLStorage(base_dir=str(store)).get_dataset(name))


def edit_dataset(store: Path, name: str, edit: Callable[[SlayerDataset], SlayerDataset]) -> None:
    """Replace a dataset by `edit` of it; a renamed one replaces the old name."""
    storage = YAMLStorage(base_dir=str(store))
    old = run_sync(storage.get_dataset(name))
    assert old is not None, name
    new = edit(old)
    if new.name != name:
        _ = run_sync(storage.delete_dataset(name))
    run_sync(storage.save_dataset(new))


def retype_fields(store: Path, *fields: str, dataset: str, datatype: DataType) -> None:
    """Declare another datatype for the named fields of a dataset."""

    def edit(d: SlayerDataset) -> SlayerDataset:
        assert set(fields) <= {f.name for f in d.fields}, fields
        retyped = [f.model_copy(update={"datatype": datatype}) if f.name in fields else f for f in d.fields]
        return d.model_copy(update={"fields": retyped})

    edit_dataset(store, dataset, edit)


def undeclare_fields(store: Path, name: str, *, rewrite: Mapping[str, str] | None = None) -> None:
    """Store a query-backed dataset without declared fields, each `rewrite` key in its definition's JSON replaced."""
    storage = YAMLStorage(base_dir=str(store))
    old = run_sync(storage.get_dataset(name))
    assert old is not None, name
    assert old.source_queries, name
    text = old.model_dump_json(exclude={"fields"})
    for before, after in (rewrite or {}).items():
        assert before in text, before
        text = text.replace(before, after)
    data = cast(dict[str, object], json.loads(text))
    run_sync(storage.save_dataset(SlayerDataset.model_validate(data)))
    stored = run_sync(storage.get_dataset(name))
    assert stored is not None, name
    assert stored.fields == [], name


def declare_grouping_fields(store: Path, *fields: Mapping[str, str]) -> None:
    """Declare grouping fields (name, datatype, expression) in the `meta` of the store's `account_changes` dataset."""
    declared = {"metric_trees": {"account_periods": {"fields": [dict(f) for f in fields]}}}
    edit_dataset(store, "account_changes", lambda d: d.model_copy(update={"meta": (d.meta or {}) | declared}))


def size_field(*, large: float = 100) -> dict[str, str]:
    """The grouping field `size`: `large` from that value at period start, else `small`."""
    expression = f"CASE WHEN value >= {large} THEN 'large' ELSE 'small' END"
    return {"name": "size", "datatype": "String", "expression": expression}


def delete_dataset(store: Path, name: str) -> None:
    assert run_sync(YAMLStorage(base_dir=str(store)).delete_dataset(name)), name


def save_dataset(store: Path, definition: dict[str, object]) -> None:
    run_sync(YAMLStorage(base_dir=str(store)).save_dataset(SlayerDataset.model_validate(definition)))


def table_rows(database: Path, relation: str) -> list[dict[str, object]]:
    """A table's rows keyed by column name, typed as DuckDB returns them."""
    with duckdb.connect(str(database), read_only=True) as con:
        cursor = con.execute(f'SELECT * FROM "{relation}"')
        names = [c[0] for c in cursor.description or []]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def plain_dataset(store: Path, *, name: str, relation: str, columns: Mapping[str, str]) -> None:
    """A dataset over a table as ingesting it would give: a field per column (name → DuckDB type), nothing derived."""
    fields = [{"name": c, "datatype": _SLAYER_TYPES[t]} for c, t in columns.items()]
    save_dataset(
        store, {"name": name, "data_source": "saas", "source": f'SELECT * FROM "{relation}"', "fields": fields}
    )


def table_dataset(
    store: Path, *, database: Path, name: str, columns: Mapping[str, str], rows: Iterable[Mapping[str, object]] = ()
) -> None:
    """Load the rows as the DuckDB table `name` (columns: name → DuckDB type) and save a plain dataset over it."""
    declared = ", ".join(f'"{c}" {t}' for c, t in columns.items())
    with duckdb.connect(str(database)) as con:
        _ = con.execute(f'CREATE TABLE "{name}" ({declared})')
        values = [[row.get(c) for c in columns] for row in rows]
        if values:
            _ = con.executemany(f'INSERT INTO "{name}" VALUES ({", ".join("?" for _ in columns)})', values)
    plain_dataset(store, name=name, relation=name, columns=columns)


def fixture_dataset(store: Path, *, name: str, relation: str) -> None:
    """A plain dataset over one of the fixture's tables, every column a field."""
    plain_dataset(store, name=name, relation=relation, columns=fixture_columns(relation))


def fixture_columns(relation: str) -> dict[str, str]:
    """Column name → DuckDB type of one of the fixture's tables."""
    columns = read_csv(_CSV_FILES[relation])[0].keys()
    return {c: _CSV_TYPES[relation].get(c, "VARCHAR") for c in columns}


def line_changes() -> list[dict[str, object]]:
    """The fixture's line change rows, typed."""
    types = fixture_columns("line_changes")
    return [{c: _typed(v, kind=types[c]) for c, v in row.items()} for row in read_csv("lines.csv")]


def line_intervals() -> list[dict[str, object]]:
    """The fixture's line history as intervals of `valid_from` and `valid_to`, every recorded row counted."""
    entry = {"keys": LINE_KEYS, "date": "date", "seq": "seq", "levels": LINE_LEVELS, "stopped": "stopped"}
    return changes_to_intervals(line_changes(), entry=entry)


def interval_columns() -> dict[str, str]:
    """Column name → DuckDB type of `line_intervals` rows."""
    types = fixture_columns("line_changes")
    ends = {"valid_from": "DATE", "valid_to": "DATE"}
    return {c: types[c] for c in LINE_KEYS} | ends | {c: types[c] for c in LINE_LEVELS}


def _typed(value: str, *, kind: str) -> object:
    if value == "":
        return None
    if kind == "DATE":
        return date.fromisoformat(value)
    if kind == "BOOLEAN":
        return value == "true"
    return {"BIGINT": int, "DOUBLE": float, "VARCHAR": str}[kind](value)


def fixture_place(path: Path, *, database: Path) -> Place:
    """A store over a copy of the fixture database, holding the plain dataset `raw_lines` over its line changes."""
    copy = path / "saas.duckdb"
    _ = copy.write_bytes(database.read_bytes())
    store = empty_store(path / "store", database=copy)
    fixture_dataset(store, name="raw_lines", relation="line_changes")
    return Place(store=store, database=copy)


def store_files(store: Path) -> dict[str, bytes]:
    """Every file of the store by relative path, for telling whether a call changed it."""
    return {str(f.relative_to(store)): f.read_bytes() for f in sorted(store.rglob("*")) if f.is_file()}


def tables(database: Path) -> list[str]:
    with duckdb.connect(str(database), read_only=True) as con:
        rows = cast(list[tuple[object, ...]], con.execute("SHOW TABLES").fetchall())
        return sorted(str(row[0]) for row in rows)
