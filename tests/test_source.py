from datetime import date
from pathlib import Path

import duckdb
import pytest
from builders import (
    APR,
    FEB,
    JAN,
    JUN,
    KEYLESS_BY_CAUSE,
    KEYLESS_ROWS,
    MAR,
    MAY,
    by_cause,
    fx_row,
    keyless_machine,
    line_steps,
    mentions,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_mapping,
    saas_steps,
    saas_tables,
    scaffolded_store,
    small_saas_ledger,
    small_saas_steps,
)
from slayer.core.models import DatasetField, SlayerDataset  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from stores import SAAS_STORE, delete_dataset, edit_dataset, read_csv

from metric_trees import AccountPeriod, StateStock, StepLog, compute_ledger
from metric_trees.source import check_store, read_rows, read_steps

MAY_10 = date(2026, 5, 10)


@pytest.fixture
def store(tmp_path: Path, saas_db: Path) -> Path:
    """A scaffolded store over a copy of the fixture database."""
    database = tmp_path / "saas.duckdb"
    _ = database.write_bytes(saas_db.read_bytes())
    return scaffolded_store(tmp_path / "store", database=database)


def without_field(name: str):
    def edit(d: SlayerDataset) -> SlayerDataset:
        return d.model_copy(update={"fields": [f for f in d.fields if f.name != name]})

    return edit


def usd_steps(*, lines: list[dict[str, object]], fx: list[dict[str, object]], as_of: date | None = None) -> StepLog:
    account = saas_account(on=JAN, state="active", currency="USD", region="americas")
    return small_saas_steps(
        accounts=[account], lines=lines, tables={"price": read_csv("price.csv"), "fx": fx}, as_of=as_of
    )


# Contract datasets


def test_fixture_store():
    steps = read_steps(storage=SAAS_STORE, machine=saas_machine())
    assert compute_ledger(steps).entries == saas_ledger().entries


def test_fixture_store_as_of():
    as_of = date(2026, 6, 1)
    assert read_steps(storage=SAAS_STORE, machine=saas_machine(), as_of=as_of) == saas_steps(as_of=as_of)


def test_renamed_datasets(store: Path):
    names = {"account_changes": "acc", "line_changes": "lin", "price": "p", "fx": "x"}
    for old, new in names.items():
        edit_dataset(store, old, lambda d, new=new: d.model_copy(update={"name": new}))
    steps = read_steps(
        storage=store, machine=saas_machine(), accounts="acc", lines="lin", tables={"price": "p", "fx": "x"}
    )
    assert steps == saas_steps()


def test_default_names_refused_after_rename(store: Path):
    edit_dataset(store, "fx", lambda d: d.model_copy(update={"name": "x"}))
    machine = saas_machine()
    with pytest.raises(ValueError, match="fx"):
        _ = read_steps(storage=store, machine=machine)


def test_end_derived_after_the_as_of_filter():
    fx = [
        fx_row(valid_from=date(2025, 1, 1), rate=1.25),
        fx_row(valid_from=MAR, rate=1.0),
        fx_row(valid_from=MAY, rate=1.25, recorded_at=date(2026, 6, 15)),
    ]
    lines = [saas_line(on=JAN), saas_line(on=MAY_10, seats=2)]

    def rate_on_may_10(as_of: date | None) -> float | None:
        steps = usd_steps(lines=lines, fx=fx, as_of=as_of)
        return next(s.lookups["fx"]["rate"] for s in steps.steps if s.date == MAY_10)

    assert rate_on_may_10(date(2026, 6, 1)) == 1.0
    assert rate_on_may_10(None) == 1.25


# Store conformance


def test_missing_field(store: Path):
    edit_dataset(store, "line_changes", without_field("discount"))
    machine = saas_machine()
    with pytest.raises(ValueError, match=mentions("line_changes", "discount")):
        _ = read_steps(storage=store, machine=machine)
    problems = check_store(storage=store, machine=machine)
    assert any("discount" in p and "line_changes" in p for p in problems)


