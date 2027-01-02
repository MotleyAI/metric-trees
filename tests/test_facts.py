import tomllib
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import cast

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
    anchored_machine,
    eur_rates,
    fx_row,
    group,
    grouping,
    mentions,
    rows_store,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_translated,
    simple_line,
    simple_machine,
    small_saas_store,
    stop,
    trial_rows,
    unanchored_rows,
)
from splits import (
    Built,
    build,
    declared,
    eligible_accounts,
    eligible_units,
    period_ledger,
    row,
    saas_facts,
    simple_facts,
    table,
)
from stores import SAAS_STORE, dataset, declare_grouping_fields, read_csv, size_field

from metric_trees import (
    Facts,
    Role,
    StateMachine,
    Term,
    Transition,
    group_causes,
    items,
    translate_ledger,
    write_facts,
)
from metric_trees.source import Runner
from metric_trees.source.contract import Json
from metric_trees.source.queries import Query
from metric_trees.source.run import open_store

MAR_5, MAR_10, MAR_20 = date(2026, 3, 5), date(2026, 3, 10), date(2026, 3, 20)
PURCHASE_AND_CANCEL = ((JAN, "lead"), (MAR_5, "active"), (MAR_20, "churned"))


def active(
    account: str = "a1", *, on: date = JAN, payment_period: str | None = "monthly", currency: str = "EUR"
) -> Row:
    attributes = {"currency": currency, "region": "emea", "payment_period": payment_period}
    return acct(account=account, on=on, state="active", attributes=attributes)


def booked(line: Row, value: float) -> Row:
    return line | {"booked_value": value}


# Writing the facts


def test_written_and_loaded(tmp_path: Path):
    ledger = saas_translated(period_steps=True)
    facts = write_facts(ledger=ledger, storage=SAAS_STORE, target=tmp_path)
    loaded = Facts.load(tmp_path)
    assert ((tmp_path / "facts.duckdb").is_file(), (tmp_path / "store").is_dir()) == (True, True)
    assert (loaded.machine, loaded.periods, loaded.as_of, loaded.translated) == (
        ledger.machine,
        ledger.periods,
        ledger.as_of,
        True,
    )
    assert loaded == facts


def test_event_ledger_refused(tmp_path: Path):
    ledger = saas_ledger()
    with pytest.raises(ValueError, match="period read"):
        _ = write_facts(ledger=ledger, storage=SAAS_STORE, target=tmp_path)


def test_grouped_ledger_refused(tmp_path: Path):
    ledger = group_causes(ledger=saas_translated(period_steps=True), grouping=grouping(group("lost", "cancel")))
    with pytest.raises(ValueError, match="before grouping"):
        _ = write_facts(ledger=ledger, storage=SAAS_STORE, target=tmp_path)


def test_rewritten(tmp_path: Path):
    machine = simple_machine()
    lines = [simple_line(on=JAN), simple_line(on=MAR, seats=12)]
    longer = rows_store(machine=machine, accounts=[acct(on=JAN, state="active")], lines=lines)
    shorter = rows_store(machine=machine, accounts=[acct(on=JAN, state="active")], lines=lines[:1])
    for store, through in ((longer, None), (shorter, FEB)):
        ledger = period_ledger(machine=machine, store=store, through=through)
        facts = write_facts(ledger=ledger, storage=store, target=tmp_path)
    assert sorted({r["period"] for r in table(facts, "account_periods")}, key=str) == [JAN, FEB]


# Period-start tables


def two_lines(account: str = "a1", *, on: date = JAN) -> list[Row]:
    """Lines worth 60 and 40."""
    return [
        saas_line(account=account, line="l1", on=on, seats=4),
        saas_line(account=account, line="l2", on=on, seats=2),
    ]


def test_account_row():
    built = saas_facts(accounts=[active(on=date(2026, 1, 10))], lines=two_lines(on=date(2026, 1, 10)), through=MAR)
    found = row(built.facts, "account_periods", account="a1", period=MAR)
    assert (found["state"], found["periods_in_state"], found["lines"], found["value"]) == ("active", 2, 2, 100)


def test_line_absent_at_period_start():
    lines = [*two_lines(), saas_line(line="l3", on=MAR_10)]
    facts = saas_facts(accounts=[active()], lines=lines, through=APR).facts
    periods = sorted((r["period"] for r in table(facts, "line_periods", where="line = 'l3'")), key=str)
    assert periods == [APR]


