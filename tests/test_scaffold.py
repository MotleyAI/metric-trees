from datetime import date
from pathlib import Path

import duckdb
import pytest
from builders import (
    KEYLESS_BY_CAUSE,
    KEYLESS_ROWS,
    Row,
    by_cause,
    changes_entry,
    days_entry,
    intervals_entry,
    keyless_machine,
    mentions,
    saas_ledger,
    saas_machine,
    saas_mapping,
    saas_steps,
    scaffolded_store,
    transformed_mapping,
)
from stores import (
    LINE_LEVELS,
    SAAS_STORE,
    Place,
    dataset,
    empty_store,
    read_csv,
    saas_database,
    save_dataset,
    store_files,
    table_dataset,
)

from metric_trees import compute_ledger
from metric_trees.source import (
    ChangesToDays,
    ChangesToIntervals,
    DatasetMapping,
    IntervalsToChanges,
    SourceMapping,
    check_store,
    data_check,
    read_steps,
    scaffold_datasets,
)
from metric_trees.source.checks import validation_findings
from metric_trees.source.run import open_store

CONTRACT = ["account_changes", "line_changes", "price", "fx"]


def renamed(name: str) -> str:
    return f"src_{name}"


def renamed_mapping() -> SourceMapping:
    fixture = saas_mapping()
    return SourceMapping(
        datasource="saas",
        datasets={
            name: DatasetMapping(
                relation=renamed(str(d.relation)), columns={f: renamed(c) for f, c in d.columns.items()}
            )
            for name, d in fixture.datasets.items()
        },
    )


def without_recorded_at(mapping: SourceMapping) -> SourceMapping:
    return mapping.model_copy(
        update={
            "datasets": {
                name: d.model_copy(update={"columns": {f: c for f, c in d.columns.items() if f != "recorded_at"}})
                for name, d in mapping.datasets.items()
            }
        }
    )


def test_fixture_mapping_names_every_contract_dataset():
    assert sorted(saas_mapping().datasets) == sorted(CONTRACT)


def test_scaffolded_store_reads_under_other_names(tmp_path: Path):
    database = saas_database(tmp_path / "renamed.duckdb", rename=renamed)
    store = scaffolded_store(tmp_path / "store", database=database, mapping=renamed_mapping())
    assert check_store(storage=store, machine=saas_machine()) == []
    steps = read_steps(storage=store, machine=saas_machine())
    assert compute_ledger(steps).entries == saas_ledger().entries
    as_of = date(2026, 6, 1)
    assert read_steps(storage=store, machine=saas_machine(), as_of=as_of) == saas_steps(as_of=as_of)


def test_fixture_store_is_scaffold_output(tmp_path: Path):
    store = scaffolded_store(tmp_path / "store", database=None)
    for name in CONTRACT:
        written, checked_in = dataset(store, name), dataset(SAAS_STORE, name)
        assert written is not None, name
        assert checked_in is not None, name
        assert written.model_dump() == checked_in.model_dump(), name


def test_source_without_recorded_at(tmp_path: Path, saas_db: Path):
    store = scaffolded_store(tmp_path / "store", database=saas_db, mapping=without_recorded_at(saas_mapping()))
    for name in CONTRACT:
        written = dataset(store, name)
        assert written is not None, name
        assert "as_of" not in written.model_dump_json(), name
    assert check_store(storage=store, machine=saas_machine()) == []
    everything = read_steps(storage=store, machine=saas_machine())
    assert read_steps(storage=store, machine=saas_machine(), as_of=date(2026, 4, 1)) == everything.model_copy(
        update={"as_of": date(2026, 4, 1)}
    )
    assert any(s.line == "a1-l1" and s.date == date(2026, 6, 1) for s in everything.steps)


CSV_FILES = {"account_changes": "accounts.csv", "line_changes": "lines.csv", "price": "price.csv", "fx": "fx.csv"}


