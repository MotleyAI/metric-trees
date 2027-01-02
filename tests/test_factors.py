from collections import defaultdict
from datetime import date

import pytest
from builders import (
    APR,
    FEB,
    FEB_10,
    JAN,
    MAR,
    MAY,
    Row,
    acct,
    anchored_machine,
    funnel_transitions,
    lever_account,
    lever_line,
    lever_machine,
    lever_store,
    list_price,
    mentions,
    path_rows,
    saas_account,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_translated,
    simple_line,
    simple_machine,
    stop,
    trial_rows,
    unanchored_rows,
    valued_run_machine,
)
from splits import (
    Built,
    build,
    cell,
    cells,
    closes,
    declared,
    factor,
    saas_facts,
    saas_split,
    simple_facts,
    simple_split,
    table,
    value,
)
from stores import SAAS_STORE, read_csv, size_field

import metric_trees
from metric_trees import (
    Cell,
    Factor,
    FactorType,
    Level,
    Population,
    Role,
    Shape,
    Split,
    State,
    Term,
    Transition,
    items,
    split,
    write_facts,
)

MAR_5, MAR_10, MAR_20 = date(2026, 3, 5), date(2026, 3, 10), date(2026, 3, 20)


@pytest.fixture(scope="module")
def fixture_split(tmp_path_factory: pytest.TempPathFactory) -> Split:
    """The fixture's translated period ledger, split without a grouping."""
    target = tmp_path_factory.mktemp("facts")
    facts = write_facts(ledger=saas_translated(period_steps=True), storage=SAAS_STORE, target=target)
    return split(facts=facts)


@pytest.fixture(scope="module")
def untranslated_facts(tmp_path_factory: pytest.TempPathFactory) -> metric_trees.Facts:
    target = tmp_path_factory.mktemp("facts")
    return write_facts(ledger=saas_ledger(period_steps=True), storage=SAAS_STORE, target=target)


def test_exports():
    names = {"Facts", "write_facts", "split", "Split", "Cell", "Factor", "FactorType", "PassedThrough"}
    names |= {"Item", "items", "Event", "Shape", "Population", "BookedTransition", "BookedLineChange", "Rates"}
    assert names <= set(metric_trees.__all__)


# Items


def test_items_of_the_fixture_machine():
    transitions = ["trial_start", "conversion", "purchase", "cancel", "win_back", "suspend", "unsuspend"]
    transitions += ["trial_expiry", "late_conversion"]
    lines = ["line_added", "line_stopped", "migration"]
    expected = [*transitions, "seats.increase", "seats.decrease", "product", "tier", *lines]
    assert sorted(i.name for i in items(saas_machine())) == sorted(expected)


def test_passed_through_causes_of_the_fixture(fixture_split: Split):
    passed = {p.cause for p in fixture_split.passed_through}
    assert passed == {"discount", "custom_seat_price", "price_version", "residual", "fx_changes"}


@pytest.mark.parametrize(
    ("name", "cause", "unit", "sign", "shape", "population"),
    [
        ("purchase", "purchase", Level.ACCOUNT, 1, Shape.CHOICE_THEN_QUANTITY, None),
        ("trial_start", "trial_start", Level.ACCOUNT, 1, Shape.INCIDENCE_ONLY, None),
        ("conversion", "conversion", Level.ACCOUNT, 1, Shape.CHOICE_THEN_QUANTITY, Population.COHORTS),
        ("cancel", "cancel", Level.ACCOUNT, -1, Shape.KNOWN_VALUE, Population.STATE),
        ("win_back", "win_back", Level.ACCOUNT, 1, Shape.CHOICE_THEN_QUANTITY, Population.STATE),
        ("seats.increase", "seats", Level.LINE, 1, Shape.QUANTITY, Population.LINES),
        ("seats.decrease", "seats", Level.LINE, -1, Shape.QUANTITY, Population.LINES),
        ("tier", "tier", Level.LINE, 1, Shape.CHOICE_BY_ORIGIN, Population.LINES),
        ("line_added", "line_added", Level.ACCOUNT, 1, Shape.CHOICE_THEN_QUANTITY, Population.ACCOUNTS),
        ("line_stopped", "line_stopped", Level.LINE, -1, Shape.KNOWN_VALUE, Population.LINES),
        ("migration", "migration", Level.ACCOUNT, 1, Shape.GAP, Population.ACCOUNTS),
    ],
)
def test_item(name: str, cause: str, unit: Level, sign: int, shape: Shape, population: Population | None):
    item = next(i for i in items(saas_machine()) if i.name == name)
    assert (item.cause, item.unit, item.sign, item.shape, item.population) == (cause, unit, sign, shape, population)


def test_source_state_of_a_transition_item():
    assert next(i for i in items(saas_machine()) if i.name == "cancel").source == "active"


def test_transition_between_valued_states_is_a_gap():
    assert next(i for i in items(valued_run_machine()) if i.name == "to_annual").shape is Shape.GAP


def test_account_unit_population():
    machine = declared(saas_machine(), seats={"increase": {"unit": "account"}})
    assert next(i for i in items(machine) if i.name == "seats.increase").population is Population.ACCOUNTS


def test_controlled_transition_passed_through():
    controlled = {"role": Role.CONTROLLED}
    transitions = [t.model_copy(update=controlled) if t.name == "cancel" else t for t in simple_machine().transitions]
    accounts = [acct(on=JAN, state="active"), acct(on=MAR_10, state="churned")]
    result = simple_split(accounts=accounts, lines=[simple_line(on=JAN)], transitions=transitions)
    assert "cancel" not in {i.name for i in items(simple_machine(transitions=transitions))}
    assert ("cancel" in {p.cause for p in result.passed_through}, cells(result, item="cancel")) == (True, [])


# Cells, takers and strata


def valued(account: str, *, value: float, on: date = JAN, region: str = "emea") -> tuple[Row, Row]:
    """A simple-machine account active from `on` with its line worth `value`."""
    account_row = acct(account=account, on=on, state="active", attributes={"region": region})
    return account_row, line_worth(account, value=value, on=on)


def line_worth(account: str, *, value: float, on: date, seat_price: float = 10) -> Row:
    return simple_line(account=account, on=on, base=value, seats=0, seat_price=seat_price)


def churn_rows(*, regions: tuple[str, ...] = ("emea",) * 4) -> tuple[list[Row], list[Row]]:
    """Four accounts worth 100, 300, 50 and 150 from January; the one worth 100 cancels in March."""
    built = [
        valued(f"c{i}", value=v, region=r) for i, (v, r) in enumerate(zip((100, 300, 50, 150), regions, strict=True))
    ]
    cancelled = acct(account="c0", on=MAR_10, state="churned", attributes={"region": regions[0]})
    accounts = [*(a for a, _ in built), cancelled]
    return accounts, [line for _, line in built]


