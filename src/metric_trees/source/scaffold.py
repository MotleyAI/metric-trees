"""Writing contract datasets from a machine and a mapping of a source's relations or datasets."""

from pathlib import Path

from pydantic import BaseModel, model_validator
from slayer.async_utils import run_sync  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.models import SlayerDataset  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.storage.yaml_storage import YAMLStorage  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed

from metric_trees.models import StateMachine
from metric_trees.source.contract import (
    AS_OF,
    AS_OF_PLACEHOLDER,
    RECORDED_AT,
    VALID_FROM,
    VALID_TO,
    Contract,
    FieldType,
    Json,
    JsonObject,
    contracts,
)

LATEST_RANK = "latest_rank"
NO_CUTOFF = "9999-12-31"  # the as_of default of a dataset-backed contract dataset


class DatasetMapping(BaseModel):
    """Where one contract dataset reads from (a relation, or a dataset in the store) and each field's column."""

    relation: str | None = None
    dataset: str | None = None
    columns: dict[str, str]

    @model_validator(mode="after")
    def _one_source(self) -> "DatasetMapping":
        if (self.relation is None) == (self.dataset is None):
            raise ValueError("A dataset mapping names exactly one of relation and dataset")
        return self


class SourceMapping(BaseModel):
    """A datasource and, per contract dataset name, its mapping."""

    datasource: str
    datasets: dict[str, DatasetMapping]


def scaffold_datasets(*, machine: StateMachine, mapping: SourceMapping, storage: str | Path) -> list[str]:
    """Write a conforming contract dataset per mapping entry into the YAML store; the names written."""
    definitions = [
        _definition(contract=c, mapping=_mapping_of(contract=c, mapping=mapping), datasource=mapping.datasource)
        for c in contracts(machine)
    ]
    store = YAMLStorage(base_dir=str(storage), embeddings=False)
    for definition in definitions:
        run_sync(store.save_dataset(SlayerDataset.model_validate(definition)))
    return [c.name for c in contracts(machine)]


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
        if contract.table is not None:
            partition = [columns[k] for k in _slot(contract)]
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
        if contract.table is not None:
            partition = [f"{dataset}.{columns[k]}" for k in _slot(contract)]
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


def _slot(contract: Contract) -> list[str]:
    """The fields identifying a lookup row: its keys, and its start when dated."""
    return [*_keys(contract), *([VALID_FROM] if contract.dated else [])]