def intermediate_datasets(store: Path) -> SourceMapping:
    """A `raw_<name>` dataset per fixture table that renames `src_<column>` to `raw_<column>` and drops the `junk`
    account; the mapping onto them."""
    datasets: dict[str, DatasetMapping] = {}
    for name, csv_name in CSV_FILES.items():
        columns = list(read_csv(csv_name)[0])
        select = ", ".join(f"{renamed(c)} AS raw_{c}" for c in columns)
        where = f" WHERE {renamed('account')} <> 'junk'" if "account" in columns else ""
        save_dataset(
            store,
            {
                "name": f"raw_{name}",
                "data_source": "saas",
                "source": f"SELECT {select} FROM {renamed(name)}{where}",
                "fields": [{"name": f"raw_{c}"} for c in columns],
            },
        )
        datasets[name] = DatasetMapping(dataset=f"raw_{name}", columns={c: f"raw_{c}" for c in columns})
    return SourceMapping(datasource="saas", datasets=datasets)


def test_scaffold_over_a_dataset(tmp_path: Path):
    database = saas_database(tmp_path / "renamed.duckdb", rename=renamed)
    with duckdb.connect(str(database)) as con:
        _ = con.execute(
            "INSERT INTO src_account_changes VALUES "
            + "('junk', DATE '2026-01-01', 0, 'zombie', NULL, 'EUR', 'emea', 'monthly')"
        )
        _ = con.execute(
            "INSERT INTO src_line_changes VALUES "
            + "('junk', 'junk-l1', DATE '2025-12-01', 0, false, NULL, NULL, NULL, 0, NULL, 'core', 'basic', 'v1')"
        )
    store = empty_store(tmp_path / "store", database=database)
    _ = scaffolded_store(store, database=None, mapping=intermediate_datasets(store))
    assert check_store(storage=store, machine=saas_machine()) == []
    assert compute_ledger(read_steps(storage=store, machine=saas_machine())).entries == saas_ledger().entries

    # End derived after the as-of filter: the USD line changes on May 10, after the May 1 rate recorded on Jun 15.
    with duckdb.connect(str(database)) as con:
        _ = con.execute(
            "INSERT INTO src_line_changes VALUES "
            + "('a2', 'a2-l1', DATE '2026-05-10', 0, false, NULL, NULL, 7, 0, NULL, 'core', 'pro', 'v1')"
        )

    def rate_on_may_10(as_of: date | None) -> float | None:
        steps = read_steps(storage=store, machine=saas_machine(), as_of=as_of)
        return next(s.lookups["fx"]["rate"] for s in steps.steps if (s.line, s.date) == ("a2-l1", date(2026, 5, 10)))

    assert rate_on_may_10(date(2026, 6, 1)) == 1.0
    assert rate_on_may_10(None) == 1.25


KEYLESS_COLUMNS = {
    "account_changes": "account VARCHAR, date DATE, seq BIGINT, state VARCHAR, region VARCHAR, recorded_at DATE",
    "line_changes": "account VARCHAR, line VARCHAR, date DATE, seq BIGINT, stopped BOOLEAN, seats DOUBLE",
    "list_price": "base DOUBLE, seat_price DOUBLE, recorded_at DATE",
    "rate_index": "valid_from DATE, rate DOUBLE, recorded_at DATE",
}


def test_scaffold_over_a_dataset_of_keyless_tables(tmp_path: Path):
    database = tmp_path / "keyless.duckdb"
    datasets: dict[str, DatasetMapping] = {}
    with duckdb.connect(str(database)) as con:
        for name, ddl in KEYLESS_COLUMNS.items():
            columns = [c.split()[0] for c in ddl.split(", ")]
            _ = con.execute(f"CREATE TABLE src_{name} ({ddl})")
            values = [tuple(r.get(c) for c in columns) for r in KEYLESS_ROWS[name]]
            _ = con.executemany(f"INSERT INTO src_{name} VALUES ({', '.join('?' * len(columns))})", values)
            datasets[name] = DatasetMapping(dataset=f"raw_{name}", columns={c: c for c in columns})
    store = empty_store(tmp_path / "store", database=database)
    for name, d in datasets.items():
        fields = [{"name": c} for c in d.columns]
        source = f"SELECT * FROM src_{name}"
        save_dataset(store, {"name": f"raw_{name}", "data_source": "saas", "source": source, "fields": fields})
    mapping = SourceMapping(datasource="saas", datasets=datasets)
    _ = scaffolded_store(store, database=None, mapping=mapping, machine=keyless_machine())
    assert check_store(storage=store, machine=keyless_machine()) == []
    assert by_cause(compute_ledger(read_steps(storage=store, machine=keyless_machine()))) == KEYLESS_BY_CAUSE


