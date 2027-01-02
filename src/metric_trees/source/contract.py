"""The contract datasets a machine needs from a store: their names, fields and types."""

from enum import StrEnum

from pydantic import BaseModel

from metric_trees.models import FX_RATES, Level, LookupTable, StateMachine

ACCOUNTS = "account_changes"
META = "metric_trees"  # the part of a dataset's meta metric-trees reads
LINES = "line_changes"
CURRENCY, RATE = "currency", "rate"  # fields of the fx_rates dataset
RECORDED_AT = "recorded_at"
BOOKED_VALUE = "booked_value"
VALID_FROM = "valid_from"
VALID_TO = "valid_to"
NEXT_DATE, NEXT_SEQ = "next_date", "next_seq"  # the next change point of a `levels` row
LINE_CHANGED = "line_changed"  # a `levels` row's flag: a line change row is at its point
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
    """One contract dataset: required and optional fields, the lookup table it serves, if any, and the fields naming
    a row whose latest recorded version wins (None: every visible row counts)."""

    name: str
    required: dict[str, FieldType]
    optional: dict[str, FieldType] = {}
    table: LookupTable | None = None
    slot: list[str] | None = None

    @property
    def fields(self) -> dict[str, FieldType]:
        return self.required | self.optional

    @property
    def dated(self) -> bool:
        return self.table is not None and self.table.dated


def contracts(machine: StateMachine) -> list[Contract]:
    """Account changes, line changes, one dataset per lookup table and, for a machine naming a currency, the rates."""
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
        slot = [*table.keys, *([VALID_FROM] if table.dated else [])]
        out.append(Contract(name=table.name, required=required, optional={RECORDED_AT: date}, table=table, slot=slot))
    if machine.currency is not None:
        required = {CURRENCY: string, VALID_FROM: date, RATE: FieldType.FLOAT}
        slot = [CURRENCY, VALID_FROM]
        out.append(Contract(name=FX_RATES, required=required, optional={RECORDED_AT: date}, slot=slot))
    return out


def levels_fields(machine: StateMachine, *, booked_value: bool) -> dict[str, FieldType]:
    """The `levels` dataset's fields and types; `booked_value` when the line changes dataset exposes it."""
    string, date, integer = FieldType.STRING, FieldType.DATE, FieldType.INTEGER
    fields = {"account": string, "line": string, "date": date, "seq": integer, NEXT_DATE: date, NEXT_SEQ: integer}
    fields |= {LINE_CHANGED: FieldType.BOOLEAN, "state": string, "stopped": FieldType.BOOLEAN}
    fields |= {BOOKED_VALUE: FieldType.FLOAT} if booked_value else {}
    fields |= {t.name: FieldType.FLOAT for t in machine.input_terms}
    attributes = [*machine.attributes_at(Level.ACCOUNT), *machine.attributes_at(Level.LINE)]
    return fields | {a.name: string for a in attributes}


def row_edge(table: LookupTable) -> str:
    """The name of the `levels` relationship to the table's row."""
    return f"{table.name}_row"