def test_taker_outside_the_window():
    machine = declared(simple_machine(), win_back={"eligible": "periods_in_state <= 12"})
    start = date(2024, 12, 1)
    churned = {"w0": date(2025, 1, 10), "w1": date(2025, 10, 10), "w2": date(2025, 12, 10), "w3": date(2026, 2, 10)}
    accounts: list[Row] = [acct(account=a, on=start, state="active") for a in churned]
    accounts += [acct(account=a, on=on, state="churned") for a, on in churned.items()]
    accounts.append(acct(account="w0", on=MAR_10, state="active"))
    lines = [line_worth(a, value=40, on=start) for a in churned]
    lines.append(simple_line(account="w0", on=MAR_10, base=8, seats=2))
    result = simple_split(accounts=accounts, lines=lines, transitions=machine.transitions)
    eligible = cell(result, item="win_back", period=MAR, eligible=True)
    other = cell(result, item="win_back", period=MAR, eligible=False)
    assert (eligible.population, eligible.takers, eligible.amount) == (3, 0, 0)
    assert (other.population, other.takers, other.amount) == (1, 1, pytest.approx(28))


def test_one_stratum():
    accounts, lines = churn_rows()
    found = cells(simple_split(accounts=accounts, lines=lines), item="cancel", period=MAR)
    assert [c.eligible for c in found] == [None]


def test_empty_period():
    accounts, lines = churn_rows()
    found = cell(simple_split(accounts=accounts, lines=lines), item="cancel", period=FEB)
    assert (found.population, found.takers, found.amount) == (4, 0, 0)


# Populations during the period


def with_entrant() -> tuple[list[Row], list[Row]]:
    """`churn_rows` plus `e`, in lead from January with a line worth 80, that purchases on Mar 5 and cancels Mar 20."""
    accounts, lines = churn_rows()
    accounts += [acct(account="e", on=on, state=s) for on, s in ((JAN, "lead"), (MAR_5, "active"), (MAR_20, "churned"))]
    return accounts, [*lines, line_worth("e", value=80, on=JAN)]


def test_entrant_into_the_source_state():
    accounts, lines = with_entrant()
    found = cell(simple_split(accounts=accounts, lines=lines), item="cancel", period=MAR)
    factors = (value(found, "value"), value(found, "selection"))
    assert (found.population, found.takers, *factors, found.amount) == (
        5,
        2,
        pytest.approx(120),
        pytest.approx(5 / 12),
        pytest.approx(-100),
    )


def test_entrant_judged_at_period_start():
    machine = declared(simple_machine(), cancel={"eligible": "periods_in_state >= 1"})
    accounts, lines = with_entrant()
    result = simple_split(accounts=accounts, lines=lines, transitions=machine.transitions)
    eligible, other = (cell(result, item="cancel", period=MAR, eligible=e) for e in (True, False))
    assert [(c.population, c.takers, c.amount) for c in (eligible, other)] == [
        (4, 1, pytest.approx(-100)),
        (1, 1, 0),
    ]


def funnel_path_built() -> Built:
    """`path_rows` under the funnel machine, naming no currency, at period grain."""
    accounts, lines = path_rows()
    machine = saas_machine(currency=None, transitions=funnel_transitions(saas_machine()))
    return saas_facts(accounts=accounts, lines=lines, machine=machine)


def test_entrants_along_paths():
    result = split(facts=funnel_path_built().facts)
    found = [cell(result, item="cancel", period=p) for p in (JAN, FEB, MAR)]
    assert [(c.population, c.takers) for c in found] == [(3, 1)] * 3


def test_every_taking_falls_in_a_cell():
    built = funnel_path_built()
    result = split(facts=built.facts)
    transitions = {i.name for i in items(built.ledger.machine) if i.source is not None}
    taken: dict[tuple[str, date], set[str]] = defaultdict(set)
    for r in table(built.facts, "takings"):
        period = r["period"]
        assert isinstance(period, date)
        if r["item"] in transitions:
            taken[(str(r["item"]), period)].add(str(r["account"]))
    counted: dict[tuple[str, date], int] = defaultdict(int)
    for c in result.cells:
        if c.item in transitions:
            counted[(c.item, c.period)] += c.takers
    assert {k: len(v) for k, v in taken.items()} == {k: n for k, n in counted.items() if n}
    assert [(c.item, c.period) for c in result.cells if c.sign * c.expression != pytest.approx(c.amount)] == []


# Conditions on the account's lines

ANY_LINE_WITH_SEATS = "count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0"
FLAT = [{"product": "core", "tier": "basic", "price_version": "v1", "base_fee": "0", "seat_price": "10"}]  # 10 a seat


def strata(result: Split, *, item: str, period: date) -> tuple[Cell, Cell]:
    """The item's eligible and not-eligible cells of the period."""
    return cell(result, item=item, period=period, eligible=True), cell(result, item=item, period=period, eligible=False)


def test_any_line_satisfies():
    machine = declared(saas_machine(currency=None), line_stopped={"unit": "account", "eligible": ANY_LINE_WITH_SEATS})
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(5)]
    lines = [saas_line(account=f"a{i}", on=JAN, seats=2) for i in range(3)]
    lines += [saas_line(account="a3", line=ln, on=JAN, seats=n) for ln, n in (("l1", 1), ("l2", 2))]
    lines.append(saas_line(account="a4", on=JAN, seats=1))
    result = saas_split(accounts=accounts, lines=lines, tables={"price": FLAT}, machine=machine, through=FEB)
    eligible, other = strata(result, item="line_stopped", period=FEB)
    assert [(c.population, value(c, "value")) for c in (eligible, other)] == [
        (4, pytest.approx(18)),
        (1, pytest.approx(10)),
    ]


def test_no_line_of_a_product():
    condition = "count(line_periods.*) FILTER (WHERE line_periods.product = 'addon') = 0"
    machine = declared(saas_machine(currency=None), line_added={"eligible": condition})
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(3)]
    lines = [saas_line(account=f"a{i}", on=JAN) for i in range(3)]
    lines.append(saas_line(account="a0", line="l2", on=JAN, product="addon"))
    result = saas_split(accounts=accounts, lines=lines, machine=machine, through=FEB)
    assert [c.population for c in strata(result, item="line_added", period=FEB)] == [2, 1]


