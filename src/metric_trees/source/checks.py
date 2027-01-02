"""Checking a store against a machine: its contract datasets, and the rows they hold."""

import json
from collections.abc import Iterable, Mapping
from pathlib import Path

from slayer.async_utils import run_sync
from slayer.client.slayer_client import SlayerClient
from slayer.core.enums import DataType, JoinType
from slayer.core.models import SlayerDataset
from slayer.engine.query_engine import SlayerQueryEngine
from slayer.live_schema.range_key_check import RangeKeyFinding
from slayer.storage.yaml_storage import YAMLStorage

from metric_trees.models import LEVELS, LookupTable, StateMachine
from metric_trees.source.contract import (
    AS_OF_PLACEHOLDER,
    BOOKED_VALUE,
    LINES,
    NEXT_DATE,
    NEXT_SEQ,
    RECORDED_AT,
    VALID_FROM,
    VALID_TO,
    Contract,
    FieldType,
    contracts,
    levels_fields,
    row_edge,
)
from metric_trees.source.queries import PAIR, Queries, Query
from metric_trees.source.run import Runner, fields_of, nulls, open_store, ties

_NUMERIC = {DataType.INTEGER, DataType.DECIMAL, DataType.FLOAT}
# Contract type → (how a refusal names it, the datatypes a store may serve it as).
_SERVED: dict[FieldType, tuple[str, set[DataType]]] = {
    FieldType.STRING: ("a string", {DataType.STRING}),
    FieldType.INTEGER: ("an integer", {DataType.INTEGER}),
    FieldType.FLOAT: ("a number", _NUMERIC),
    FieldType.BOOLEAN: ("a boolean", {DataType.BOOLEAN}),
    FieldType.DATE: ("a date", {DataType.DATE}),
}


def check_store(*, storage: str | Path, machine: StateMachine) -> list[str]:
    """What the store's contract datasets and `levels` lack or serve with another type, without reading any rows."""
    store = open_store(storage)
    client = SlayerClient(storage=store)
    problems: list[str] = []
    for contract in contracts(machine):
        dataset = run_sync(store.get_dataset(contract.name))
        if dataset is None:
            problems.append(f"Dataset {contract.name!r} is missing")
        else:
            problems += _conformance(contract=contract, dataset=dataset)
            source = dataset.data_source
            if run_sync(store.get_datasource(source)) is None:
                problems.append(
                    f"Dataset {contract.name!r} names the datasource {source!r}, which the store does not hold"
                )
            else:
                expected = contract.fields | ({VALID_TO: FieldType.DATE} if contract.dated else {})
                problems += _types(expected=expected, dataset=dataset, client=client)
    return problems + _levels(machine=machine, store=store, client=client, typed=not problems)


def _levels(*, machine: StateMachine, store: YAMLStorage, client: SlayerClient, typed: bool) -> list[str]:
    """What `levels` lacks: fields, their types when `typed`, its range key and its lookup relationships."""
    dataset = run_sync(store.get_dataset(LEVELS))
    if dataset is None:
        return [f"Dataset {LEVELS!r} is missing: write it with the `metric-trees {LEVELS}` command"]
    expected = levels_fields(machine, booked_value=BOOKED_VALUE in dataset_fields(store, LINES))
    problems: list[str] = []
    missing = sorted(set(expected) - _fields(dataset))
    if missing:
        problems.append(f"Dataset {LEVELS!r} lacks field(s) {missing}")
    ranges = [(set(r.key), r.start_fields, r.end_fields) for r in dataset.range_keys]
    if ({*PAIR}, ("date", "seq"), (NEXT_DATE, NEXT_SEQ)) not in ranges:
        problems.append(
            f"Dataset {LEVELS!r} declares no range key over {PAIR} from (date, seq) to ({NEXT_DATE}, {NEXT_SEQ})"
        )
    for table in machine.tables:
        problems += _lookup_edge(table=table, dataset=dataset)
    if typed:
        problems += _types(expected=expected, dataset=dataset, client=client)
    if problems:
        problems.append(f"Rewrite {LEVELS!r} with the `metric-trees {LEVELS}` command")
    return problems


