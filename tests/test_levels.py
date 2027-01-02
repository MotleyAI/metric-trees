"""The stored `levels` dataset: its rows, its definition, how it is written and what conformance requires of it."""

import json
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import cast

import pytest
from builders import (
    APR,
    FEB,
    FEB_10,
    JAN,
    JAN_20,
    JUN,
    KEYLESS_ROWS,
    MAR,
    MAR_5,
    MAR_10,
    MAR_20,
    OLD,
    SHAPE_KEYS,
    Row,
    acct,
    dataset_backed_store,
    eur_rates,
    keyless_machine,
    lever_account,
    lever_line,
    lever_machine,
    list_price,
    rows_store,
    saas_account,
    saas_line,
    saas_machine,
    saas_mapping,
    scaffolded_store,
    shape_machine,
    shape_prices,
    simple_line,
    simple_machine,
    stop,
    surcharge_machine,
    surcharge_row,
)
from slayer.core.enums import DataType, JoinType
from slayer.core.models import DatasetRelationship, SlayerDataset
from slayer.core.range_keys import RangeKey
from stores import dataset, delete_dataset, edit_dataset, empty_store, read_csv, save_dataset

from metric_trees import Attribute, Level, LookupTable, Role, StateMachine
from metric_trees.source import (
    SourceMapping,
    check_store,
    data_check,
    read_dataset,
    read_steps,
    scaffold_datasets,
    scaffold_levels,
)
from metric_trees.source.contract import VALID_FROM, VALID_TO

LEVELS = "levels"
FEB_15, APR_10 = date(2026, 2, 15), date(2026, 4, 10)
SPAN = ("date", "seq", "next_date", "next_seq")
NUMERIC = {DataType.INTEGER, DataType.DECIMAL, DataType.FLOAT}


def naming(*parts: str) -> str:
    """A regex matching text that holds every pattern, whatever the case."""
    return "(?is)" + "".join(f"(?=.*({p}))" for p in parts)


def levels_of(store: Path) -> SlayerDataset:
    found = dataset(store, LEVELS)
    assert found is not None
    return found


def line_levels(store: Path, *fields: str, as_of: date | None = None, line: str = "l1") -> list[tuple[object, ...]]:
    """The line's `levels` rows in (date, seq) order: its span, then `fields`."""
    rows = [r for r in read_dataset(storage=store, dataset=LEVELS, as_of=as_of) if r["line"] == line]
    rows.sort(key=lambda r: (cast(date, r["date"]), cast(int, r["seq"])))
    return [tuple(r[f] for f in (*SPAN, *fields)) for r in rows]


def lever_rows_store(*, accounts: list[Row], lines: list[Row], prices: list[Row] | None = None) -> Path:
    prices = prices or [list_price(price=10), list_price(tier="pro", price=20)]
    return rows_store(machine=lever_machine(), accounts=accounts, lines=lines, tables={"list_price": prices})


def shape_store(*, keys: str, dated: bool) -> Path:
    return rows_store(
        machine=shape_machine(keys=keys, dated=dated),
        accounts=[lever_account(on=JAN)],
        lines=[lever_line(on=JAN, seats=1)],
        tables={"list_price": shape_prices(keys=keys, dated=dated)},
    )


def surcharge_rows_store() -> Path:
    tables = {
        "price": [dict(r) for r in read_csv("price.csv")],
        "fx_rates": eur_rates(),
        "surcharge": [
            surcharge_row(valid_from=date(2025, 1, 1), factor=1.0),
            surcharge_row(valid_from=MAR, factor=1.1),
        ],
    }
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN), saas_line(on=APR, seats=2)]
    return rows_store(machine=surcharge_machine(), accounts=accounts, lines=lines, tables=tables)


@pytest.fixture
def store(tmp_path: Path, saas_db: Path) -> Path:
    """The fixture scaffolded over a copy of its database."""
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    return scaffolded_store(tmp_path / "store", database=database)


# Rows


