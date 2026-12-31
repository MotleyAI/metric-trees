"""The table-shape transforms: each against hand-written rows and against its Python reference."""

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from pathlib import Path

import duckdb
import pytest
import shapes
from builders import (
    APR,
    FEB,
    FEB_28,
    JAN,
    MAR,
    MAY,
    Row,
    by_cause,
    changes_entry,
    days_entry,
    intervals_entry,
    line_steps,
    mentions,
    rows_store,
    saas_machine,
    saas_snapshot_accounts,
    saas_snapshot_line,
    saas_steps,
    saas_tables,
    simple_machine,
    snapshot_columns,
    snapshot_entries,
    snapshot_mapping,
    snapshot_store,
    transformed_mapping,
    trial_to_churned_snapshots,
)
from shapes import canon
from stores import (
    LINE_KEYS,
    LINE_LEVELS,
    Place,
    dataset,
    empty_store,
    interval_columns,
    line_changes,
    line_intervals,
    read_csv,
    store_files,
    table_dataset,
    tables,
)

import metric_trees.source as source
from metric_trees import Level, compute_ledger
from metric_trees.source import SourceMapping, check_store, read_steps, scaffold_datasets

JAN_10, FEB_15, JUN_15 = date(2026, 1, 10), date(2026, 2, 15), date(2026, 6, 15)
CHANGES = {
    "k": "VARCHAR",
    "day": "DATE",
    "n": "BIGINT",
    "gone": "BOOLEAN",
    "seats": "DOUBLE",
    "tier": "VARCHAR",
    "note": "VARCHAR",
    "seen": "DATE",
}
INTERVALS = {"k": "VARCHAR", "begins": "DATE", "ends": "DATE", "seats": "DOUBLE", "tier": "VARCHAR", "seen": "DATE"}
LEVELS = ["seats", "tier"]
# Field names of the entries below, as the Python references take them.
DAYS: Row = {"keys": ["k"], "date": "day", "seq": "n", "levels": LEVELS, "stopped": "gone"}
STARTS: Row = {"keys": ["k"], "start": "begins", "end": "ends", "levels": LEVELS}
LINE_DAYS: Row = {"keys": LINE_KEYS, "date": "date", "seq": "seq", "levels": LINE_LEVELS, "stopped": "stopped"}
LINE_STARTS: Row = {"keys": LINE_KEYS, "start": "valid_from", "end": "valid_to", "levels": LINE_LEVELS}
SNAPS = {"k": "VARCHAR", "j": "VARCHAR", "day": "DATE", "seats": "DOUBLE", "tier": "VARCHAR", "seen": "DATE"}
PARENTS = {"owner": "VARCHAR", "taken": "DATE", "noted": "DATE"}
SNAP: Row = {"keys": ["k", "j"], "date": "day", "levels": LEVELS, "within": {"keys": ["owner"], "date": "taken"}}


@pytest.fixture
def blank(tmp_path: Path) -> Place:
    """A store over an empty database."""
    database = tmp_path / "blank.duckdb"
    return Place(store=empty_store(tmp_path / "store", database=database), database=database)


# Source rows


def change(
    *,
    k: str = "a",
    on: date | datetime,
    n: int = 0,
    seats: float | None = 1,
    tier: str | None = "basic",
    note: str | None = None,
    seen: date | None = None,
) -> Row:
    return {"k": k, "day": on, "n": n, "gone": False, "seats": seats, "tier": tier, "note": note, "seen": seen}


def stop(*, k: str = "a", on: date, n: int = 0) -> Row:
    return change(k=k, on=on, n=n, seats=None, tier=None) | {"gone": True}


def interval(
    *, k: str = "a", begins: date, ends: date | None, seats: float = 1, tier: str = "basic", seen: date | None = None
) -> Row:
    return {"k": k, "begins": begins, "ends": ends, "seats": seats, "tier": tier, "seen": seen}


# Output rows


def changed(*, k: str = "a", on: date, seq: int = 0, seats: float | None = 1, tier: str | None = "basic") -> Row:
    return {"k": k, "date": on, "seq": seq, "stopped": False, "seats": seats, "tier": tier}


def stopped(*, k: str = "a", on: date, seq: int = 0, seats: float | None = 1, tier: str | None = "basic") -> Row:
    return changed(k=k, on=on, seq=seq, seats=seats, tier=tier) | {"stopped": True}


def held(*, k: str = "a", start: date, end: date | None, seats: float = 1, tier: str | None = "basic") -> Row:
    return {"k": k, "valid_from": start, "valid_to": end, "seats": seats, "tier": tier}


# Writing a transform over rows


def to_changes(place: Place, rows: Iterable[Row], *, entry: Mapping[str, object] | None = None) -> str:
    """Load the interval rows and write an intervals → change log dataset over them; its name."""
    table_dataset(place.store, database=place.database, name="spans", columns=INTERVALS, rows=rows)
    fields = {"name": "log", "dataset": "spans"} | STARTS | dict(entry or {})
    source.intervals_to_changes(
        storage=place.store, datasource="saas", entry=source.IntervalsToChanges.model_validate(fields)
    )
    return str(fields["name"])


