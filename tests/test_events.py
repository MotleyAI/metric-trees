import csv
import importlib
import sys
from datetime import date
from pathlib import Path

import duckdb
import pytest
from builders import (
    FEB,
    JAN,
    SAAS,
    acct,
    by_cause,
    read_csv,
    saas_account,
    saas_line,
    saas_log,
    saas_machine,
    saas_tables,
    simple_line,
    simple_machine,
    small_saas_log,
)

from metric_trees import (
    AccountInterval,
    AccountSnapshot,
    EventLog,
    LineInterval,
    LineSnapshot,
    LookupRow,
    compute_ledger,
)
from metric_trees.duckdb_loader import read_duckdb


def simple_log(
    *,
    accounts: list[AccountInterval],
    lines: list[LineInterval],
    as_of: date | None = None,
    **machine_updates: object,
) -> EventLog:
    return EventLog(machine=simple_machine(**machine_updates), accounts=accounts, lines=lines, as_of=as_of)


def usd_fx(*, valid_from: date, rate: float, recorded_at: date | None = None) -> LookupRow:
    return LookupRow(
        table="fx",
        keys={"currency": "USD"},
        columns={"rate": rate},
        valid_from=valid_from,
        recorded_at=recorded_at,
    )


def fx_log(*rows: LookupRow, as_of: date | None = None) -> EventLog:
    return EventLog(machine=saas_machine(), accounts=[], lines=[], lookups=list(rows), as_of=as_of)


def test_valid_log_accepted():
    log = saas_log()
    assert {a.account for a in log.accounts} == {"a1", "a2", "a3", "a4", "a5", "a6"}
    assert len(log.lines) == 18


def test_unknown_column_refused():
    rows = read_csv("lines.csv")
    rows[3]["colour"] = "red"
    machine, accounts = saas_machine(), read_csv("accounts.csv")
    tables = {"price": read_csv("price.csv"), "fx": read_csv("fx.csv")}
    with pytest.raises(ValueError, match="colour"):
        _ = EventLog.from_rows(machine=machine, accounts=accounts, lines=rows, tables=tables)


def test_unknown_term_refused():
    line = simple_line(start=JAN)
    line = line.model_copy(update={"terms": line.terms | {"sets": 3}})
    accounts = [acct(start=JAN, state="active")]
    with pytest.raises(ValueError, match="sets"):
        _ = simple_log(accounts=accounts, lines=[line])


def test_unknown_attribute_refused():
    accounts = [acct(start=JAN, state="active", attributes={"colour": "red"})]
    with pytest.raises(ValueError, match="colour"):
        _ = simple_log(accounts=accounts, lines=[])


def test_unknown_state_refused():
    accounts = [acct(start=JAN, state="zombie")]
    with pytest.raises(ValueError, match="zombie"):
        _ = simple_log(accounts=accounts, lines=[])


def test_unknown_table_refused():
    row = LookupRow(table="tax", keys={"currency": "USD"}, columns={"rate": 0.2})
    with pytest.raises(ValueError, match="tax"):
        _ = fx_log(row)


def test_account_gap_refused():
    accounts = [acct(start=JAN, end=FEB, state="active"), acct(start=date(2026, 3, 1), state="active")]
    lines = [simple_line(start=JAN)]
    with pytest.raises(ValueError, match=r"a1.*gap|gap.*a1"):
        _ = simple_log(accounts=accounts, lines=lines)


def test_account_overlap_refused():
    accounts = [acct(start=JAN, state="trial"), acct(start=FEB, state="active")]
    lines = [simple_line(start=JAN)]
    with pytest.raises(ValueError, match="a1"):
        _ = simple_log(accounts=accounts, lines=lines)


def test_line_overlap_refused():
    lines = [simple_line(start=JAN, end=date(2026, 3, 1)), simple_line(start=FEB)]
    accounts = [acct(start=JAN, state="active")]
    with pytest.raises(ValueError, match="main"):
        _ = simple_log(accounts=accounts, lines=lines)


def test_line_before_account_refused():
    accounts, lines = [acct(start=FEB, state="active")], [simple_line(start=JAN)]
    with pytest.raises(ValueError, match="main"):
        _ = simple_log(accounts=accounts, lines=lines)


def test_same_day_intervals_ordered_by_seq():
    accounts = [acct(start=JAN, state="active")]
    lines = [
        simple_line(start=JAN, end=FEB),
        simple_line(start=FEB, end=FEB, seq=1, seats=12),
        simple_line(start=FEB, seq=2, seats=12, rate=1.25),
    ]
    _ = simple_log(accounts=accounts, lines=lines)


