from datetime import date
from pathlib import Path

import duckdb
import pytest
from builders import (
    JAN,
    KEYLESS_BY_CAUSE,
    KEYLESS_ROWS,
    MAR,
    MAY,
    Row,
    by_cause,
    changes_entry,
    dataset_backed_store,
    days_entry,
    eur_rates,
    fx_row,
    intervals_entry,
    keyless_machine,
    mentions,
    rows_store,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_mapping,
    saas_steps,
    saas_translated,
    scaffolded_store,
    surcharge_machine,
    surcharge_row,
    transformed_mapping,
)
from stores import (
    LINE_LEVELS,
    SAAS_STORE,
    Place,
    dataset,
    edit_dataset,
    empty_store,
    read_csv,
    saas_database,
    save_dataset,
    size_field,
    store_files,
    table_dataset,
)

import metric_trees
from metric_trees import compute_ledger, write_facts
from metric_trees.source import (
    ChangesToDays,
    ChangesToIntervals,
    DatasetMapping,
    IntervalsToChanges,
    SourceMapping,
    check_store,
    data_check,
    read_dataset,
    read_steps,
    scaffold_datasets,
)
from metric_trees.source.checks import validation_findings
from metric_trees.source.contract import VALID_TO, FieldType, contracts
from metric_trees.source.run import open_store

CONTRACT = ["account_changes", "line_changes", "price", "fx_rates"]
LEVELS = "levels"
STORED = [*CONTRACT, LEVELS]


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
    ledger = compute_ledger(steps)
    assert ledger.entries == saas_ledger().entries
    assert metric_trees.translate_ledger(ledger=ledger, storage=store).entries == saas_translated().entries
    as_of = date(2026, 6, 1)
    assert read_steps(storage=store, machine=saas_machine(), as_of=as_of) == saas_steps(as_of=as_of)


def test_fixture_store_is_scaffold_output(tmp_path: Path):
    store = scaffolded_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    for name in STORED:
        written, checked_in = dataset(store, name), dataset(SAAS_STORE, name)
        assert written is not None, name
        assert checked_in is not None, name
        assert written.model_dump() == checked_in.model_dump(), name
    datasets = sorted(f.name for f in SAAS_STORE.rglob("*.dataset.yaml"))
    assert datasets == sorted(f"{name}.dataset.yaml" for name in STORED)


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


CSV_FILES = {
    "account_changes": "accounts.csv",
    "line_changes": "lines.csv",
    "price": "price.csv",
    "fx_rates": "fx_rates.csv",
}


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


GROUPING_META = {"metric_trees": {"account_periods": {"fields": [size_field()]}}}


def declare_meta(store: Path, name: str) -> None:
    edit_dataset(store, name, lambda d: d.model_copy(update={"meta": (d.meta or {}) | GROUPING_META}))


def test_grouping_fields_carried_from_the_mapped_dataset(tmp_path: Path):
    database = saas_database(tmp_path / "renamed.duckdb", rename=renamed)
    store = empty_store(tmp_path / "store", database=database)
    mapping = intermediate_datasets(store)
    declare_meta(store, "raw_account_changes")
    for _ in range(2):
        _ = scaffold_datasets(machine=saas_machine(), mapping=mapping, storage=store)
    found = dataset(store, "account_changes")
    assert found is not None
    assert (found.meta or {}).get("metric_trees") == GROUPING_META["metric_trees"]
    ledger = compute_ledger(read_steps(storage=store, machine=saas_machine(), period_steps=True))
    assert write_facts(ledger=ledger, storage=store, target=tmp_path / "facts").fields == ["size"]


def test_grouping_fields_in_the_mapping_entry(tmp_path: Path):
    mapping = saas_mapping()
    declared = (mapping.datasets["account_changes"].meta or {}).get("metric_trees")
    assert declared == GROUPING_META["metric_trees"]
    store = scaffolded_store(tmp_path / "store", database=tmp_path / "absent.duckdb", mapping=mapping)
    found = dataset(store, "account_changes")
    assert found is not None
    assert (found.meta or {}).get("metric_trees") == declared


def test_grouping_fields_declared_twice_refused(tmp_path: Path):
    database = saas_database(tmp_path / "renamed.duckdb", rename=renamed)
    store = empty_store(tmp_path / "store", database=database)
    mapping = intermediate_datasets(store)
    declare_meta(store, "raw_account_changes")
    entry = mapping.datasets["account_changes"].model_copy(update={"meta": GROUPING_META})
    mapping = mapping.model_copy(update={"datasets": mapping.datasets | {"account_changes": entry}})
    before, machine = store_files(store), saas_machine()
    with pytest.raises(ValueError, match="account_changes"):
        _ = scaffold_datasets(machine=machine, mapping=mapping, storage=store)
    assert store_files(store) == before


def test_meta_carried_through_a_transform(place: Place):
    declare_meta(place.store, "raw_lines")
    mapping = transformed_mapping(transforms=[intervals_entry(), changes_entry()], lines="line_log")
    _ = scaffold_datasets(machine=saas_machine(), mapping=SourceMapping.model_validate(mapping), storage=place.store)
    metas = {name: (found.meta or {}).get("metric_trees") for name in CONTRACT if (found := dataset(place.store, name))}
    fixture = (saas_mapping().datasets["account_changes"].meta or {}).get("metric_trees")
    assert metas == dict.fromkeys(CONTRACT) | {
        "account_changes": fixture,
        "line_changes": GROUPING_META["metric_trees"],
    }