def to_days(place: Place, rows: Iterable[Row], *, entry: Mapping[str, object] | None = None) -> str:
    """Load the change rows and write a change log → day level dataset over them; its name."""
    table_dataset(place.store, database=place.database, name="moves", columns=CHANGES, rows=rows)
    fields = {"name": "days", "dataset": "moves"} | DAYS | dict(entry or {})
    source.changes_to_days(storage=place.store, datasource="saas", entry=source.ChangesToDays.model_validate(fields))
    return str(fields["name"])


def to_intervals(place: Place, rows: Iterable[Row], *, entry: Mapping[str, object] | None = None) -> str:
    """Load the change rows and write a change log → intervals dataset over them; its name."""
    table_dataset(place.store, database=place.database, name="moves", columns=CHANGES, rows=rows)
    fields = {"name": "held", "dataset": "moves"} | DAYS | dict(entry or {})
    source.changes_to_intervals(
        storage=place.store, datasource="saas", entry=source.ChangesToIntervals.model_validate(fields)
    )
    return str(fields["name"])


def read(place: Place, name: str, *, as_of: date | None = None) -> list[Row]:
    return source.read_dataset(storage=place.store, dataset=name, as_of=as_of)


def to_snapshots(
    place: Place, rows: Iterable[Row], *, parents: Iterable[Row] = (), entry: Mapping[str, object] | None = None
) -> str:
    """Load the snapshot and parent rows and write a snapshots → change log dataset over them; its name."""
    table_dataset(place.store, database=place.database, name="snaps", columns=SNAPS, rows=rows)
    table_dataset(place.store, database=place.database, name="parents", columns=PARENTS, rows=parents)
    fields = {"name": "snap_log", "dataset": "snaps"} | SNAP | dict(entry or {})
    within = fields["within"]
    if isinstance(within, dict):
        fields["within"] = {"dataset": "parents"} | within
    source.snapshots_to_changes(
        storage=place.store, datasource="saas", entry=source.SnapshotsToChanges.model_validate(fields)
    )
    return str(fields["name"])


def test_transform_names_are_public():
    names = {"IntervalsToChanges", "ChangesToDays", "ChangesToIntervals", "SnapshotsToChanges"}
    functions = {"intervals_to_changes", "changes_to_days", "changes_to_intervals", "snapshots_to_changes"}
    assert names | functions <= set(source.__all__)


# Intervals to change log

STARTS_CASES: dict[str, tuple[list[Row], dict[str, object], list[Row]]] = {
    "adjacent": (
        [interval(begins=JAN, ends=MAR), interval(begins=MAR, ends=None, seats=2)],
        {},
        [changed(on=JAN), changed(on=MAR, seats=2)],
    ),
    "gap": (
        [interval(begins=JAN, ends=MAR, tier="pro"), interval(begins=MAY, ends=None)],
        {},
        [changed(on=JAN, tier="pro"), stopped(on=MAR, tier="pro"), changed(on=MAY)],
    ),
    "open": ([interval(begins=JAN, ends=None)], {}, [changed(on=JAN)]),
    "stops_off": (
        [interval(begins=JAN, ends=MAR)],
        {"stops": False},
        [{"k": "a", "date": JAN, "seq": 0, "seats": 1, "tier": "basic"}],
    ),
    "zero_length": (
        [
            interval(begins=JAN, ends=JAN),
            interval(k="b", begins=FEB, ends=JAN),
            interval(k="c", begins=JAN, ends=JAN),
            interval(k="c", begins=JAN, ends=MAR),
        ],
        {},
        [changed(k="c", on=JAN), stopped(k="c", on=MAR)],
    ),
    "two_keys": (
        [interval(begins=JAN, ends=MAR), interval(k="b", begins=MAR, ends=None)],
        {},
        [changed(on=JAN), stopped(on=MAR), changed(k="b", on=MAR)],
    ),
}


@pytest.mark.parametrize("case", STARTS_CASES)
def test_intervals_to_changes_reference(case: str):
    rows, entry, expected = STARTS_CASES[case]
    assert canon(shapes.intervals_to_changes(rows, entry=STARTS | entry)) == canon(expected)


@pytest.mark.parametrize("case", STARTS_CASES)
def test_intervals_to_changes(blank: Place, case: str):
    rows, entry, expected = STARTS_CASES[case]
    assert canon(read(blank, to_changes(blank, rows, entry=entry))) == canon(expected)


def test_fixture_intervals(place: Place):
    table_dataset(
        place.store, database=place.database, name="line_spans", columns=interval_columns(), rows=line_intervals()
    )
    entry = source.IntervalsToChanges.model_validate({"name": "line_log", "dataset": "line_spans"} | LINE_STARTS)
    source.intervals_to_changes(storage=place.store, datasource="saas", entry=entry)
    expected = shapes.intervals_to_changes(line_intervals(), entry=LINE_STARTS)
    rows = read(place, "line_log")
    assert canon(rows) == canon(expected)
    assert sum(1 for r in rows if r["stopped"]) == 3


