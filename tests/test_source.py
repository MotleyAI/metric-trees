import json
import re
from datetime import date
from pathlib import Path

import duckdb
import pytest
from builders import (
    APR,
    FEB,
    JAN,
    JAN_20,
    KEYLESS_BY_CAUSE,
    KEYLESS_ROWS,
    MAR,
    MAY,
    Row,
    acct,
    by_cause,
    dataset_backed_store,
    eur_rates,
    fx_row,
    keyless_machine,
    lever_account,
    lever_line,
    lever_machine,
    lever_store,
    line_steps,
    list_price,
    mentions,
    rows_store,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_mapping,
    saas_rows_store,
    saas_steps,
    saas_tables,
    scaffolded_store,
    small_saas_ledger,
    small_saas_steps,
    small_saas_store,
    surcharge_machine,
    surcharge_row,
)
from slayer.core.enums import DataType
from slayer.core.models import DatasetField, SlayerDataset
from stores import SAAS_STORE, delete_dataset, edit_dataset, read_csv, retype_fields, undeclare_fields

from metric_trees import StepLog, compute_ledger
from metric_trees.source import check_store, read_steps
from metric_trees.source.contract import contracts

MAY_10 = date(2026, 5, 10)
TABLE_SEQ = -1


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


def surcharge_tables(surcharge: list[Row], *, rates: list[Row] | None = None) -> dict[str, list[Row]]:
    price: list[Row] = [dict(r) for r in read_csv("price.csv")]
    return {"price": price, "fx_rates": eur_rates() if rates is None else rates, "surcharge": surcharge}


def surcharge_store(*, accounts: list[Row], lines: list[Row], surcharge: list[Row]) -> Path:
    return small_saas_store(
        accounts=accounts, lines=lines, tables=surcharge_tables(surcharge), machine=surcharge_machine()
    )


def surcharge_steps(
    *, accounts: list[Row], lines: list[Row], surcharge: list[Row], as_of: date | None = None
) -> StepLog:
    store = surcharge_store(accounts=accounts, lines=lines, surcharge=surcharge)
    return read_steps(storage=store, machine=surcharge_machine(), as_of=as_of)


EMEA_SURCHARGE = [
    surcharge_row(valid_from=date(2025, 1, 1), factor=1.0),
    surcharge_row(valid_from=MAR, factor=1.1),
    surcharge_row(valid_from=MAY, factor=1.2, recorded_at=date(2026, 6, 15)),
]


# Contract datasets


def test_fixture_store():
    assert saas_steps() == read_steps(storage=saas_rows_store(), machine=saas_machine())


def test_fixture_store_as_of():
    as_of = date(2026, 6, 1)
    assert saas_steps(as_of=as_of) == read_steps(storage=saas_rows_store(), machine=saas_machine(), as_of=as_of)


def test_contract_dataset_names():
    assert [c.name for c in contracts(saas_machine())] == ["account_changes", "line_changes", "price", "fx_rates"]


def test_renamed_datasets(store: Path):
    edit_dataset(store, "line_changes", lambda d: d.model_copy(update={"name": "lin"}))
    machine = saas_machine()
    with pytest.raises(ValueError, match="line_changes"):
        _ = read_steps(storage=store, machine=machine)
    assert any("line_changes" in p for p in check_store(storage=store, machine=machine))


def test_rates_without_a_currency(store: Path):
    machine = saas_machine(currency=None)
    assert "fx_rates" not in [c.name for c in contracts(machine)]
    delete_dataset(store, "fx_rates")
    assert check_store(storage=store, machine=machine) == []


def test_end_derived_after_the_as_of_filter():
    lines = [saas_line(on=JAN), saas_line(on=MAY_10, seats=2)]

    def factor_on_may_10(as_of: date | None) -> float:
        steps = surcharge_steps(
            accounts=[saas_account(on=JAN, state="active")], lines=lines, surcharge=EMEA_SURCHARGE, as_of=as_of
        )
        return next(s.lookups["surcharge"]["factor"] for s in steps.steps if s.date == MAY_10)

    assert factor_on_may_10(date(2026, 6, 1)) == 1.1
    assert factor_on_may_10(None) == 1.2