def line_tested_churn() -> Split:
    """Active accounts paying annually with 5 seats, monthly with 5 seats, and monthly with 1 seat (worth 30), the
    last cancelling in March; `cancel` is open to a monthly payer with a line of more than one seat."""
    condition = f"payment_period <> 'annual' AND {ANY_LINE_WITH_SEATS}"
    machine = declared(saas_machine(currency=None), cancel={"eligible": condition})
    held = {"annual": ("annual", 5), "wide": ("monthly", 5), "narrow": ("monthly", 1)}
    accounts = [
        acct(account=a, on=JAN, state="active", attributes={"currency": "EUR", "region": "emea", "payment_period": p})
        for a, (p, _) in held.items()
    ]
    accounts.append(saas_account(account="narrow", on=MAR_10, state="churned"))
    lines = [saas_line(account=a, on=JAN, seats=n) for a, (_, n) in held.items()]
    return saas_split(accounts=accounts, lines=lines, machine=machine)


def test_line_test_beside_an_account_attribute():
    assert [c.population for c in strata(line_tested_churn(), item="cancel", period=FEB)] == [1, 2]


def test_taker_failing_a_line_test():
    eligible, other = strata(line_tested_churn(), item="cancel", period=MAR)
    assert [(c.population, c.takers, c.amount) for c in (eligible, other)] == [(1, 0, 0), (2, 1, pytest.approx(-30))]


def test_entrant_judged_by_its_lines_at_period_start():
    machine = declared(saas_machine(currency=None), cancel={"eligible": "count(line_periods.*) > 0"})
    accounts = [saas_account(account="e", on=on, state=s) for on, s in ((JAN, "lead"), (MAR_5, "active"))]
    accounts += [
        saas_account(account="e", on=MAR_20, state="churned"),
        saas_account(account="a", on=JAN, state="active"),
    ]
    lines = [saas_line(account="e", on=MAR_5), saas_line(account="a", on=JAN)]
    eligible, other = strata(saas_split(accounts=accounts, lines=lines, machine=machine), item="cancel", period=MAR)
    assert [(c.population, c.takers) for c in (eligible, other)] == [(1, 0), (1, 1)]


def test_line_totals_stay_whole():
    """An eligible account's line that fails the line's part of the condition still counts in the stratum's p̄."""
    machine = declared(
        saas_machine(currency=None), seats={"increase": {"unit": "account", "eligible": ANY_LINE_WITH_SEATS}}
    )
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(line=ln, on=JAN, seats=n, tier=t) for ln, n, t in (("l1", 1, "basic"), ("l2", 2, "pro"))]
    lines.append(saas_line(line="l2", on=MAR_10, seats=3, tier="pro"))
    eligible, other = strata(
        saas_split(accounts=accounts, lines=lines, machine=machine), item="seats.increase", period=MAR
    )
    assert (eligible.population, eligible.takers, value(eligible, "price"), eligible.amount) == (
        1,
        1,
        pytest.approx(12.5),
        pytest.approx(15),
    )
    assert other.population == 0


# Entry cohorts anchored on an earlier state


def anchored_split(
    rows: tuple[list[Row], list[Row]],
    *,
    by: tuple[str, ...] = (),
    direct: bool = False,
    late: dict[str, object] | None = None,
    through: date | None = None,
    fields: tuple[dict[str, str], ...] = (),
) -> Split:
    """Simple-machine rows split under the anchored machine."""
    machine = anchored_machine(direct=direct, late=late)
    accounts, lines = rows
    return simple_split(
        accounts=accounts,
        lines=lines,
        by=by,
        through=through,
        fields=fields,
        states=machine.states,
        transitions=machine.transitions,
    )


def cohort(found: Cell, entry: date | None) -> tuple[float | None, float | None]:
    """N and r of one of the cell's cohorts."""
    return value(found, "population", entry_period=entry), value(found, "incidence", entry_period=entry)


def with_unanchored() -> tuple[list[Row], list[Row]]:
    """`trial_rows` and `unanchored_rows` together."""
    (entered, entered_lines), (without, other_lines) = trial_rows(), unanchored_rows()
    return [*entered, *without], [*entered_lines, *other_lines]


def test_population_of_an_anchored_transition():
    found = cell(anchored_split(trial_rows()), item="late_conversion", period=APR)
    assert (cohort(found, JAN), found.takers, found.amount) == ((3, pytest.approx(1 / 3)), 1, pytest.approx(200))
    assert [f.entry_period for f in found.factors if f.name == "population"] == [JAN]


def test_anchored_cohort_keeps_its_size():
    result = anchored_split(trial_rows())
    sizes = [cohort(cell(result, item="late_conversion", period=p), JAN) for p in (JAN, FEB, MAR)]
    assert sizes == [(3, 0)] * 3


def test_transitions_sharing_an_anchor():
    result = anchored_split(trial_rows())
    conversion = cell(result, item="conversion", period=JAN)
    expiry = cell(result, item="trial_expiry", period=FEB)
    assert [(cohort(c, JAN), c.takers) for c in (conversion, expiry)] == [
        ((3, pytest.approx(1 / 3)), 1),
        ((3, pytest.approx(2 / 3)), 2),
    ]


def test_account_without_an_anchor_entry():
    result = anchored_split(unanchored_rows(), direct=True)
    found = cell(result, item="late_conversion", period=APR)
    assert (cohort(found, None), found.takers, found.amount, closes(found)) == ((1, 1), 1, pytest.approx(70), True)
    assert [f.entry_period for f in found.factors if f.name == "population"] == [None]


def test_cohort_without_entry_from_the_period_the_source_is_reached():
    result = anchored_split(unanchored_rows(), direct=True)
    found = [cell(result, item="late_conversion", period=p) for p in (FEB, MAR)]
    assert [(c.population, factor(c, "population", entry_period=None) is None) for c in found] == [
        (0, True),
        (1, False),
    ]
    assert cohort(found[1], None) == (1, 0)


def test_cohorts_with_and_without_entry_in_one_cell():
    found = cell(anchored_split(with_unanchored(), direct=True), item="late_conversion", period=APR)
    assert (cohort(found, JAN), cohort(found, None)) == ((3, pytest.approx(1 / 3)), (1, 1))
    assert (found.takers, found.amount, closes(found)) == (2, pytest.approx(270), True)


def test_age_condition_without_an_anchor_entry():
    result = anchored_split(unanchored_rows(), direct=True, late={"eligible": "periods_in_state <= 3"})
    eligible, other = strata(result, item="late_conversion", period=APR)
    assert [(c.population, c.takers, c.amount) for c in (eligible, other)] == [(0, 0, 0), (1, 1, pytest.approx(70))]