def test_other_field_names(place: Place):
    def other(name: str) -> str:
        return f"src_{name}"

    rows = [{other(f): v for f, v in row.items()} for row in line_intervals()]
    columns = {other(c): t for c, t in interval_columns().items()}
    table_dataset(place.store, database=place.database, name="spans", columns=columns, rows=rows)
    keys, levels = [other(k) for k in LINE_KEYS], [other(f) for f in LINE_LEVELS]
    names: Row = {"keys": keys, "start": other("valid_from"), "end": other("valid_to"), "levels": levels}
    entry = source.IntervalsToChanges.model_validate({"name": "log", "dataset": "spans"} | names)
    source.intervals_to_changes(storage=place.store, datasource="saas", entry=entry)
    expected = shapes.intervals_to_changes(rows, entry=names)
    assert canon(read(place, "log")) == canon(expected)
    assert set(expected[0]) == {*keys, *levels, "date", "seq", "stopped"}


# Change log to day level

DAYS_CASES: dict[str, tuple[list[Row], dict[str, object], list[Row]]] = {
    "several_changes_on_one_day": (
        [change(on=FEB_15, n=1, seats=8), change(on=FEB_15, n=2, seats=9)],
        {},
        [changed(on=FEB_15, seq=2, seats=9)],
    ),
    "opened_and_stopped_on_one_day": (
        [change(on=JAN_10, n=1), stop(on=JAN_10, n=2), change(k="b", on=JAN_10)],
        {},
        [changed(k="b", on=JAN_10)],
    ),
    "stop_reopen_and_stop_within_one_day": (
        [change(on=JAN), stop(on=MAR), change(on=MAY, n=1), stop(on=MAY, n=2)],
        {},
        [changed(on=JAN), stopped(on=MAR, seats=None, tier=None)],
    ),
    "no_stopped_field": (
        [change(on=JAN_10, n=1), stop(on=JAN_10, n=2), change(on=FEB_15, n=3, tier="pro")],
        {"stopped": None},
        [
            {"k": "a", "date": JAN_10, "seq": 2, "seats": None, "tier": None},
            {"k": "a", "date": FEB_15, "seq": 3, "seats": 1, "tier": "pro"},
        ],
    ),
    "times_of_one_day": (
        [change(on=datetime(2026, 2, 15, 9), n=1, seats=8), change(on=datetime(2026, 2, 15, 17), n=2, seats=9)],
        {},
        [changed(on=FEB_15, seq=2, seats=9)],
    ),
}


@pytest.mark.parametrize("case", DAYS_CASES)
def test_changes_to_days_reference(case: str):
    rows, entry, expected = DAYS_CASES[case]
    assert canon(shapes.changes_to_days(rows, entry=DAYS | entry)) == canon(expected)


@pytest.mark.parametrize("case", DAYS_CASES)
def test_changes_to_days(blank: Place, case: str):
    rows, entry, expected = DAYS_CASES[case]
    if case == "times_of_one_day":
        columns = CHANGES | {"day": "TIMESTAMP"}
        table_dataset(blank.store, database=blank.database, name="moves", columns=columns, rows=rows)
        fields = {"name": "days", "dataset": "moves"} | DAYS
        source.changes_to_days(
            storage=blank.store, datasource="saas", entry=source.ChangesToDays.model_validate(fields)
        )
        assert canon(read(blank, "days")) == canon(expected)
    else:
        assert canon(read(blank, to_days(blank, rows, entry=entry))) == canon(expected)


def test_fixture_day_level(place: Place):
    before = tables(place.database)
    entry = source.ChangesToDays.model_validate({"name": "line_days", "dataset": "raw_lines"} | LINE_DAYS)
    source.changes_to_days(storage=place.store, datasource="saas", entry=entry)
    rows = read(place, "line_days")
    assert canon(rows) == canon(shapes.changes_to_days(line_changes(), entry=LINE_DAYS))
    assert len(rows) == len(read_csv("lines.csv")) - 1
    # Nothing materialised: a query-backed dataset, and no new table.
    written = dataset(place.store, "line_days")
    assert written is not None
    assert written.source_queries
    assert tables(place.database) == before


# Change log to intervals

