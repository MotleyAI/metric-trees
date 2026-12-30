import csv
from datetime import date
from pathlib import Path

import pytest
from builders import (
    APR,
    FEB,
    JAN,
    JUN,
    MAR,
    MAY,
    acct,
    by_cause,
    fx_row,
    line_steps,
    mentions,
    roll_forward,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_steps,
    saas_tables,
    simple_ledger,
    simple_line,
    simple_machine,
    simple_steps,
    small_saas_ledger,
    small_saas_steps,
    stop,
)
from stores import SAAS_STORE, read_csv

from metric_trees import AccountSnapshot, LineSnapshot, compute_ledger
from metric_trees.source import read_rows, read_snapshot, read_steps

FEB_15 = date(2026, 2, 15)


def usd_account(*, on: date = JAN, state: str = "active") -> dict[str, object]:
    return saas_account(on=on, state=state, currency="USD", region="americas")


def usd_rates(*rows: dict[str, object]) -> dict[str, list[dict[str, object]]]:
    return {"price": [dict(r) for r in read_csv("price.csv")], "fx": [*rows]}


# Change log


def test_fixture_reads():
    steps = saas_steps()
    assert {s.account for s in steps.steps} == {"a1", "a2", "a3", "a4", "a5", "a6"}
    assert {s.line for s in steps.steps} == {
        "a1-l1",
        "a2-l1",
        "a3-l1",
        "a4-l1",
        "a4-l2",
        "a4-l3",
        "a4-l4",
        "a5-l1",
        "a6-l1",
    }


def test_same_day_changes_keep_their_order():
    lines = [
        saas_line(on=JAN, seats=5),
        saas_line(on=FEB_15, seq=1, seats=8),
        saas_line(on=FEB_15, seq=2, seats=8, tier="pro"),
    ]
    steps = small_saas_steps(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (FEB_15, 1, False), (FEB_15, 2, False)]
    ledger = compute_ledger(steps)
    assert [(e.seq, e.cause) for e in ledger.entries if e.date == FEB_15] == [(1, "seats"), (2, "tier")]


def test_explicit_stop_and_return():
    lines = [saas_line(on=JAN), stop(line="l1", on=MAR), saas_line(on=MAY)]
    steps = small_saas_steps(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (MAR, 0, True), (MAY, 0, False)]
    ledger = compute_ledger(steps)
    assert by_cause(ledger, date=MAR) == {"line_stopped": -30}
    assert by_cause(ledger, date=MAY) == {"line_added": 30}
    assert roll_forward(ledger, account="a1", period=APR).closing == 0


def test_sparse_seq():
    lines = [simple_line(on=JAN), simple_line(on=FEB, seq=2, seats=12), simple_line(on=FEB, seq=7, seats=11)]
    steps = simple_steps(accounts=[acct(on=JAN, state="active")], lines=lines)
    assert line_steps(steps, line="main") == [(JAN, 0, False), (FEB, 2, False), (FEB, 7, False)]
    ledger = compute_ledger(steps)
    assert [(e.seq, e.amount) for e in ledger.entries if e.date == FEB] == [(2, 20), (7, -10)]


def test_line_reappears_in_fixture():
    ledger = saas_ledger()
    assert by_cause(ledger, line_id="a4-l4", date=FEB) == {"line_stopped": -20}
    assert by_cause(ledger, line_id="a4-l4", date=MAR) == {}
    assert by_cause(ledger, line_id="a4-l4", date=APR) == {"line_added": 20}


# Change-log consistency


def test_unknown_state():
    accounts, lines = [acct(on=JAN, state="zombie")], [simple_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("a1", "2026-01-01", "zombie")):
        _ = simple_steps(accounts=accounts, lines=lines)


@pytest.mark.parametrize("level", ["account", "line"])
def test_reserved_segment_value(level: str):
    account = saas_account(on=JAN, state="active")
    line = saas_line(on=JAN)
    if level == "account":
        account["region"] = "(none)"
    else:
        line["tier"] = "(none)"
    with pytest.raises(ValueError, match=r"reserved value '\(none\)'"):
        _ = small_saas_steps(accounts=[account], lines=[line])