def test_both_levels_at_each_change_point():
    accounts = [lever_account(on=JAN), lever_account(on=MAR_10, region="apac")]
    lines = [lever_line(on=JAN), lever_line(on=FEB_15, tier="pro")]
    assert line_levels(lever_rows_store(accounts=accounts, lines=lines), "tier", "region") == [
        (JAN, 0, FEB_15, 0, "basic", "emea"),
        (FEB_15, 0, MAR_10, 0, "pro", "emea"),
        (MAR_10, 0, None, None, "pro", "apac"),
    ]


def test_account_change_before_the_lines_first_row():
    accounts = [lever_account(on=JAN), lever_account(on=FEB, region="apac")]
    store = lever_rows_store(accounts=accounts, lines=[lever_line(on=FEB_10)])
    assert line_levels(store, "region", "state") == [(FEB_10, 0, None, None, "apac", "active")]


def test_account_change_after_a_stop():
    accounts = [
        lever_account(on=JAN),
        lever_account(on=MAR_20, state="churned"),
        lever_account(on=APR_10, state="active"),
    ]
    lines = [lever_line(on=JAN), stop(on=MAR_5, line="l1"), lever_line(on=APR_10, seats=3)]
    assert line_levels(lever_rows_store(accounts=accounts, lines=lines), "stopped", "state") == [
        (JAN, 0, MAR_5, 0, False, "active"),
        (MAR_5, 0, MAR_20, 0, True, "active"),
        (MAR_20, 0, APR_10, 0, True, "churned"),
        (APR_10, 0, None, None, False, "active"),
    ]


def test_line_and_account_rows_sharing_a_date_and_seq():
    accounts = [lever_account(on=JAN), lever_account(on=FEB_15, region="apac")]
    lines = [lever_line(on=JAN), lever_line(on=FEB_15, tier="pro", seats=7)]
    assert line_levels(lever_rows_store(accounts=accounts, lines=lines), "tier", "region", "seats") == [
        (JAN, 0, FEB_15, 0, "basic", "emea", 5),
        (FEB_15, 0, None, None, "pro", "apac", 7),
    ]


def test_several_rows_on_one_date():
    lines = [lever_line(on=JAN), lever_line(on=JAN, seats=6) | {"seq": 1}]
    assert line_levels(lever_rows_store(accounts=[lever_account(on=JAN)], lines=lines), "seats") == [
        (JAN, 0, JAN, 1, 5),
        (JAN, 1, None, None, 6),
    ]


def test_each_account_line_and_point_once():
    accounts = [lever_account(on=JAN), lever_account(on=FEB_15, region="apac"), lever_account(on=MAR, region="latam")]
    lines = [
        lever_line(on=JAN),
        lever_line(on=FEB_15, tier="pro"),
        lever_line(account="a1", line="l2", on=FEB_10),
    ]
    rows = read_dataset(storage=lever_rows_store(accounts=accounts, lines=lines), dataset=LEVELS)
    keys = [(r["account"], r["line"], r["date"], r["seq"]) for r in rows]
    assert len(keys) == len(set(keys))
    assert sorted(k for k in keys if k[1] == "l2") == [
        ("a1", "l2", FEB_10, 0),
        ("a1", "l2", FEB_15, 0),
        ("a1", "l2", MAR, 0),
    ]


def without_booked_value(mapping: SourceMapping) -> SourceMapping:
    lines = mapping.datasets["line_changes"]
    columns = {f: c for f, c in lines.columns.items() if f != "booked_value"}
    datasets = mapping.datasets | {"line_changes": lines.model_copy(update={"columns": columns})}
    return mapping.model_copy(update={"datasets": datasets})


def test_booked_value_held(store: Path):
    assert "booked_value" in {f.name for f in levels_of(store).fields}
    booked = {
        (r["account"], r["line"], r["date"], r["seq"]): r["booked_value"]
        for r in read_dataset(storage=store, dataset="line_changes")
    }
    rows = read_dataset(storage=store, dataset=LEVELS)
    held = {(r["account"], r["line"], r["date"], r["seq"]): r["booked_value"] for r in rows}
    assert any(v is not None for v in booked.values())
    assert {k: v for k, v in held.items() if k in booked} == booked