def test_dated_table_without_an_as_of_key(store: Path):
    edit_dataset(store, "fx", lambda d: d.model_copy(update={"range_keys": []}))
    machine = saas_machine()
    with pytest.raises(ValueError, match=r"(?s)(?=.*fx)(?=.*(as-of|range) key)"):
        _ = read_steps(storage=store, machine=machine)


def test_recorded_at_without_as_of(tmp_path: Path, saas_db: Path):
    mapping = saas_mapping()
    accounts = mapping.datasets["account_changes"]
    columns = {f: c for f, c in accounts.columns.items() if f != "recorded_at"}
    datasets = mapping.datasets | {"account_changes": accounts.model_copy(update={"columns": columns})}
    store = scaffolded_store(
        tmp_path / "store", database=saas_db, mapping=mapping.model_copy(update={"datasets": datasets})
    )
    edit_dataset(
        store,
        "account_changes",
        lambda d: d.model_copy(update={"fields": [*d.fields, DatasetField(name="recorded_at")]}),
    )
    machine = saas_machine()
    with pytest.raises(ValueError, match=mentions("account_changes", "as_of")):
        _ = read_steps(storage=store, machine=machine)


def test_missing_dataset(store: Path):
    delete_dataset(store, "fx")
    machine = saas_machine()
    with pytest.raises(ValueError, match="fx"):
        _ = read_steps(storage=store, machine=machine)


def test_conformance_check_reads_no_rows(tmp_path: Path):
    store = scaffolded_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    assert check_store(storage=store, machine=saas_machine()) == []


def test_conformance_check_on_the_fixture_store():
    assert check_store(storage=SAAS_STORE, machine=saas_machine()) == []


# Steps and lookups resolved in the source


def test_levels_and_lookups_on_every_step():
    steps = saas_steps()
    for s in steps.steps:
        if s.stopped:
            continue
        assert set(s.terms) == {"seats", "discount", "custom_seat_price"}
        assert {"currency", "region", "payment_period", "product", "tier", "price_version"} <= set(s.attributes)
        assert set(s.lookups["price"]) == {"base_fee", "seat_price"}
        assert set(s.lookups["fx"]) == {"rate"}
    step = next(s for s in steps.steps if (s.line, s.date, s.seq) == ("a1-l1", date(2026, 2, 15), 2))
    assert (step.account, step.state, step.terms["seats"], step.attributes["tier"]) == ("a1", "active", 8, "pro")
    assert step.lookups == {"price": {"base_fee": 40, "seat_price": 15}, "fx": {"rate": 1}}
    trial = next(s for s in steps.steps if (s.line, s.date) == ("a2-l1", date(2026, 1, 5)))
    assert (trial.state, trial.lookups["fx"]["rate"]) == ("trial", 1.25)


def test_each_step_once():
    keys = [(s.account, s.line, s.date, s.seq) for s in saas_steps().steps]
    assert len(keys) == len(set(keys))
    assert keys == sorted(keys)


def test_account_change_gives_a_step_to_every_line():
    a4 = {(s.line, s.date) for s in saas_steps().steps if s.account == "a4" and s.date == date(2026, 5, 5)}
    assert a4 == {("a4-l3", date(2026, 5, 5)), ("a4-l4", date(2026, 5, 5))}


def test_dated_table_step_only_for_matching_lines():
    table_steps = {(s.account, s.line, s.date) for s in saas_steps().steps if s.seq == -1}
    assert table_steps == {("a2", "a2-l1", MAR), ("a2", "a2-l1", MAY)}


def test_keyless_tables():
    rows = KEYLESS_ROWS
    tables = {t: rows[t] for t in ["list_price", "rate_index"]}
    steps = read_rows(
        machine=keyless_machine(), accounts=rows["account_changes"], lines=rows["line_changes"], tables=tables
    )
    assert line_steps(steps, line="main") == [(JAN, 0, False), (MAR, -1, False), (MAY, 0, False)]
    assert by_cause(compute_ledger(steps)) == KEYLESS_BY_CAUSE


def test_unresolved_lookup():
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(on=JAN), saas_line(on=FEB, price_version="v9")]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "2026-02-01", "price", "v9")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