def test_scaffold_refuses_a_mapping_without_a_contract_dataset(tmp_path: Path):
    mapping = saas_mapping()
    mapping = mapping.model_copy(update={"datasets": {k: v for k, v in mapping.datasets.items() if k != "fx"}})
    with pytest.raises(ValueError, match="fx"):
        _ = scaffolded_store(tmp_path / "store", database=None, mapping=mapping)


def test_scaffold_refuses_a_mapping_without_a_required_column(tmp_path: Path):
    mapping = saas_mapping()
    lines = mapping.datasets["line_changes"]
    columns = {f: c for f, c in lines.columns.items() if f != "seats"}
    mapping = mapping.model_copy(
        update={"datasets": mapping.datasets | {"line_changes": lines.model_copy(update={"columns": columns})}}
    )
    with pytest.raises(ValueError, match=mentions("line_changes", "seats")):
        _ = scaffolded_store(tmp_path / "store", database=None, mapping=mapping)


# Transforms

DATED_SPANS = {"k": "VARCHAR", "begins": "DATE", "ends": "DATE", "date": "DOUBLE"}
DATED_LOG = changes_entry(
    name="dated_log", dataset="dated_spans", keys=["k"], start="begins", end="ends", levels=["date"]
)


def test_mapping_accepts_the_three_kinds():
    transforms = [days_entry(), intervals_entry(), changes_entry()]
    mapping = SourceMapping.model_validate(transformed_mapping(transforms=transforms, lines=None))
    days, intervals, changes = mapping.transforms
    assert isinstance(days, ChangesToDays)
    assert isinstance(intervals, ChangesToIntervals)
    assert isinstance(changes, IntervalsToChanges)
    assert (intervals.carried, changes.stops, changes.recorded_at) == ([], True, None)
    unknown = transformed_mapping(transforms=[days_entry(kind="days_to_changes")], lines=None)
    with pytest.raises(ValueError, match="days_to_changes"):
        _ = SourceMapping.model_validate(unknown)


def test_transforms_written_first(place: Place):
    mapping = transformed_mapping(transforms=[intervals_entry(), changes_entry()], lines="line_log")
    written = scaffold_datasets(
        machine=saas_machine(), mapping=SourceMapping.model_validate(mapping), storage=place.store
    )
    assert written[:2] == ["line_intervals", "line_log"]
    assert sorted(written[2:]) == sorted(CONTRACT)
    assert all(dataset(place.store, name) is not None for name in written)
    assert check_store(storage=place.store, machine=saas_machine()) == []