def _lookup_edge(*, table: LookupTable, dataset: SlayerDataset) -> list[str]:
    """What `levels`' relationship to the table lacks."""
    name = row_edge(table)
    found = [r for r in dataset.relationships if r.name == name]
    what = f"Dataset {LEVELS!r} declares no relationship {name!r} to table {table.name!r}"
    if not found:
        return [what]
    edge, keys = found[0], list(table.keys)
    if edge.to != table.name or sorted(zip(edge.from_columns, edge.to_columns, strict=False)) != [
        (k, k) for k in sorted(keys)
    ]:
        return [f"{what} on exactly its keys {keys}"]
    if edge.join_type is not JoinType.LEFT:
        return [f"{what} keeping the rows that find none"]
    condition = "" if edge.condition is None else json.dumps(edge.model_dump(mode="json")["condition"])
    if table.dated and "as_of(" not in condition.lower():
        return [f"{what} whose condition reads the date of the hop into {LEVELS!r} (as_of())"]
    return []


def _types(*, expected: Mapping[str, FieldType], dataset: SlayerDataset, client: SlayerClient) -> list[str]:
    """The fields the dataset serves with another type than `expected`, from a dry run."""
    name = dataset.name
    fields = [f for f in expected if f in _fields(dataset)]
    if not fields:
        return []
    query: Query = {
        "population": name,
        "dimensions": [f"{name}.{f}" for f in fields],
        "distinct_dimension_values": False,
    }
    served = client.query_sync(query, dry_run=True).column_types or {}
    problems: list[str] = []
    for field in fields:
        what, allowed = _SERVED[expected[field]]
        found = served.get(f"{name}.{field}")
        if found not in allowed:
            shown = "an unknown type" if found is None else str(found)
            problems.append(f"Dataset {name!r} serves field {field!r} as {shown}, not as {what}")
    return problems


def _conformance(*, contract: Contract, dataset: SlayerDataset) -> list[str]:
    name = dataset.name
    problems: list[str] = []
    fields = _fields(dataset)
    required = set(contract.required) | ({VALID_TO} if contract.dated else set[str]())
    missing = sorted(required - fields)
    if missing:
        problems.append(f"Dataset {name!r} lacks field(s) {missing}")
    if contract.table is not None and contract.dated:
        keys = set(contract.table.keys)
        if not any(set(r.key) == keys and r.start == VALID_FROM for r in dataset.range_keys):
            problems.append(
                f"Dataset {name!r} declares no as-of key (a range key) over {contract.table.keys} from {VALID_FROM}"
            )
    if RECORDED_AT in fields and AS_OF_PLACEHOLDER not in _source_text(dataset):
        problems.append(f"Dataset {name!r} exposes {RECORDED_AT} but its source does not filter on as_of")
    return problems


def data_check(*, storage: str | Path, machine: StateMachine) -> list[str]:
    """Null required fields, tied rows and SLayer's own dataset validation findings, reported rather than raised."""
    problems = check_store(storage=storage, machine=machine)
    if problems:
        return problems
    store = open_store(storage)
    queries = Queries(machine=machine, booked_value=BOOKED_VALUE in dataset_fields(store, LINES))
    findings = validation_findings(store=store, names=[*(c.name for c in contracts(machine)), LEVELS])
    drifted = {name for e in findings if isinstance(name := getattr(e, "dataset_name", None), str)}
    runner = Runner(store=store, as_of=None)
    problems = nulls(runner=runner, queries=queries, skip=drifted, rates=True)
    problems += ties(runner=runner, queries=queries, rates=True)
    return problems + [_finding(e) for e in findings]


def validation_findings(*, store: YAMLStorage, names: Iterable[str]) -> list[object]:
    """SLayer's `validate_datasets` entries for the named datasets' datasources."""
    datasets = _datasets(store=store, names=names)
    engine = SlayerQueryEngine(storage=store)
    entries: list[object] = []
    for datasource in sorted({d.data_source for d in datasets}):
        entries += engine.run_sync(engine.validate_datasets(data_source=datasource))
    return entries


def dataset_fields(store: YAMLStorage, name: str) -> set[str]:
    dataset = run_sync(store.get_dataset(name))
    return set() if dataset is None else _fields(dataset)


def _datasets(*, store: YAMLStorage, names: Iterable[str]) -> list[SlayerDataset]:
    found = [run_sync(store.get_dataset(n)) for n in names]
    return [d for d in found if d is not None]


def _fields(dataset: SlayerDataset) -> set[str]:
    return set(fields_of(dataset) or [])


def _source_text(dataset: SlayerDataset) -> str:
    stages = [s.model_dump_json() for s in dataset.source_queries or []]
    return " ".join([dataset.source or "", *dataset.filters, *stages])


def _finding(entry: object) -> str:
    return entry.summary if isinstance(entry, RangeKeyFinding) else str(entry)