def test_line_reappears():
    ledger = compute_ledger(saas_log())
    assert by_cause(ledger, line_id="a4-l4", date=FEB) == {"line_stopped": -20}
    assert by_cause(ledger, line_id="a4-l4", date=date(2026, 3, 1)) == {}
    assert by_cause(ledger, line_id="a4-l4", date=date(2026, 4, 1)) == {"line_added": 20}


def test_null_term_outside_coalesce_refused():
    line = saas_line(start=JAN)
    line = line.model_copy(update={"terms": line.terms | {"seats": None}})
    accounts = [saas_account(start=JAN, state="active")]
    with pytest.raises(ValueError, match=r"seats"):
        _ = small_saas_log(accounts=accounts, lines=[line])


def test_null_term_inside_coalesce_accepted():
    _ = small_saas_log(accounts=[saas_account(start=JAN, state="active")], lines=[saas_line(start=JAN)])


def test_unresolved_lookup_refused():
    accounts, lines = [saas_account(start=JAN, state="active")], [saas_line(start=JAN, product="enterprise")]
    with pytest.raises(ValueError, match="enterprise"):
        _ = small_saas_log(accounts=accounts, lines=lines)


def test_no_lines_block_allows_one_line_per_account():
    accounts = [acct(start=JAN, state="active")]
    lines = [simple_line(start=JAN), simple_line(start=JAN, line="second")]
    with pytest.raises(ValueError, match="a1"):
        _ = simple_log(accounts=accounts, lines=lines)


@pytest.mark.parametrize("level", ["account", "line"])
def test_reserved_segment_value_refused(level: str):
    accounts = [saas_account(start=JAN, state="active")]
    lines = [saas_line(start=JAN)]
    if level == "account":
        accounts = [accounts[0].model_copy(update={"attributes": accounts[0].attributes | {"region": "(none)"}})]
    else:
        lines = [lines[0].model_copy(update={"attributes": lines[0].attributes | {"tier": "(none)"}})]
    with pytest.raises(ValueError, match=r"reserved value '\(none\)'"):
        _ = small_saas_log(accounts=accounts, lines=lines)


def test_no_lines_block_requires_a_line_per_account():
    accounts = [acct(start=JAN, state="active"), acct(account="a2", start=JAN, state="active")]
    lines = [simple_line(start=JAN)]
    with pytest.raises(ValueError, match=r"\['a2'\] have no line"):
        _ = simple_log(accounts=accounts, lines=lines)


def test_lookup_resolves():
    log = saas_log()
    assert log.lookup(table="price", keys={"product": "core", "tier": "pro", "price_version": "v1"}) == {
        "base_fee": 40,
        "seat_price": 15,
    }


def test_backdated_rate():
    usd = {"currency": "USD"}
    # The May 1 rate is recorded on Jun 15.
    assert saas_log(as_of=date(2026, 6, 1)).lookup(table="fx", keys=usd, on=date(2026, 5, 10)) == {"rate": 1.0}
    assert saas_log().lookup(table="fx", keys=usd, on=date(2026, 5, 10)) == {"rate": 1.25}
    assert saas_log().lookup(table="fx", keys=usd, on=date(2026, 5, 1)) == {"rate": 1.25}
    assert saas_log().lookup(table="fx", keys=usd, on=date(2026, 4, 30)) == {"rate": 1.0}


def test_backdated_rate_in_ledger():
    may = date(2026, 5, 1)
    assert by_cause(compute_ledger(saas_log()), entity_id="a2", date=may) == {"fx": -26}
    assert by_cause(compute_ledger(saas_log(as_of=date(2026, 6, 1))), entity_id="a2", date=may) == {}


def test_stored_valid_to_ignored_for_dated_tables():
    rows = [
        usd_fx(valid_from=date(2025, 1, 1), rate=1.25).model_copy(update={"valid_to": FEB}),
        usd_fx(valid_from=date(2026, 3, 1), rate=1.0),
    ]
    assert fx_log(*rows).lookup(table="fx", keys={"currency": "USD"}, on=date(2026, 2, 15)) == {"rate": 1.25}


def test_correction_recorded_after_cutoff():
    accounts = [
        acct(start=JAN, state="active", recorded_at=JAN),
        acct(start=date(2026, 3, 1), state="churned", recorded_at=date(2026, 7, 1)),
    ]
    lines = [simple_line(start=JAN)]
    log = simple_log(accounts=accounts, lines=lines, as_of=date(2026, 6, 30))
    assert [a.state for a in log.accounts] == ["active"]
    with pytest.raises(ValueError):
        _ = simple_log(accounts=accounts, lines=lines)


