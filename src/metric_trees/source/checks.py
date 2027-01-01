"""Checking a store against a machine: its contract datasets, and the rows they hold."""

from collections.abc import Iterable
from pathlib import Path

from slayer.async_utils import run_sync
from slayer.client.slayer_client import SlayerClient
from slayer.core.enums import DataType
from slayer.core.models import SlayerDataset
from slayer.engine.query_engine import SlayerQueryEngine
from slayer.live_schema.range_key_check import RangeKeyFinding
from slayer.storage.yaml_storage import YAMLStorage

from metric_trees.models import StateMachine
from metric_trees.source.contract import (
    AS_OF_PLACEHOLDER,
    BOOKED_VALUE,
    LINES,
    RECORDED_AT,
    VALID_FROM,
    VALID_TO,
    Contract,
    FieldType,
    contracts,
)
from metric_trees.source.queries import Queries, Query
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
    """What the store's contract datasets lack or serve with another type, without reading any rows."""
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
                problems += _types(contract=contract, dataset=dataset, client=client)
    return problems


def _types(*, contract: Contract, dataset: SlayerDataset, client: SlayerClient) -> list[str]:
    """The contract fields the dataset serves with another type than the contract's, from a dry run."""
    name = dataset.name
    expected = contract.fields | ({VALID_TO: FieldType.DATE} if contract.dated else {})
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
    findings = validation_findings(store=store, names=[c.name for c in contracts(machine)])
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