# Store conformance


def test_missing_field(store: Path):
    edit_dataset(store, "line_changes", without_field("discount"))
    machine = saas_machine()
    with pytest.raises(ValueError, match=mentions("line_changes", "discount")):
        _ = read_steps(storage=store, machine=machine)
    problems = check_store(storage=store, machine=machine)
    assert any("discount" in p and "line_changes" in p for p in problems)


def test_dated_table_without_an_as_of_key():
    lines = [saas_line(on=JAN)]
    store = surcharge_store(accounts=[saas_account(on=JAN, state="active")], lines=lines, surcharge=EMEA_SURCHARGE)
    edit_dataset(store, "surcharge", lambda d: d.model_copy(update={"range_keys": []}))
    machine = surcharge_machine()
    with pytest.raises(ValueError, match=r"(?s)(?=.*surcharge)(?=.*(as-of|range) key)"):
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
    delete_dataset(store, "price")
    machine = saas_machine()
    with pytest.raises(ValueError, match="price"):
        _ = read_steps(storage=store, machine=machine)


def test_missing_rates_dataset(store: Path):
    delete_dataset(store, "fx_rates")
    machine = saas_machine()
    assert any("fx_rates" in p for p in check_store(storage=store, machine=machine))
    with pytest.raises(ValueError, match="fx_rates"):
        _ = read_steps(storage=store, machine=machine)


def test_rates_dataset_without_rate(store: Path):
    edit_dataset(store, "fx_rates", without_field("rate"))
    problems = check_store(storage=store, machine=saas_machine())
    assert any("fx_rates" in p and "rate" in p for p in problems), problems


def test_conformance_check_reads_no_rows(tmp_path: Path):
    store = scaffolded_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    assert check_store(storage=store, machine=saas_machine()) == []


def test_missing_datasource(tmp_path: Path):
    store, machine = scaffolded_store(tmp_path / "store", database=tmp_path / "absent.duckdb"), saas_machine()
    (store / "datasources" / "saas.yaml").unlink()
    problems = check_store(storage=store, machine=machine)
    assert len(problems) == len(contracts(machine)), problems
    for contract, problem in zip(contracts(machine), problems, strict=True):
        assert re.search(naming(contract.name, "datasource", "'saas'"), problem), problem
    with pytest.raises(ValueError, match="datasource 'saas'"):
        _ = read_steps(storage=store, machine=machine)


def test_conformance_check_on_the_fixture_store():
    assert check_store(storage=SAAS_STORE, machine=saas_machine()) == []


# Field types

DATE_TIME = "(datetime|timestamp)"
# (dataset, field, datatype served) → the expected and the served type the refusal names.
WRONG_TYPES: dict[tuple[str, str, DataType], tuple[str, ...]] = {
    ("fx_rates", "valid_from", DataType.DATETIME): (r"\bdate\b", DATE_TIME),
    ("account_changes", "date", DataType.DATETIME): (r"\bdate\b", DATE_TIME),
    ("line_changes", "recorded_at", DataType.DATETIME_TZ): (r"\bdate\b", "datetimetz|timestamp"),
    ("line_changes", "seq", DataType.STRING): ("integer", "string"),
    ("line_changes", "stopped", DataType.INTEGER): ("boolean", "integer"),
    ("line_changes", "seats", DataType.STRING): ("string",),
    ("line_changes", "booked_value", DataType.BOOLEAN): ("boolean",),
    ("surcharge", "factor", DataType.DATE): (r"\bdate\b",),
    ("fx_rates", "rate", DataType.STRING): ("string",),
    ("line_changes", "tier", DataType.INTEGER): ("string", "integer"),
    ("account_changes", "state", DataType.BOOLEAN): ("string", "boolean"),
    ("surcharge", "region", DataType.FLOAT): ("string", "float"),
}
NUMERIC = [("line_changes", "seats"), ("line_changes", "booked_value"), ("surcharge", "factor"), ("fx_rates", "rate")]