def test_booked_value_absent(tmp_path: Path, saas_db: Path):
    store = scaffolded_store(tmp_path / "store", database=saas_db, mapping=without_booked_value(saas_mapping()))
    assert "booked_value" not in {f.name for f in levels_of(store).fields}
    assert check_store(storage=store, machine=saas_machine()) == []


LATE_LINES = [lever_line(on=JAN), lever_line(on=FEB, seats=6, recorded_at=JUN), lever_line(on=MAR, seats=7)]
LATE_PRICES = [list_price(price=10), list_price(tier="pro", price=20)]


def late_relation_store(_: Path) -> Path:
    return lever_rows_store(accounts=[lever_account(on=JAN)], lines=LATE_LINES, prices=LATE_PRICES)


def late_dataset_store(path: Path) -> Path:
    rows = {"account_changes": [lever_account(on=JAN)], "line_changes": LATE_LINES, "list_price": LATE_PRICES}
    return dataset_backed_store(path, machine=lever_machine(), rows=rows)


@pytest.mark.parametrize("build", [late_relation_store, late_dataset_store], ids=["relation", "dataset"])
def test_rows_recorded_after_the_as_of_date(tmp_path: Path, build: Callable[[Path], Path]):
    store = build(tmp_path)
    assert check_store(storage=store, machine=lever_machine()) == []
    assert line_levels(store, "seats", as_of=MAR) == [(JAN, 0, MAR, 0, 5), (MAR, 0, None, None, 7)]
    assert line_levels(store, "seats") == [(JAN, 0, FEB, 0, 5), (FEB, 0, MAR, 0, 6), (MAR, 0, None, None, 7)]


# The stored definition

MACHINES: dict[str, Callable[[], StateMachine]] = {
    "no_table": simple_machine,
    "keyless": keyless_machine,
    "dated_both_levels": lambda: lever_machine(),
    **{
        f"{keys}_{'dated' if dated else 'undated'}": (lambda k=keys, d=dated: shape_machine(keys=k, dated=d))
        for keys in SHAPE_KEYS
        for dated in (False, True)
    },
}
every_machine = pytest.mark.parametrize("build", list(MACHINES.values()), ids=list(MACHINES))


def empty_rows_store(machine: StateMachine) -> Path:
    return rows_store(machine=machine, accounts=[], lines=[])


def condition_text(relationship: DatasetRelationship) -> str:
    dumped = relationship.model_dump(mode="json")
    return "" if relationship.condition is None else json.dumps(dumped["condition"]).lower()


@every_machine
def test_range_key(build: Callable[[], StateMachine]):
    keys = levels_of(empty_rows_store(build())).range_keys
    assert [(r.key, r.start, r.end) for r in keys] == [
        (["account", "line"], ["date", "seq"], ["next_date", "next_seq"])
    ]


@every_machine
def test_one_relationship_per_table(build: Callable[[], StateMachine]):
    machine = build()
    edges = {str(r.name): r for r in levels_of(empty_rows_store(machine)).relationships}
    assert sorted(edges) == sorted(f"{t.name}_row" for t in machine.tables)
    for table in machine.tables:
        edge = edges[f"{table.name}_row"]
        assert edge.to == table.name
        assert (edge.from_columns, edge.to_columns) == (table.keys, table.keys)
        assert edge.join_type is JoinType.LEFT
        condition = condition_text(edge)
        if table.dated:
            assert all(part in condition for part in ("as_of(", VALID_FROM, VALID_TO)), condition
        elif table.keys:
            assert edge.condition is None
        else:
            assert "as_of(" not in condition