def test_price_per_unit():
    lines = [saas_line(on=JAN, seats=4, discount=0.25)]
    facts = saas_facts(accounts=[active()], lines=lines, through=FEB).facts
    assert row(facts, "line_periods", line="l1", period=FEB)["price__seats"] == pytest.approx(7.5)


def test_unvalued_account():
    accounts = [active(), saas_account(on=FEB, state="churned")]
    facts = saas_facts(accounts=accounts, lines=two_lines(), through=MAR).facts
    values = [r["value"] for r in table(facts, "line_periods", where=f"period = DATE '{MAR}'")]
    assert (values, row(facts, "account_periods", period=MAR)["value"]) == ([0, 0], 0)


def test_first_period():
    accounts, lines = [active(on=date(2026, 1, 10))], two_lines(on=date(2026, 1, 10))
    facts = saas_facts(accounts=accounts, lines=lines, through=FEB).facts
    january = row(facts, "account_periods", period=JAN)
    assert (january["state"], january["region"], january["lines"], january["value"]) == ("lead", "emea", 0, 0)
    assert (january["periods_in_state"], row(facts, "account_periods", period=FEB)["state"]) == (None, "active")


def test_cohort_membership():
    accounts = [saas_account(on=date(2026, 1, 5), state="trial"), saas_account(on=date(2026, 2, 10), state="active")]
    facts = saas_facts(accounts=accounts, lines=two_lines(on=date(2026, 1, 5)), through=APR).facts
    found = table(facts, "cohort_periods")
    rows = sorted(((r["period"], r["state"], r["entry_period"], r["age"]) for r in found), key=str)
    assert rows == [(JAN, "trial", JAN, 0), (FEB, "trial", JAN, 1), (MAR, "trial", JAN, 2), (APR, "trial", JAN, 3)]


def test_cohort_re_entry():
    retrial = Transition(name="retrial", source="churned", target="trial")
    accounts = [acct(on=d, state=s) for d, s in ((JAN, "trial"), (FEB, "active"), (MAR, "churned"), (APR, "trial"))]
    built = simple_facts(
        accounts=accounts,
        lines=[simple_line(on=JAN)],
        through=MAY,
        transitions=[*simple_machine().transitions, retrial],
    )
    entries = sorted({r["entry_period"] for r in table(built.facts, "cohort_periods")}, key=str)
    assert entries == [JAN, APR]


def anchored_facts(
    rows: tuple[list[Row], list[Row]], *, through: date = MAY, direct: bool = False, retrial: bool = False
) -> Facts:
    """Simple-machine rows under the anchored machine, as facts."""
    machine = anchored_machine(direct=direct, retrial=retrial)
    accounts, lines = rows
    built = simple_facts(
        accounts=accounts, lines=lines, through=through, states=machine.states, transitions=machine.transitions
    )
    return built.facts


def memberships(facts: Facts, *, account: str) -> list[tuple[object, ...]]:
    """(period, anchor, source, entry period, age) of the account's cohort rows, in period order."""
    found = table(facts, "cohort_periods", where=f"account = '{account}'")
    rows = [(r["period"], r["state"], r["source"], r["entry_period"], r["age"]) for r in found]
    return sorted(rows, key=lambda r: (str(r[0]), str(r[3])))


def test_membership_of_an_anchor():
    facts = anchored_facts(trial_rows(), through=APR)
    assert memberships(facts, account="t2") == [
        (p, "trial", None, JAN, age) for age, p in enumerate((JAN, FEB, MAR, APR))
    ]
    assert {r["state"] for r in table(facts, "cohort_periods")} == {"trial"}


def test_membership_without_entry():
    facts = anchored_facts(unanchored_rows(converts=False), direct=True)
    assert memberships(facts, account="x") == [(p, "trial", "expired", None, None) for p in (MAR, APR, MAY)]
    found = table(facts, "cohort_periods")
    assert [(r["cohort"] is None, r["periods_in_state"], r["region"]) for r in found] == [(False, None, "emea")] * 3


def test_both_memberships_in_one_period():
    accounts = [acct(account="x", on=on, state=s) for on, s in ((JAN, "lead"), (FEB, "expired"), (MAR_10, "trial"))]
    facts = anchored_facts((accounts, [simple_line(account="x", on=JAN)]), direct=True, retrial=True)
    assert memberships(facts, account="x") == [
        (FEB, "trial", "expired", None, None),
        (MAR, "trial", None, MAR, 0),
        (MAR, "trial", "expired", None, None),
        (APR, "trial", None, MAR, 1),
        (MAY, "trial", None, MAR, 2),
    ]