def test_age_condition_on_the_anchors_cohort():
    """The age runs from the entry into the anchor: 3 in April, 4 in May."""
    accounts, lines = trial_rows()
    accounts.append(acct(account="t2", on=date(2026, 5, 10), state="active", attributes={"region": "emea"}))
    result = anchored_split((accounts, lines), late={"eligible": "periods_in_state <= 3"})
    april, may = (strata(result, item="late_conversion", period=p) for p in (APR, MAY))
    assert [(c.population, c.takers) for c in april] == [(3, 1), (0, 0)]
    assert [(c.population, c.takers) for c in may] == [(0, 0), (3, 1)]


# Cohort table


def table_of(
    result: Split, anchor: str = "trial"
) -> dict[tuple[tuple[str, ...], date, str], tuple[int, int, float | None]]:
    """(group, period, transition) → (size, takers, incidence) of the January cohort's rows."""
    rows = result.cohort_table(anchor=anchor)
    assert {r.entry_period for r in rows} == {JAN}
    return {(r.group, r.period, i.transition): (r.size, i.takers, i.incidence) for r in rows for i in r.transitions}


def test_cohort_table_of_a_shared_anchor():
    found = table_of(anchored_split(trial_rows()))
    transitions = ("conversion", "trial_expiry", "late_conversion")
    assert set(found) == {((), p, t) for p in (JAN, FEB, MAR, APR) for t in transitions}
    assert {size for size, _, _ in found.values()} == {3}
    taken = {k[1:]: v[1:] for k, v in found.items() if v[1]}
    assert taken == {
        (JAN, "conversion"): (1, pytest.approx(1 / 3)),
        (FEB, "trial_expiry"): (2, pytest.approx(2 / 3)),
        (APR, "late_conversion"): (1, pytest.approx(1 / 3)),
    }
    assert found[((), MAR, "late_conversion")] == (3, 0, 0)


def test_cohort_table_has_one_row_per_period_and_entry_period():
    rows = anchored_split(trial_rows()).cohort_table(anchor="trial")
    found = sorted((r.group, r.period, r.entry_period, r.size) for r in rows)
    assert found == [((), p, JAN, 3) for p in (JAN, FEB, MAR, APR)]


def test_cohort_table_sums_the_strata():
    result = anchored_split(trial_rows(last_region="apac"), late={"eligible": "region = 'emea'"})
    eligible, other = strata(result, item="late_conversion", period=APR)
    assert (cohort(eligible, JAN)[0], cohort(other, JAN)[0]) == (2, 1)
    assert table_of(result)[((), APR, "late_conversion")] == (3, 1, pytest.approx(1 / 3))


def test_cohort_table_per_group():
    found = table_of(anchored_split(trial_rows(last_region="apac"), by=("region",)))
    assert {k[0]: v[0] for k, v in found.items()} == {("emea",): 2, ("apac",): 1}
    assert found[(("emea",), FEB, "trial_expiry")] == (2, 1, pytest.approx(0.5))
    assert found[(("apac",), FEB, "trial_expiry")] == (1, 1, 1)


def test_cohort_table_leaves_out_memberships_without_entry():
    result = anchored_split(with_unanchored(), direct=True)
    assert table_of(result)[((), APR, "late_conversion")] == (3, 1, pytest.approx(1 / 3))
    assert anchored_split(unanchored_rows(), direct=True).cohort_table(anchor="trial") == []


def test_cohort_table_of_a_state_that_anchors_nothing_refused():
    result = anchored_split(trial_rows())
    with pytest.raises(ValueError, match="active"):
        _ = result.cohort_table(anchor="active")


def test_cohort_table_exports():
    assert {"CohortRow", "CohortIncidence"} <= set(metric_trees.__all__)
    (first, *_) = anchored_split(trial_rows()).cohort_table(anchor="trial")
    assert (type(first).__name__, type(first.transitions[0]).__name__) == ("CohortRow", "CohortIncidence")


# Incidence


def test_rate():
    accounts, lines = churn_rows()
    found = cell(simple_split(accounts=accounts, lines=lines), item="cancel", period=MAR)
    assert (found.population, found.takers, value(found, "incidence")) == (4, 1, pytest.approx(0.25))


def test_cohorts():
    trials = {f"j{i}": JAN for i in range(4)} | {f"f{i}": date(2026, 2, 2) for i in range(2)}
    accounts = [acct(account=a, on=on, state="trial") for a, on in trials.items()]
    accounts += [acct(account=a, on=on, state="active") for a, on in (("j0", FEB_10), ("f0", date(2026, 2, 20)))]
    lines = [simple_line(account=a, on=on) for a, on in trials.items()]
    found = cell(simple_split(accounts=accounts, lines=lines), item="conversion", period=FEB)
    by_cohort = [
        (value(found, "population", entry_period=c), value(found, "incidence", entry_period=c)) for c in (JAN, FEB)
    ]
    assert (by_cohort, found.takers) == ([(4, pytest.approx(0.25)), (2, pytest.approx(0.5))], 2)


def test_arrivals_count():
    starts = {"p1": MAR_10, "p2": MAR_10, "x": JAN}
    accounts = [acct(account=a, on=on, state="active") for a, on in starts.items()]
    lines = [simple_line(account=a, on=on) for a, on in starts.items()]
    found = cell(simple_split(accounts=accounts, lines=lines), item="purchase", period=MAR)
    absent = (found.population, factor(found, "population"), factor(found, "incidence"))
    assert (value(found, "arrivals"), absent) == (2, (None, None, None))


def test_empty_population():
    accounts = [saas_account(on=JAN, state="active"), saas_account(account="a2", on=MAR_10, state="active")]
    lines = [saas_line(on=JAN), saas_line(account="a2", on=MAR_10)]
    found = cell(saas_split(accounts=accounts, lines=lines), item="unsuspend", period=MAR)
    assert (found.population, found.takers, value(found, "incidence"), found.amount) == (0, 0, None, 0)


def test_lines_per_taker():
    machine = declared(saas_machine(currency=None), seats={"increase": {"unit": "account"}})
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(10)]
    lines = [saas_line(account=f"a{i}", on=JAN, seats=2) for i in range(10)]
    lines += [saas_line(account="a0", line="l2", on=JAN, seats=2)]
    lines += [saas_line(account=a, line=ln, on=MAR_10, seats=3) for a, ln in (("a0", "l1"), ("a0", "l2"), ("a1", "l1"))]
    found = cell(saas_split(accounts=accounts, lines=lines, machine=machine), item="seats.increase", period=MAR)
    rates = (value(found, "incidence"), value(found, "lines"))
    assert (found.population, found.takers, *rates) == (10, 2, pytest.approx(0.2), pytest.approx(1.5))


# Known value shape


def test_churn():
    accounts, lines = churn_rows()
    found = cell(simple_split(accounts=accounts, lines=lines), item="cancel", period=MAR)
    factors = (value(found, "population"), value(found, "incidence"), value(found, "value"), value(found, "selection"))
    assert (*factors, found.amount) == (4, pytest.approx(0.25), pytest.approx(150), pytest.approx(2 / 3), -100)


