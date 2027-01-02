"""The stored `levels` dataset: both levels in effect from each change point of a line, and its lookup edges."""

from metric_trees.models import LEVELS, Level, LookupTable, StateMachine
from metric_trees.source.contract import (
    ACCOUNTS,
    BOOKED_VALUE,
    LINE_CHANGED,
    LINES,
    NEXT_DATE,
    NEXT_SEQ,
    Json,
    JsonObject,
    row_edge,
)
from metric_trees.source.queries import PAIR, POINT, Query, all_of, band, pair_test, to_one

LINE_ROW, ACCOUNT_ROW = "line_row", "account_row"  # the change rows in effect at a change point


def levels_definition(*, machine: StateMachine, booked_value: bool, datasource: str) -> JsonObject:
    """`levels` over the change logs, with its range key and one relationship per lookup table."""
    range_key: JsonObject = {"key": [*PAIR], "start": ["date", "seq"], "end": [NEXT_DATE, NEXT_SEQ]}
    return {
        "name": LEVELS,
        "data_source": datasource,
        "source_queries": [*_stages(machine=machine, booked_value=booked_value)],
        "range_keys": [range_key],
        "relationships": [_lookup(t) for t in machine.tables],
    }


def _stages(*, machine: StateMachine, booked_value: bool) -> list[Query]:
    account_attributes = [a.name for a in machine.attributes_at(Level.ACCOUNT)]
    line_fields = [*([BOOKED_VALUE] if booked_value else []), *(t.name for t in machine.input_terms)]
    line_fields += [a.name for a in machine.attributes_at(Level.LINE)]
    k = "entity_keys"
    held: list[Json] = [
        *(f"{k}.{f}" for f in POINT),
        {"field": f"{k}.{LINE_ROW}.date = {k}.date AND {k}.{LINE_ROW}.seq = {k}.seq", "alias": LINE_CHANGED},
        {"field": f"{k}.{ACCOUNT_ROW}.state", "alias": "state"},
        {"field": f"{k}.{LINE_ROW}.stopped", "alias": "stopped"},
        *({"field": f"{k}.{LINE_ROW}.{f}", "alias": f} for f in line_fields),
        *({"field": f"{k}.{ACCOUNT_ROW}.{a}", "alias": a} for a in account_attributes),
    ]
    names = [LINE_CHANGED, "state", "stopped", *line_fields, *account_attributes]
    successor = "PARTITION BY points.account, points.line ORDER BY points.date, points.seq"
    return [
        _spans(name="lsp", dataset=LINES, fields=[*POINT, "stopped", *line_fields], partition=PAIR),
        _spans(name="asp", dataset=ACCOUNTS, fields=["account", "date", "seq", "state", *account_attributes]),
        {"name": "pairs", "population": "lsp", "dimensions": ["lsp.account", "lsp.line"]},
        {
            "name": "line_keys",
            "population": "lsp",
            "dimensions": [f"lsp.{f}" for f in POINT],
            "distinct_dimension_values": False,
        },
        {
            "name": "account_keys",
            # Joined: an account change is a change point of each of the account's lines.
            "population": {
                "dataset": "asp",
                "alias": "a",
                "joins": [{"type": "inner", "dataset": "pairs", "alias": "p", "on": "a.account = p.account"}],
            },
            "dimensions": ["a.account", "p.line", "a.date", "a.seq"],
            "distinct_dimension_values": False,
        },
        {"name": k, "operation": "union", "inputs": ["line_keys", "account_keys"]},
        {
            "name": "points",
            "population": k,
            "extensions": [_in_effect(stage=k)],
            "dimensions": held,
            "distinct_dimension_values": False,
        },
        {
            "population": "points",
            "dimensions": [
                *(f"points.{f}" for f in [*POINT, *names]),
                {"field": f"LEAD(points.date) OVER ({successor})", "alias": NEXT_DATE},
                {"field": f"LEAD(points.seq) OVER ({successor})", "alias": NEXT_SEQ},
            ],
            "distinct_dimension_values": False,
        },
    ]


def _spans(*, name: str, dataset: str, fields: list[str], partition: list[str] | None = None) -> Query:
    """The dataset's rows with the key of the entity's next row; the entity is the account unless `partition`."""
    by = ", ".join(f"{dataset}.{p}" for p in partition or ["account"])
    over = f"PARTITION BY {by} ORDER BY {dataset}.date, {dataset}.seq"
    return {
        "name": name,
        "population": dataset,
        "dimensions": [
            *(f"{dataset}.{f}" for f in fields),
            {"field": f"LEAD({dataset}.date) OVER ({over})", "alias": NEXT_DATE},
            {"field": f"LEAD({dataset}.seq) OVER ({over})", "alias": NEXT_SEQ},
        ],
        "distinct_dimension_values": False,
    }


def _in_effect(*, stage: str) -> Query:
    """The stage's relationships to the line row and the account row in effect at its change point; a point before
    the line's first row has none."""
    edges: list[Json] = [
        to_one(name=name, to=target, keys=keys, condition=pair_test(row=name), join=join)
        for name, target, keys, join in ((LINE_ROW, "lsp", PAIR, "inner"), (ACCOUNT_ROW, "asp", ["account"], "left"))
    ]
    return {"dataset": stage, "relationships": edges}


def _lookup(table: LookupTable) -> Query:
    """The relationship to the table's row at a `levels` row's keys, as of the hop's date for a dated table."""
    name = row_edge(table)
    condition = None if table.keys else all_of([])
    if table.dated:
        condition = band(day="as_of()", row=name)
    return to_one(name=name, to=table.name, keys=list(table.keys), condition=condition, join="left")
