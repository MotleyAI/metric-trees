from datetime import date

import pytest
from builders import FEB, JAN, MAR, acct, saas_ledger, simple_line, simple_machine, truth_rows

from metric_trees import (
    CauseMapping,
    CompareMode,
    EventLog,
    Movement,
    TruthRow,
    compare_ledger,
    compute_ledger,
)


def seat_ledger():
    """Seats 10 → 12 (seq 1) and 12 → 11 (seq 2) on Feb 1: +20 then −10."""
    lines = [
        simple_line(start=JAN, end=FEB),
        simple_line(start=FEB, end=FEB, seq=1, seats=12),
        simple_line(start=FEB, seq=2, seats=11),
    ]
    log = EventLog(machine=simple_machine(), accounts=[acct(start=JAN, state="active")], lines=lines)
    return compute_ledger(log)


def truth(*rows: tuple[date, int, str, float]) -> list[TruthRow]:
    return [
        TruthRow(account="a1", line="main", date=d, seq=seq, cause=cause, amount=amount)
        for d, seq, cause, amount in rows
    ]


PURCHASE = (JAN, 0, "purchase", 200)


def test_fixture_agrees():
    result = compare_ledger(ledger=saas_ledger(), truth=truth_rows())
    assert result.mismatches == []
    assert result.only_in_truth == []
    assert result.only_in_ledger == []
    assert result.truth_total == pytest.approx(582.5)
    assert result.ledger_total == pytest.approx(582.5)


def test_truth_row_fields():
    row = truth_rows()[0]
    assert (row.account, row.line, row.date, row.seq, row.cause, row.amount, row.movement) == (
        "a1",
        "a1-l1",
        date(2026, 1, 10),
        0,
        "purchase",
        70,
        Movement.NEW,
    )
    assert TruthRow(account="a1", date=JAN, cause="x", amount=1).line is None


def test_default_mode_is_atomic():
    swapped = truth(PURCHASE, (FEB, 2, "seats", 20), (FEB, 1, "seats", -10))
    default = compare_ledger(ledger=seat_ledger(), truth=swapped)
    assert default == compare_ledger(ledger=seat_ledger(), truth=swapped, mode=CompareMode.ATOMIC)
    assert len(default.mismatches) == 2


def test_wrong_sequential_split():
    swapped = truth(PURCHASE, (FEB, 1, "seats", -10), (FEB, 2, "seats", 20))
    atomic = compare_ledger(ledger=seat_ledger(), truth=swapped)
    assert sorted((m.key.seq, m.truth, m.ledger) for m in atomic.mismatches) == [(1, -10, 20), (2, 20, -10)]
    aggregate = compare_ledger(ledger=seat_ledger(), truth=swapped, mode=CompareMode.AGGREGATE)
    assert aggregate.mismatches == []
    assert aggregate.only_in_truth == aggregate.only_in_ledger == []


def test_aggregate_keys_have_no_seq():
    result = compare_ledger(ledger=seat_ledger(), truth=truth(PURCHASE), mode=CompareMode.AGGREGATE)
    assert [(k.date, k.seq, k.cause) for k in result.only_in_ledger] == [(FEB, None, "seats")]


def test_missing_entry():
    rows = truth(PURCHASE, (FEB, 1, "seats", 20), (FEB, 2, "seats", -10), (MAR, 0, "seats", 5))
    result = compare_ledger(ledger=seat_ledger(), truth=rows)
    assert [(k.account, k.line, k.date, k.seq, k.cause) for k in result.only_in_truth] == [
        ("a1", "main", MAR, 0, "seats")
    ]
    assert result.mismatches == []


def test_extra_ledger_entry():
    result = compare_ledger(ledger=seat_ledger(), truth=truth(PURCHASE, (FEB, 1, "seats", 20)))
    assert [(k.seq, k.cause) for k in result.only_in_ledger] == [(2, "seats")]


def test_zero_truth_rows_ignored():
    rows = truth(PURCHASE, (FEB, 1, "seats", 20), (FEB, 2, "seats", -10), (MAR, 0, "rate", 0))
    assert compare_ledger(ledger=seat_ledger(), truth=rows).only_in_truth == []


def test_cause_mapping():
    lines = [
        simple_line(start=JAN, end=FEB),
        simple_line(start=FEB, end=MAR, base=85),
        simple_line(start=MAR, base=100),
    ]
    ledger = compute_ledger(EventLog(machine=simple_machine(), accounts=[acct(start=JAN, state="active")], lines=lines))
    rows = truth(PURCHASE, (FEB, 0, "discount_started", -15), (MAR, 0, "discount_ended", 15))
    unmapped = compare_ledger(ledger=ledger, truth=rows)
    assert {k.cause for k in unmapped.only_in_truth} == {"discount_started", "discount_ended"}
    mapping = [
        CauseMapping(truth="discount_started", ledger="base"),
        CauseMapping(truth="discount_ended", ledger="base"),
    ]
    mapped = compare_ledger(ledger=ledger, truth=rows, cause_map=mapping)
    assert (mapped.mismatches, mapped.only_in_truth, mapped.only_in_ledger) == ([], [], [])


def test_tolerance():
    rows = truth(PURCHASE, (FEB, 1, "seats", 20.0001), (FEB, 2, "seats", -10))
    assert len(compare_ledger(ledger=seat_ledger(), truth=rows).mismatches) == 1
    assert compare_ledger(ledger=seat_ledger(), truth=rows, tolerance=0.01).mismatches == []


def test_truth_without_line_compares_with_the_account_total():
    rows = [
        TruthRow(account="a1", date=JAN, cause="purchase", amount=200),
        TruthRow(account="a1", date=FEB, seq=1, cause="seats", amount=20),
        TruthRow(account="a1", date=FEB, seq=2, cause="seats", amount=-10),
    ]
    result = compare_ledger(ledger=seat_ledger(), truth=rows)
    assert (result.mismatches, result.only_in_truth, result.only_in_ledger) == ([], [], [])


def test_unlined_truth_row_keeps_the_account_s_other_rows_per_line():
    rows = [
        TruthRow(account="a1", date=JAN, cause="purchase", amount=200),
        TruthRow(account="a1", line="other", date=FEB, seq=1, cause="seats", amount=20),
        TruthRow(account="a1", line="main", date=FEB, seq=2, cause="seats", amount=-10),
    ]
    result = compare_ledger(ledger=seat_ledger(), truth=rows)
    assert result.mismatches == []
    assert [(k.line, k.seq) for k in result.only_in_truth] == [("other", 1)]
    assert [(k.line, k.seq) for k in result.only_in_ledger] == [("main", 1)]