def test_membership_key():
    """One key per entered membership of an anchor and per membership without entry, never null."""
    accounts = [acct(account="x", on=on, state=s) for on, s in ((JAN, "lead"), (FEB, "expired"), (MAR_10, "trial"))]
    facts = anchored_facts((accounts, [simple_line(account="x", on=JAN)]), direct=True, retrial=True)
    found = table(facts, "cohort_periods")
    keys = {(r["cohort"], r["source"], r["entry_period"]) for r in found}
    assert (len(keys), len({k for k, _, _ in keys}), None in {k for k, _, _ in keys}) == (2, 2, False)
    assert len({(r["account"], r["cohort"], r["period"]) for r in found}) == len(found)


def test_membership_keys_of_two_sources_stay_apart():
    """Two transitions anchored on `trial` from different sources: a membership without entry per source state."""
    machine = anchored_machine(direct=True)
    data = machine.model_dump()
    data["states"] = [*data["states"], {"name": "paused"}]
    cohort = {"rate_basis": "entry_cohort", "anchor": "trial"}
    data["transitions"] += [
        {"name": "pause", "source": "expired", "target": "paused"},
        {"name": "resume", "source": "paused", "target": "active", "movement": "new"} | cohort,
    ]
    machine = StateMachine.model_validate(data)
    accounts = [acct(account="x", on=on, state=s) for on, s in ((JAN, "lead"), (FEB, "expired"), (MAR_10, "paused"))]
    built = simple_facts(
        accounts=accounts,
        lines=[simple_line(account="x", on=JAN)],
        through=APR,
        states=machine.states,
        transitions=machine.transitions,
    )
    found = table(built.facts, "cohort_periods")
    by_period = sorted(((r["period"], r["source"]) for r in found), key=str)
    assert by_period == [(FEB, "expired"), (MAR, "expired"), (MAR, "paused"), (APR, "paused")]
    assert len({r["cohort"] for r in found}) == 2


def purchase_and_cancel(*, machine: StateMachine | None = None) -> Built:
    """An account in lead from January, with a line worth 60, that purchases on Mar 5 and cancels on Mar 20."""
    attributes = {"currency": "EUR", "region": "emea", "payment_period": "monthly"}
    accounts = [acct(on=on, state=s, attributes=attributes) for on, s in PURCHASE_AND_CANCEL]
    return saas_facts(accounts=accounts, lines=[saas_line(on=JAN, seats=4)], machine=machine, through=APR)


def test_states_of_a_period():
    facts = purchase_and_cancel().facts
    found = sorted(table(facts, "state_periods", where=f"period = DATE '{MAR}'"), key=lambda r: str(r["state"]))
    start = row(facts, "account_periods", period=MAR)
    assert [(r["state"], r["entered"], r["value"], r["lines"], r["region"]) for r in found] == [
        ("active", True, 0, start["lines"], "emea"),
        ("churned", True, 0, start["lines"], "emea"),
        ("lead", False, 0, start["lines"], "emea"),
    ]
    assert [r["periods_in_state"] for r in found if r["entered"]] == [0, 0]


def test_one_state_row_per_period_without_a_change():
    facts = saas_facts(accounts=[active()], lines=two_lines(), through=MAR).facts
    found = [(r["period"], r["state"], r["entered"]) for r in table(facts, "state_periods", where="account = 'a1'")]
    assert sorted((p, s, e) for p, s, e in found if p != JAN) == [(FEB, "active", False), (MAR, "active", False)]


def test_every_period_start_state_has_a_row(tmp_path: Path):
    facts = write_facts(ledger=saas_translated(period_steps=True), storage=SAAS_STORE, target=tmp_path)
    started = {(r["account"], r["period"], r["state"]) for r in table(facts, "state_periods", where="NOT entered")}
    opening = {(r["account"], r["period"], r["state"]) for r in table(facts, "account_periods")}
    assert started == opening


# Takings


def takings(facts: Facts, *, period: date, item: str | None = None) -> list[dict[str, object]]:
    where = f"period = DATE '{period}'" + ("" if item is None else f" AND item = '{item}'")
    return sorted(table(facts, "takings", where=where), key=lambda r: (str(r["account"]), str(r["line"])))


def test_churn_takings():
    accounts = [active(), saas_account(on=MAR_10, state="churned")]
    facts = saas_facts(accounts=accounts, lines=two_lines()).facts
    assert [(r["item"], r["line"], r["amount"]) for r in takings(facts, period=MAR)] == [
        ("cancel", "l1", pytest.approx(-60)),
        ("cancel", "l2", pytest.approx(-40)),
    ]