def test_repeated_line_key():
    lines = [simple_line(on=JAN), simple_line(on=FEB, seats=12), simple_line(on=FEB, seats=13)]
    accounts = [acct(on=JAN, state="active")]
    with pytest.raises(ValueError, match=mentions("a1", "main", "2026-02-01")):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_repeated_account_key():
    accounts = [acct(on=JAN, state="trial"), acct(on=FEB, state="active"), acct(on=FEB, state="churned")]
    lines = [simple_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("a1", "2026-02-01")):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_line_before_its_account():
    accounts, lines = [acct(on=FEB, state="active")], [simple_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("main", "2026-01-01", "2026-02-01")):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_line_without_account_changes():
    accounts = [acct(on=JAN, state="active")]
    lines = [simple_line(on=JAN), simple_line(account="a2", on=JAN)]
    with pytest.raises(ValueError, match=mentions("a2", "main")):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_null_term_outside_coalesce():
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN, seats=None)]
    with pytest.raises(ValueError, match=mentions("l1", "seats")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


def test_null_term_inside_coalesce_accepted():
    steps = small_saas_steps(accounts=[saas_account(on=JAN, state="active")], lines=[saas_line(on=JAN)])
    assert [s.terms["custom_seat_price"] for s in steps.steps] == [None]


def test_stop_row_levels_ignored():
    lines = [saas_line(on=JAN), stop(line="l1", on=MAR) | {"seats": None, "tier": "nonsense"}]
    ledger = small_saas_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    assert by_cause(ledger, date=MAR) == {"line_stopped": -30}


@pytest.mark.parametrize(
    "lines",
    [
        [stop(line="l1", on=JAN), saas_line(on=FEB)],
        [saas_line(on=JAN), stop(line="l1", on=FEB), stop(line="l1", on=MAR)],
    ],
    ids=["first-row", "after-stop"],
)
def test_stop_of_an_absent_line(lines: list[dict[str, object]]):
    accounts = [saas_account(on=JAN, state="active")]
    with pytest.raises(ValueError, match=mentions("l1", "stop")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


def test_stop_without_declared_lines():
    accounts, lines = [acct(on=JAN, state="active")], [simple_line(on=JAN), stop(on=MAR)]
    with pytest.raises(ValueError, match="line changes cannot occur"):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_no_lines_block_allows_one_line_per_account():
    lines = [simple_line(on=JAN), simple_line(on=JAN, line="second")]
    accounts = [acct(on=JAN, state="active")]
    with pytest.raises(ValueError, match="a1"):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_no_lines_block_refuses_a_late_line():
    accounts, lines = [acct(on=JAN, state="active")], [simple_line(on=FEB)]
    with pytest.raises(ValueError, match="line changes cannot occur"):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_no_lines_block_requires_a_line_per_account():
    accounts = [acct(on=JAN, state="active"), acct(account="a2", on=JAN, state="active")]
    lines = [simple_line(on=JAN)]
    with pytest.raises(ValueError, match=r"\['a2'\] have no line"):
        _ = simple_steps(accounts=accounts, lines=lines)


# Rows input


def test_csv_rows_equal_the_fixture_store():
    assert read_steps(storage=SAAS_STORE, machine=saas_machine()) == saas_steps()


def test_csv_rows_equal_typed_rows(tmp_path: Path):
    def write(name: str, header: str, *rows: str) -> list[dict[str, str]]:
        _ = (tmp_path / name).write_text("\n".join([header, *rows]) + "\n")
        with (tmp_path / name).open(newline="") as f:
            return list(csv.DictReader(f))

    from_csv = read_rows(
        machine=saas_machine(),
        accounts=write(
            "accounts.csv",
            "account,date,seq,state,recorded_at,currency,region,payment_period",
            "a2,2026-01-05,0,trial,,USD,americas,annual",
            "a2,2026-01-20,0,active,,USD,americas,annual",
        ),
        lines=write(
            "lines.csv",
            "account,line,date,seq,stopped,recorded_at,booked_value,seats,discount,custom_seat_price,"
            + "product,tier,price_version",
            "a2,a2-l1,2026-01-05,0,false,,,4,0,,core,pro,v1",
            "a2,a2-l1,2026-03-01,0,false,,,6,0,,core,pro,v1",
        ),
        tables={
            "price": write("price.csv", "product,tier,price_version,base_fee,seat_price", "core,pro,v1,40,15"),
            "fx": write("fx.csv", "currency,valid_from,recorded_at,rate", "USD,2025-01-01,,1.25"),
        },
    )
    attributes = {"currency": "USD", "region": "americas", "payment_period": "annual"}
    line = {"account": "a2", "line": "a2-l1", "stopped": False, "seq": 0, "discount": 0.0, "custom_seat_price": None}
    line |= {"product": "core", "tier": "pro", "price_version": "v1"}
    typed = read_rows(
        machine=saas_machine(),
        accounts=[
            {"account": "a2", "date": date(2026, 1, 5), "seq": 0, "state": "trial"} | attributes,
            {"account": "a2", "date": date(2026, 1, 20), "seq": 0, "state": "active"} | attributes,
        ],
        lines=[line | {"date": date(2026, 1, 5), "seats": 4.0}, line | {"date": MAR, "seats": 6.0}],
        tables={
            "price": [{"product": "core", "tier": "pro", "price_version": "v1", "base_fee": 40.0, "seat_price": 15.0}],
            "fx": [{"currency": "USD", "valid_from": date(2025, 1, 1), "rate": 1.25}],
        },
    )
    assert from_csv == typed


def test_unknown_column():
    rows = read_csv("lines.csv")
    rows[3]["colour"] = "red"
    machine, accounts, tables = saas_machine(), read_csv("accounts.csv"), saas_tables()
    with pytest.raises(ValueError, match=mentions("colour", "3")):
        _ = read_rows(machine=machine, accounts=accounts, lines=rows, tables=tables)


def test_unknown_term_column():
    line = simple_line(on=JAN) | {"sets": 3}
    accounts = [acct(on=JAN, state="active")]
    with pytest.raises(ValueError, match="sets"):
        _ = simple_steps(accounts=accounts, lines=[line])


def test_unknown_attribute_column():
    accounts, lines = [acct(on=JAN, state="active", attributes={"colour": "red"})], [simple_line(on=JAN)]
    with pytest.raises(ValueError, match="colour"):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_stored_valid_to_is_an_unknown_column():
    fx = [r | {"valid_to": ""} for r in read_csv("fx.csv")]
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    tables = {"price": read_csv("price.csv"), "fx": fx}
    with pytest.raises(ValueError, match="valid_to"):
        _ = small_saas_steps(accounts=accounts, lines=lines, tables=tables)


def test_rows_for_an_undeclared_table():
    machine, accounts, lines = saas_machine(), [saas_account(on=JAN, state="active")], [saas_line(on=JAN)]
    tables = saas_tables() | {"tax": []}
    with pytest.raises(ValueError, match="tax"):
        _ = read_rows(machine=machine, accounts=accounts, lines=lines, tables=tables)


def test_unresolved_lookup():
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN, product="enterprise")]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "price", "enterprise")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


