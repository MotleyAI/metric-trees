"""Writing contract datasets from a machine and a mapping of a source's relations or datasets."""

from pathlib import Path

from pydantic import BaseModel, model_validator
from slayer.async_utils import run_sync
from slayer.client.slayer_client import SlayerClient
from slayer.core.models import SlayerDataset
from slayer.storage.yaml_storage import YAMLStorage

from metric_trees.models import LEVELS, StateMachine
from metric_trees.source.contract import (
    AS_OF,
    AS_OF_PLACEHOLDER,
    BOOKED_VALUE,
    LINES,
    META,
    NO_CUTOFF,
    RECORDED_AT,
    VALID_FROM,
    VALID_TO,
    Contract,
    FieldType,
    Json,
    JsonObject,
    contracts,
)
from metric_trees.source.levels import levels_definition
from metric_trees.source.run import fields_of, open_store
from metric_trees.source.transforms import SnapshotsToChanges, Transform, check_entry, check_within

LATEST_RANK = "latest_rank"


class DatasetMapping(BaseModel):
    """Where one contract dataset reads from (a relation, or a dataset in the store) and each field's column."""

    relation: str | None = None
    dataset: str | None = None
    columns: dict[str, str]
    meta: dict[str, Json] | None = None  # its `metric_trees` part is written onto the contract dataset

    @model_validator(mode="after")
    def _one_source(self) -> "DatasetMapping":
        if (self.relation is None) == (self.dataset is None):
            raise ValueError("A dataset mapping names exactly one of relation and dataset")
        return self


class SourceMapping(BaseModel):
    """A datasource, the transforms to write first and, per contract dataset name, its mapping."""

    datasource: str
    transforms: list[Transform] = []
    datasets: dict[str, DatasetMapping]


def scaffold_datasets(*, machine: StateMachine, mapping: SourceMapping, storage: str | Path) -> list[str]:
    """Write the mapping's transforms, then a conforming contract dataset per entry, into the YAML store; the names
    written."""
    needed = contracts(machine)
    outputs = _transform_outputs(mapping=mapping, storage=storage, taken={c.name for c in needed})
    definitions = [t.definition(datasource=mapping.datasource) for t in mapping.transforms]
    for contract in needed:
        found = _mapping_of(contract=contract, mapping=mapping)
        given = outputs.get(found.dataset or "")
        missing = [] if given is None else sorted(set(found.columns.values()) - set(given))
        if missing:
            raise ValueError(
                f"The mapping of {contract.name!r} names column(s) {missing} that transform {found.dataset!r} lacks"
            )
        definition = _definition(contract=contract, mapping=found, datasource=mapping.datasource)
        carried = _carried_meta(contract=contract.name, entry=found, mapping=mapping, storage=storage)
        if carried is not None:
            definition["meta"] = {META: carried}
        definitions.append(definition)
    store = YAMLStorage(base_dir=str(storage), embeddings=False)
    client = SlayerClient(storage=store)
    for definition in definitions:
        if "source_queries" in definition:
            _ = run_sync(client.create_dataset(definition))
        else:
            run_sync(store.save_dataset(SlayerDataset.model_validate(definition)))
    return [*outputs, *(c.name for c in needed), scaffold_levels(machine=machine, storage=storage)]


def scaffold_levels(*, machine: StateMachine, storage: str | Path) -> str:
    """Write `levels` and its lookup relationships into the YAML store from the machine and the store's line changes
    dataset, replacing any there; its name."""
    store = YAMLStorage(base_dir=str(storage), embeddings=False)
    lines = run_sync(store.get_dataset(LINES))
    if lines is None:
        raise ValueError(f"The store holds no {LINES!r} dataset to define {LEVELS!r} over")
    booked_value = BOOKED_VALUE in (fields_of(lines) or [])
    definition = levels_definition(machine=machine, booked_value=booked_value, datasource=lines.data_source)
    _ = run_sync(SlayerClient(storage=store).create_dataset(definition))
    return LEVELS