def test_table_keyed_by_both_levels():
    keys = ["region", "product", "tier"]
    table = LookupTable(name="list_price", keys=keys, columns=["seat_price"], dated=True, role=Role.CONTROLLED)
    machine = lever_machine(tables=[table])
    prices = [
        {"region": "emea", "product": "core", "tier": "basic", "valid_from": OLD, "seat_price": 10},
        {"region": "emea", "product": "core", "tier": "basic", "valid_from": FEB, "seat_price": 11},
        {"region": "apac", "product": "core", "tier": "basic", "valid_from": OLD, "seat_price": 20},
        {"region": "apac", "product": "core", "tier": "pro", "valid_from": OLD, "seat_price": 30},
    ]
    store = rows_store(
        machine=machine,
        accounts=[lever_account(on=JAN), lever_account(on=MAR_10, region="apac")],
        lines=[lever_line(on=JAN), lever_line(on=APR, tier="pro")],
        tables={"list_price": prices},
    )
    (edge,) = levels_of(store).relationships
    assert (edge.from_columns, edge.to_columns) == (keys, keys)
    steps = read_steps(storage=store, machine=machine).steps
    assert [(s.date, s.seq, s.lookups["list_price"]["seat_price"]) for s in steps] == [
        (JAN, 0, 10),
        (FEB, -1, 11),
        (MAR_10, 0, 20),
        (APR, 0, 30),
    ]


def test_no_relationship_without_tables():
    machine = simple_machine()
    accounts = [acct(on=JAN, state="active", attributes={"region": "emea"})]
    store = rows_store(machine=machine, accounts=accounts, lines=[simple_line(on=JAN), simple_line(on=MAR, seats=12)])
    assert levels_of(store).relationships == []
    steps = read_steps(storage=store, machine=machine).steps
    assert [(s.date, s.terms["seats"], s.attributes["region"]) for s in steps] == [(JAN, 10, "emea"), (MAR, 12, "emea")]


def expected_types(machine: StateMachine, *, booked_value: bool) -> dict[str, set[DataType]]:
    string, date_, integer = {DataType.STRING}, {DataType.DATE}, {DataType.INTEGER}
    types: dict[str, set[DataType]] = {
        "account": string,
        "line": string,
        "date": date_,
        "seq": integer,
        "next_date": date_,
        "next_seq": integer,
        "state": string,
        "stopped": {DataType.BOOLEAN},
        "line_changed": {DataType.BOOLEAN},
    }
    types |= {t.name: NUMERIC for t in machine.input_terms}
    types |= {a.name: string for a in machine.attributes}
    return types | ({"booked_value": NUMERIC} if booked_value else {})


@every_machine
def test_typed_field_for_every_column(build: Callable[[], StateMachine]):
    machine = build()
    fields = levels_of(empty_rows_store(machine)).fields
    expected = expected_types(machine, booked_value=True)
    assert sorted(f.name for f in fields) == sorted(expected)
    for field in fields:
        assert field.datatype in expected[field.name], field.name


# Writing


def test_scaffold_writes_levels_last(tmp_path: Path, saas_db: Path):
    store = empty_store(tmp_path / "store", database=saas_db)
    written = scaffold_datasets(machine=saas_machine(), mapping=saas_mapping(), storage=store)
    assert written[-1] == LEVELS
    assert written.count(LEVELS) == 1
    assert check_store(storage=store, machine=saas_machine()) == []


def test_levels_written_into_a_store_without_it(store: Path):
    machine = saas_machine()
    before = read_steps(storage=store, machine=machine)
    delete_dataset(store, LEVELS)
    _ = scaffold_levels(machine=machine, storage=store)
    assert check_store(storage=store, machine=machine) == []
    assert read_steps(storage=store, machine=machine) == before


def test_machine_gains_a_table():
    store, machine = surcharge_rows_store(), surcharge_machine()
    _ = scaffold_levels(machine=saas_machine(), storage=store)
    problems = check_store(storage=store, machine=machine)
    assert any(re.search(naming(r"\blevels\b", "surcharge"), p) for p in problems), problems
    _ = scaffold_levels(machine=machine, storage=store)
    assert check_store(storage=store, machine=machine) == []
    assert "surcharge_row" in {r.name for r in levels_of(store).relationships}
    factors = [s.lookups["surcharge"]["factor"] for s in read_steps(storage=store, machine=machine).steps]
    assert factors == [1.0, 1.1, 1.1]


