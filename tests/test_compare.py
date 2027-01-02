from datetime import date

import pytest
from builders import (
    FEB,
    JAN,
    MAR,
    acct,
    group,
    grouped,
    saas_account,
    saas_funnel_machine,
    saas_line,
    saas_snapshot_accounts,
    saas_snapshot_line,
    saas_translated,
    simple_ledger,
    simple_line,
    small_saas_ledger,
    snapshot_store,
    truth_rows,
)
from stores import Place

from metric_trees import (
    CauseMapping,
    CompareMode,
    Movement,
    Role,
    TruthRow,
    compare_ledger,
    compute_ledger,
)
from metric_trees.source import read_steps


def seat_ledger():
    """Seats 10 → 12 (seq 1) and 12 → 11 (seq 2) on Feb 1: +20 then −10."""
    lines = [simple_line(on=JAN), simple_line(on=FEB, seq=1, seats=12), simple_line(on=FEB, seq=2, seats=11)]
    return simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines)


def truth(*rows: tuple[date, int, str, float]) -> list[TruthRow]:
    return [
        TruthRow(account="a1", line="main", date=d, seq=seq, cause=cause, amount=amount)
        for d, seq, cause, amount in rows
    ]


PURCHASE = (JAN, 0, "purchase", 200)


def test_fixture_agrees():
    result = compare_ledger(ledger=saas_translated(), truth=truth_rows())
    assert result.mismatches == []
    assert result.only_in_truth == []
    assert result.only_in_ledger == []
    assert result.truth_total == pytest.approx(622.5)
    assert result.ledger_total == pytest.approx(622.5)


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
    lines = [simple_line(on=JAN), simple_line(on=FEB, base=85), simple_line(on=MAR, base=100)]
    ledger = simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines)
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


DEAL = date(2026, 4, 10)


def contract_truth() -> list[TruthRow]:
    """The fixture's truth with one `contract` row of −2.5 for the step that changed seats and discount."""
    rows = [r for r in truth_rows() if (r.account, r.date) != ("a3", DEAL)]
    return [*rows, TruthRow(account="a3", line="a3-l1", date=DEAL, cause="contract", amount=-2.5)]


def contract_ledger():
    return grouped(saas_translated(), group("contract", "seats", "discount", role=Role.CONTROLLED))


def test_two_terms_one_truth_cause():
    result = compare_ledger(ledger=contract_ledger(), truth=contract_truth())
    at_step = [k for k in [*result.only_in_truth, *result.only_in_ledger] if (k.account, k.date) == ("a3", DEAL)]
    assert at_step == []
    assert [m for m in result.mismatches if (m.key.account, m.key.date) == ("a3", DEAL)] == []
    assert result.ledger_total == pytest.approx(result.truth_total)


def test_truth_causes_map_to_a_group():
    mapping = [CauseMapping(truth="seats", ledger="contract")]
    result = compare_ledger(ledger=contract_ledger(), truth=contract_truth(), cause_map=mapping)
    assert (result.mismatches, result.only_in_truth, result.only_in_ledger) == ([], [], [])


def test_several_transitions_one_truth_cause():
    rows = [r.model_copy(update={"cause": "left"}) if r.cause in ("cancel", "suspend") else r for r in truth_rows()]
    assert sum(r.cause == "left" for r in rows) == 4
    ledger = grouped(saas_translated(), group("lost", "cancel", "suspend"))
    result = compare_ledger(ledger=ledger, truth=rows, cause_map=[CauseMapping(truth="left", ledger="lost")])
    assert (result.mismatches, result.only_in_truth, result.only_in_ledger) == ([], [], [])


def test_ungrouped_ledger_against_a_grouped_truth():
    result = compare_ledger(ledger=saas_translated(), truth=contract_truth())
    assert [(k.account, k.line, k.date, k.seq, k.cause) for k in result.only_in_truth] == [
        ("a3", "a3-l1", DEAL, 0, "contract")
    ]
    assert [(k.account, k.date, k.cause) for k in result.only_in_ledger] == [
        ("a3", DEAL, "discount"),
        ("a3", DEAL, "seats"),
    ]
    assert result.mismatches == []


# Period mode