def typed_store() -> Path:
    """A surcharge store, every contract field declared with the contract's type."""
    lines = [saas_line(on=JAN), saas_line(on=APR, seats=2)]
    return surcharge_store(accounts=[saas_account(on=JAN, state="active")], lines=lines, surcharge=EMEA_SURCHARGE)


def naming(*parts: str) -> str:
    """A regex matching text that holds every pattern, whatever the case."""
    return "(?is)" + "".join(f"(?=.*({p}))" for p in parts)


@pytest.mark.parametrize("case", WRONG_TYPES, ids=[f"{d}.{f}" for d, f, _ in WRONG_TYPES])
def test_field_served_with_another_type(case: tuple[str, str, DataType]):
    dataset, field, served = case
    store, machine = typed_store(), surcharge_machine()
    assert check_store(storage=store, machine=machine) == []
    retype_fields(store, field, dataset=dataset, datatype=served)
    named = naming(dataset, rf"\b{field}\b", *WRONG_TYPES[case])
    problems = check_store(storage=store, machine=machine)
    assert len(problems) == 1, problems
    assert re.search(named, problems[0]), problems
    with pytest.raises(ValueError, match=named):
        _ = read_steps(storage=store, machine=machine)


def test_date_served_with_a_time_of_day():
    store, machine = typed_store(), surcharge_machine()
    # Both bounds: SLayer refuses an as-of key whose bounds differ in type.
    retype_fields(store, "valid_from", "valid_to", dataset="surcharge", datatype=DataType.DATETIME)
    problems = check_store(storage=store, machine=machine)
    for bound in ("valid_from", "valid_to"):
        named = naming("surcharge", bound, r"\bdate\b", DATE_TIME)
        assert len([p for p in problems if re.search(named, p)]) == 1, problems
    assert len(problems) == 2
    with pytest.raises(ValueError, match=naming("surcharge", "valid_from", r"\bdate\b", DATE_TIME)):
        _ = read_steps(storage=store, machine=machine)


@pytest.mark.parametrize("served", [DataType.INTEGER, DataType.DECIMAL, DataType.FLOAT])
def test_numeric_field_of_any_numeric_type(served: DataType):
    store, machine = typed_store(), surcharge_machine()
    for dataset, field in NUMERIC:
        retype_fields(store, field, dataset=dataset, datatype=served)
    assert check_store(storage=store, machine=machine) == []


def test_decimal_lookup_column_conforms_and_reads_as_a_float():
    store, machine = typed_store(), surcharge_machine()
    with duckdb.connect(str(store.parent / "rows.duckdb")) as con:
        _ = con.execute("ALTER TABLE surcharge ALTER factor TYPE DECIMAL(6, 2)")
    retype_fields(store, "factor", dataset="surcharge", datatype=DataType.DECIMAL)
    assert check_store(storage=store, machine=machine) == []
    factors = [s.lookups["surcharge"]["factor"] for s in read_steps(storage=store, machine=machine).steps]
    assert factors == [1.0, 1.1, 1.1, 1.2]
    assert all(type(f) is float for f in factors)


def query_backed_store(path: Path) -> Path:
    """The surcharge machine's contract scaffolded over intermediate datasets, with no database behind it."""
    store = dataset_backed_store(path, machine=surcharge_machine(), rows={})
    (path / "source.duckdb").unlink()
    return store


def test_types_not_declared_in_the_definition(tmp_path: Path):
    store, machine = query_backed_store(tmp_path), surcharge_machine()
    for contract in contracts(machine):
        if contract.table is None:  # a lookup table's dataset keeps the fields `levels` relates to
            undeclare_fields(store, contract.name)
    assert check_store(storage=store, machine=machine) == []


def test_wrong_type_behind_a_query_backed_dataset(tmp_path: Path):
    store, machine = query_backed_store(tmp_path), surcharge_machine()
    as_text = {"raw_seq AS BIGINT": "raw_seq AS VARCHAR"}
    for contract in [c for c in contracts(machine) if c.table is None]:
        rewrite = as_text if contract.name == "line_changes" else {}
        undeclare_fields(store, contract.name, rewrite=rewrite)
    named = naming("line_changes", r"\bseq\b", "integer", "string")
    problems = check_store(storage=store, machine=machine)
    assert len(problems) == 1, problems
    assert re.search(named, problems[0]), problems
    with pytest.raises(ValueError, match=named):
        _ = read_steps(storage=store, machine=machine)