def _carried_meta(*, contract: str, entry: DatasetMapping, mapping: SourceMapping, storage: str | Path) -> Json | None:
    """The `metric_trees` meta of the dataset the entry names, followed back through transforms, else the entry's
    own; refused when both carry one."""
    own = (entry.meta or {}).get(META)
    transforms = {t.name: t for t in mapping.transforms}
    dataset, seen = entry.dataset, set[str]()
    while dataset in transforms and dataset not in seen:
        seen.add(dataset)
        dataset = transforms[dataset].dataset
    found = None if dataset is None else run_sync(open_store(storage).get_dataset(dataset))
    named = None if found is None else (found.meta or {}).get(META)
    if named is not None and own is not None:
        raise ValueError(
            f"The mapping of {contract!r} carries {META!r} meta, and so does the dataset {dataset!r} it reads: "
            + "declare it in one place"
        )
    return own if named is None else named


def _transform_outputs(*, mapping: SourceMapping, storage: str | Path, taken: set[str]) -> dict[str, list[str]]:
    """Each transform's output fields by its name, in list order; refuses what cannot be written."""
    outputs: dict[str, list[str]] = {}
    if not mapping.transforms:
        return outputs
    store = open_store(storage)
    for entry in mapping.transforms:
        if entry.name in outputs:
            raise ValueError(f"Two transforms are named {entry.name!r}")
        if entry.name in taken:
            raise ValueError(f"Transform {entry.name!r} is named like a contract dataset")
        check_entry(entry=entry, fields=_fields_of(name=entry.dataset, entry=entry, store=store, outputs=outputs))
        if isinstance(entry, SnapshotsToChanges) and entry.within is not None:
            parent = _fields_of(name=entry.within.dataset, entry=entry, store=store, outputs=outputs)
            check_within(entry=entry, fields=parent)
        outputs[entry.name] = entry.output()
    return outputs


def _fields_of(*, name: str, entry: Transform, store: YAMLStorage, outputs: dict[str, list[str]]) -> list[str] | None:
    """The fields of a dataset a transform reads: an earlier transform's output, else a dataset in the store."""
    if name in outputs:
        return outputs[name]
    source = run_sync(store.get_dataset(name))
    if source is None:
        raise ValueError(
            f"Transform {entry.name!r} reads {name!r}, which is neither a dataset in the store "
            + "nor a transform listed before it"
        )
    return fields_of(source)


def _mapping_of(*, contract: Contract, mapping: SourceMapping) -> DatasetMapping:
    found = mapping.datasets.get(contract.name)
    if found is None:
        raise ValueError(f"The mapping names no source for the contract dataset {contract.name!r}")
    missing = sorted(set(contract.required) - set(found.columns))
    if missing:
        raise ValueError(f"The mapping of {contract.name!r} names no column for {missing}")
    unknown = sorted(set(found.columns) - set(contract.fields))
    if unknown:
        raise ValueError(f"The mapping of {contract.name!r} names unknown field(s) {unknown}")
    return found


def _definition(*, contract: Contract, mapping: DatasetMapping, datasource: str) -> JsonObject:
    fields = {f: t for f, t in contract.fields.items() if f in mapping.columns}
    definition: JsonObject = {"name": contract.name, "data_source": datasource}
    if contract.dated:
        keys: list[Json] = [*_keys(contract)]
        definition["range_keys"] = [{"key": keys, "start": VALID_FROM, "end": VALID_TO}]
    if mapping.relation is not None:
        return definition | _over_relation(contract=contract, relation=mapping.relation, columns=mapping.columns)
    assert mapping.dataset is not None
    source = _over_dataset(contract=contract, dataset=mapping.dataset, columns=mapping.columns, fields=fields)
    return definition | source