HELD_CASES: dict[str, tuple[list[Row], dict[str, object], list[Row]]] = {
    "equal_levels_across_a_gap_in_the_calendar": (
        [change(on=JAN), change(on=MAR), change(on=MAY, seats=2)],
        {},
        [held(start=JAN, end=MAY), held(start=MAY, end=None, seats=2)],
    ),
    "stop_closes_the_interval": ([change(on=JAN), stop(on=MAR)], {}, [held(start=JAN, end=MAR)]),
    "reopened_with_equal_levels": (
        [change(on=JAN), stop(on=MAR), change(on=MAY)],
        {},
        [held(start=JAN, end=MAR), held(start=MAY, end=None)],
    ),
    "opened_and_stopped_on_one_day": (
        [change(on=JAN_10, n=1), stop(on=JAN_10, n=2), change(k="b", on=JAN_10)],
        {},
        [held(k="b", start=JAN_10, end=None)],
    ),
    "carried_fields": (
        [change(on=JAN, note="a"), change(on=FEB, note="b")],
        {"carried": ["note"]},
        [held(start=JAN, end=None) | {"note": "a"}],
    ),
    "carried_field_of_a_later_interval": (
        [change(on=JAN, note="a"), change(on=FEB, n=1, seats=2, note="b"), change(on=FEB, n=2, seats=2, note="c")],
        {"carried": ["note"]},
        [held(start=JAN, end=FEB) | {"note": "a"}, held(start=FEB, end=None, seats=2) | {"note": "c"}],
    ),
    "null_equals_null": (
        [change(on=JAN, tier=None), change(on=FEB, tier=None)],
        {},
        [held(start=JAN, end=None, tier=None)],
    ),
    "null_differs_from_a_value": (
        [change(on=JAN, tier=None), change(on=FEB)],
        {},
        [held(start=JAN, end=FEB, tier=None), held(start=FEB, end=None)],
    ),
    "no_stopped_field": (
        [change(on=JAN), change(on=MAR, seats=2)],
        {"stopped": None},
        [held(start=JAN, end=MAR), held(start=MAR, end=None, seats=2)],
    ),
}


@pytest.mark.parametrize("case", HELD_CASES)
def test_changes_to_intervals_reference(case: str):
    rows, entry, expected = HELD_CASES[case]
    assert canon(shapes.changes_to_intervals(rows, entry=DAYS | entry)) == canon(expected)


@pytest.mark.parametrize("case", HELD_CASES)
def test_changes_to_intervals(blank: Place, case: str):
    rows, entry, expected = HELD_CASES[case]
    assert canon(read(blank, to_intervals(blank, rows, entry=entry))) == canon(expected)


def write_line_intervals(place: Place) -> None:
    entry = source.ChangesToIntervals.model_validate({"name": "line_intervals", "dataset": "raw_lines"} | LINE_DAYS)
    source.changes_to_intervals(storage=place.store, datasource="saas", entry=entry)


def test_fixture_intervals_from_the_change_log(place: Place):
    write_line_intervals(place)
    assert canon(read(place, "line_intervals")) == canon(line_intervals())
    written = dataset(place.store, "line_intervals")
    assert written is not None
    assert [(sorted(r.key), r.start, r.end) for r in written.range_keys] == [(LINE_KEYS, "valid_from", "valid_to")]


def test_round_trip(place: Place):
    write_line_intervals(place)
    entry = source.IntervalsToChanges.model_validate({"name": "line_log", "dataset": "line_intervals"} | LINE_STARTS)
    source.intervals_to_changes(storage=place.store, datasource="saas", entry=entry)
    days = shapes.changes_to_days(line_changes(), entry=LINE_DAYS)
    expected = shapes.without_repeats(days, keys=LINE_KEYS, levels=LINE_LEVELS)

    def comparable(rows: Iterable[Mapping[str, object]]) -> list[list[tuple[str, object]]]:
        """Without `seq`, and without the levels of stop rows."""
        kept = ({f: v for f, v in row.items() if not (row["stopped"] and f in LINE_LEVELS)} for row in rows)
        return canon(kept, without=["seq"])

    rows = read(place, "line_log")
    assert comparable(rows) == comparable(expected)
    assert len(rows) == len(days)


# Empty source

EMPTY: dict[str, tuple[Callable[..., str], set[str]]] = {
    "intervals_to_changes": (to_changes, {"k", "date", "seq", "stopped", "seats", "tier"}),
    "changes_to_days": (to_days, {"k", "date", "seq", "stopped", "seats", "tier"}),
    "changes_to_intervals": (to_intervals, {"k", "valid_from", "valid_to", "seats", "tier"}),
    "snapshots_to_changes": (to_snapshots, {"k", "j", "date", "seq", "stopped", "seats", "tier"}),
}


@pytest.mark.parametrize("kind", EMPTY)
def test_empty_source(blank: Place, kind: str):
    write, fields = EMPTY[kind]
    name = write(blank, [])
    assert read(blank, name) == []
    assert source.read_dataset(storage=blank.store, dataset=name, fields=sorted(fields)) == []
    with pytest.raises(ValueError, match=mentions(name, "seen")):
        _ = source.read_dataset(storage=blank.store, dataset=name, fields=["seen"])


# Recorded rows in a transform


def test_change_hidden_by_as_of(blank: Place):
    rows = [change(on=JAN), change(on=MAY, seats=2, seen=JUN_15)]
    name = to_intervals(blank, rows, entry={"recorded_at": "seen"})
    assert canon(read(blank, name, as_of=date(2026, 6, 1))) == canon([held(start=JAN, end=None)])
    assert canon(read(blank, name)) == canon([held(start=JAN, end=MAY), held(start=MAY, end=None, seats=2)])


