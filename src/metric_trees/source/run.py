"""Running the reader's queries through one embedded SLayer client."""

import datetime as dt
from collections.abc import Collection
from pathlib import Path
from typing import cast, final

from slayer.client.slayer_client import SlayerClient  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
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


def ties(*, runner: Runner, queries: Queries) -> list[str]:
    """Visible change rows sharing their key, and visible lookup rows sharing keys and start."""
    problems: list[str] = []
    for what, fields, query in queries.ties():
        for row in runner.run(query):
            shared = ", ".join(f"{f} {row[f]}" for f in fields)
            kind = f"{what} change rows" if what in ("account", "line") else f"{what!r} rows"
            problems.append(f"{row['rows']} visible {kind} share {shared}")
    return problems


def nulls(*, runner: Runner, queries: Queries, skip: Collection[str] = ()) -> list[str]:
    """Visible rows holding a null required field, in the datasets not in `skip`."""
    problems: list[str] = []
    for dataset, fields, required, query in queries.nulls():
        if dataset in skip:
            continue
        for row in runner.run(query):
            held = ", ".join(f"{f} {row[f]}" for f in fields if row[f] is not None)
            missing = ", ".join(f for f in required if row[f] is None)
            problems.append(f"{row['rows']} visible {dataset!r} rows with {held} have a null {missing}")
    return problems
