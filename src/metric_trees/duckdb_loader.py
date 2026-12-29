"""Reading an event log from DuckDB relations laid out like the rows loader's input."""

import datetime as dt
from collections.abc import Mapping
from pathlib import Path
from typing import Any

try:
    import duckdb
except ImportError as e:
    raise ImportError("The DuckDB loader needs the duckdb extra: pip install 'metric-trees[duckdb]'") from e

from metric_trees.events import EventLog
from metric_trees.models import StateMachine


def read_duckdb(
    *,
    database: str | Path,
    machine: StateMachine,
    accounts: str = "account_intervals",
    lines: str = "line_intervals",
    tables: Mapping[str, str] | None = None,
    as_of: dt.date | None = None,
) -> EventLog:
    """Load from relations with the `EventLog.from_rows` columns; each lookup table defaults to its own name."""
    relations = tables or {t.name: t.name for t in machine.tables}
    with duckdb.connect(str(database), read_only=True) as con:
        return EventLog.from_rows(
            machine=machine,
            accounts=_rows(con=con, relation=accounts),
            lines=_rows(con=con, relation=lines),
            tables={name: _rows(con=con, relation=relation) for name, relation in relations.items()},
            as_of=as_of,
        )


def _rows(*, con: duckdb.DuckDBPyConnection, relation: str) -> list[dict[str, Any]]:
    table = con.table(relation)
    return [dict(zip(table.columns, row, strict=True)) for row in table.fetchall()]