def test_corrected_interval(blank: Place):
    rows = [interval(begins=JAN, ends=None, seen=APR), interval(begins=JAN, ends=None, seats=2, seen=MAY)]
    name = to_changes(blank, rows, entry={"recorded_at": "seen"})
    assert canon(read(blank, name)) == canon([changed(on=JAN, seats=2)])
    assert canon(read(blank, name, as_of=date(2026, 4, 15))) == canon([changed(on=JAN)])


def test_change_rows_are_not_deduplicated(blank: Place):
    rows = [change(on=JAN, seen=FEB), change(on=JAN, seats=2, seen=MAR)]
    name = to_days(blank, rows, entry={"recorded_at": "seen"})
    assert canon(read(blank, name)) == canon([changed(on=JAN), changed(on=JAN, seats=2)])
    assert canon(read(blank, name, as_of=FEB)) == canon([changed(on=JAN)])


def fixture_rows_store(*, lines: Iterable[Row]) -> Path:
    """The fixture's account changes and tables with these line change rows, under a store of their own."""
    return rows_store(machine=saas_machine(), accounts=read_csv("accounts.csv"), lines=lines, tables=saas_tables())


def scaffold(place: Place, *, transforms: list[Row], lines: str) -> None:
    mapping = SourceMapping.model_validate(transformed_mapping(transforms=transforms, lines=lines))
    _ = scaffold_datasets(machine=saas_machine(), mapping=mapping, storage=place.store)


@pytest.mark.parametrize("as_of", [None, APR])
def test_as_of_through_a_contract_dataset(place: Place, as_of: date | None):
    scaffold(place, transforms=[days_entry()], lines="line_days")
    days = shapes.changes_to_days(line_changes(), entry=days_entry(), as_of=as_of)
    expected = read_steps(storage=fixture_rows_store(lines=days), machine=saas_machine(), as_of=as_of)
    assert read_steps(storage=place.store, machine=saas_machine(), as_of=as_of) == expected


# Ties pass through


def test_tied_change_rows_at_day_level(place: Place):
    with duckdb.connect(str(place.database)) as con:
        _ = con.execute(
            "INSERT INTO line_changes VALUES "
            + "('a2', 'a2-l1', DATE '2026-03-01', 0, false, NULL, NULL, 9, 0, NULL, 'core', 'pro', 'v1')"
        )
    scaffold(place, transforms=[days_entry()], lines="line_days")
    tied = [r for r in read(place, "line_days") if (r["line"], shapes.day(r["date"])) == ("a2-l1", MAR)]
    assert sorted(str(r["seats"]) for r in tied) == ["6.0", "9.0"]
    machine = saas_machine()
    with pytest.raises(ValueError, match=mentions("a2-l1", "2026-03-01")):
        _ = read_steps(storage=place.store, machine=machine)


def test_tied_change_rows_into_intervals(blank: Place):
    rows = [change(on=JAN), change(on=JAN, seats=2), change(k="b", on=JAN)]
    name = to_intervals(blank, rows)
    tied = [r for r in read(blank, name) if r["k"] == "a"]
    assert sorted(str(r["seats"]) for r in tied) == ["1.0", "2.0"]


def test_tied_interval_rows(blank: Place):
    rows = [interval(begins=JAN, ends=None, seen=APR), interval(begins=JAN, ends=None, seats=2, seen=APR)]
    name = to_changes(blank, rows, entry={"recorded_at": "seen"})
    assert canon(read(blank, name)) == canon([changed(on=JAN), changed(on=JAN, seats=2)])


# Chains and the ledger


def test_chained_transforms(place: Place):
    mapping = transformed_mapping(transforms=[intervals_entry(), changes_entry()], lines=None)
    written = scaffold_datasets(
        machine=saas_machine(), mapping=SourceMapping.model_validate(mapping), storage=place.store
    )
    assert written[:2] == ["line_intervals", "line_log"]
    assert dataset(place.store, "line_intervals") is not None
    assert read(place, "line_log")


@pytest.mark.parametrize("as_of", [None, APR])
def test_ledger_through_a_transformed_source(place: Place, as_of: date | None):
    scaffold(place, transforms=[intervals_entry(), changes_entry()], lines="line_log")
    assert check_store(storage=place.store, machine=saas_machine()) == []
    intervals = shapes.changes_to_intervals(line_changes(), entry=intervals_entry(), as_of=as_of)
    lines = shapes.intervals_to_changes(intervals, entry=changes_entry())
    expected = read_steps(storage=fixture_rows_store(lines=lines), machine=saas_machine(), as_of=as_of)
    steps = read_steps(storage=place.store, machine=saas_machine(), as_of=as_of)
    assert compute_ledger(steps).entries == compute_ledger(expected).entries
    assert len(lines) == (20 if as_of is None else 19)


# Snapshots to change log