def test_end_derived_after_the_as_of_filter_over_a_dataset(tmp_path: Path):
    may_10 = date(2026, 5, 10)
    machine = surcharge_machine()
    rows: dict[str, list[Row]] = {
        "account_changes": [saas_account(on=JAN, state="active")],
        "line_changes": [saas_line(on=JAN), saas_line(on=may_10, seats=2)],
        "price": [dict(r) for r in read_csv("price.csv")],
        "fx_rates": eur_rates(),
        "surcharge": [
            surcharge_row(valid_from=date(2025, 1, 1), factor=1.0),
            surcharge_row(valid_from=MAR, factor=1.1),
            surcharge_row(valid_from=MAY, factor=1.2, recorded_at=date(2026, 6, 15)),
        ],
    }
    store = dataset_backed_store(tmp_path, machine=machine, rows=rows)
    assert check_store(storage=store, machine=machine) == []

    def factor_on_may_10(as_of: date | None) -> float:
        steps = read_steps(storage=store, machine=machine, as_of=as_of)
        return next(s.lookups["surcharge"]["factor"] for s in steps.steps if s.date == may_10)

    assert factor_on_may_10(date(2026, 6, 1)) == 1.1
    assert factor_on_may_10(None) == 1.2


def test_latest_recorded_rate():
    rates = [
        *eur_rates(),
        fx_row(valid_from=date(2025, 1, 1), rate=1.25),
        fx_row(valid_from=MAR, rate=1.1, recorded_at=date(2026, 4, 1)),
        fx_row(valid_from=MAR, rate=1.2, recorded_at=date(2026, 5, 1)),
    ]
    tables = {"price": [dict(r) for r in read_csv("price.csv")], "fx_rates": rates}
    store = rows_store(
        machine=saas_machine(),
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN)],
        tables=tables,
    )

    def march_usd(as_of: date | None) -> list[float]:
        rows = read_dataset(storage=store, dataset="fx_rates", as_of=as_of)
        return [float(str(r["rate"])) for r in rows if (r["currency"], r["valid_from"]) == ("USD", MAR)]

    assert march_usd(date(2026, 4, 15)) == [1.1]
    assert march_usd(None) == [1.2]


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
    mapping = mapping.model_copy(update={"datasets": {k: v for k, v in mapping.datasets.items() if k != "fx_rates"}})
    with pytest.raises(ValueError, match="fx_rates"):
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
    assert sorted(written[2:]) == sorted(STORED)
    assert written[-1] == LEVELS
    assert all(dataset(place.store, name) is not None for name in written)
    assert check_store(storage=place.store, machine=saas_machine()) == []


SNAPSHOT_WITHIN_ABSENT: Row = {
    "name": "line_log",
    "kind": "snapshots_to_changes",
    "dataset": "raw_lines",
    "keys": ["account", "line"],
    "levels": [*LINE_LEVELS],
    "date": "date",
    "within": {"dataset": "absent", "keys": ["account"], "date": "date"},
}

# Mapping JSON → what the refusal names.
REFUSED: dict[str, tuple[Row, tuple[str, ...]]] = {
    "unknown_transform_source": (
        transformed_mapping(transforms=[days_entry(dataset="absent")], lines="line_days"),
        ("line_days", "absent"),
    ),
    "unknown_snapshot_parent": (
        transformed_mapping(transforms=[SNAPSHOT_WITHIN_ABSENT], lines=None),
        ("line_log", "absent"),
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


# Field types


def field_types(store: Path, name: str) -> dict[str, str]:
    """Field → declared datatype of a stored dataset, every field typed."""
    stored = dataset(store, name)
    assert stored is not None, name
    assert stored.fields, name
    assert all(f.datatype is not None for f in stored.fields), name
    return {f.name: str(f.datatype) for f in stored.fields}


def test_query_backed_dataset_carries_its_field_types(tmp_path: Path):
    machine = surcharge_machine()
    store = dataset_backed_store(tmp_path, machine=machine, rows={})
    for contract in contracts(machine):
        expected = {f: t.value for f, t in contract.fields.items()}
        if contract.dated:
            expected[VALID_TO] = FieldType.DATE.value
        assert field_types(store, contract.name) == expected, contract.name


def test_transform_outputs_carry_their_field_types(place: Place):
    mapping = transformed_mapping(transforms=[intervals_entry(), changes_entry()], lines="line_log")
    machine = saas_machine()
    written = scaffold_datasets(machine=machine, mapping=SourceMapping.model_validate(mapping), storage=place.store)
    types = {name: field_types(place.store, name) for name in written}
    for contract in contracts(machine):
        expected = {f: t.value for f, t in contract.fields.items()}
        assert types[contract.name].items() <= expected.items(), contract.name
    assert sorted(types["line_changes"]) == sorted(["account", "line", "date", "seq", "stopped", *LINE_LEVELS])
    assert types["line_log"]["date"] == types["line_intervals"]["valid_from"] == FieldType.DATE.value


# Data check


def test_tied_rates_reported(tmp_path: Path, saas_db: Path):
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    with duckdb.connect(str(database)) as con:
        _ = con.execute("INSERT INTO fx_rates VALUES ('USD', DATE '2026-03-01', NULL, 1.1)")
    store = scaffolded_store(tmp_path / "store", database=database)
    report = data_check(storage=store, machine=saas_machine())
    assert any(all(part in problem for part in ("fx_rates", "USD", "2026-03-01")) for problem in report), report
    assert compute_ledger(read_steps(storage=store, machine=saas_machine())).entries == saas_ledger().entries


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


def test_slayer_validation_of_the_fixture_store():
    assert validation_findings(store=open_store(SAAS_STORE), names=CONTRACT) == []