def test_corrected_lookup_row():
    rows = [
        usd_fx(valid_from=date(2025, 1, 1), rate=1.25),
        usd_fx(valid_from=date(2026, 3, 1), rate=1.1, recorded_at=date(2026, 4, 1)),
        usd_fx(valid_from=date(2026, 3, 1), rate=1.2, recorded_at=date(2026, 5, 1)),
    ]
    on = date(2026, 3, 15)
    assert fx_log(*rows, as_of=date(2026, 5, 1)).lookup(table="fx", keys={"currency": "USD"}, on=on) == {"rate": 1.2}
    assert fx_log(*rows, as_of=date(2026, 4, 15)).lookup(table="fx", keys={"currency": "USD"}, on=on) == {"rate": 1.1}
    assert fx_log(*rows, as_of=date(2026, 3, 31)).lookup(table="fx", keys={"currency": "USD"}, on=on) == {"rate": 1.25}


def test_ambiguous_duplicate_refused():
    rows = [
        usd_fx(valid_from=date(2026, 3, 1), rate=1.1, recorded_at=date(2026, 4, 1)),
        usd_fx(valid_from=date(2026, 3, 1), rate=1.2, recorded_at=date(2026, 4, 1)),
    ]
    with pytest.raises(ValueError, match=r"fx.*2026-03-01|2026-03-01.*fx"):
        _ = fx_log(*rows)


def test_rows_recorded_after_as_of_dropped():
    log = saas_log(as_of=date(2026, 4, 1))
    assert all(line.valid_from != date(2026, 6, 1) for line in log.lines)


def test_snapshot_to_log():
    accounts = [
        AccountSnapshot(account="a1", period=JAN, state="active"),
        AccountSnapshot(account="a1", period=FEB, state="active"),
    ]
    terms = {"base": 100, "seat_price": 10}
    lines = [
        LineSnapshot(account="a1", line="main", period=JAN, terms=terms | {"seats": 10, "rate": 1.0}),
        LineSnapshot(account="a1", line="main", period=FEB, terms=terms | {"seats": 12, "rate": 1.25}),
    ]
    log = EventLog.from_snapshot(machine=simple_machine(), accounts=accounts, lines=lines)
    assert [(line.valid_from, line.seq) for line in log.lines] == [(JAN, 0), (FEB, 0)]
    ledger = compute_ledger(log)
    assert by_cause(ledger, date=JAN) == {"purchase": 200}
    assert by_cause(ledger, date=FEB, seq=0) == pytest.approx({"seats": 18, "rate": -42})


def test_snapshot_line_missing_next_period_stops():
    accounts = [AccountSnapshot(account="a1", period=m, state="active") for m in (JAN, FEB)]
    lines = [
        LineSnapshot(
            account="a1",
            line="l1",
            period=JAN,
            terms={"seats": 1, "discount": 0, "custom_seat_price": None},
            attributes={"product": "core", "tier": "basic", "price_version": "v1"},
        )
    ]
    attributes = {"currency": "EUR", "region": "emea", "payment_period": "monthly"}
    accounts = [a.model_copy(update={"attributes": attributes}) for a in accounts]
    log = EventLog.from_snapshot(
        machine=saas_machine(),
        accounts=accounts,
        lines=lines,
        lookups=saas_tables(),
    )
    assert by_cause(compute_ledger(log), date=FEB) == {"line_stopped": -30}