def snap(
    *, k: str = "a", j: str = "x", on: date, seats: float = 1, tier: str = "basic", seen: date | None = None
) -> Row:
    return {"k": k, "j": j, "day": on, "seats": seats, "tier": tier, "seen": seen}


def parent(*, owner: str = "a", on: date, noted: date | None = None) -> Row:
    return {"owner": owner, "taken": on, "noted": noted}


def snapped(*, k: str = "a", j: str = "x", on: date, seats: float = 1, tier: str = "basic", stop: bool = False) -> Row:
    return {"k": k, "j": j, "date": on, "seq": 0, "stopped": stop, "seats": seats, "tier": tier}


SNAPS_CASES: dict[str, tuple[list[Row], list[Row], dict[str, object], list[Row]]] = {
    "line_leaves_and_returns": (
        [snap(on=JAN), snap(on=MAR, seats=2)],
        [parent(on=m) for m in (JAN, FEB, MAR)],
        {},
        [snapped(on=JAN), snapped(on=FEB, stop=True), snapped(on=MAR, seats=2)],
    ),
    "last_snapshot": (
        [snap(on=m) for m in (JAN, FEB, MAR)],
        [parent(on=m) for m in (JAN, FEB, MAR)],
        {},
        [snapped(on=m) for m in (JAN, FEB, MAR)],
    ),
    "nothing_after_the_parents_last_snapshot": (
        [snap(on=JAN), snap(on=APR)],
        [parent(on=JAN), parent(on=FEB)],
        {},
        [snapped(on=JAN), snapped(on=FEB, stop=True), snapped(on=APR)],
    ),
    "gap_in_the_parents_snapshots": (
        [snap(on=JAN, tier="pro")],
        [parent(on=JAN), parent(on=MAR)],
        {},
        [snapped(on=JAN, tier="pro"), snapped(on=MAR, tier="pro", stop=True)],
    ),
    "dates_not_at_a_period_start": (
        [snap(on=JAN_10)],
        [parent(on=JAN_10), parent(on=FEB_15)],
        {},
        [snapped(on=JAN_10), snapped(on=FEB_15, stop=True)],
    ),
    "another_parents_snapshot": (
        [snap(on=JAN), snap(k="b", on=JAN)],
        [parent(on=JAN), parent(owner="b", on=JAN), parent(owner="b", on=FEB)],
        {},
        [snapped(on=JAN), snapped(k="b", on=JAN), snapped(k="b", on=FEB, stop=True)],
    ),
    "two_children_of_one_parent": (
        [snap(on=JAN), snap(j="y", on=JAN), snap(j="y", on=FEB)],
        [parent(on=JAN), parent(on=FEB)],
        {},
        [snapped(on=JAN), snapped(on=FEB, stop=True), snapped(j="y", on=JAN), snapped(j="y", on=FEB)],
    ),
    "tied_rows": (
        [snap(on=JAN), snap(on=JAN, seats=2)],
        [parent(on=JAN)],
        {},
        [snapped(on=JAN), snapped(on=JAN, seats=2)],
    ),
    "without_a_parent": (
        [snap(on=JAN), snap(on=MAR, seats=2)],
        [],
        {"within": None},
        [
            {"k": "a", "j": "x", "date": JAN, "seq": 0, "seats": 1, "tier": "basic"},
            {"k": "a", "j": "x", "date": MAR, "seq": 0, "seats": 2, "tier": "basic"},
        ],
    ),
}


@pytest.mark.parametrize("case", SNAPS_CASES)
def test_snapshots_to_changes_reference(case: str):
    rows, parents, entry, expected = SNAPS_CASES[case]
    assert canon(shapes.snapshots_to_changes(rows, entry=SNAP | entry, parents=parents)) == canon(expected)


@pytest.mark.parametrize("case", SNAPS_CASES)
def test_snapshots_to_changes(blank: Place, case: str):
    rows, parents, entry, expected = SNAPS_CASES[case]
    assert canon(read(blank, to_snapshots(blank, rows, parents=parents, entry=entry))) == canon(expected)


def test_hidden_parent_snapshot(blank: Place):
    within = {"keys": ["owner"], "date": "taken", "recorded_at": "noted"}
    name = to_snapshots(
        blank, [snap(on=JAN)], parents=[parent(on=JAN), parent(on=FEB, noted=JUN_15)], entry={"within": within}
    )
    assert canon(read(blank, name, as_of=date(2026, 6, 1))) == canon([snapped(on=JAN)])
    assert canon(read(blank, name)) == canon([snapped(on=JAN), snapped(on=FEB, stop=True)])


def test_revised_parent_snapshot(blank: Place):
    """Two recorded revisions of one parent snapshot give one stop row."""
    within = {"keys": ["owner"], "date": "taken", "recorded_at": "noted"}
    parents = [parent(on=JAN), parent(on=FEB, noted=FEB), parent(on=FEB, noted=MAR)]
    name = to_snapshots(blank, [snap(on=JAN)], parents=parents, entry={"within": within})
    assert canon(read(blank, name, as_of=date(2026, 6, 1))) == canon([snapped(on=JAN), snapped(on=FEB, stop=True)])