def test_null_lookup_key():
    accounts, lines = [saas_account(on=JAN, state="active", currency=None)], [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "fx")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


def test_null_line_refused():
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(on=JAN), saas_line(on=FEB, seats=9) | {"line": None}]
    with pytest.raises(ValueError, match=mentions("line_changes", "a1", "2026-02-01", "null line")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


def test_null_account_refused():
    accounts = [saas_account(on=JAN, state="active"), saas_account(on=FEB, state="active") | {"account": None}]
    lines = [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("account_changes", "2026-02-01", "null account")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


def test_null_stopped_refused(store: Path, tmp_path: Path):
    with duckdb.connect(str(tmp_path / "saas.duckdb")) as con:
        _ = con.execute("UPDATE line_changes SET stopped = NULL WHERE line = 'a1-l1' AND date = DATE '2026-02-15'")
    machine = saas_machine()
    with pytest.raises(ValueError, match=mentions("line_changes", "a1-l1", "2026-02-15", "null stopped")):
        _ = read_steps(storage=store, machine=machine)


def test_null_lookup_column_refused():
    price = read_csv("price.csv")
    price[0] = price[0] | {"base_fee": ""}
    tables = {"price": price, "fx": saas_tables()["fx"]}
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("price", price[0]["product"], price[0]["tier"], "null base_fee")):
        _ = small_saas_steps(accounts=accounts, lines=lines, tables=tables)


def test_decimal_column(store: Path, tmp_path: Path):
    with duckdb.connect(str(tmp_path / "saas.duckdb")) as con:
        _ = con.execute("ALTER TABLE line_changes ALTER seats TYPE DECIMAL(6, 2)")
        _ = con.execute("ALTER TABLE fx ALTER rate TYPE DECIMAL(6, 4)")
    steps = read_steps(storage=store, machine=saas_machine())
    seats = [s.terms["seats"] for s in steps.steps if not s.stopped]
    rates = [s.lookups["fx"]["rate"] for s in steps.steps if not s.stopped]
    assert all(type(v) is float for v in [*seats, *rates])
    assert compute_ledger(steps).entries == saas_ledger().entries


def test_repeated_step_from_joins(store: Path):
    def no_end(d: SlayerDataset) -> SlayerDataset:
        fields = [
            f.model_copy(update={"expression": "CAST(NULL AS DATE)"}) if f.name == "valid_to" else f for f in d.fields
        ]
        return d.model_copy(update={"fields": fields})

    edit_dataset(store, "fx", no_end)
    machine = saas_machine()
    with pytest.raises(ValueError, match=r"(?s)(?=.*a2)(?=.*(?i:repeat))"):
        _ = read_steps(storage=store, machine=machine)


def test_repeated_step_refused_by_the_step_log():
    steps = saas_steps()
    data = steps.model_dump()
    data["steps"] = [*data["steps"], data["steps"][0]]
    with pytest.raises(ValueError, match=mentions("a1", "a1-l1", "2026-01-10")):
        _ = StepLog.model_validate(data)


def test_step_log_round_trips():
    steps = saas_steps()
    assert StepLog.model_validate_json(steps.model_dump_json()) == steps


# Mixed combinations from the source


def combination_keys(steps: StepLog, *, on: date, table: str) -> set[tuple[str, ...]]:
    return {tuple(c.keys.values()) for c in steps.combinations if c.date == on and c.table == table}


def test_two_changed_keys():
    steps = small_saas_steps(
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN), saas_line(on=FEB, tier="pro", price_version="v2")],
    )
    assert combination_keys(steps, on=FEB, table="price") == {
        ("core", "basic", "v1"),
        ("core", "pro", "v1"),
        ("core", "basic", "v2"),
        ("core", "pro", "v2"),
    }
    rows = [c for c in steps.combinations if c.date == FEB and c.table == "price"]
    assert len(rows) == 4
    assert next(c.columns for c in rows if c.keys == {"product": "core", "tier": "pro", "price_version": "v1"}) == {
        "base_fee": 40,
        "seat_price": 15,
    }