# Steps and lookups resolved in the source


def test_levels_and_lookups_on_every_step():
    steps = saas_steps()
    for s in steps.steps:
        if s.stopped:
            continue
        assert set(s.terms) == {"seats", "discount", "custom_seat_price"}
        assert {"currency", "region", "payment_period", "product", "tier", "price_version"} <= set(s.attributes)
        assert set(s.lookups) == {"price"}
        assert set(s.lookups["price"]) == {"base_fee", "seat_price"}
    step = next(s for s in steps.steps if (s.line, s.date, s.seq) == ("a1-l1", date(2026, 2, 15), 2))
    assert (step.account, step.state, step.terms["seats"], step.attributes["tier"]) == ("a1", "active", 8, "pro")
    assert step.lookups == {"price": {"base_fee": 40, "seat_price": 15}}
    trial = next(s for s in steps.steps if (s.line, s.date) == ("a2-l1", date(2026, 1, 5)))
    assert (trial.state, trial.attributes["currency"]) == ("trial", "USD")


def test_each_step_once():
    keys = [(s.account, s.line, s.date, s.seq) for s in saas_steps().steps]
    assert len(keys) == len(set(keys))
    assert keys == sorted(keys)


def test_account_change_gives_a_step_to_every_line():
    a4 = {(s.line, s.date) for s in saas_steps().steps if s.account == "a4" and s.date == date(2026, 5, 5)}
    assert a4 == {("a4-l3", date(2026, 5, 5)), ("a4-l4", date(2026, 5, 5))}


def test_dated_table_step_only_for_matching_lines():
    accounts = [
        saas_account(account="a1", on=JAN, state="active", region="americas"),
        saas_account(account="a2", on=JAN, state="active", region="emea"),
    ]
    lines = [saas_line(account="a1", on=JAN), saas_line(account="a2", on=JAN)]
    surcharge = [
        surcharge_row(region="americas", valid_from=date(2025, 1, 1), factor=1.0),
        surcharge_row(region="americas", valid_from=MAR, factor=1.1),
        surcharge_row(region="americas", valid_from=MAY, factor=1.2),
        surcharge_row(region="emea", valid_from=date(2025, 1, 1), factor=1.0),
    ]
    steps = surcharge_steps(accounts=accounts, lines=lines, surcharge=surcharge)
    table_steps = {(s.account, s.date) for s in steps.steps if s.seq == TABLE_SEQ}
    assert table_steps == {("a1", MAR), ("a1", MAY)}


def test_no_step_from_a_rate_change():
    rates = [*eur_rates(), fx_row(valid_from=date(2025, 1, 1), rate=1.25), fx_row(valid_from=MAR, rate=1.0)]
    accounts = [saas_account(on=JAN, state="active", currency="USD", region="americas")]
    lines = [saas_line(on=JAN), saas_line(on=APR, seats=2)]
    steps = small_saas_steps(accounts=accounts, lines=lines, tables={"price": read_csv("price.csv"), "fx_rates": rates})
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (APR, 0, False)]


def test_no_step_from_the_fixture_rate_changes():
    steps = saas_steps()
    assert all(s.seq != TABLE_SEQ for s in steps.steps)
    assert [(s.date, s.seq) for s in steps.steps if s.line == "a2-l1"] == [
        (date(2026, 1, 5), 0),
        (date(2026, 1, 20), 0),
        (MAR, 0),
    ]


def test_keyless_tables():
    rows = KEYLESS_ROWS
    machine = keyless_machine()
    tables = {t: rows[t] for t in ["list_price", "rate_index"]}
    store = rows_store(machine=machine, accounts=rows["account_changes"], lines=rows["line_changes"], tables=tables)
    steps = read_steps(storage=store, machine=machine)
    assert line_steps(steps, line="main") == [(JAN, 0, False), (MAR, -1, False), (MAY, 0, False)]
    assert by_cause(compute_ledger(steps)) == KEYLESS_BY_CAUSE