def revised(*, seats: float, within: bool) -> Row:
    row = snapped(on=JAN, seats=seats)
    return row if within else {f: v for f, v in row.items() if f != "stopped"}


@pytest.mark.parametrize("within", [True, False])
@pytest.mark.parametrize(("as_of", "seats"), [(date(2026, 2, 1), 12), (JAN_10, 10)])
def test_revised_snapshot_row(blank: Place, within: bool, as_of: date, seats: float):
    """Per keys and date, the visible revision recorded latest."""
    rows = [snap(on=JAN, seats=10, seen=date(2026, 1, 2)), snap(on=JAN, seats=12, seen=date(2026, 1, 20))]
    entry = {"recorded_at": "seen"} | ({} if within else {"within": None})
    expected = canon([revised(seats=seats, within=within)])
    reference = shapes.snapshots_to_changes(rows, entry=SNAP | entry, parents=[parent(on=JAN)], as_of=as_of)
    assert canon(reference) == expected
    name = to_snapshots(blank, rows, parents=[parent(on=JAN)], entry=entry)
    assert canon(read(blank, name, as_of=as_of)) == expected


def test_snapshot_rows_recorded_together(blank: Place):
    """Rows of one key and date recorded at once stay tied."""
    rows = [snap(on=JAN, seen=JAN_10), snap(on=JAN, seats=2, seen=JAN_10)]
    name = to_snapshots(blank, rows, parents=[parent(on=JAN)], entry={"recorded_at": "seen"})
    assert canon(read(blank, name, as_of=date(2026, 2, 1))) == canon([snapped(on=JAN), snapped(on=JAN, seats=2)])


def test_hidden_snapshot_row(blank: Place):
    rows = [snap(on=JAN), snap(on=FEB, seats=2, seen=JUN_15)]
    name = to_snapshots(blank, rows, parents=[parent(on=JAN), parent(on=FEB)], entry={"recorded_at": "seen"})
    expected = [snapped(on=JAN), snapped(on=FEB, stop=True)]
    assert canon(read(blank, name, as_of=date(2026, 6, 1))) == canon(expected)
    reference = shapes.snapshots_to_changes(
        rows, entry=SNAP | {"recorded_at": "seen"}, parents=[parent(on=JAN), parent(on=FEB)], as_of=date(2026, 6, 1)
    )
    assert canon(reference) == canon(expected)
    assert canon(read(blank, name)) == canon([snapped(on=JAN), snapped(on=FEB, seats=2)])


# Snapshots through the contract


def test_snapshot_to_log(blank: Place):
    machine = simple_machine()
    accounts = [{"account": "a1", "date": m, "state": "active", "region": "emea"} for m in (JAN, FEB)]
    terms = {"account": "a1", "line": "main", "base": 100, "seat_price": 10}
    lines = [terms | {"date": JAN, "seats": 10, "rate": 1.0}, terms | {"date": FEB, "seats": 12, "rate": 1.25}]
    snapshot_store(blank, machine=machine, accounts=accounts, lines=lines)
    steps = read_steps(storage=blank.store, machine=machine)
    assert line_steps(steps, line="main") == [(JAN, 0, False), (FEB, 0, False)]
    ledger = compute_ledger(steps)
    assert by_cause(ledger, date=JAN) == {"purchase": 200}
    assert by_cause(ledger, date=FEB, seq=0) == pytest.approx({"seats": 18, "rate": -42})


def test_snapshot_line_leaves_and_returns(place: Place):
    accounts, lines = saas_snapshot_accounts(JAN, FEB, MAR), [saas_snapshot_line(JAN), saas_snapshot_line(MAR)]
    snapshot_store(place, machine=saas_machine(), accounts=accounts, lines=lines)
    steps = read_steps(storage=place.store, machine=saas_machine())
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (FEB, 0, True), (MAR, 0, False)]
    ledger = compute_ledger(steps)
    assert by_cause(ledger, date=FEB) == {"line_stopped": -30}
    assert by_cause(ledger, date=MAR) == {"line_added": 30}


def test_snapshot_last_period(place: Place):
    lines = [saas_snapshot_line(m) for m in (JAN, FEB, MAR)]
    snapshot_store(place, machine=saas_machine(), accounts=saas_snapshot_accounts(JAN, FEB, MAR), lines=lines)
    assert not any(s.stopped for s in read_steps(storage=place.store, machine=saas_machine()).steps)


def test_snapshot_dated_off_a_period_start(place: Place):
    day = date(2026, 1, 15)
    snapshot_store(place, machine=saas_machine(), accounts=saas_snapshot_accounts(day), lines=[saas_snapshot_line(day)])
    steps = read_steps(storage=place.store, machine=saas_machine())
    assert line_steps(steps, line="l1") == [(day, 0, False)]
    assert by_cause(compute_ledger(steps), date=day) == {"purchase": 30}