def levels_without_booked_value(store: Path) -> None:
    """Write `levels` while `line_changes` hides `booked_value`, then restore `line_changes`."""
    original = dataset(store, "line_changes")
    assert original is not None
    edit_dataset(
        store,
        "line_changes",
        lambda d: d.model_copy(update={"fields": [f for f in d.fields if f.name != "booked_value"]}),
    )
    _ = scaffold_levels(machine=saas_machine(), storage=store)
    edit_dataset(store, "line_changes", lambda _: original)
    assert "booked_value" not in {f.name for f in levels_of(store).fields}


def test_booked_value_added(store: Path):
    levels_without_booked_value(store)
    _ = scaffold_levels(machine=saas_machine(), storage=store)
    assert "booked_value" in {f.name for f in levels_of(store).fields}
    assert check_store(storage=store, machine=saas_machine()) == []


def test_levels_written_without_a_database(tmp_path: Path):
    store = scaffolded_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    delete_dataset(store, LEVELS)
    _ = scaffold_levels(machine=saas_machine(), storage=store)
    fields = levels_of(store).fields
    expected = expected_types(saas_machine(), booked_value=True)
    assert sorted(f.name for f in fields) == sorted(expected)
    assert all(f.datatype in expected[f.name] for f in fields)
    assert check_store(storage=store, machine=saas_machine()) == []


def test_levels_replaced(store: Path):
    written = levels_of(store).model_dump()
    edit_dataset(store, LEVELS, lambda d: d.model_copy(update={"relationships": []}))
    assert check_store(storage=store, machine=saas_machine()) != []
    _ = scaffold_levels(machine=saas_machine(), storage=store)
    assert levels_of(store).model_dump() == written
    assert check_store(storage=store, machine=saas_machine()) == []


def test_levels_has_no_metric_trees_meta(store: Path):
    assert "metric_trees" not in json.dumps(levels_of(store).model_dump(mode="json").get("meta") or {})


# Conformance


def refused(store: Path, machine: StateMachine, *parts: str) -> None:
    """The check and the read both refuse the store, naming every part."""
    named = naming(*parts)
    problems = check_store(storage=store, machine=machine)
    assert any(re.search(named, p) for p in problems), problems
    with pytest.raises(ValueError, match=named):
        _ = read_steps(storage=store, machine=machine)


def test_missing_levels(store: Path):
    delete_dataset(store, LEVELS)
    refused(store, saas_machine(), r"\blevels\b", "missing", "command")


def test_levels_without_a_field():
    segment = Attribute(name="segment", level=Level.ACCOUNT)
    machine = lever_machine(attributes=[*lever_machine().attributes, segment])
    accounts = [lever_account(on=JAN) | {"segment": "smb"}]
    store = rows_store(
        machine=machine, accounts=accounts, lines=[lever_line(on=JAN)], tables={"list_price": LATE_PRICES}
    )
    assert check_store(storage=store, machine=machine) == []
    _ = scaffold_levels(machine=lever_machine(), storage=store)
    refused(store, machine, r"\blevels\b", r"\bsegment\b")


def test_levels_without_the_booked_value(store: Path):
    levels_without_booked_value(store)
    refused(store, saas_machine(), r"\blevels\b", r"\bbooked_value\b")


def serve_as_text(store: Path, field: str) -> None:
    """Serve one field of `levels` as a string through a last stage; its range key goes, as SLayer refuses one whose
    bounds differ in type."""
    stored = levels_of(store)
    assert stored.source_queries
    data = cast(dict[str, object], json.loads(stored.model_dump_json()))
    stages = cast(list[dict[str, object]], data["source_queries"])
    inner = str(stages[-1].get("name") or "served")
    stages[-1]["name"] = inner
    names = [f.name for f in stored.fields]
    dimensions: list[object] = [
        {"field": f"CAST({inner}.{n} AS VARCHAR)", "alias": n} if n == field else f"{inner}.{n}" for n in names
    ]
    stages.append({"population": inner, "dimensions": dimensions, "distinct_dimension_values": False})
    data["range_keys"] = []
    save_dataset(store, data)