def test_value_less_transition_taking():
    accounts = [saas_account(on=date(2026, 1, 5), state="lead"), saas_account(on=date(2026, 1, 20), state="trial")]
    facts = saas_facts(accounts=accounts, lines=two_lines(on=date(2026, 1, 5))).facts
    assert [(r["item"], r["line"], r["amount"]) for r in takings(facts, period=JAN)] == [("trial_start", None, 0)]


def test_transition_takings_carry_their_source_state():
    found = takings(purchase_and_cancel().facts, period=MAR)
    assert sorted((str(r["item"]), r["state"], r["entry_period"]) for r in found) == [
        ("cancel", "active", None),
        ("purchase", "lead", None),
    ]


def test_seat_increase_taking():
    lines = [simple_line(on=JAN, base=0, seat_price=20), simple_line(on=MAR_10, base=0, seat_price=20, seats=13)]
    facts = simple_facts(accounts=[acct(on=JAN, state="active")], lines=lines).facts
    rows = takings(facts, period=MAR)
    assert [(r["item"], r["amount"], r["quantity__seats"]) for r in rows] == [("seats.increase", 60, 3)]


def test_tier_change_taking():
    lines = [saas_line(on=JAN, seats=2), saas_line(on=MAR_10, seats=2, tier="pro")]
    facts = saas_facts(accounts=[active()], lines=lines).facts
    rows = takings(facts, period=MAR)
    assert [(r["item"], r["amount"], r["destination"]) for r in rows] == [("tier", pytest.approx(30), "pro")]


def entry_taking(*lines: Row) -> dict[str, object]:
    accounts = [saas_account(on=JAN, state="lead"), active(on=MAR_10)]
    facts = saas_facts(accounts=accounts, lines=list(lines)).facts
    (found,) = takings(facts, period=MAR, item="purchase")
    return found


def test_entry_line_taking():
    found = entry_taking(saas_line(on=MAR_10, seats=5))
    choice = (found["product"], found["tier"], found["quantity__seats"])
    assert (*choice, found["base"], found["price__seats"], found["amount"]) == ("core", "basic", 5, 20, 10, 70)


def test_booked_entry_value_taking():
    found = entry_taking(booked(saas_line(on=MAR_10, seats=5), 77))
    assert (found["amount"], found["base"], found["price__seats"]) == (
        pytest.approx(77),
        pytest.approx(22),
        pytest.approx(11),
    )


def test_booked_value_with_a_zero_formula():
    found = entry_taking(booked(saas_line(on=MAR_10, seats=5, discount=1), 15))
    assert (found["base"], found["price__seats"]) == (pytest.approx(15), 0)


def test_transition_suppresses_line_items():
    accounts = [active(), saas_account(on=MAR_20, state="churned")]
    lines = [*two_lines(), saas_line(line="l1", on=MAR_10, seats=6)]
    facts = saas_facts(accounts=accounts, lines=lines).facts
    assert sorted({str(r["item"]) for r in takings(facts, period=MAR)}) == ["cancel"]


def test_lever_has_no_takings():
    lines = [saas_line(on=JAN, seats=4), saas_line(on=MAR_10, seats=4, discount=0.1)]
    facts = saas_facts(accounts=[active()], lines=lines).facts
    assert takings(facts, period=MAR) == []


def test_takings_close_to_the_ledger(tmp_path: Path):
    ledger = saas_translated(period_steps=True)
    facts = write_facts(ledger=ledger, storage=SAAS_STORE, target=tmp_path)
    summed: dict[tuple[date, str], float] = defaultdict(float)
    for r in table(facts, "takings"):
        period, amount = r["period"], r["amount"]
        assert isinstance(period, date)
        assert isinstance(amount, float | int)
        summed[(period, str(r["item"]).split(".")[0])] += amount
    causes = {i.cause for i in items(ledger.machine)}
    expected: dict[tuple[date, str], float] = defaultdict(float)
    for e in ledger.period_entries:
        if e.cause in causes:
            expected[(e.period, e.cause)] += e.amount
    assert {k: pytest.approx(v) for k, v in expected.items() if v} == {k: v for k, v in summed.items() if v}


# Datasets over the facts