def test_stopped_line_per_account():
    machine = declared(saas_machine(currency=None), line_stopped={"unit": "account"})
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(5)]
    lines = [saas_line(account=f"a{i}", line=ln, on=JAN, seats=0) for i in range(5) for ln in ("l1", "l2")]
    lines += [stop(account="a0", line=ln, on=MAR_10) for ln in ("l1", "l2")]
    found = cell(saas_split(accounts=accounts, lines=lines, machine=machine), item="line_stopped", period=MAR)
    names = ("population", "incidence", "lines", "value", "selection")
    assert (*(value(found, n) for n in names), found.amount) == (5, pytest.approx(0.2), 2, 20, 1, pytest.approx(-40))


# Quantity shape


def seat_rows(prices: list[float], seats: dict[int, float]) -> tuple[list[Row], list[Row]]:
    """Simple-machine accounts with 10 seats at these prices from January; those in `seats` change to them in March."""
    accounts = [acct(account=f"s{i}", on=JAN, state="active") for i in range(len(prices))]
    lines = [simple_line(account=f"s{i}", on=JAN, base=0, seat_price=p) for i, p in enumerate(prices)]
    lines += [simple_line(account=f"s{i}", on=MAR_10, base=0, seat_price=prices[i], seats=n) for i, n in seats.items()]
    return accounts, lines


def test_seat_increase():
    accounts, lines = seat_rows([10, 20, 10, 20, 5], {1: 13, 3: 12})
    found = cell(simple_split(accounts=accounts, lines=lines), item="seats.increase", period=MAR)
    names = ("population", "incidence", "quantity", "price", "selection")
    expected = (
        5,
        pytest.approx(0.4),
        pytest.approx(2.5),
        pytest.approx(13),
        pytest.approx(20 / 13),
        pytest.approx(100),
    )
    actual = (*(value(found, n) for n in names), found.amount)
    assert actual == expected


def test_seat_decrease():
    accounts, lines = seat_rows([10, 10, 10, 10], {0: 8})
    found = cell(simple_split(accounts=accounts, lines=lines), item="seats.decrease", period=MAR)
    names = ("population", "incidence", "quantity", "price", "selection")
    assert (*(value(found, n) for n in names), found.amount) == (4, pytest.approx(0.25), 2, 10, 1, pytest.approx(-20))


def test_associated_taker_without_lines_in_its_cell():
    """An account's increase on its core line counts it in the addon cell too, where the chain ends at ℓ̄ 0."""
    machine = declared(saas_machine(currency=None), seats={"increase": {"unit": "account"}})
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(2)]
    lines = [saas_line(account=f"a{i}", on=JAN, seats=2) for i in range(2)]
    lines += [saas_line(account="a0", line="l2", on=JAN, seats=2, product="addon")]
    lines += [saas_line(account="a0", on=MAR_10, seats=3)]
    result = saas_split(accounts=accounts, lines=lines, machine=machine, by=["product"])
    addon = cell(result, item="seats.increase", period=MAR, group=("addon",))
    quantity = value(addon, "quantity", term="seats")
    assert (addon.takers, value(addon, "lines"), quantity, addon.amount) == (1, 0, None, 0)


def lever_split(*, lines: list[Row], prices: list[Row], accounts: int = 2) -> Split:
    machine = lever_machine(dated=False)
    rows = [lever_account(account=f"a{i}", on=JAN) for i in range(accounts)]
    return split(
        facts=build(machine=machine, store=lever_store(accounts=rows, lines=lines, prices=prices, dated=False)).facts
    )


def test_price_after_the_choice():
    lines = [lever_line(account=f"a{i}", on=JAN, seats=5) for i in range(2)]
    lines.append(lever_line(account="a0", on=MAR_10, seats=8, tier="pro"))
    prices = [list_price(price=10, valid_from=None), list_price(price=20, tier="pro", valid_from=None)]
    found = cell(lever_split(lines=lines, prices=prices), item="seats.increase", period=MAR)
    assert (value(found, "price"), value(found, "selection"), found.amount) == (10, pytest.approx(2), pytest.approx(60))


# Choice then quantity shape


def entries(*lines: Row, accounts: tuple[str, ...] = ("a1",), machine: metric_trees.StateMachine | None = None) -> Cell:
    """The March purchase cell of accounts that enter `active` on Mar 10 with these lines."""
    rows = [saas_account(account=a, on=JAN, state="lead") for a in accounts]
    rows += [saas_account(account=a, on=MAR_10, state="active") for a in accounts]
    return cell(saas_split(accounts=rows, lines=list(lines), machine=machine), item="purchase", period=MAR)


def booked(line: Row, amount: float) -> Row:
    return line | {"booked_value": amount}


def test_new_business():
    found = entries(
        saas_line(account="a1", on=MAR_10, seats=5),
        saas_line(account="a2", on=MAR_10, seats=3),
        saas_line(account="a2", line="l2", on=MAR_10, seats=2, product="addon"),
        accounts=("a1", "a2"),
    )
    core = [value(found, n, option="core|basic") for n in ("share", "base")]
    core += [value(found, n, option="core|basic", term="seats") for n in ("quantity", "price")]
    addon = [value(found, n, option="addon|basic") for n in ("share", "base")]
    addon += [value(found, n, option="addon|basic", term="seats") for n in ("quantity", "price")]
    assert (value(found, "arrivals"), value(found, "lines"), found.amount) == (
        2,
        pytest.approx(1.5),
        pytest.approx(140),
    )
    assert (core, addon) == ([pytest.approx(2 / 3), 20, 4, 10], [pytest.approx(1 / 3), 10, 2, 5])


def test_unordered_choice_type():
    found = entries(saas_line(on=MAR_10, seats=5))
    share = factor(found, "share", option="core|basic")
    assert share is not None
    assert share.type is FactorType.CHOICE


def test_entry_with_no_line():
    found = entries()
    assert (found.takers, value(found, "lines"), factor(found, "share"), found.amount) == (1, 0, None, 0)


def test_booked_entry_value():
    found = entries(booked(saas_line(on=MAR_10, seats=5), 77))
    shares = (value(found, "base", option="core|basic"), value(found, "price", option="core|basic", term="seats"))
    assert (*shares, found.amount) == (pytest.approx(22), pytest.approx(11), pytest.approx(77))