GOLDEN_STEPS = Path(__file__).parent / "golden" / "steps.json"


@pytest.mark.parametrize(
    ("name", "as_of", "period_steps"),
    [("event", None, False), ("period", None, True), ("event_as_of_2026-04-01", APR, False)],
)
def test_same_steps_as_before(name: str, as_of: date | None, period_steps: bool):
    golden = StepLog.model_validate_json(json.dumps(json.loads(GOLDEN_STEPS.read_text())[name]))
    assert saas_steps(as_of=as_of, period_steps=period_steps) == golden


def test_dated_table_step_between_change_points():
    feb_15 = date(2026, 2, 15)
    prices = [list_price(price=10), list_price(price=12, valid_from=JAN_20)]
    lines = [lever_line(on=JAN, seats=1), lever_line(on=feb_15, seats=2)]
    store = lever_store(accounts=[lever_account(on=JAN)], lines=lines, prices=prices)
    steps = read_steps(storage=store, machine=lever_machine()).steps
    assert [(s.date, s.seq, s.terms["seats"], s.lookups["list_price"]["seat_price"]) for s in steps] == [
        (JAN, 0, 1, 10),
        (JAN_20, TABLE_SEQ, 1, 12),
        (feb_15, 0, 2, 12),
    ]


def test_keyless_dated_row_in_effect():
    feb_20, mar_10 = date(2026, 2, 20), date(2026, 3, 10)
    rows, machine = KEYLESS_ROWS, keyless_machine()
    tables = {
        "list_price": rows["list_price"],
        "rate_index": [{"valid_from": JAN, "rate": 1.0}, {"valid_from": feb_20, "rate": 2.0}],
    }
    lines = [rows["line_changes"][0], rows["line_changes"][0] | {"date": mar_10, "seats": 11}]
    store = rows_store(machine=machine, accounts=rows["account_changes"], lines=lines, tables=tables)
    steps = read_steps(storage=store, machine=machine).steps
    assert [(s.date, s.lookups["rate_index"]["rate"]) for s in steps] == [(JAN, 1.0), (feb_20, 2.0), (mar_10, 2.0)]


def test_machine_without_account_attributes():
    machine = lever_machine(attributes=[a for a in lever_machine().attributes if a.name != "region"])
    accounts = [acct(on=JAN, state="active"), acct(on=MAR, state="churned")]
    lines = [lever_line(on=JAN), lever_line(on=FEB, tier="pro")]
    prices = [list_price(price=10), list_price(tier="pro", price=20)]
    store = rows_store(machine=machine, accounts=accounts, lines=lines, tables={"list_price": prices})
    steps = read_steps(storage=store, machine=machine).steps
    assert [(s.date, s.state, s.attributes["tier"], s.lookups["list_price"]["seat_price"]) for s in steps] == [
        (JAN, "active", "basic", 10),
        (FEB, "active", "pro", 20),
        (MAR, "churned", "pro", 20),
    ]


def test_unresolved_lookup():
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(on=JAN), saas_line(on=FEB, price_version="v9")]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "2026-02-01", "price", "v9")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


def test_null_lookup_key():
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(on=JAN) | {"tier": None}]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "price")):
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
    tables = {"price": price, "fx_rates": saas_tables()["fx_rates"]}
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("price", price[0]["product"], price[0]["tier"], "null base_fee")):
        _ = small_saas_steps(accounts=accounts, lines=lines, tables=tables)


def test_decimal_column(store: Path, tmp_path: Path):
    with duckdb.connect(str(tmp_path / "saas.duckdb")) as con:
        _ = con.execute("ALTER TABLE line_changes ALTER seats TYPE DECIMAL(6, 2)")
        _ = con.execute("ALTER TABLE price ALTER base_fee TYPE DECIMAL(6, 2)")
    steps = read_steps(storage=store, machine=saas_machine())
    seats = [s.terms["seats"] for s in steps.steps if not s.stopped]
    fees = [s.lookups["price"]["base_fee"] for s in steps.steps if not s.stopped]
    assert all(type(v) is float for v in [*seats, *fees])
    assert compute_ledger(steps).entries == saas_ledger().entries