def payers(*conditions: tuple[str, str]) -> Built:
    """An annual and a monthly payer active since January, through June."""
    machine = declared(saas_machine(currency=None), **{item: {"eligible": c} for item, c in conditions})
    accounts = [active("annual", payment_period="annual"), active("monthly"), active("unknown", payment_period=None)]
    lines = [saas_line(account=a, on=JAN) for a in ("annual", "monthly", "unknown")]
    return saas_facts(accounts=accounts, lines=lines, machine=machine, through=JUN)


def test_eligibility_metric():
    built = payers(("cancel", "payment_period <> 'annual' OR periods_in_state % 12 = 0"))
    found = eligible_accounts(built.facts, item="cancel", period=JUN)
    assert (found["annual"], found["monthly"]) == (False, True)


def saved(facts: Facts, name: str) -> tuple[set[str], set[str]]:
    """The names of a facts dataset's fields and of its saved metrics."""
    found = dataset(facts.store, name)
    assert found is not None
    return {f.name for f in found.fields}, {m.name for m in found.metrics}


FACT_DATASETS = ("account_periods", "state_periods", "line_periods", "cohort_periods", "takings")


def test_condition_saved_as_a_metric():
    conditions = {
        "cancel": {"eligible": "payment_period = 'monthly'"},
        "seats": {"decrease": {"eligible": "seats > 1"}},
    }
    machine = declared(saas_machine(currency=None), **conditions)
    facts = saas_facts(accounts=[active()], lines=[saas_line(on=JAN)], machine=machine, through=FEB).facts
    names = {name: saved(facts, name) for name in FACT_DATASETS}
    metrics = {name: sorted(m) for name, (_, m) in names.items() if m}
    assert metrics == {"state_periods": ["eligible__cancel"], "line_periods": ["eligible__seats__decrease"]}
    assert [f for fields, _ in names.values() for f in fields if f.startswith("eligible__")] == []


def test_no_condition_no_metric():
    built = payers(("cancel", "payment_period = 'monthly'"))
    names = [n for name in FACT_DATASETS for part in saved(built.facts, name) for n in part]
    assert [n for n in names if "suspend" in n] == []


def test_null_in_a_condition():
    built = payers(("cancel", "payment_period = 'monthly'"))
    assert eligible_accounts(built.facts, item="cancel", period=JUN)["unknown"] is False


ANY_LINE_WITH_SEATS = "count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0"


def line_tested(lines: list[Row], *, accounts: list[Row] | None = None, **conditions: dict[str, object]) -> Facts:
    """Accounts `a` and `b` (active from January unless given) with these lines, under the declared conditions."""
    machine = declared(saas_machine(currency=None), **conditions)
    accounts = accounts or [active("a"), active("b")]
    return saas_facts(accounts=accounts, lines=lines, machine=machine, through=MAR).facts


def test_line_test_of_an_account():
    lines = [saas_line(account="a", line="l1", on=JAN, seats=1), saas_line(account="a", line="l2", on=JAN, seats=2)]
    lines.append(saas_line(account="b", on=JAN, seats=1))
    facts = line_tested(lines, line_stopped={"unit": "account", "eligible": ANY_LINE_WITH_SEATS})
    found = eligible_accounts(facts, item="line_stopped", period=MAR, dataset="account_periods")
    assert found == {"a": True, "b": False}


def test_line_test_on_a_lines_value():
    """An addon line is worth 10 + 5 a seat; a discount of 1 makes it worth 0."""
    condition = "count(line_periods.*) FILTER (WHERE line_periods.product = 'addon' AND line_periods.value > 0) > 0"
    lines = [
        saas_line(account="a", on=JAN, product="addon", seats=6),
        saas_line(account="b", on=JAN, product="addon", seats=6, discount=1),
    ]
    facts = line_tested(lines, line_added={"eligible": condition})
    values = {r["account"]: r["value"] for r in table(facts, "line_periods", where=f"period = '{MAR}'")}
    assert values == {"a": pytest.approx(40), "b": 0}
    assert eligible_accounts(facts, item="line_added", period=MAR, dataset="account_periods") == {"a": True, "b": False}


def test_line_test_on_a_transitions_population():
    lines = [saas_line(account="a", line="l1", on=JAN), saas_line(account="a", line="l2", on=JAN, product="addon")]
    lines.append(saas_line(account="b", on=JAN))
    facts = line_tested(lines, cancel={"eligible": "count_distinct(line_periods.product) < 2"})
    assert eligible_accounts(facts, item="cancel", period=MAR, state="active") == {"a": False, "b": True}