def test_fixture_agrees_by_period():
    result = compare_ledger(ledger=saas_translated(), truth=truth_rows(), mode=CompareMode.PERIOD)
    assert (result.mismatches, result.only_in_truth, result.only_in_ledger) == ([], [], [])
    assert result.truth_total == pytest.approx(622.5)


MAR_3, MAR_20, MAR_31 = date(2026, 3, 3), date(2026, 3, 20), date(2026, 3, 31)


def march_seats_ledger():
    """Seats 10 → 11.5 on Mar 31: +15."""
    lines = [simple_line(on=JAN), simple_line(on=MAR_31, seats=11.5)]
    return simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines)


def test_several_dates_in_one_period():
    rows = truth((date(2026, 1, 1), 0, "purchase", 200), (MAR_3, 0, "seats", 20), (MAR_20, 2, "seats", -5))
    result = compare_ledger(ledger=march_seats_ledger(), truth=rows, mode=CompareMode.PERIOD)
    assert (result.mismatches, result.only_in_truth, result.only_in_ledger) == ([], [], [])


def test_period_keys_are_period_starts():
    rows = truth((MAR_3, 0, "seats", 20), (MAR_20, 2, "seats", -4))
    result = compare_ledger(ledger=march_seats_ledger(), truth=rows, mode=CompareMode.PERIOD)
    assert [(m.key.account, m.key.line, m.key.date, m.key.seq, m.key.cause) for m in result.mismatches] == [
        ("a1", "main", MAR, None, "seats")
    ]
    assert [(m.truth, m.ledger) for m in result.mismatches] == [(16, 15)]
    assert [(k.date, k.seq, k.cause) for k in result.only_in_ledger] == [(JAN, None, "purchase")]


def test_unlined_truth_row_by_period():
    accounts = [saas_account(on=date(2026, 1, 5), state="trial"), saas_account(on=date(2026, 1, 20), state="active")]
    lines = [saas_line(line="l1", on=date(2026, 1, 5), seats=1), saas_line(line="l2", on=date(2026, 1, 5), seats=5)]
    ledger = small_saas_ledger(accounts=accounts, lines=lines)
    assert sorted(e.amount for e in ledger.entries if e.cause == "conversion") == [30, 70]
    rows = [TruthRow(account="a1", date=date(2026, 1, 25), seq=3, cause="conversion", amount=100)]
    result = compare_ledger(ledger=ledger, truth=rows, mode=CompareMode.PERIOD)
    assert (result.mismatches, result.only_in_truth, result.only_in_ledger) == ([], [], [])


def test_snapshot_ledger_against_event_level_truth(place: Place):
    jan_1, jan_31, feb_28 = date(2026, 1, 1), date(2026, 1, 31), date(2026, 2, 28)
    accounts = [
        *saas_snapshot_accounts(jan_1, account="c1", state="lead"),
        *saas_snapshot_accounts(jan_31, account="c1", state="active"),
        *saas_snapshot_accounts(jan_1, jan_31, account="c2", state="lead"),
        *saas_snapshot_accounts(feb_28, account="c2", state="churned"),
    ]
    lines = [saas_snapshot_line(d, account="c1") for d in (jan_1, jan_31)]
    lines += [saas_snapshot_line(d, account="c2") for d in (jan_1, jan_31, feb_28)]
    machine = saas_funnel_machine()
    snapshot_store(place, machine=machine, accounts=accounts, lines=lines)
    ledger = compute_ledger(read_steps(storage=place.store, machine=machine, transition_paths=True))
    rows = [
        TruthRow(account="c1", line="l1", date=date(2026, 1, 15), cause="conversion", amount=30),
        TruthRow(account="c2", line="l1", date=date(2026, 2, 5), cause="purchase", amount=30),
        TruthRow(account="c2", line="l1", date=date(2026, 2, 20), cause="cancel", amount=-30),
    ]
    result = compare_ledger(ledger=ledger, truth=rows, mode=CompareMode.PERIOD)
    assert result.mismatches == []
    assert result.only_in_ledger == []
    assert [(k.account, k.line, k.date, k.cause) for k in result.only_in_truth] == [
        ("c2", "l1", FEB, "cancel"),
        ("c2", "l1", FEB, "purchase"),
    ]