def test_two_quantity_terms():
    terms = [Term(name=t, role=Role.ENDOGENOUS) for t in ("seats", "storage")]
    terms += [Term(name=t, role=Role.CONTROLLED) for t in ("base", "seat_price", "storage_price")]
    value_expression = "base + seats * seat_price + storage * storage_price"
    line: Row = {"account": "a1", "line": "main", "date": JAN, "seq": 0, "stopped": False}
    line.update({"base": 10, "seats": 2, "seat_price": 5, "storage": 4, "storage_price": 1})
    accounts = [acct(on=JAN, state="lead"), acct(on=MAR_10, state="active")]
    result = simple_split(accounts=accounts, lines=[line], value_terms=terms, value=value_expression)
    found = cell(result, item="purchase", period=MAR)
    seats = (value(found, "quantity", term="seats"), value(found, "price", term="seats"))
    storage = (value(found, "quantity", term="storage"), value(found, "price", term="storage"))
    assert (value(found, "base"), seats, storage, found.amount) == (10, (2, 5), (4, 1), pytest.approx(24))


# Choice by origin shape

ENTERPRISE = {"base_fee": "90", "seat_price": "20"}  # 90 more than basic at 2 seats


def tier_cell(
    *, moves: dict[str, str], basic: int, pro: int = 0, machine: metric_trees.StateMachine | None = None
) -> Cell:
    """Two-seat lines, one per account, on `basic` and `pro` from January; `moves` maps account → tier in March."""
    tiers = ["basic"] * basic + ["pro"] * pro
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(len(tiers))]
    lines = [saas_line(account=f"a{i}", on=JAN, seats=2, tier=t) for i, t in enumerate(tiers)]
    lines += [saas_line(account=a, on=MAR_10, seats=2, tier=t) for a, t in moves.items()]
    prices = [*read_csv("price.csv"), {"product": "core", "tier": "enterprise", "price_version": "v1"} | ENTERPRISE]
    facts = saas_facts(accounts=accounts, lines=lines, tables={"price": prices}, machine=machine).facts
    return cell(split(facts=facts), item="tier", period=MAR)


def test_tier_change():
    found = tier_cell(moves={"a0": "pro"}, basic=3, pro=2)
    basic = [value(found, n, origin="basic") for n in ("population", "incidence")]
    basic += [value(found, n, origin="basic", option="pro") for n in ("share", "gap")]
    pro = [value(found, n, origin="pro") for n in ("population", "incidence")]
    assert (basic, pro, found.amount) == ([3, pytest.approx(1 / 3), 1, pytest.approx(30)], [2, 0], pytest.approx(30))


def test_two_destinations():
    found = tier_cell(moves={"a0": "pro", "a1": "enterprise"}, basic=4)
    pro = [value(found, n, origin="basic", option="pro") for n in ("share", "gap")]
    enterprise = [value(found, n, origin="basic", option="enterprise") for n in ("share", "gap")]
    assert (value(found, "incidence", origin="basic"), pro, enterprise) == (
        pytest.approx(0.5),
        [pytest.approx(0.5), pytest.approx(30)],
        [pytest.approx(0.5), pytest.approx(90)],
    )


def test_options_holding_the_separator_stay_apart():
    prices = [*read_csv("price.csv")]
    prices += [{"product": p, "tier": t, "price_version": "v1"} | ENTERPRISE for p, t in (("a|b", "c"), ("a", "b|c"))]
    accounts = [saas_account(account=a, on=JAN, state="lead") for a in ("a1", "a2")]
    accounts += [saas_account(account=a, on=MAR_10, state="active") for a in ("a1", "a2")]
    lines = [
        saas_line(account="a1", on=MAR_10, seats=2, product="a|b", tier="c"),
        saas_line(account="a2", on=MAR_10, seats=2, product="a", tier="b|c"),
    ]
    facts = saas_facts(accounts=accounts, lines=lines, tables={"price": prices}).facts
    found = cell(split(facts=facts), item="purchase", period=MAR)
    assert sorted(str(f.option) for f in found.factors if f.name == "share") == ["a\\|b|c", "a|b\\|c"]


def test_undeclared_option_refused():
    machine = declared(saas_machine(currency=None), tier={"options": ["basic", "pro"]})
    with pytest.raises(ValueError, match=mentions("tier", "enterprise")):
        _ = tier_cell(moves={"a0": "enterprise"}, basic=2, machine=machine)


def test_ordered_choice_type():
    machine = declared(saas_machine(currency=None), tier={"options": ["basic", "pro"]})
    share = factor(tier_cell(moves={"a0": "pro"}, basic=2, machine=machine), "share", origin="basic", option="pro")
    assert share is not None
    assert share.type is FactorType.ORDERED_CHOICE


# Gap and incidence-only shapes


def test_migration():
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(10)]
    lines = [saas_line(account=f"a{i}", on=JAN, seats=3) for i in range(10)]
    lines += [stop(account="a0", line="l1", on=MAR_10), saas_line(account="a0", line="l2", on=MAR_10, seats=6)]
    found = cell(saas_split(accounts=accounts, lines=lines), item="migration", period=MAR)
    names = ("population", "incidence", "gap")
    assert (*(value(found, n) for n in names), found.amount) == (
        10,
        pytest.approx(0.1),
        pytest.approx(30),
        pytest.approx(30),
    )


def test_trial_expiry():
    machine = simple_machine()
    states = [*machine.states, State(name="expired")]
    transitions = [*machine.transitions, Transition(name="expiry", source="trial", target="expired")]
    accounts = [acct(account=f"t{i}", on=JAN, state="trial") for i in range(4)]
    accounts.append(acct(account="t0", on=MAR_10, state="expired"))
    lines = [simple_line(account=f"t{i}", on=JAN) for i in range(4)]
    result = simple_split(accounts=accounts, lines=lines, states=states, transitions=transitions)
    found = cell(result, item="expiry", period=MAR)
    names = sorted(f.name for f in found.factors)
    assert (names, value(found, "population"), value(found, "incidence"), found.amount) == (
        ["incidence", "population"],
        4,
        pytest.approx(0.25),
        0,
    )


# Exact closure


def test_no_takers():
    accounts, lines = seat_rows([10, 10], {})
    accounts.append(acct(account="late", on=MAR_10, state="active"))
    lines.append(simple_line(account="late", on=MAR_10))
    found = cell(simple_split(accounts=accounts, lines=lines), item="seats.increase", period=MAR)
    names = ("population", "incidence", "price", "quantity", "selection")
    assert (*(value(found, n) for n in names), found.amount) == (2, 0, 10, None, None, 0)