def test_line_test_of_an_account_without_lines():
    accounts = [active("a"), active("b"), *(saas_account(account=a, on=FEB, state="churned") for a in ("a", "b"))]
    lines = [saas_line(account="a", on=JAN), saas_line(account="b", on=JAN), stop(account="a", line="l1", on=FEB)]
    facts = line_tested(lines, accounts=accounts, win_back={"eligible": "count(line_periods.*) = 0"})
    assert eligible_accounts(facts, item="win_back", period=MAR, state="churned") == {"a": True, "b": False}


def test_line_test_on_a_cohort():
    accounts = [saas_account(account=a, on=JAN, state="trial") for a in ("a", "b")]
    lines = [saas_line(account="a", line="l1", on=JAN), saas_line(account="a", line="l2", on=JAN)]
    lines.append(saas_line(account="b", on=JAN))
    facts = line_tested(lines, accounts=accounts, conversion={"eligible": "count(line_periods.*) > 1"})
    found = eligible_accounts(facts, item="conversion", period=MAR, dataset="cohort_periods")
    assert found == {"a": True, "b": False}


def test_line_test_of_a_cohort_member_in_its_entry_period():
    """In its first period an account has no line at period start."""
    accounts = [saas_account(account="a", on=JAN, state="trial")]
    facts = line_tested(
        [saas_line(account="a", on=JAN)], accounts=accounts, conversion={"eligible": "count(line_periods.*) = 0"}
    )
    found = eligible_units(facts, item="conversion", dataset="cohort_periods")
    assert sorted((r["period"], r["eligible"]) for r in found) == [(JAN, True), (FEB, False), (MAR, False)]


def test_line_field_outside_an_aggregate_refused():
    machine = declared(saas_machine(currency=None), cancel={"eligible": "line_periods.seats > 1"})
    store = small_saas_store(accounts=[active()], lines=[saas_line(on=JAN)], machine=machine)
    ledger = period_ledger(machine=machine, store=store, through=FEB)
    with pytest.raises(ValueError, match="cancel"):
        _ = write_facts(ledger=ledger, storage=store, target=store.parent / "facts")


def test_unparseable_condition_refused():
    machine = declared(saas_machine(currency=None), cancel={"eligible": "payment_period ="})
    accounts, lines = [active()], [saas_line(on=JAN)]
    with pytest.raises(ValueError, match="cancel"):
        _ = saas_facts(accounts=accounts, lines=lines, machine=machine, through=FEB)


def test_entry_line_without_a_period_start_row():
    accounts = [saas_account(on=JAN, state="lead"), active(on=MAR_10)]
    facts = saas_facts(accounts=accounts, lines=[saas_line(on=MAR_10, seats=5)]).facts
    runner = Runner(store=open_store(facts.target / "store"), as_of=None)
    rows = runner.run(
        {
            "population": "takings",
            "dimensions": ["takings.item", "takings.period", "takings.line_periods.line"],
            "filters": ["takings.item = 'purchase'"],
        }
    )
    assert [r["line_periods.line"] for r in rows] == [None]


def runner(facts: Facts) -> Runner:
    return Runner(store=open_store(facts.target / "store"), as_of=None)


def test_taking_joins_its_source_state_row():
    rows = runner(purchase_and_cancel().facts).run(
        {
            "population": "takings",
            "dimensions": [
                "takings.item",
                "takings.period",
                "takings.state_periods.state",
                "takings.state_periods.entered",
            ],
        }
    )
    found = sorted(
        (r["item"], r["state_periods.state"], r["state_periods.entered"]) for r in rows if r["period"] == MAR
    )
    assert found == [("cancel", "active", True), ("purchase", "lead", False)]


def test_state_row_joins_its_period_start_row():
    rows = runner(purchase_and_cancel().facts).run(
        {
            "population": "state_periods",
            "dimensions": ["state_periods.state", "state_periods.period", "state_periods.account_periods.state"],
        }
    )
    assert sorted((r["state"], r["account_periods.state"]) for r in rows if r["period"] == MAR) == [
        ("active", "lead"),
        ("churned", "lead"),
        ("lead", "lead"),
    ]


def test_entrant_eligibility_judged_at_age_0():
    machine = declared(saas_machine(currency=None), cancel={"eligible": "periods_in_state % 12 = 0"})
    built = purchase_and_cancel(machine=machine)
    assert eligible_accounts(built.facts, item="cancel", period=MAR, state="active") == {"a1": True}


