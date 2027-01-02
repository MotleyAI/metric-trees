from datetime import date

import pytest
from builders import (
    APR,
    FEB,
    JAN,
    JUN,
    MAR,
    MAY,
    Row,
    acct,
    by_cause,
    line_steps,
    mentions,
    read,
    roll_forward,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_rows_store,
    saas_steps,
    simple_ledger,
    simple_line,
    simple_steps,
    small_saas_ledger,
    small_saas_steps,
    small_saas_store,
    stop,
    surcharge_machine,
    surcharge_row,
)
from stores import read_csv

from metric_trees import StepLog, compute_ledger

FEB_15 = date(2026, 2, 15)


def surcharge_steps(*, lines: list[Row], rows: list[Row], as_of: date | None = None) -> StepLog:
    """The lines of one active emea account, read with these `surcharge` rows."""
    machine = surcharge_machine()
    tables = {"price": read_csv("price.csv"), "surcharge": rows}
    accounts = [saas_account(on=JAN, state="active")]
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    return read(storage=store, machine=machine, as_of=as_of, through=None)


# Change log


def test_fixture_reads():
    steps = saas_steps()
    assert {s.account for s in steps.steps} == {"a1", "a2", "a3", "a4", "a5", "a6", "a7"}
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
        "a7-l1",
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


# Fixture store


def test_fixture_store_equals_its_rows():
    machine = saas_machine()
    assert read(storage=saas_rows_store(), machine=machine, as_of=None, through=None) == saas_steps()


def test_unresolved_lookup():
    accounts, lines = [saas_account(on=JAN, state="active")], [saas_line(on=JAN, product="enterprise")]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "price", "enterprise")):
        _ = small_saas_steps(accounts=accounts, lines=lines)


# As-of visibility


def test_backdated_rate():
    rows = [
        surcharge_row(valid_from=date(2025, 1, 1), factor=1.25),
        surcharge_row(valid_from=MAR, factor=1.0, recorded_at=date(2026, 12, 15)),
    ]
    lines = [saas_line(on=JAN), saas_line(on=APR, seats=2)]
    early = surcharge_steps(lines=lines, rows=rows, as_of=date(2026, 6, 30))
    late = surcharge_steps(lines=lines, rows=rows)
    assert [(s.date, s.lookups["surcharge"]["factor"]) for s in early.steps] == [(JAN, 1.25), (APR, 1.25)]
    assert [(s.date, s.seq, s.lookups["surcharge"]["factor"]) for s in late.steps] == [
        (JAN, 0, 1.25),
        (MAR, -1, 1.0),
        (APR, 0, 1.0),
    ]
    assert by_cause(compute_ledger(late), date=MAR) == {"surcharge": -7.5}
    assert by_cause(compute_ledger(early), date=MAR) == {}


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
    rows = [
        surcharge_row(valid_from=date(2025, 1, 1), factor=1.25),
        surcharge_row(valid_from=MAR, factor=1.1, recorded_at=APR),
        surcharge_row(valid_from=MAR, factor=1.2, recorded_at=MAY),
    ]
    lines = [saas_line(on=JAN), saas_line(on=date(2026, 3, 15), seats=2)]

    def factor_on_march_15(as_of: date) -> float | None:
        steps = surcharge_steps(lines=lines, rows=rows, as_of=as_of)
        return next(s.lookups["surcharge"]["factor"] for s in steps.steps if s.date == date(2026, 3, 15))

    assert factor_on_march_15(MAY) == 1.2
    assert factor_on_march_15(date(2026, 4, 15)) == 1.1
    assert factor_on_march_15(date(2026, 3, 31)) == 1.25


def test_ambiguous_duplicate():
    rows = [
        surcharge_row(valid_from=date(2025, 1, 1), factor=1.25),
        surcharge_row(valid_from=MAR, factor=1.1, recorded_at=APR),
        surcharge_row(valid_from=MAR, factor=1.2, recorded_at=APR),
    ]
    lines = [saas_line(on=JAN)]
    with pytest.raises(ValueError, match=mentions("surcharge", "2026-03-01")):
        _ = surcharge_steps(lines=lines, rows=rows)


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


def test_simple_ledger_runs():
    assert by_cause(simple_ledger(accounts=[acct(on=JAN, state="active")], lines=[simple_line(on=JAN)])) == {
        "purchase": 200
    }


def test_transition_paths_off_by_default():
    assert not StepLog(machine=saas_machine()).transition_paths
    assert not saas_steps().transition_paths
    assert saas_steps(transition_paths=True).transition_paths
    assert StepLog.model_validate_json(saas_steps(transition_paths=True).model_dump_json()).transition_paths