def test_tied_snapshot_rows_refused(place: Place):
    lines = [saas_snapshot_line(JAN), saas_snapshot_line(FEB), saas_snapshot_line(FEB, seats=2)]
    snapshot_store(place, machine=saas_machine(), accounts=saas_snapshot_accounts(JAN, FEB), lines=lines)
    tied = [r for r in read(place, "line_log") if shapes.day(r["date"]) == FEB]
    assert sorted(str(r["seats"]) for r in tied) == ["1.0", "2.0"]
    machine = saas_machine()
    with pytest.raises(ValueError, match=mentions("l1", "2026-02-01")):
        _ = read_steps(storage=place.store, machine=machine)


@pytest.mark.parametrize(
    ("within", "named"),
    [({"date": "nope"}, "nope"), ({"dataset": "absent"}, "absent")],
    ids=["unknown-field", "unknown-dataset"],
)
def test_unknown_parent(place: Place, within: dict[str, object], named: str):
    machine = saas_machine()
    account_columns, line_columns = snapshot_columns(machine)
    table_dataset(place.store, database=place.database, name="account_snaps", columns=account_columns)
    table_dataset(place.store, database=place.database, name="line_snaps", columns=line_columns)
    before = store_files(place.store)
    mapping = snapshot_mapping(machine, within=within)
    with pytest.raises(ValueError, match=mentions("line_log", named)):
        _ = scaffold_datasets(machine=machine, mapping=mapping, storage=place.store)
    assert store_files(place.store) == before


def month_end_snapshots() -> tuple[list[Row], list[Row]]:
    """The fixture's account and line states at each month end, dated the month's first day."""
    steps = saas_steps()
    machine = steps.machine
    grain = machine.grain
    line_attributes = [a.name for a in machine.attributes_at(Level.LINE)]
    last = max(s.date for s in steps.steps)
    accounts: list[Row] = []
    lines: list[Row] = []
    for account, changes in steps.account_changes.items():
        period = grain.start(changes[0].date)
        while period <= grain.start(last):
            end = grain.shift(period, 1)
            change = [c for c in changes if c.date < end][-1]
            row: Row = {"account": account, "date": period, "state": change.state}
            accounts.append(row | change.attributes)
            for (owner, line), line_rows in steps.line_steps.items():
                held = [s for s in line_rows if s.date < end]
                if owner != account or not held or held[-1].stopped:
                    continue
                step = held[-1]
                attributes = {a: step.attributes[a] for a in line_attributes}
                line_row: Row = {"account": account, "line": line, "date": period, "booked_value": step.booked_value}
                lines.append(line_row | step.terms | attributes)
            period = end
    return accounts, lines


def test_fixture_through_snapshots(place: Place):
    machine = saas_machine()
    accounts, lines = month_end_snapshots()
    snapshot_store(place, machine=machine, accounts=accounts, lines=lines)
    assert check_store(storage=place.store, machine=machine) == []
    ledger = compute_ledger(read_steps(storage=place.store, machine=machine))
    _, line_entry = snapshot_entries(machine)
    changes = shapes.snapshots_to_changes(lines, entry=line_entry, parents=accounts)
    assert sum(1 for r in changes if r["stopped"]) == 3
    direct = rows_store(
        machine=machine, accounts=[r | {"seq": 0} for r in accounts], lines=changes, tables=saas_tables()
    )
    expected = compute_ledger(read_steps(storage=direct, machine=machine))
    assert (ledger.entries, ledger.roll_forwards, ledger.counts) == (
        expected.entries,
        expected.roll_forwards,
        expected.counts,
    )


# Snapshots that skip states


def test_snapshot_store_read_with_paths(place: Place):
    trial_to_churned_snapshots(place)
    steps = read_steps(storage=place.store, machine=saas_machine(), transition_paths=True)
    assert steps.transition_paths
    ledger = compute_ledger(steps)
    assert by_cause(ledger, entity_id="a1", date=FEB_28) == {}
    counts = {(c.period, c.cause): c.count for c in ledger.counts.transitions}
    assert (counts[(FEB, "conversion")], counts[(FEB, "cancel")]) == (1, 1)


def test_snapshot_store_read_without_paths(place: Place):
    trial_to_churned_snapshots(place)
    steps = read_steps(storage=place.store, machine=saas_machine())
    assert not steps.transition_paths
    with pytest.raises(ValueError, match=mentions("a1", "2026-02-28", "trial", "churned")):
        _ = compute_ledger(steps)


def test_paths_option_changes_nothing_read(place: Place):
    trial_to_churned_snapshots(place)
    plain = read_steps(storage=place.store, machine=saas_machine())
    paths = read_steps(storage=place.store, machine=saas_machine(), transition_paths=True)
    assert (paths.accounts, paths.steps, paths.combinations, paths.as_of, paths.through) == (
        plain.accounts,
        plain.steps,
        plain.combinations,
        plain.as_of,
        plain.through,
    )