def cohort_joins(facts: Facts, *, item: str) -> list[tuple[object, ...]]:
    """(account, period, anchor, source, entry period) of the cohort row each taking of the item joins."""
    joined = ("state", "source", "entry_period", "cohort")
    dimensions: list[Json] = ["takings.account", "takings.period", "takings.item", "takings.cohort"]
    for f in joined:
        dimensions.append({"field": f"takings.cohort_periods.{f}", "alias": f"joined_{f}"})
    query: Query = {"population": "takings", "dimensions": dimensions, "filters": [f"takings.item = '{item}'"]}
    rows = runner(facts).run(query)
    assert [r["cohort"] for r in rows] == [r["joined_cohort"] for r in rows]
    return sorted((r["account"], r["period"], *(r[f"joined_{f}"] for f in joined[:3])) for r in rows)


def test_taking_joins_its_anchors_membership():
    facts = anchored_facts(trial_rows(), through=APR)
    assert cohort_joins(facts, item="late_conversion") == [("t1", APR, "trial", None, JAN)]
    assert cohort_joins(facts, item="trial_expiry") == [(a, FEB, "trial", None, JAN) for a in ("t1", "t2")]


def test_taking_without_an_anchor_entry():
    facts = anchored_facts(unanchored_rows(), direct=True)
    assert cohort_joins(facts, item="late_conversion") == [("x", APR, "trial", "expired", None)]


def test_takings_of_other_transitions_carry_no_membership():
    facts = anchored_facts(unanchored_rows(), direct=True)
    assert [r["cohort"] for r in table(facts, "takings", where="item = 'lead_expiry'")] == [None]


# Grouping fields


def sized(*fields: dict[str, str]) -> tuple[Built, Facts]:
    """An account worth 3,500 from January through March, its facts written with these fields declared."""
    machine = saas_machine(currency=None)
    built = saas_facts(accounts=[active()], lines=[saas_line(on=JAN, seats=348)], machine=machine, through=MAR)
    declare_grouping_fields(built.store, *fields)
    return built, write_facts(ledger=built.ledger, storage=built.store, target=built.facts.target)


BANDS = "CASE WHEN value >= 10000 THEN 'large' WHEN value >= 1000 THEN 'mid' ELSE 'small' END"


def test_size_field():
    _, facts = sized({"name": "size", "datatype": "String", "expression": BANDS})
    rows = runner(facts).run(
        {"population": "account_periods", "dimensions": ["account_periods.period", "account_periods.size"]}
    )
    assert (facts.fields, sorted((r["period"], r["size"]) for r in rows)) == (
        ["size"],
        [(JAN, "small"), (FEB, "mid"), (MAR, "mid")],
    )
    assert Facts.load(facts.target).fields == ["size"]


def test_field_over_the_derived_columns():
    expression = "CASE WHEN state = 'active' AND lines = 1 AND periods_in_state >= 2 THEN region ELSE 'new' END"
    _, facts = sized({"name": "tenure", "datatype": "String", "expression": expression})
    rows = runner(facts).run(
        {"population": "account_periods", "dimensions": ["account_periods.period", "account_periods.tenure"]}
    )
    assert sorted((r["period"], r["tenure"]) for r in rows) == [(JAN, "new"), (FEB, "new"), (MAR, "emea")]


def test_no_grouping_field_declared():
    built, facts = sized()
    fields, metrics = saved(facts, "account_periods")
    assert (facts.fields, fields, metrics) == ([], set(table(facts, "account_periods")[0]), set())
    assert built.facts.fields == []


@pytest.mark.parametrize("name", ["region", "tier", "value", "periods_in_state", "residual", "line_periods"])
def test_clashing_grouping_field_refused(name: str):
    built = saas_facts(accounts=[active()], lines=[saas_line(on=JAN)], through=FEB)
    declare_grouping_fields(built.store, size_field() | {"name": name})
    with pytest.raises(ValueError, match=name):
        _ = write_facts(ledger=built.ledger, storage=built.store, target=built.facts.target)


def test_unreadable_grouping_field_refused():
    built = saas_facts(accounts=[active()], lines=[saas_line(on=JAN)], through=FEB)
    declare_grouping_fields(built.store, size_field() | {"expression": "CASE WHEN value >="})
    with pytest.raises(ValueError, match="size"):
        _ = write_facts(ledger=built.ledger, storage=built.store, target=built.facts.target)


# Currency of the facts


def usd_facts(*, lines: list[Row], rates: list[Row], translated: bool = True, state_on: date = JAN) -> Built:
    tables = {"price": read_csv("price.csv"), "fx_rates": [*eur_rates(), *rates]}
    accounts = [active(on=state_on, currency="USD")]
    return saas_facts(accounts=accounts, lines=lines, tables=tables, machine=saas_machine(), translated=translated)


