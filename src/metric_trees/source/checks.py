"""Checking a store against a machine: its contract datasets, and the rows they hold."""

from collections.abc import Iterable, Mapping
from pathlib import Path

from slayer.async_utils import run_sync  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.models import SlayerDataset  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.query import SlayerQuery  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.engine.query_engine import SlayerQueryEngine  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.live_schema.range_key_check import RangeKeyFinding  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.live_schema.schema_drift import WholeDatasetDelete  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.storage.yaml_storage import YAMLStorage  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed

from metric_trees.models import StateMachine
from metric_trees.source.contract import (
    ACCOUNTS,
    AS_OF_PLACEHOLDER,
    BOOKED_VALUE,
    LINES,
    RECORDED_AT,
    VALID_FROM,
    VALID_TO,
    Contract,
    contracts,
    dataset_names,
)
from metric_trees.source.queries import Queries
from metric_trees.source.run import Runner, nulls, open_store, ties


def check_store(
    *,
    storage: str | Path,
    machine: StateMachine,
    accounts: str = ACCOUNTS,
    lines: str = LINES,
    tables: Mapping[str, str] | None = None,
) -> list[str]:
    """What the store's contract datasets lack, read from their definitions only."""
    store = open_store(storage)
    names = dataset_names(machine=machine, accounts=accounts, lines=lines, tables=tables)
    problems: list[str] = []
    for contract in contracts(machine):
        name = names[contract.name]
        dataset = run_sync(store.get_dataset(name))
        if dataset is None:
            problems.append(f"Dataset {name!r} for {contract.name!r} is missing")
        else:
            problems += _conformance(contract=contract, dataset=dataset)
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


def data_check(
    *,
    storage: str | Path,
    machine: StateMachine,
    accounts: str = ACCOUNTS,
    lines: str = LINES,
    tables: Mapping[str, str] | None = None,
) -> list[str]:
    """Null required fields, tied rows and SLayer's own dataset validation findings, reported rather than raised."""
    problems = check_store(storage=storage, machine=machine, accounts=accounts, lines=lines, tables=tables)
    if problems:
        return problems
    names = dataset_names(machine=machine, accounts=accounts, lines=lines, tables=tables)
    store = open_store(storage)
    queries = Queries(machine=machine, names=names, booked_value=BOOKED_VALUE in dataset_fields(store, names[LINES]))
    findings = validation_findings(store=store, names=names.values())
    drifted = {name for e in findings if isinstance(name := getattr(e, "dataset_name", None), str)}
    runner = Runner(store=store, as_of=None)
    problems = nulls(runner=runner, queries=queries, skip=drifted) + ties(runner=runner, queries=queries)
    return problems + [_finding(e) for e in findings]


def validation_findings(*, store: YAMLStorage, names: Iterable[str], raw: bool = False) -> list[object]:
    """SLayer's `validate_datasets` entries for the named datasets' datasources; unless `raw`, without the false
    drift it reports for a SQL source holding a `{? ?}` block, whose trial it runs unbound."""
    datasets = _datasets(store=store, names=names)
    unbound = {d.name for d in datasets if d.source is not None and "{?" in d.source}
    engine = SlayerQueryEngine(storage=store)
    entries: list[object] = []
    for datasource in sorted({d.data_source for d in datasets}):
        entries += engine.run_sync(engine.validate_datasets(data_source=datasource))
    if raw:
        return entries
    # Until DEV-2944 lands: SLayer trial-executes the raw source text.
    return [e for e in entries if not (isinstance(e, WholeDatasetDelete) and e.dataset_name in unbound and _failed(e))]


def dataset_fields(store: YAMLStorage, name: str) -> set[str]:
    dataset = run_sync(store.get_dataset(name))
    return set() if dataset is None else _fields(dataset)


def _datasets(*, store: YAMLStorage, names: Iterable[str]) -> list[SlayerDataset]:
    found = [run_sync(store.get_dataset(n)) for n in names]
    return [d for d in found if d is not None]


def _fields(dataset: SlayerDataset) -> set[str]:
    """Its field names; a query-backed dataset's are its last stage's columns."""
    if dataset.fields or not dataset.source_queries:
        return {f.name for f in dataset.fields}
    last = dataset.source_queries[-1]
    if not isinstance(last, SlayerQuery):
        return set()
    return {d.alias or d.field.rsplit(".", 1)[-1] for d in last.dimensions or []}


def _source_text(dataset: SlayerDataset) -> str:
    stages = [s.model_dump_json() for s in dataset.source_queries or []]
    return " ".join([dataset.source or "", *dataset.filters, *stages])


def _failed(entry: WholeDatasetDelete) -> bool:
    return any("Trial-execute on dataset.sql failed" in r.reason for r in entry.reasons)


def _finding(entry: object) -> str:
    return entry.summary if isinstance(entry, RangeKeyFinding) else str(entry)