def test_zero_population_average():
    lines = [lever_line(account=f"a{i}", on=JAN, seats=5) for i in range(2)]
    lines.append(lever_line(account="a0", on=MAR_10, seats=8, tier="pro"))
    prices = [list_price(price=0, valid_from=None), list_price(price=20, tier="pro", valid_from=None)]
    found = cell(lever_split(lines=lines, prices=prices), item="seats.increase", period=MAR)
    price = factor(found, "price")
    assert price is not None
    assert (sorted(f.name for f in found.factors), price.type, price.value, found.amount) == (
        ["incidence", "population", "price", "quantity"],
        FactorType.PRICE,
        pytest.approx(20),
        pytest.approx(60),
    )


def test_every_cell_closes(fixture_split: Split):
    assert [(c.item, c.period) for c in fixture_split.cells if c.sign * c.expression != pytest.approx(c.amount)] == []


def test_split_closes_to_the_ledger(fixture_split: Split):
    ledger = saas_translated(period_steps=True)
    totals: dict[date, float] = defaultdict(float)
    for e in ledger.period_entries:
        totals[e.period] += e.amount
    split_totals: dict[date, float] = defaultdict(float)
    for c in fixture_split.cells:
        split_totals[c.period] += c.amount
    for p in fixture_split.passed_through:
        split_totals[p.period] += p.amount
    assert {p: pytest.approx(t) for p, t in totals.items()} == dict(split_totals)


def test_path_within_the_period():
    machine = valued_run_machine()
    accounts = [acct(on=on, state=s) for on, s in ((JAN, "lead"), (MAR_5, "monthly"), (MAR_20, "annual"))]
    lines = [simple_line(on=JAN, base=0, seats=20)]
    result = simple_split(accounts=accounts, lines=lines, states=machine.states, transitions=machine.transitions)
    purchase, to_annual = (cell(result, item=i, period=MAR) for i in ("purchase", "to_annual"))
    assert (value(purchase, "arrivals"), purchase.amount) == (1, pytest.approx(200))
    assert (to_annual.population, to_annual.takers, value(to_annual, "gap"), to_annual.amount) == (1, 1, 0, 0)
    assert [(c.item, c.period) for c in result.cells if c.sign * c.expression != pytest.approx(c.amount)] == []


@pytest.mark.parametrize("cause", ["fx_changes", "discount"])
def test_passed_through_amounts(fixture_split: Split, cause: str):
    ledger = saas_translated(period_steps=True)
    expected: dict[date, float] = defaultdict(float)
    for e in ledger.period_entries:
        if e.cause == cause:
            expected[e.period] += e.amount
    passed = {p.period: p.amount for p in fixture_split.passed_through if p.cause == cause}
    assert {p: pytest.approx(a) for p, a in expected.items() if a} == {p: a for p, a in passed.items() if a}


def churn_factors(amount: float) -> dict[str, object]:
    factors = [
        Factor(name="population", type=FactorType.POPULATION, value=4),
        Factor(name="incidence", type=FactorType.INCIDENCE, value=0.25),
        Factor(name="value", type=FactorType.KNOWN_VALUE, value=150),
        Factor(name="selection", type=FactorType.SELECTION, value=2 / 3),
    ]
    fields: dict[str, object] = {"item": "cancel", "period": MAR, "group": ("emea",), "eligible": True}
    return fields | {
        "sign": -1,
        "shape": Shape.KNOWN_VALUE,
        "population": 4,
        "takers": 1,
        "amount": amount,
        "factors": factors,
    }


def test_cell_closes():
    assert Cell.model_validate(churn_factors(-100)).expression == pytest.approx(100)


def test_cell_that_does_not_close_refused():
    data = churn_factors(-50)
    with pytest.raises(ValueError, match=mentions("cancel", MAR, "emea", "eligible")):
        _ = Cell.model_validate(data)


# Factor types and roles


def test_roles_of_a_churn_cell():
    accounts, lines = churn_rows()
    found = cell(simple_split(accounts=accounts, lines=lines), item="cancel", period=MAR)
    typed = [(f.name, f.type, f.role) for f in found.factors]
    assert sorted(typed) == [
        ("incidence", FactorType.INCIDENCE, Role.ENDOGENOUS),
        ("population", FactorType.POPULATION, None),
        ("selection", FactorType.SELECTION, Role.ENDOGENOUS),
        ("value", FactorType.KNOWN_VALUE, None),
    ]


@pytest.mark.parametrize(
    ("kind", "role"),
    [
        (FactorType.POPULATION, None),
        (FactorType.ARRIVALS, Role.ENDOGENOUS),
        (FactorType.INCIDENCE, Role.ENDOGENOUS),
        (FactorType.SELECTION, Role.ENDOGENOUS),
        (FactorType.QUANTITY, Role.ENDOGENOUS),
        (FactorType.CHOICE, Role.ENDOGENOUS),
        (FactorType.ORDERED_CHOICE, Role.ENDOGENOUS),
        (FactorType.KNOWN_VALUE, None),
        (FactorType.PRICE, Role.CONTROLLED),
        (FactorType.AMOUNT, None),
    ],
)
def test_factor_role(kind: FactorType, role: Role | None):
    assert Factor(name="f", type=kind, value=1).role is role


# Grouping and association


def test_by_region():
    accounts, lines = churn_rows(regions=("emea", "emea", "emea", "americas"))
    result = simple_split(accounts=accounts, lines=lines, by=["region"])
    emea, americas = (cell(result, item="cancel", period=MAR, group=(r,)) for r in ("emea", "americas"))
    whole = cell(simple_split(accounts=accounts, lines=lines), item="cancel", period=MAR)
    assert ((emea.population, emea.takers, emea.amount), (americas.population, americas.takers)) == (
        (3, 1, -100),
        (1, 0),
    )
    assert emea.population is not None
    assert americas.population is not None
    assert (emea.population + americas.population, emea.amount + americas.amount) == (whole.population, whole.amount)
    assert result.adds_up("cancel")


def test_associated_counts_partitioned_amounts():
    accounts = [saas_account(account=f"a{i}", on=JAN, state="active") for i in range(4)]
    accounts.append(saas_account(account="a3", on=MAR_10, state="churned"))
    lines = [saas_line(account=f"a{i}", on=JAN, seats=8) for i in range(3)]
    lines += [
        saas_line(account="a3", on=JAN, seats=4),
        saas_line(account="a3", line="l2", on=JAN, seats=6, product="addon"),
    ]
    result = saas_split(accounts=accounts, lines=lines, by=["product"])
    core, addon = (cell(result, item="cancel", period=MAR, group=(p,)) for p in ("core", "addon"))
    described = [(c.population, c.takers, value(c, "value"), value(c, "selection"), c.amount) for c in (core, addon)]
    assert described == [
        (4, 1, pytest.approx(90), pytest.approx(2 / 3), pytest.approx(-60)),
        (1, 1, pytest.approx(40), pytest.approx(1), pytest.approx(-40)),
    ]


