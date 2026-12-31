"""Running the reader's queries through one embedded SLayer client."""

import datetime as dt
from collections.abc import Collection, Sequence
from decimal import Decimal
from pathlib import Path
from typing import cast, final

from slayer.async_utils import run_sync  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.client.slayer_client import SlayerClient  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.models import SlayerDataset  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.query import SlayerQuery  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.storage.yaml_storage import YAMLStorage  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed

from metric_trees.source.contract import AS_OF
from metric_trees.source.queries import Queries, Query

Row = dict[str, object]


def open_store(storage: str | Path) -> YAMLStorage:
    """The YAML store, read-only and without embeddings."""
    return YAMLStorage(base_dir=str(storage), read_only=True, embeddings=False)


@final
class Runner:
    """Runs queries as of `as_of`, returning rows keyed by column name without the dataset prefix."""

    def __init__(self, *, store: YAMLStorage, as_of: dt.date | None):
        self.client = SlayerClient(storage=store)
        self.as_of = as_of

    def run(self, query: Query | list[Query]) -> list[Row]:
        variables = None if self.as_of is None else {AS_OF: self.as_of.isoformat()}
        result = self.client.query_sync(query, variables=variables)
        rows = cast(list[Row], result.data)
        return [{k.split(".", 1)[-1]: v for k, v in row.items()} for row in rows]


def fields_of(dataset: SlayerDataset) -> list[str] | None:
    """Its field names; a query-backed dataset's are its last stage's columns, None when that is not a plain query."""
    if dataset.fields or not dataset.source_queries:
        return [f.name for f in dataset.fields]
    last = dataset.source_queries[-1]
    if not isinstance(last, SlayerQuery):
        return None
    return [d.alias or d.field.rsplit(".", 1)[-1] for d in last.dimensions or []]


def read_dataset(
    *, storage: str | Path, dataset: str, as_of: dt.date | None = None, fields: Sequence[str] | None = None
) -> list[Row]:
    """The dataset's rows keyed by field name, repeated rows kept and decimals as floats."""
    store = open_store(storage)
    found = run_sync(store.get_dataset(dataset))
    if found is None:
        raise ValueError(f"The store holds no dataset {dataset!r}")
    known = fields_of(found)
    if fields is None:
        if known is None:
            raise ValueError(f"The fields of dataset {dataset!r} cannot be told from its definition: name the fields")
        fields = known
    elif known is not None and (unknown := [f for f in fields if f not in known]):
        raise ValueError(f"Dataset {dataset!r} has no field(s) {unknown}")
    query: Query = {
        "population": dataset,
        "dimensions": [f"{dataset}.{f}" for f in fields],
        "distinct_dimension_values": False,
    }
    rows = Runner(store=store, as_of=as_of).run(query)
    return [{f: float(v) if isinstance(v, Decimal) else v for f, v in row.items()} for row in rows]


def ties(*, runner: Runner, queries: Queries, rates: bool = False) -> list[str]:
    """Visible change rows sharing their key, and visible lookup rows (and rates, when `rates`) sharing keys and
    start."""
    problems: list[str] = []
    for what, fields, query in queries.ties(rates=rates):
        for row in runner.run(query):
            shared = ", ".join(f"{f} {row[f]}" for f in fields)
            kind = f"{what} change rows" if what in ("account", "line") else f"{what!r} rows"
            problems.append(f"{row['rows']} visible {kind} share {shared}")
    return problems


def nulls(*, runner: Runner, queries: Queries, skip: Collection[str] = (), rates: bool = False) -> list[str]:
    """Visible rows holding a null required field, in the datasets not in `skip`, the rates included when `rates`."""
    problems: list[str] = []
    for dataset, fields, required, query in queries.nulls(rates=rates):
        if dataset in skip:
            continue
        for row in runner.run(query):
            held = ", ".join(f"{f} {row[f]}" for f in fields if row[f] is not None)
            missing = ", ".join(f for f in required if row[f] is None)
            problems.append(f"{row['rows']} visible {dataset!r} rows with {held} have a null {missing}")
    return problems


def to_date(value: object) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value))


def to_int(value: object) -> int:
    if isinstance(value, int | Decimal | str):
        return int(value)
    raise ValueError(f"Not an integer: {value!r}")


def to_text(value: object) -> str:
    return str(value)


def to_optional_text(value: object) -> str | None:
    return None if value is None else str(value)


def to_number(value: object) -> float:
    if isinstance(value, Decimal | int | float | str):
        return float(value)
    raise ValueError(f"Not a number: {value!r}")


def to_optional_number(value: object) -> float | None:
    return None if value is None else to_number(value)