# As-of visibility


def test_backdated_rate():
    rates = usd_rates(
        fx_row(valid_from=date(2025, 1, 1), rate=1.25),
        fx_row(valid_from=MAR, rate=1.0, recorded_at=date(2026, 12, 15)),
    )
    lines = [saas_line(on=JAN), saas_line(on=APR, seats=2)]
    early = small_saas_steps(accounts=[usd_account()], lines=lines, tables=rates, as_of=date(2026, 6, 30))
    late = small_saas_steps(accounts=[usd_account()], lines=lines, tables=rates)
    assert [(s.date, s.lookups["fx"]["rate"]) for s in early.steps] == [(JAN, 1.25), (APR, 1.25)]
    assert [(s.date, s.seq, s.lookups["fx"]["rate"]) for s in late.steps] == [
        (JAN, 0, 1.25),
        (MAR, -1, 1.0),
        (APR, 0, 1.0),
    ]
    assert by_cause(compute_ledger(late), date=MAR) == {"fx": 6}
    assert by_cause(compute_ledger(early), date=MAR) == {}


def test_backdated_rate_in_fixture():
    assert by_cause(saas_ledger(), entity_id="a2", date=MAY) == {"fx": -26}
    assert by_cause(saas_ledger(as_of=date(2026, 6, 1)), entity_id="a2", date=MAY) == {}


def test_correction_recorded_after_the_cutoff():
    accounts = [
        acct(on=JAN, state="active", recorded_at=JAN),
        acct(on=JAN, state="trial", recorded_at=date(2026, 7, 1)),
    ]
    lines = [simple_line(on=JAN)]
    steps = simple_steps(accounts=accounts, lines=lines, as_of=date(2026, 6, 30))
    assert [s.state for s in steps.steps] == ["active"]
    with pytest.raises(ValueError, match="a1"):
        _ = simple_steps(accounts=accounts, lines=lines)


def test_corrected_lookup_row():
    rates = usd_rates(
        fx_row(valid_from=date(2025, 1, 1), rate=1.25),
        fx_row(valid_from=MAR, rate=1.1, recorded_at=APR),
        fx_row(valid_from=MAR, rate=1.2, recorded_at=MAY),
    )
    lines = [saas_line(on=JAN), saas_line(on=date(2026, 3, 15), seats=2)]

    def rate_on_march_15(as_of: date) -> float | None:
        steps = small_saas_steps(accounts=[usd_account()], lines=lines, tables=rates, as_of=as_of)
        return next(s.lookups["fx"]["rate"] for s in steps.steps if s.date == date(2026, 3, 15))

    assert rate_on_march_15(MAY) == 1.2
    assert rate_on_march_15(date(2026, 4, 15)) == 1.1
    assert rate_on_march_15(date(2026, 3, 31)) == 1.25