# Mapping JSON → what the refusal names.
REFUSED: dict[str, tuple[Row, tuple[str, ...]]] = {
    "unknown_transform_source": (
        transformed_mapping(transforms=[days_entry(dataset="absent")], lines="line_days"),
        ("line_days", "absent"),
    ),
    "bare_relation_as_source": (
        transformed_mapping(transforms=[days_entry(dataset="price")], lines="line_days"),
        ("line_days", "price"),
    ),
    "later_transform_as_source": (
        transformed_mapping(transforms=[changes_entry(), intervals_entry()], lines="line_log"),
        ("line_log", "line_intervals"),
    ),
    "unknown_transform_field": (
        transformed_mapping(transforms=[days_entry(levels=[*LINE_LEVELS, "nope"])], lines="line_days"),
        ("line_days", "nope"),
    ),
    "field_an_earlier_transform_does_not_expose": (
        transformed_mapping(transforms=[intervals_entry(), changes_entry(recorded_at="recorded_at")], lines="line_log"),
        ("line_log", "recorded_at"),
    ),
    "named_like_a_contract_dataset": (
        transformed_mapping(transforms=[days_entry(name="line_changes")], lines=None),
        ("line_changes",),
    ),
    "two_transforms_share_a_name": (
        transformed_mapping(transforms=[days_entry(), intervals_entry(name="line_days")], lines="line_days"),
        ("line_days",),
    ),
    "named_like_its_source": (
        transformed_mapping(transforms=[days_entry(name="raw_lines")], lines=None),
        ("raw_lines",),
    ),
    "no_key": (transformed_mapping(transforms=[days_entry(keys=[])], lines="line_days"), ("line_days",)),
    "generated_name_taken": (transformed_mapping(transforms=[DATED_LOG], lines=None), ("dated_log", "date")),
    "field_named_twice": (
        transformed_mapping(transforms=[days_entry(levels=[*LINE_LEVELS, "seats"])], lines="line_days"),
        ("line_days", "seats"),
    ),
    "key_named_as_a_level": (
        transformed_mapping(transforms=[days_entry(levels=[*LINE_LEVELS, "line"])], lines="line_days"),
        ("line_days", "line"),
    ),
    "contract_column_missing_from_a_transform": (
        transformed_mapping(transforms=[days_entry()], lines="line_days", seats="nope"),
        ("line_changes", "nope"),
    ),
    "contract_recorded_at_over_a_transform": (
        transformed_mapping(transforms=[days_entry()], lines="line_days", recorded_at="recorded_at"),
        ("line_changes", "recorded_at"),
    ),
}


@pytest.mark.parametrize("case", REFUSED)
def test_refused_transforms(place: Place, case: str):
    table_dataset(place.store, database=place.database, name="dated_spans", columns=DATED_SPANS)
    mapping, named = REFUSED[case]
    machine, before, parsed = saas_machine(), store_files(place.store), SourceMapping.model_validate(mapping)
    with pytest.raises(ValueError, match=mentions(*named)):
        _ = scaffold_datasets(machine=machine, mapping=parsed, storage=place.store)
    assert store_files(place.store) == before


# Data check


def test_repeated_start_reported(tmp_path: Path, saas_db: Path):
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    with duckdb.connect(str(database)) as con:
        _ = con.execute("INSERT INTO fx VALUES ('USD', DATE '2026-03-01', DATE '2026-04-01', 1.1)")
    store = scaffolded_store(tmp_path / "store", database=database, mapping=without_recorded_at(saas_mapping()))
    report = data_check(storage=store, machine=saas_machine())
    assert any(all(part in problem for part in ("fx", "USD", "2026-03-01")) for problem in report), report


def test_clean_fixture():
    assert data_check(storage=SAAS_STORE, machine=saas_machine()) == []


def test_data_check_does_not_raise_on_ties(tmp_path: Path, saas_db: Path):
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    with duckdb.connect(str(database)) as con:
        _ = con.execute("INSERT INTO price VALUES ('core', 'pro', 'v1', 45, 15)")
    store = scaffolded_store(tmp_path / "store", database=database)
    report = data_check(storage=store, machine=saas_machine())
    assert any(all(part in problem for part in ("price", "core", "pro", "v1")) for problem in report), report


def test_data_check_reports_null_fields(tmp_path: Path, saas_db: Path):
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    with duckdb.connect(str(database)) as con:
        _ = con.execute("UPDATE account_changes SET state = NULL WHERE account = 'a1'")
    store = scaffolded_store(tmp_path / "store", database=database)
    report = data_check(storage=store, machine=saas_machine())
    assert any(all(part in problem for part in ("account_changes", "a1", "null state")) for problem in report), report


def test_drift_still_reported(tmp_path: Path, saas_db: Path):
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    with duckdb.connect(str(database)) as con:
        _ = con.execute("ALTER TABLE price DROP COLUMN seat_price")
    store = scaffolded_store(tmp_path / "store", database=database)
    report = data_check(storage=store, machine=saas_machine())
    assert any("price" in problem and "seat_price" in problem for problem in report), report


@pytest.mark.xfail(strict=True, reason="DEV-2944: validate-datasets trial-executes a {? ?} source unbound")
def test_slayer_validation_of_the_fixture_store():
    assert validation_findings(store=open_store(SAAS_STORE), names=CONTRACT, raw=True) == []