def test_levels_field_of_the_wrong_type(store: Path):
    serve_as_text(store, "next_seq")
    refused(store, saas_machine(), r"\blevels\b", r"\bnext_seq\b", "integer", "string")


def test_levels_without_its_range_key(store: Path):
    date_only = RangeKey(key=["account", "line"], start="date", end="next_date")
    edit_dataset(store, LEVELS, lambda d: d.model_copy(update={"range_keys": [date_only]}))
    refused(store, saas_machine(), r"\blevels\b", "range key")


def edit_edge(store: Path, table: str, **update: object) -> None:
    """Replace the `levels` relationship to `table` by `update` of it, or drop it when `update` is empty."""

    def edit(d: SlayerDataset) -> SlayerDataset:
        edges = [
            r if r.to != table else r.model_copy(update=update) for r in d.relationships if r.to != table or update
        ]
        assert edges != d.relationships
        return d.model_copy(update={"relationships": edges})

    edit_dataset(store, LEVELS, edit)


def test_levels_without_a_tables_relationship():
    store = lever_rows_store(accounts=[lever_account(on=JAN)], lines=[lever_line(on=JAN)])
    edit_edge(store, "list_price")
    refused(store, lever_machine(), r"\blevels\b", r"\blist_price\b")


def test_relationship_on_other_keys():
    store = shape_store(keys="mixed", dated=False)
    edit_edge(store, "list_price", from_columns=["region"], to_columns=["region"])
    refused(
        store, shape_machine(keys="mixed", dated=False), r"\blevels\b", r"\blist_price\b", r"\bregion\b", r"\btier\b"
    )


def test_relationship_dropping_unresolved_rows():
    store = lever_rows_store(accounts=[lever_account(on=JAN)], lines=[lever_line(on=JAN)])
    edit_edge(store, "list_price", join_type=JoinType.INNER)
    refused(store, lever_machine(), r"\blevels\b", r"\blist_price\b")


def test_dated_relationship_without_the_hops_date():
    store = lever_rows_store(accounts=[lever_account(on=JAN)], lines=[lever_line(on=JAN)])
    edit_edge(store, "list_price", condition=None)
    refused(store, lever_machine(), r"\blevels\b", r"\blist_price\b")


def test_condition_spelled_another_way():
    lines = [lever_line(on=JAN), lever_line(on=FEB_15, seats=6)]
    prices = [list_price(price=10), list_price(price=12, valid_from=JAN_20)]
    store, machine = lever_rows_store(accounts=[lever_account(on=JAN)], lines=lines, prices=prices), lever_machine()
    before = read_steps(storage=store, machine=machine)
    row = "list_price_row"
    swapped = f"{row}.{VALID_FROM} <= as_of() AND ({row}.{VALID_TO} IS NULL OR {row}.{VALID_TO} > as_of())"

    def edit(d: SlayerDataset) -> SlayerDataset:
        edges = [
            DatasetRelationship.model_validate(r.model_dump(mode="json") | {"condition": swapped})
            if r.to == "list_price"
            else r
            for r in d.relationships
        ]
        return d.model_copy(update={"relationships": edges})

    edit_dataset(store, LEVELS, edit)
    assert check_store(storage=store, machine=machine) == []
    assert read_steps(storage=store, machine=machine) == before


def test_dataset_outside_the_contract(store: Path):
    save_dataset(store, {"name": "notes", "data_source": "saas", "source": "SELECT 1 AS x", "fields": [{"name": "x"}]})
    assert check_store(storage=store, machine=saas_machine()) == []


# Data check


def test_data_check_on_keyless_tables():
    rows, machine = KEYLESS_ROWS, keyless_machine()
    tables = {t: rows[t] for t in ["list_price", "rate_index"]}
    store = rows_store(machine=machine, accounts=rows["account_changes"], lines=rows["line_changes"], tables=tables)
    assert data_check(storage=store, machine=machine) == []