def test_one_changed_key():
    steps = small_saas_steps(
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN), saas_line(on=FEB, tier="pro")],
    )
    assert combination_keys(steps, on=FEB, table="price") == {("core", "basic", "v1"), ("core", "pro", "v1")}
    assert len([c for c in steps.combinations if c.date == FEB]) == 2


def test_no_combinations_without_key_changes():
    steps = small_saas_steps(
        accounts=[saas_account(on=JAN, state="active")], lines=[saas_line(on=JAN), saas_line(on=FEB, seats=3)]
    )
    assert steps.combinations == []


def test_dated_combination_as_of_the_step():
    feb_15 = date(2026, 2, 15)
    accounts = [saas_account(on=JAN, state="active"), saas_account(on=feb_15, state="active", currency="USD")]
    steps = small_saas_steps(accounts=accounts, lines=[saas_line(on=JAN), saas_line(on=feb_15, seats=2)])
    fx = {c.keys["currency"]: c.columns["rate"] for c in steps.combinations if c.table == "fx"}
    assert fx == {"EUR": 1, "USD": 1.25}


def test_repeated_combination_refused():
    steps = small_saas_steps(
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN), saas_line(on=FEB, tier="pro")],
    )
    data = steps.model_dump()
    data["combinations"] = [*data["combinations"], data["combinations"][0]]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "2026-02-01", "price")):
        _ = StepLog.model_validate(data)


# Period-start states from the source


def test_stock_at_period_start():
    accounts = [
        saas_account(on=date(2026, 1, 20), state="active"),
        saas_account(on=date(2026, 5, 5), state="suspended"),
    ]
    lines = [saas_line(on=date(2026, 1, 20)), saas_line(on=date(2026, 6, 10), seats=2)]
    ledger = small_saas_ledger(accounts=accounts, lines=lines)
    stocks = ledger.counts.stocks
    for period in (FEB, MAR, APR, MAY):
        assert StateStock(period=period, state="active", count=1) in stocks
    assert StateStock(period=JUN, state="suspended", count=1) in stocks
    assert not any(s.period == JAN for s in stocks)


def test_change_on_the_first_day():
    accounts = [saas_account(on=date(2026, 1, 10), state="trial"), saas_account(on=FEB, state="active")]
    ledger = small_saas_ledger(accounts=accounts, lines=[saas_line(on=date(2026, 1, 10))])
    assert StateStock(period=FEB, state="trial", count=1) in ledger.counts.stocks
    feb = next(p for p in ledger.account_periods if p.period == FEB)
    assert feb == AccountPeriod(
        entity_id="a1", period=FEB, opening_state="trial", closing_state="active", valued_before=False
    )
    assert by_cause(ledger, date=FEB) == {"conversion": 30}


# Ties refused


def test_tied_dated_rows():
    fx = [fx_row(valid_from=date(2025, 1, 1), rate=1.25), fx_row(valid_from=MAR, rate=1.0, recorded_at=FEB)]
    fx.append(fx_row(valid_from=MAR, rate=1.1, recorded_at=FEB))
    lines = [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("fx", "USD", "2026-03-01")):
        _ = usd_steps(lines=lines, fx=fx)


def test_tied_undated_rows():
    price = [r | {"recorded_at": "2026-01-01"} for r in read_csv("price.csv")]
    price.append(price[1] | {"base_fee": "45"})
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    tables = {"price": price, "fx": saas_tables()["fx"]}
    with pytest.raises(ValueError, match=mentions("price", "core", "pro", "v1")):
        _ = small_saas_steps(accounts=accounts, lines=lines, tables=tables)


def test_latest_recorded_lookup_row_wins():
    price = [r | {"recorded_at": "2026-01-01"} for r in read_csv("price.csv")]
    price.append(price[0] | {"base_fee": "30", "recorded_at": "2026-02-01"})
    tables = {"price": price, "fx": saas_tables()["fx"]}
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    assert by_cause(small_saas_ledger(accounts=accounts, lines=lines, tables=tables)) == {"purchase": 40}
    early = small_saas_ledger(accounts=accounts, lines=lines, tables=tables, as_of=date(2026, 1, 15))
    assert by_cause(early) == {"purchase": 30}