def test_ambiguous_duplicate():
    rates = usd_rates(
        fx_row(valid_from=date(2025, 1, 1), rate=1.25),
        fx_row(valid_from=MAR, rate=1.1, recorded_at=APR),
        fx_row(valid_from=MAR, rate=1.2, recorded_at=APR),
    )
    accounts, lines = [usd_account()], [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("fx", "2026-03-01")):
        _ = small_saas_steps(accounts=accounts, lines=lines, tables=rates)


def test_hidden_later_change():
    steps = saas_steps(as_of=APR)
    assert line_steps(steps, line="a1-l1")[-1] == (APR, 0, False)
    last = [s for s in steps.steps if s.line == "a1-l1"][-1]
    assert (last.terms["seats"], last.attributes["tier"], last.attributes["price_version"]) == (8, "pro", "v2")
    ledger = compute_ledger(steps)
    assert by_cause(ledger, entity_id="a1", period=JUN) == {}
    assert roll_forward(ledger, account="a1", period=JUN).closing == 194


def test_scheduled_change_visible_once_recorded():
    assert line_steps(saas_steps(as_of=date(2026, 4, 30)), line="a1-l1")[-1] == (JUN, 0, False)


# Period snapshots


def test_snapshot_to_log():
    accounts = [AccountSnapshot(account="a1", period=m, state="active") for m in (JAN, FEB)]
    terms = {"base": 100, "seat_price": 10}
    lines = [
        LineSnapshot(account="a1", line="main", period=JAN, terms=terms | {"seats": 10, "rate": 1.0}),
        LineSnapshot(account="a1", line="main", period=FEB, terms=terms | {"seats": 12, "rate": 1.25}),
    ]
    steps = read_snapshot(machine=simple_machine(), accounts=accounts, lines=lines)
    assert line_steps(steps, line="main") == [(JAN, 0, False), (FEB, 0, False)]
    ledger = compute_ledger(steps)
    assert by_cause(ledger, date=JAN) == {"purchase": 200}
    assert by_cause(ledger, date=FEB, seq=0) == pytest.approx({"seats": 18, "rate": -42})


def saas_snapshot_line(period: date) -> LineSnapshot:
    return LineSnapshot(
        account="a1",
        line="l1",
        period=period,
        terms={"seats": 1, "discount": 0, "custom_seat_price": None},
        attributes={"product": "core", "tier": "basic", "price_version": "v1"},
    )


def saas_snapshot_accounts(*periods: date) -> list[AccountSnapshot]:
    attributes: dict[str, str | None] = {"currency": "EUR", "region": "emea", "payment_period": "monthly"}
    return [AccountSnapshot(account="a1", period=p, state="active", attributes=attributes) for p in periods]


def test_snapshot_line_leaves_and_returns():
    steps = read_snapshot(
        machine=saas_machine(),
        accounts=saas_snapshot_accounts(JAN, FEB, MAR),
        lines=[saas_snapshot_line(JAN), saas_snapshot_line(MAR)],
        tables=saas_tables(),
    )
    assert line_steps(steps, line="l1") == [(JAN, 0, False), (FEB, 0, True), (MAR, 0, False)]
    ledger = compute_ledger(steps)
    assert by_cause(ledger, date=FEB) == {"line_stopped": -30}
    assert by_cause(ledger, date=MAR) == {"line_added": 30}


def test_snapshot_last_period():
    steps = read_snapshot(
        machine=saas_machine(),
        accounts=saas_snapshot_accounts(JAN, FEB, MAR),
        lines=[saas_snapshot_line(m) for m in (JAN, FEB, MAR)],
        tables=saas_tables(),
    )
    assert not any(s.stopped for s in steps.steps)


def test_snapshot_period_not_at_a_period_start():
    accounts = [AccountSnapshot(account="a1", period=date(2026, 1, 15), state="active")]
    machine = simple_machine()
    with pytest.raises(ValueError, match=mentions("a1", "2026-01-15")):
        _ = read_snapshot(machine=machine, accounts=accounts)


def test_simple_ledger_runs():
    assert by_cause(simple_ledger(accounts=[acct(on=JAN, state="active")], lines=[simple_line(on=JAN)])) == {
        "purchase": 200
    }