def test_csv_rows_equal_typed_rows(tmp_path: Path):
    attributes: dict[str, str | None] = {"currency": "USD", "region": "americas", "payment_period": "annual"}
    price_keys = {"product": "core", "tier": "pro", "price_version": "v1"}
    line_attributes: dict[str, str | None] = {**price_keys}
    accounts = [
        AccountInterval(
            account="a2", valid_from=date(2026, 1, 5), valid_to=date(2026, 1, 20), state="trial", attributes=attributes
        ),
        AccountInterval(account="a2", valid_from=date(2026, 1, 20), state="active", attributes=attributes),
    ]
    lines = [
        LineInterval(
            account="a2",
            line="a2-l1",
            valid_from=date(2026, 1, 5),
            valid_to=date(2026, 3, 1),
            terms={"seats": 4, "discount": 0, "custom_seat_price": None},
            attributes=line_attributes,
        ),
        LineInterval(
            account="a2",
            line="a2-l1",
            valid_from=date(2026, 3, 1),
            terms={"seats": 6, "discount": 0, "custom_seat_price": None},
            attributes=line_attributes,
        ),
    ]
    lookups = [
        LookupRow(table="price", keys=price_keys, columns={"base_fee": 40, "seat_price": 15}),
        LookupRow(table="fx", keys={"currency": "USD"}, columns={"rate": 1.25}, valid_from=date(2025, 1, 1)),
    ]
    typed = EventLog(machine=saas_machine(), accounts=accounts, lines=lines, lookups=lookups)

    def write(name: str, header: str, *rows: str) -> list[dict[str, str]]:
        _ = (tmp_path / name).write_text("\n".join([header, *rows]) + "\n")
        with (tmp_path / name).open(newline="") as f:
            return list(csv.DictReader(f))

    from_csv = EventLog.from_rows(
        machine=saas_machine(),
        accounts=write(
            "accounts.csv",
            "account,valid_from,valid_to,seq,state,recorded_at,currency,region,payment_period",
            "a2,2026-01-05,2026-01-20,0,trial,,USD,americas,annual",
            "a2,2026-01-20,,0,active,,USD,americas,annual",
        ),
        lines=write(
            "lines.csv",
            "account,line,valid_from,valid_to,seq,recorded_at,booked_value,seats,discount,custom_seat_price,"
            + "product,tier,price_version",
            "a2,a2-l1,2026-01-05,2026-03-01,0,,,4,0,,core,pro,v1",
            "a2,a2-l1,2026-03-01,,0,,,6,0,,core,pro,v1",
        ),
        tables={
            "price": write("price.csv", "product,tier,price_version,base_fee,seat_price", "core,pro,v1,40,15"),
            "fx": write("fx.csv", "currency,valid_from,valid_to,recorded_at,rate", "USD,2025-01-01,,,1.25"),
        },
    )
    assert from_csv == typed


def test_duckdb_file(tmp_path: Path):
    database = tmp_path / "saas.duckdb"
    with duckdb.connect(str(database)) as con:
        for relation, name in [
            ("account_intervals", "accounts.csv"),
            ("line_intervals", "lines.csv"),
            ("price", "price.csv"),
            ("fx", "fx.csv"),
        ]:
            _ = con.execute(f"CREATE TABLE {relation} AS SELECT * FROM read_csv('{SAAS / name}', header = true)")
    assert read_duckdb(database=database, machine=saas_machine()) == saas_log()


def test_duckdb_relation_names_are_parameters(tmp_path: Path):
    database = tmp_path / "saas.duckdb"
    with duckdb.connect(str(database)) as con:
        for relation, name in [("acc", "accounts.csv"), ("lin", "lines.csv"), ("p", "price.csv"), ("x", "fx.csv")]:
            _ = con.execute(f"CREATE TABLE {relation} AS SELECT * FROM read_csv('{SAAS / name}', header = true)")
    log = read_duckdb(
        database=database,
        machine=saas_machine(),
        accounts="acc",
        lines="lin",
        tables={"price": "p", "fx": "x"},
        as_of=date(2026, 6, 1),
    )
    assert log == saas_log(as_of=date(2026, 6, 1))


def test_duckdb_loader_without_extra(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "duckdb", None)
    monkeypatch.delitem(sys.modules, "metric_trees.duckdb_loader")
    with pytest.raises(ImportError, match=r"metric-trees\[duckdb\]"):
        _ = importlib.import_module("metric_trees.duckdb_loader")


def test_closed_last_account_interval_refused():
    accounts = [acct(start=JAN, end=FEB, state="active")]
    with pytest.raises(ValueError, match="must be open"):
        _ = simple_log(accounts=accounts, lines=[])


def test_snapshot_period_must_start_a_period():
    accounts = [AccountSnapshot(account="a1", period=date(2026, 1, 15), state="active")]
    machine = simple_machine()
    with pytest.raises(ValueError, match="not the start"):
        _ = EventLog.from_snapshot(machine=machine, accounts=accounts)


def test_rows_for_undeclared_table_refused():
    machine = saas_machine()
    with pytest.raises(ValueError, match="tax"):
        _ = EventLog.from_rows(machine=machine, accounts=[], lines=[], tables={"tax": []})


def test_lookup_row_with_wrong_columns_refused():
    row = LookupRow(table="fx", keys={"currency": "USD"}, columns={"fx_rate": 1.0}, valid_from=JAN)
    with pytest.raises(ValueError, match="columns"):
        _ = fx_log(row)


def test_dated_lookup_row_needs_valid_from():
    row = LookupRow(table="fx", keys={"currency": "USD"}, columns={"rate": 1.0})
    with pytest.raises(ValueError, match="valid_from"):
        _ = fx_log(row)