def _over_relation(*, contract: Contract, relation: str, columns: dict[str, str]) -> JsonObject:
    """A SQL source filtered on as_of and deduped to the latest recorded row before any field is derived."""
    recorded = columns.get(RECORDED_AT)
    source = relation
    if recorded is not None:
        visible = f"{{? ({recorded} IS NULL OR {recorded} <= '{AS_OF_PLACEHOLDER}') ?}}"
        source = f"SELECT * FROM {relation} WHERE {visible}"
        if contract.slot is not None:
            partition = [columns[k] for k in contract.slot]
            source += f" QUALIFY RANK() {_over(partition=partition, order=f'{recorded} DESC NULLS LAST')} = 1"
    fields: list[Json] = [_field(name=f, kind=t, column=columns[f]) for f, t in contract.fields.items() if f in columns]
    if contract.dated:
        start, partition = columns[VALID_FROM], [columns[k] for k in _keys(contract)]
        end = f"LEAD({start}) {_over(partition=partition, order=start)}"
        fields.append({"name": VALID_TO, "datatype": FieldType.DATE.value, "expression": end})
    return {"source": source, "fields": fields}


def _over_dataset(
    *, contract: Contract, dataset: str, columns: dict[str, str], fields: dict[str, FieldType]
) -> JsonObject:
    """A query-backed source: renamed fields filtered on as_of, then the latest recorded row, then the end."""
    recorded = columns.get(RECORDED_AT)
    dimensions: list[Json] = [
        {"field": _cast(f"{dataset}.{columns[f]}", kind=t), "alias": f} for f, t in fields.items()
    ]
    first: JsonObject = {"name": "mapped", "population": dataset, "distinct_dimension_values": False}
    stages = [first]
    over = "mapped"
    if recorded is not None:
        column = f"{dataset}.{recorded}"
        first["filters"] = [f"{column} IS NULL OR {column} <= '{AS_OF_PLACEHOLDER}'"]
        if contract.slot is not None:
            partition = [f"{dataset}.{columns[k]}" for k in contract.slot]
            rank = f"RANK() {_over(partition=partition, order=f'{column} DESC NULLS LAST')}"
            dimensions.append({"field": rank, "alias": LATEST_RANK})
            stages.append(_stage(name="latest", over=over, fields=fields, filters=[f"mapped.{LATEST_RANK} = 1"]))
            over = "latest"
    first["dimensions"] = dimensions
    if contract.dated:
        partition = [f"{over}.{k}" for k in _keys(contract)]
        end = f"LEAD({over}.{VALID_FROM}) {_over(partition=partition, order=f'{over}.{VALID_FROM}')}"
        stages.append(_stage(name="ended", over=over, fields=fields, filters=[], end=end))
    del stages[-1]["name"]
    queries: list[Json] = [*stages]
    out: JsonObject = {"source_queries": queries}
    if recorded is not None:
        out["query_variables"] = {AS_OF: NO_CUTOFF}
    return out


def _field(*, name: str, kind: FieldType, column: str) -> JsonObject:
    field: JsonObject = {"name": name, "datatype": kind.value}
    if column != name:
        field["expression"] = column
    return field


def _stage(
    *, name: str, over: str, fields: dict[str, FieldType], filters: list[str], end: str | None = None
) -> JsonObject:
    dimensions: list[Json] = [f"{over}.{f}" for f in fields]
    if end is not None:
        dimensions.append({"field": end, "alias": VALID_TO})
    stage: JsonObject = {"name": name, "population": over, "distinct_dimension_values": False, "dimensions": dimensions}
    if filters:
        stage["filters"] = [*filters]
    return stage


def _cast(column: str, *, kind: FieldType) -> str:
    """The column as its contract type, whatever the intermediate dataset declares."""
    return f"CAST({column} AS {_SQL_TYPES[kind]})"


_SQL_TYPES = {
    FieldType.STRING: "VARCHAR",
    FieldType.INTEGER: "BIGINT",
    FieldType.FLOAT: "DOUBLE",
    FieldType.BOOLEAN: "BOOLEAN",
    FieldType.DATE: "DATE",
}


def _over(*, partition: list[str], order: str) -> str:
    """A window clause; a keyless table's rows form one partition."""
    by = f"PARTITION BY {', '.join(partition)} " if partition else ""
    return f"OVER ({by}ORDER BY {order})"


def _keys(contract: Contract) -> list[str]:
    assert contract.table is not None
    return list(contract.table.keys)
