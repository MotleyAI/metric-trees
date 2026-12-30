"""The contract datasets a machine needs from a store: their default names, fields and types."""

from collections.abc import Mapping
from enum import StrEnum

from pydantic import BaseModel

from metric_trees.models import Level, LookupTable, StateMachine

ACCOUNTS = "account_changes"
LINES = "line_changes"
RECORDED_AT = "recorded_at"
BOOKED_VALUE = "booked_value"
VALID_FROM = "valid_from"
VALID_TO = "valid_to"
AS_OF = "as_of"
AS_OF_PLACEHOLDER = "{as_of}"
NO_CUTOFF = "9999-12-31"  # the as_of default of a dataset reading `recorded_at` through query stages

type Json = str | int | float | bool | None | list[Json] | dict[str, Json]
type JsonObject = dict[str, Json]


class FieldType(StrEnum):
    """SLayer datatypes of contract fields."""

    STRING = "String"
    INTEGER = "Integer"
    FLOAT = "Float"
    BOOLEAN = "Boolean"
    DATE = "Date"


class Contract(BaseModel):
    """One contract dataset: required and optional fields, and the lookup table it serves, if any."""

    name: str
    required: dict[str, FieldType]
    optional: dict[str, FieldType] = {}
    table: LookupTable | None = None

    @property
    def fields(self) -> dict[str, FieldType]:
        return self.required | self.optional

    @property
    def dated(self) -> bool:
        return self.table is not None and self.table.dated


def contracts(machine: StateMachine) -> list[Contract]:
    """Account changes, line changes and one dataset per lookup table, under their default names."""
    string, date = FieldType.STRING, FieldType.DATE
    account_attributes = {a.name: string for a in machine.attributes_at(Level.ACCOUNT)}
    line_attributes = {a.name: string for a in machine.attributes_at(Level.LINE)}
    terms = {t.name: FieldType.FLOAT for t in machine.input_terms}
    out = [
        Contract(
            name=ACCOUNTS,
            required={"account": string, "date": date, "seq": FieldType.INTEGER, "state": string} | account_attributes,
            optional={RECORDED_AT: date},
        ),
        Contract(
            name=LINES,
            required={
                "account": string,
                "line": string,
                "date": date,
                "seq": FieldType.INTEGER,
                "stopped": FieldType.BOOLEAN,
            }
            | terms
            | line_attributes,
            optional={RECORDED_AT: date, BOOKED_VALUE: FieldType.FLOAT},
        ),
    ]
    for table in machine.tables:
        required = dict.fromkeys(table.keys, string) | ({VALID_FROM: date} if table.dated else {})
        required |= {c: FieldType.FLOAT for c in table.columns}
        out.append(Contract(name=table.name, required=required, optional={RECORDED_AT: date}, table=table))
    return out


def dataset_names(
    *, machine: StateMachine, accounts: str = ACCOUNTS, lines: str = LINES, tables: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Contract name → the store's dataset name for it."""
    names = {ACCOUNTS: accounts, LINES: lines}
    return names | {t.name: (tables or {}).get(t.name, t.name) for t in machine.tables}