def test_associated_amounts():
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(on=JAN), saas_line(line="l2", on=JAN, product="addon")]
    lines.append(saas_line(line="l3", on=MAR_10, seats=4, product="addon"))
    result = saas_split(accounts=accounts, lines=lines, by=["product"])
    found = [cell(result, item="line_added", period=MAR, group=(p,)) for p in ("core", "addon")]
    assert [(c.takers, c.amount, c.sign * c.expression) for c in found] == [(1, 30, pytest.approx(30))] * 2
    assert not result.adds_up("line_added")


def test_account_without_lines():
    accounts = [saas_account(account=a, on=JAN, state="active") for a in ("a1", "a2")]
    accounts += [saas_account(account=a, on=FEB, state="churned") for a in ("a1", "a2")]
    accounts.append(saas_account(account="a1", on=MAR_10, state="active"))
    lines = [saas_line(account=a, on=JAN) for a in ("a1", "a2")] + [
        stop(account=a, line="l1", on=FEB) for a in ("a1", "a2")
    ]
    lines.append(saas_line(account="a1", line="l2", on=MAR_10, seats=1))
    result = saas_split(accounts=accounts, lines=lines, by=["product"])
    found = cells(result, item="win_back", period=MAR)
    assert [(c.group, c.population, c.takers, c.amount) for c in found] == [(("(none)",), 2, 1, pytest.approx(30))]


def test_unknown_grouping_attribute_refused():
    accounts, lines = churn_rows()
    with pytest.raises(ValueError, match="plan"):
        _ = simple_split(accounts=accounts, lines=lines, by=["plan"])


# Grouping by a field of the facts


def test_by_a_grouping_field():
    accounts, lines = churn_rows()
    result = simple_split(accounts=accounts, lines=lines, by=["size"], fields=[size_field()])
    large, small = (cell(result, item="cancel", period=MAR, group=(g,)) for g in ("large", "small"))
    whole = cell(simple_split(accounts=accounts, lines=lines), item="cancel", period=MAR)
    assert [(c.population, c.takers, c.amount) for c in (large, small)] == [(3, 1, -100), (1, 0, 0)]
    assert large.population is not None
    assert small.population is not None
    assert (large.population + small.population, large.amount + small.amount) == (whole.population, whole.amount)
    assert (result.by, result.adds_up("cancel")) == (["size"], True)


def test_attribute_and_field_together():
    accounts, lines = churn_rows(regions=("emea", "emea", "emea", "americas"))
    result = simple_split(accounts=accounts, lines=lines, by=["region", "size"], fields=[size_field()])
    found = {c.group: (c.population, c.takers, c.amount) for c in cells(result, item="cancel", period=MAR)}
    assert found == {("emea", "large"): (2, 1, -100), ("emea", "small"): (1, 0, 0), ("americas", "large"): (1, 0, 0)}
    assert all(closes(c) for c in result.cells)
    assert result.adds_up("cancel")


def test_line_unit_item_by_a_grouping_field():
    """An account worth 150 over two lines, one of which adds a seat."""
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(line="l1", on=JAN, seats=4), saas_line(line="l2", on=JAN, seats=7)]
    lines.append(saas_line(line="l1", on=MAR_10, seats=5))
    result = saas_split(accounts=accounts, lines=lines, by=["size"], fields=[size_field()])
    found = cells(result, item="seats.increase", period=MAR)
    assert [(c.group, c.population, c.takers, c.amount) for c in found] == [(("large",), 2, 1, pytest.approx(10))]
    assert result.adds_up("seats.increase")


def test_account_unit_line_item_by_a_grouping_field_adds_up():
    accounts = [saas_account(on=JAN, state="active")]
    lines = [saas_line(line="l1", on=JAN, seats=8), saas_line(line="l2", on=MAR_10, seats=4)]
    result = saas_split(accounts=accounts, lines=lines, by=["size"], fields=[size_field()])
    found = cells(result, item="line_added", period=MAR)
    assert [(c.group, c.population, c.takers, c.amount) for c in found] == [(("large",), 1, 1, pytest.approx(60))]
    assert result.adds_up("line_added")


def test_arrival_by_a_grouping_field():
    account, line = valued("p", value=300, on=MAR_10)
    result = simple_split(accounts=[account], lines=[line], by=["size"], fields=[size_field()])
    found = cells(result, item="purchase", period=MAR)
    assert [(c.group, value(c, "arrivals"), c.amount) for c in found] == [(("small",), 1, pytest.approx(300))]


def test_cohort_item_by_a_grouping_field():
    """Trial accounts are worth 0 at period start, `t0` 200 once converted."""
    result = anchored_split(trial_rows(), by=("size",), fields=(size_field(),))
    found = {c.group: (cohort(c, JAN), c.takers) for c in cells(result, item="late_conversion", period=APR)}
    assert found == {("small",): ((2, pytest.approx(0.5)), 1), ("large",): ((1, 0), 0)}


def test_undeclared_grouping_field_refused():
    accounts, lines = churn_rows()
    facts = simple_facts(accounts=accounts, lines=lines, fields=[size_field()]).facts
    with pytest.raises(ValueError, match="band"):
        _ = split(facts=facts, by=["band"])


def test_grouping_field_of_other_facts_refused():
    accounts, lines = churn_rows()
    with pytest.raises(ValueError, match="size"):
        _ = simple_split(accounts=accounts, lines=lines, by=["size"])


# Currency of a split


def test_untranslated_and_ungrouped_refused(untranslated_facts: metric_trees.Facts):
    with pytest.raises(ValueError, match=mentions("translate", "currency")):
        _ = split(facts=untranslated_facts)


def test_untranslated_by_currency(untranslated_facts: metric_trees.Facts):
    result = split(facts=untranslated_facts, by=["currency"])
    groups = {c.group for c in result.cells}
    open_cells = [(c.item, c.period) for c in result.cells if c.sign * c.expression != pytest.approx(c.amount)]
    assert (groups, open_cells) == ({("EUR",), ("USD",)}, [])


def test_translated_churn_population_value(fixture_split: Split):
    ledger = saas_translated(period_steps=True)
    found = cell(fixture_split, item="cancel", period=MAY)
    population = [p.entity_id for p in ledger.account_periods if p.period == MAY and p.opening_state == "active"]
    opening = sum(r.opening for r in ledger.roll_forwards if r.period == MAY and r.entity_id in population)
    n, v = value(found, "population"), value(found, "value")
    assert n is not None
    assert v is not None
    assert n * v == pytest.approx(opening)


def test_split_records_its_grouping():
    accounts, lines = churn_rows()
    assert simple_split(accounts=accounts, lines=lines, by=["region"]).by == ["region"]
