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
)
from splits import Built, declared, period_ledger, row, saas_facts, simple_facts, table
from stores import SAAS_STORE, read_csv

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
from metric_trees.source.run import open_store, read_dataset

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


def eligibility(built: Built, *, item: str, period: date) -> dict[str, object]:
    """The item's eligibility field on each account's period-start `state_periods` row."""
    rows = read_dataset(
        storage=built.facts.target / "store",
        dataset="state_periods",
        fields=["account", "period", "entered", f"eligible__{item}"],
    )
    return {str(r["account"]): r[f"eligible__{item}"] for r in rows if (r["period"], r["entered"]) == (period, False)}


def payers(*conditions: tuple[str, str]) -> Built:
    """An annual and a monthly payer active since January, through June."""
    machine = declared(saas_machine(currency=None), **{item: {"eligible": c} for item, c in conditions})
    accounts = [active("annual", payment_period="annual"), active("monthly"), active("unknown", payment_period=None)]
    lines = [saas_line(account=a, on=JAN) for a in ("annual", "monthly", "unknown")]
    return saas_facts(accounts=accounts, lines=lines, machine=machine, through=JUN)


def test_eligibility_field():
    built = payers(("cancel", "payment_period <> 'annual' OR periods_in_state % 12 = 0"))
    found = eligibility(built, item="cancel", period=JUN)
    assert (found["annual"], found["monthly"]) == (False, True)


def test_no_condition_field():
    built = payers(("cancel", "payment_period = 'monthly'"))
    assert set(eligibility(built, item="suspend", period=JUN).values()) == {True}


def test_null_in_a_condition():
    built = payers(("cancel", "payment_period = 'monthly'"))
    assert eligibility(built, item="cancel", period=JUN)["unknown"] is False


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
    rows = read_dataset(
        storage=built.facts.target / "store",
        dataset="state_periods",
        fields=["period", "state", "eligible__cancel"],
    )
    assert [r["eligible__cancel"] for r in rows if (r["period"], r["state"]) == (MAR, "active")] == [True]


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
    updates = quantity_machine(value, *terms)
    return simple_facts(accounts=[acct(on=JAN, state="active")], lines=[quantity_line(**terms)], through=FEB, **updates)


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
