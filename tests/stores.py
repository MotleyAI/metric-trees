"""The fixture as a DuckDB file, and SLayer store helpers; needs no metric_trees.source."""

import csv
from collections.abc import Callable
from pathlib import Path

import duckdb
from slayer.async_utils import run_sync  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.models import DatasourceConfig, SlayerDataset  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.storage.yaml_storage import YAMLStorage  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed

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
    "fx": {"valid_from": "DATE", "recorded_at": "DATE", "rate": "DOUBLE"},
}
_CSV_FILES = {"account_changes": "accounts.csv", "line_changes": "lines.csv", "price": "price.csv", "fx": "fx.csv"}


def read_csv(name: str) -> list[dict[str, str]]:
    with (SAAS / name).open(newline="") as f:
        return list(csv.DictReader(f))


def saas_database(path: Path, *, rename: Callable[[str], str] = lambda name: name) -> Path:
    """The fixture's CSVs as DuckDB tables `account_changes`, `line_changes`, `price` and `fx`, names passed through
    `rename` (relations and columns alike)."""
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


def delete_dataset(store: Path, name: str) -> None:
    assert run_sync(YAMLStorage(base_dir=str(store)).delete_dataset(name)), name


def save_dataset(store: Path, definition: dict[str, object]) -> None:
    run_sync(YAMLStorage(base_dir=str(store)).save_dataset(SlayerDataset.model_validate(definition)))