USD_RATES = [fx_row(valid_from=date(2025, 1, 1), rate=1.25), fx_row(valid_from=MAR, rate=1.0)]


def test_opening_rate():
    built = usd_facts(lines=[saas_line(on=JAN, seats=8), saas_line(on=MAR_10, seats=9)], rates=USD_RATES)
    opening = next(r.opening for r in built.ledger.roll_forwards if r.period == MAR)
    value = row(built.facts, "account_periods", period=MAR)["value"]
    assert (value, opening) == (pytest.approx(80), pytest.approx(80))


def test_price_follows_the_entry_rate():
    rates = [fx_row(valid_from=date(2026, 1, 10), rate=1.25)]
    built = usd_facts(lines=[saas_line(on=date(2026, 1, 12), seats=5)], rates=rates, state_on=date(2026, 1, 12))
    (found,) = takings(built.facts, period=JAN, item="purchase")
    assert (found["base"], found["price__seats"]) == (pytest.approx(16), pytest.approx(8))


def test_untranslated_facts():
    built = usd_facts(
        lines=[saas_line(on=JAN, seats=8), saas_line(on=MAR_10, seats=9)], rates=USD_RATES, translated=False
    )
    value = row(built.facts, "account_periods", period=MAR)["value"]
    assert (value, built.facts.translated) == (pytest.approx(100), False)


def test_no_rate_for_a_period_refused(tmp_path: Path):
    """A trial's line moves no value, so the ledger translates, but its price at February's start needs a rate."""
    machine = saas_machine()
    attributes = {"currency": "USD", "region": "emea", "payment_period": "monthly"}
    tables = {"price": read_csv("price.csv"), "fx_rates": [*eur_rates(), fx_row(valid_from=MAY, rate=1.25)]}
    store = rows_store(
        machine=machine,
        accounts=[acct(on=JAN, state="trial", attributes=attributes)],
        lines=[saas_line(on=JAN, seats=3)],
        tables=tables,
    )
    ledger = translate_ledger(ledger=period_ledger(machine=machine, store=store, through=MAR), storage=store)
    with pytest.raises(ValueError, match=mentions("a1", "USD", FEB)):
        _ = write_facts(ledger=ledger, storage=store, target=tmp_path)


# Terms the facts cannot price


def quantity_machine(value: str, *terms: str) -> dict[str, object]:
    """Simple-machine updates with endogenous quantity terms and controlled prices."""
    endogenous = {"seats", "storage"}
    declared_terms = [Term(name=t, role=Role.ENDOGENOUS if t in endogenous else Role.CONTROLLED) for t in terms]
    return {"value_terms": declared_terms, "value": value}


def quantity_line(**terms: float) -> Row:
    line: Row = {"account": "a1", "line": "main", "date": JAN, "seq": 0, "stopped": False}
    line.update(terms)
    return line


def quantity_facts(value: str, **terms: float) -> Built:
    machine = simple_machine(**quantity_machine(value, *terms))
    store = rows_store(machine=machine, accounts=[acct(on=JAN, state="active")], lines=[quantity_line(**terms)])
    return build(machine=machine, store=store, through=FEB)


def test_nullable_quantity_refused():
    with pytest.raises(ValueError, match="seats"):
        _ = quantity_facts("coalesce(seats, 1) * price", seats=3, price=10)


def test_not_affine_refused():
    with pytest.raises(ValueError, match=mentions("a1", "main", "seats") + r"(?=.*2026-0[12]-01)"):
        _ = quantity_facts("seats * seats * price", seats=3, price=10)


def test_cross_term_refused():
    with pytest.raises(ValueError, match=mentions("seats", "storage")):
        _ = quantity_facts("seats * storage * price", seats=2, storage=3, price=10)


def test_two_additive_quantities():
    value = "base + seats * seat_price + storage * storage_price"
    built = quantity_facts(value, base=10, seats=2, seat_price=5, storage=4, storage_price=1)
    found = row(built.facts, "line_periods", period=FEB)
    assert (found["price__seats"], found["price__storage"]) == (5, 1)


def test_duckdb_is_a_runtime_dependency():
    project = cast(
        dict[str, list[str]], tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())["project"]
    )
    assert any(d.split("[")[0].split(">")[0].split("=")[0].strip() == "duckdb" for d in project["dependencies"])
