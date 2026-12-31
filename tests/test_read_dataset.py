from datetime import date
from pathlib import Path

import duckdb
import pytest
from builders import mentions, scaffolded_store
from shapes import canon
from stores import SAAS_STORE, Place, read_csv, save_dataset

import metric_trees.source as source

FX_FIELDS = {"currency", "valid_from", "rate", "recorded_at"}


def test_reader_names_are_public():
    assert {"open_store", "Runner", "read_dataset"} <= set(source.__all__)
    runner = source.Runner(store=source.open_store(SAAS_STORE), as_of=None)
    rows = runner.run({"population": "price", "dimensions": ["price.product"], "distinct_dimension_values": False})
    assert len(rows) == len(read_csv("price.csv"))


def test_all_fields():
    rows = source.read_dataset(storage=SAAS_STORE, dataset="fx_rates")
    assert len(rows) == 4
    assert all(set(row) == FX_FIELDS for row in rows)


def test_chosen_fields():
    rows = source.read_dataset(storage=SAAS_STORE, dataset="fx_rates", fields=["currency", "rate"])
    expected = [{"currency": r["currency"], "rate": float(r["rate"])} for r in read_csv("fx_rates.csv")]
    assert canon(rows) == canon(expected)


def test_as_of_a_date():
    rows = source.read_dataset(storage=SAAS_STORE, dataset="fx_rates", as_of=date(2026, 6, 1))
    assert len(rows) == 3
    assert canon(rows) == canon(
        {
            "currency": r["currency"],
            "valid_from": date.fromisoformat(r["valid_from"]),
            "rate": float(r["rate"]),
            "recorded_at": None,
        }
        for r in read_csv("fx_rates.csv")
        if not r["recorded_at"]
    )


def test_as_of_on_a_dataset_that_does_not_use_it():
    rows = source.read_dataset(storage=SAAS_STORE, dataset="price", as_of=date(2026, 1, 1))
    assert len(rows) == len(read_csv("price.csv"))


def test_repeated_rows_kept():
    rows = source.read_dataset(storage=SAAS_STORE, dataset="line_changes", fields=["account"])
    assert sorted(str(r["account"]) for r in rows) == sorted(r["account"] for r in read_csv("lines.csv"))
    assert all(set(row) == {"account"} for row in rows)


def test_unknown_dataset():
    with pytest.raises(ValueError, match="absent"):
        _ = source.read_dataset(storage=SAAS_STORE, dataset="absent")


def test_unknown_field():
    with pytest.raises(ValueError, match=mentions("fx_rates", "nope")):
        _ = source.read_dataset(storage=SAAS_STORE, dataset="fx_rates", fields=["currency", "nope"])


def test_decimal_column(tmp_path: Path, saas_db: Path):
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    with duckdb.connect(str(database)) as con:
        _ = con.execute("ALTER TABLE fx_rates ALTER rate TYPE DECIMAL(6, 4)")
    store = scaffolded_store(tmp_path / "store", database=database)
    rates = [row["rate"] for row in source.read_dataset(storage=store, dataset="fx_rates")]
    assert sorted(str(rate) for rate in rates) == ["1.0", "1.0", "1.25", "1.25"]
    assert all(type(rate) is float for rate in rates)


def test_fields_that_cannot_be_told(place: Place):
    def stage(name: str) -> dict[str, object]:
        dimensions = ["raw_lines.account"]
        return {"name": name, "population": "raw_lines", "dimensions": dimensions, "distinct_dimension_values": False}

    union = {"operation": "union", "inputs": ["first", "second"]}
    stages = [stage("first"), stage("second"), union]
    save_dataset(place.store, {"name": "both", "data_source": "saas", "source_queries": stages})
    with pytest.raises(ValueError, match=mentions("both", "fields")):
        _ = source.read_dataset(storage=place.store, dataset="both")
    rows = source.read_dataset(storage=place.store, dataset="both", fields=["account"])
    assert rows
    assert all(set(row) == {"account"} for row in rows)