def test_repeated_step_from_joins():
    def no_end(d: SlayerDataset) -> SlayerDataset:
        fields = [
            f.model_copy(update={"expression": "CAST(NULL AS DATE)"}) if f.name == "valid_to" else f for f in d.fields
        ]
        return d.model_copy(update={"fields": fields})

    lines = [saas_line(on=JAN), saas_line(on=APR, seats=2)]
    store = surcharge_store(accounts=[saas_account(on=JAN, state="active")], lines=lines, surcharge=EMEA_SURCHARGE)
    edit_dataset(store, "surcharge", no_end)
    machine = surcharge_machine()
    with pytest.raises(ValueError, match=r"(?s)(?=.*a1)(?=.*(?i:repeat))"):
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
    accounts = [saas_account(on=JAN, state="active"), saas_account(on=feb_15, state="active", region="americas")]
    surcharge = [
        surcharge_row(region="emea", valid_from=date(2025, 1, 1), factor=1.0),
        surcharge_row(region="americas", valid_from=date(2025, 1, 1), factor=1.25),
        surcharge_row(region="americas", valid_from=MAR, factor=1.5),
    ]
    lines = [saas_line(on=JAN), saas_line(on=feb_15, seats=2)]
    steps = surcharge_steps(accounts=accounts, lines=lines, surcharge=surcharge)
    factors = {c.keys["region"]: c.columns["factor"] for c in steps.combinations if c.table == "surcharge"}
    assert factors == {"emea": 1.0, "americas": 1.25}


def test_repeated_combination_refused():
    steps = small_saas_steps(
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN), saas_line(on=FEB, tier="pro")],
    )
    data = steps.model_dump()
    data["combinations"] = [*data["combinations"], data["combinations"][0]]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "2026-02-01", "price")):
        _ = StepLog.model_validate(data)


def test_absent_mix():
    price = [r for r in read_csv("price.csv") if (r["product"], r["tier"], r["price_version"]) != ("core", "pro", "v1")]
    steps = small_saas_steps(
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN), saas_line(on=FEB, tier="pro", price_version="v2")],
        tables={"price": price},
    )
    assert combination_keys(steps, on=FEB, table="price") == {
        ("core", "basic", "v1"),
        ("core", "basic", "v2"),
        ("core", "pro", "v2"),
    }


# Ties refused


def test_tied_dated_rows():
    surcharge = [
        surcharge_row(valid_from=date(2025, 1, 1), factor=1.0),
        surcharge_row(valid_from=MAR, factor=1.1, recorded_at=FEB),
        surcharge_row(valid_from=MAR, factor=1.2, recorded_at=FEB),
    ]
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("surcharge", "emea", "2026-03-01")):
        _ = surcharge_steps(accounts=accounts, lines=lines, surcharge=surcharge)


def test_tied_undated_rows():
    price = [r | {"recorded_at": "2026-01-01"} for r in read_csv("price.csv")]
    price.append(price[1] | {"base_fee": "45"})
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    tables = {"price": price, "fx_rates": saas_tables()["fx_rates"]}
    with pytest.raises(ValueError, match=mentions("price", "core", "pro", "v1")):
        _ = small_saas_steps(accounts=accounts, lines=lines, tables=tables)


def test_latest_recorded_lookup_row_wins():
    price = [r | {"recorded_at": "2026-01-01"} for r in read_csv("price.csv")]
    price.append(price[0] | {"base_fee": "30", "recorded_at": "2026-02-01"})
    tables = {"price": price, "fx_rates": saas_tables()["fx_rates"]}
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    assert by_cause(small_saas_ledger(accounts=accounts, lines=lines, tables=tables)) == {"purchase": 40}
    early = small_saas_ledger(accounts=accounts, lines=lines, tables=tables, as_of=date(2026, 1, 15))
    assert by_cause(early) == {"purchase": 30}
