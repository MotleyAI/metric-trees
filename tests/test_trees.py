from collections.abc import Callable
from datetime import date
from math import prod
from pathlib import Path

import pytest
from builders import (
    APR,
    FEB,
    JAN,
    JUN,
    MAR,
    MAY,
    STEP,
    Row,
    acct,
    anchored_machine,
    group,
    grouped,
    grouped_saas_ledger,
    mentions,
    path_translated,
    saas_account,
    saas_grouping,
    saas_ledger,
    saas_line,
    saas_machine,
    saas_translated,
    simple_ledger,
    simple_line,
    simple_machine,
    small_saas_store,
    stop,
    unanchored_rows,
)
from splits import Built, declared, saas_facts, simple_facts
from stores import SAAS_STORE, read_csv, size_field

from metric_trees import (
    Actual,
    Actuals,
    Decomposition,
    Facts,
    GeneratedTree,
    Grain,
    Ledger,
    Metric,
    MovementRule,
    Operator,
    Partition,
    Role,
    compute_ledger,
    drivers_tree,
    group_causes,
    movements_tree,
    split,
    write_facts,
)
from metric_trees.source import read_steps

LEDGER = saas_ledger()
MOVEMENTS = ["new", "expansion", "contraction", "churn", "reactivation"]


def by_name(generated: GeneratedTree) -> dict[str, Metric]:
    return {m.name: m for m in generated.tree.metrics}


def operands(generated: GeneratedTree, name: str) -> list[str]:
    (decomposition,) = by_name(generated)[name].decompositions
    assert decomposition.operator is Operator.SUM
    return decomposition.operands


def grouped_translated() -> Ledger:
    """The fixture's translated ledger under the example's grouping."""
    return group_causes(ledger=saas_translated(), grouping=saas_grouping())


def stored_ledger(*, accounts: list[Row], lines: list[Row]) -> tuple[Path, Ledger]:
    """The rows' store and the ledger read from it."""
    store = small_saas_store(accounts=accounts, lines=lines)
    return store, compute_ledger(read_steps(storage=store, machine=saas_machine()))


def value(generated: GeneratedTree, *, metric: str, period: date, segment: str | None = None) -> float:
    """An actual inside the data range, which is never None."""
    actual = generated.actuals.get(metric=metric, period=period, segment=segment)
    assert actual is not None
    return actual


def assert_children_sum(generated: GeneratedTree):
    segments = {a.segment for a in generated.actuals.values}
    for metric in generated.tree.metrics:
        for d in metric.decompositions:
            for period in generated.actuals.periods:
                for segment in segments:
                    parent = value(generated, metric=metric.name, period=period, segment=segment)
                    children = [value(generated, metric=o, period=period, segment=segment) for o in d.operands]
                    assert parent == pytest.approx(sum(children))


def assert_segments_sum(generated: GeneratedTree):
    segments = {a.segment for a in generated.actuals.values} - {None}
    assert segments
    for metric in generated.tree.metrics:
        for period in generated.actuals.periods:
            whole = value(generated, metric=metric.name, period=period)
            parts = [value(generated, metric=metric.name, period=period, segment=s) for s in segments]
            assert whole == pytest.approx(sum(parts))


def test_movements_tree_shape():
    generated = movements_tree(ledger=LEDGER)
    assert operands(generated, "net_change") == MOVEMENTS
    assert {m.name for m in generated.tree.metrics} == {"net_change", *MOVEMENTS}
    assert all(not by_name(generated)[m].decompositions for m in MOVEMENTS)


def test_movements_actuals():
    actuals = movements_tree(ledger=LEDGER).actuals
    june = {m: actuals.get(metric=m, period=JUN) for m in ["net_change", *MOVEMENTS]}
    assert june == {"net_change": 137, "new": 0, "expansion": 0, "contraction": -36, "churn": 0, "reactivation": 173}
    april = {m: actuals.get(metric=m, period=APR) for m in MOVEMENTS}
    assert april == pytest.approx({"new": 0, "expansion": 54, "contraction": -2.5, "churn": -145, "reactivation": 0})


def test_movements_actuals_follow_the_rule():
    actuals = movements_tree(ledger=LEDGER, rule=MovementRule.EVENT).actuals
    assert actuals.get(metric="churn", period=MAY) == -108
    assert actuals.get(metric="reactivation", period=MAY) == 80


def test_drivers_tree_shape():
    generated = drivers_tree(ledger=saas_translated())
    assert operands(generated, "net_change") == ["exogenous", "controlled", "endogenous", "unspecified"]
    assert operands(generated, "controlled") == ["discount", "custom_seat_price", "price_version"]
    assert operands(generated, "endogenous") == [
        "trial_start",
        "conversion",
        "purchase",
        "cancel",
        "win_back",
        "suspend",
        "unsuspend",
        "trial_expiry",
        "late_conversion",
        "line_added",
        "line_stopped",
        "migration",
        "seats",
        "product",
        "tier",
    ]
    assert operands(generated, "unspecified") == ["residual"]
    metrics = by_name(generated)
    assert metrics["seats"].role is Role.ENDOGENOUS
    assert metrics["price_version"].role is Role.CONTROLLED
    assert metrics["fx_changes"].role is Role.EXOGENOUS
    assert metrics["residual"].role is Role.UNSPECIFIED


def test_one_cause_role():
    assert operands(drivers_tree(ledger=saas_translated()), "exogenous") == ["fx_changes"]


def test_no_exogenous_cause_in_a_local_ledger():
    generated = drivers_tree(ledger=LEDGER)
    assert operands(generated, "net_change") == ["controlled", "endogenous", "unspecified"]
    assert "exogenous" not in by_name(generated)
    assert operands(generated, "unspecified") == ["residual"]


def test_role_without_causes_left_out():
    machine = simple_machine()
    terms = [t.model_copy(update={"role": Role.CONTROLLED}) if t.name == "rate" else t for t in machine.value_terms]
    ledger = simple_ledger(accounts=[acct(on=JAN, state="active")], lines=[simple_line(on=JAN)], value_terms=terms)
    generated = drivers_tree(ledger=ledger)
    assert operands(generated, "net_change") == ["controlled", "endogenous", "unspecified"]
    assert operands(generated, "controlled") == ["base", "seat_price", "rate"]


def test_drivers_actuals():
    actuals = drivers_tree(ledger=saas_translated()).actuals
    assert actuals.get(metric="unsuspend", period=JUN) == 145
    assert actuals.get(metric="endogenous", period=JUN) == 137
    assert actuals.get(metric="fx_changes", period=MAR) == 20
    assert actuals.get(metric="exogenous", period=MAY) == -26
    assert actuals.get(metric="residual", period=FEB) == 7


@pytest.mark.parametrize("rule", list(MovementRule))
def test_movements_children_sum_to_parent(rule: MovementRule):
    assert_children_sum(movements_tree(ledger=LEDGER, rule=rule))


def test_drivers_children_sum_to_parent():
    assert_children_sum(drivers_tree(ledger=LEDGER))


def test_net_change_agrees_between_trees():
    movements = movements_tree(ledger=LEDGER).actuals
    drivers = drivers_tree(ledger=LEDGER).actuals
    for period in LEDGER.periods:
        assert movements.get(metric="net_change", period=period) == pytest.approx(
            drivers.get(metric="net_change", period=period)
        )


def test_cause_absent_in_a_period():
    assert drivers_tree(ledger=LEDGER).actuals.get(metric="seats", period=MAY) == 0


def test_no_actuals_outside_the_data_range():
    actuals = drivers_tree(ledger=LEDGER).actuals
    assert actuals.periods == [JAN, FEB, MAR, APR, MAY, JUN]
    assert actuals.get(metric="seats", period=date(2025, 12, 1)) is None
    assert actuals.get(metric="net_change", period=date(2026, 7, 1)) is None


def test_cut_adds_a_partition_to_every_node():
    generated = movements_tree(ledger=LEDGER, cut="region", storage=SAAS_STORE)
    assert all(m.partitions == [Partition(dimension="region")] for m in generated.tree.metrics)


def test_null_attribute():
    actuals = movements_tree(ledger=saas_translated(), cut="region", storage=SAAS_STORE).actuals
    assert actuals.get(metric="contraction", period=MAR, segment="(none)") == -10
    assert actuals.get(metric="contraction", period=MAR, segment="emea") == 0
    assert actuals.get(metric="expansion", period=MAR, segment="americas") == 50


def test_tier_changes_mid_period():
    actuals = drivers_tree(ledger=LEDGER, cut="tier", storage=SAAS_STORE).actuals
    assert actuals.get(metric="tier", period=FEB, segment="basic") == 60
    assert actuals.get(metric="tier", period=FEB, segment="pro") == 0
    assert actuals.get(metric="seats", period=FEB, segment="basic") == 50


def test_line_starting_in_period_uses_first_value():
    actuals = drivers_tree(ledger=LEDGER, cut="tier", storage=SAAS_STORE).actuals
    assert actuals.get(metric="migration", period=MAR, segment="basic") == -70
    assert actuals.get(metric="migration", period=MAR, segment="pro") == 60


def test_line_starting_and_stopping_in_period():
    lines = [
        saas_line(line="l1", on=JAN),
        saas_line(line="l2", on=date(2026, 1, 5), tier="pro"),
        stop(line="l2", on=date(2026, 1, 20)),
    ]
    store, ledger = stored_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    actuals = drivers_tree(ledger=ledger, cut="tier", storage=store).actuals
    assert actuals.get(metric="line_added", period=JAN, segment="pro") == 55
    assert actuals.get(metric="line_stopped", period=JAN, segment="pro") == -55
    assert actuals.get(metric="purchase", period=JAN, segment="basic") == 30


@pytest.mark.parametrize("cut", ["region", "tier"])
def test_segments_sum(cut: str):
    assert_segments_sum(drivers_tree(ledger=LEDGER, cut=cut, storage=SAAS_STORE))
    for rule in MovementRule:
        assert_segments_sum(movements_tree(ledger=LEDGER, rule=rule, cut=cut, storage=SAAS_STORE))


@pytest.mark.parametrize("cut", ["region", "tier"])
def test_cut_children_sum_to_parent(cut: str):
    assert_children_sum(drivers_tree(ledger=LEDGER, cut=cut, storage=SAAS_STORE))
    assert_children_sum(movements_tree(ledger=LEDGER, cut=cut, storage=SAAS_STORE))


def test_unknown_cut_refused():
    with pytest.raises(ValueError, match="colour"):
        _ = drivers_tree(ledger=LEDGER, cut="colour", storage=SAAS_STORE)


def test_cut_without_a_store_refused():
    with pytest.raises(ValueError, match="store"):
        _ = drivers_tree(ledger=LEDGER, cut="region")
    with pytest.raises(ValueError, match="store"):
        _ = movements_tree(ledger=LEDGER, cut="region")


def test_cut_through_the_store_matches_the_fixture():
    actuals = drivers_tree(ledger=LEDGER, cut="region", storage=SAAS_STORE).actuals
    assert actuals.get(metric="unsuspend", period=JUN, segment="americas") == 145
    assert actuals.get(metric="win_back", period=JUN, segment="emea") == 28
    assert actuals.get(metric="suspend", period=MAY, segment="(none)") == -80
    assert actuals.get(metric="seats", period=MAR, segment="americas") == 30


def test_cut_as_of_the_ledgers_date():
    lines = [
        saas_line(on=JAN),
        saas_line(on=FEB, tier="pro") | {"recorded_at": APR},
        saas_line(on=date(2026, 3, 10), seats=3),
    ]
    store = small_saas_store(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    ledger = compute_ledger(read_steps(storage=store, machine=saas_machine(), as_of=date(2026, 3, 15)))
    actuals = drivers_tree(ledger=ledger, cut="tier", storage=store).actuals
    assert actuals.get(metric="seats", period=MAR, segment="basic") == 20
    assert actuals.get(metric="seats", period=MAR, segment="pro") == 0


def test_cut_of_a_translated_ledger():
    generated = drivers_tree(ledger=saas_translated(), cut="region", storage=SAAS_STORE)
    assert value(generated, metric="fx_changes", period=MAR, segment="americas") == 20
    assert value(generated, metric="fx_changes", period=MAY, segment="americas") == -26
    assert value(generated, metric="fx_changes", period=MAR, segment="emea") == 0
    assert_segments_sum(generated)


GROUP_MEMBERS = ["discount", "custom_seat_price", "price_version", "cancel", "suspend", "win_back", "unsuspend"]


def test_grouped_drivers_tree_shape():
    generated = drivers_tree(ledger=grouped_translated())
    assert operands(generated, "net_change") == ["exogenous", "controlled", "endogenous", "unspecified"]
    assert operands(generated, "controlled") == ["pricing"]
    assert operands(generated, "endogenous") == [
        "trial_start",
        "conversion",
        "purchase",
        "lost",
        "regained",
        "trial_expiry",
        "late_conversion",
        "line_added",
        "line_stopped",
        "migration",
        "seats",
        "product",
        "tier",
    ]
    metrics = by_name(generated)
    assert not set(GROUP_MEMBERS) & set(metrics)
    for name, role in [("pricing", Role.CONTROLLED), ("lost", Role.ENDOGENOUS), ("regained", Role.ENDOGENOUS)]:
        assert (metrics[name].role, metrics[name].decompositions) == (role, [])


def test_group_with_a_declared_role_sits_under_it():
    ledger = grouped(LEDGER, group("contract", "seats", "discount", role=Role.CONTROLLED))
    generated = drivers_tree(ledger=ledger)
    assert operands(generated, "controlled") == ["contract", "custom_seat_price", "price_version"]
    assert "contract" not in operands(generated, "endogenous")
    metrics = by_name(generated)
    assert metrics["contract"].decompositions == []
    assert not {"seats", "discount"} & set(metrics)


def test_grouped_drivers_actuals():
    generated = drivers_tree(ledger=grouped_saas_ledger())
    actuals = generated.actuals
    assert actuals.get(metric="regained", period=JUN) == 173
    assert actuals.get(metric="lost", period=MAY) == -108
    assert actuals.get(metric="pricing", period=APR) == 11.5
    assert actuals.get(metric="controlled", period=APR) == 11.5
    assert actuals.get(metric="pricing", period=JUN) == 0
    assert_children_sum(generated)


def test_grouping_keeps_net_change_and_role_totals():
    ungrouped = drivers_tree(ledger=LEDGER).actuals
    regrouped = drivers_tree(ledger=grouped_saas_ledger()).actuals
    for metric in ["net_change", "controlled", "endogenous", "unspecified"]:
        for period in LEDGER.periods:
            assert regrouped.get(metric=metric, period=period) == pytest.approx(
                ungrouped.get(metric=metric, period=period)
            )


def test_movements_tree_of_a_grouped_ledger():
    ungrouped = movements_tree(ledger=LEDGER).actuals
    regrouped = movements_tree(ledger=grouped_saas_ledger()).actuals
    for metric in ["net_change", *MOVEMENTS]:
        for period in LEDGER.periods:
            assert regrouped.get(metric=metric, period=period) == pytest.approx(
                ungrouped.get(metric=metric, period=period)
            )


@pytest.mark.parametrize("cut", ["region", "tier"])
def test_cut_on_a_grouped_ledger(cut: str):
    ledger = grouped_saas_ledger()
    generated = drivers_tree(ledger=ledger, cut=cut, storage=SAAS_STORE)
    assert_segments_sum(generated)
    assert_children_sum(generated)
    for rule in MovementRule:
        assert_segments_sum(movements_tree(ledger=ledger, rule=rule, cut=cut, storage=SAAS_STORE))


def test_cut_segments_of_a_group_node():
    actuals = drivers_tree(ledger=grouped_saas_ledger(), cut="region", storage=SAAS_STORE).actuals
    assert actuals.get(metric="regained", period=JUN, segment="americas") == 145
    assert actuals.get(metric="regained", period=JUN, segment="emea") == 28
    assert actuals.get(metric="lost", period=MAY, segment="(none)") == -80


def test_cut_on_a_grouped_ledger_with_a_dropped_entry():
    lines = [
        saas_line(line="l1", on=JAN),
        saas_line(line="l1", on=STEP, seats=3, tier="pro"),
        saas_line(line="l2", on=JAN, seats=5),
        saas_line(line="l2", on=STEP, seats=2 + 2e-11, tier="pro"),
        saas_line(line="l3", on=JAN),
        saas_line(line="l3", on=STEP, seats=3, tier="pro", discount=0.5),
    ]
    store, ledger = stored_ledger(accounts=[saas_account(on=JAN, state="active")], lines=lines)
    generated = drivers_tree(ledger=grouped(ledger, group("plan", "seats", "tier")), cut="tier", storage=store)
    assert_segments_sum(generated)
    assert_children_sum(generated)
    assert value(generated, metric="plan", period=FEB, segment="basic") == pytest.approx(110)
    assert value(generated, metric="plan", period=FEB) == pytest.approx(110)


def test_trees_of_a_grouped_translated_ledger_with_path_steps():
    ledger = group_causes(ledger=path_translated().translated, grouping=saas_grouping())
    drivers = drivers_tree(ledger=ledger)
    assert_children_sum(drivers)
    for rule in MovementRule:
        movements = movements_tree(ledger=ledger, rule=rule)
        assert_children_sum(movements)
        for period in ledger.periods:
            assert value(movements, metric="net_change", period=period) == pytest.approx(
                value(drivers, metric="net_change", period=period)
            )


# Factors under the drivers tree


@pytest.fixture(scope="module")
def period_facts(tmp_path_factory: pytest.TempPathFactory) -> Facts:
    """The fixture's translated period ledger as facts."""
    target = tmp_path_factory.mktemp("facts")
    return write_facts(ledger=saas_translated(period_steps=True), storage=SAAS_STORE, target=target)


@pytest.fixture(scope="module")
def factor_tree(period_facts: Facts) -> GeneratedTree:
    return drivers_tree(ledger=saas_translated(period_steps=True), split=split(facts=period_facts))


def decomposition(generated: GeneratedTree, name: str) -> Decomposition:
    (found,) = by_name(generated)[name].decompositions
    return found


def actual(generated: GeneratedTree, *, metric: str, period: date, segment: str | None = None) -> float | None:
    return generated.actuals.get(metric=metric, period=period, segment=segment)


def product(values: list[float | None]) -> float | None:
    if any(v is None for v in values):
        return None
    return prod(v for v in values if v is not None)


def test_churn_node(factor_tree: GeneratedTree):
    found = decomposition(factor_tree, "cancel")
    factors = ["cancel/population", "cancel/incidence", "cancel/value", "cancel/selection"]
    multiplied = product([actual(factor_tree, metric=f, period=MAY) for f in factors])
    assert (found.operator, found.negated, found.operands) == (Operator.PRODUCT, True, factors)
    assert multiplied == pytest.approx(-value(factor_tree, metric="cancel", period=MAY))


def test_factor_nodes_carry_their_roles(factor_tree: GeneratedTree):
    roles = [by_name(factor_tree)[f"cancel/{f}"].role for f in ("population", "incidence", "value", "selection")]
    assert roles == [Role.UNSPECIFIED, Role.ENDOGENOUS, Role.UNSPECIFIED, Role.ENDOGENOUS]


def test_term_node(factor_tree: GeneratedTree):
    found = decomposition(factor_tree, "seats")
    directions = [decomposition(factor_tree, d).operator for d in found.operands]
    assert (found.operator, found.operands, directions) == (
        Operator.SUM,
        ["seats.increase", "seats.decrease"],
        [Operator.PRODUCT, Operator.PRODUCT],
    )


def test_choice_node(factor_tree: GeneratedTree):
    found = decomposition(factor_tree, "purchase")
    count, lines, options = found.operands
    assert (found.operator, count, lines, decomposition(factor_tree, options).operator) == (
        Operator.PRODUCT,
        "purchase/arrivals",
        "purchase/lines",
        Operator.SUM,
    )
    for option in decomposition(factor_tree, options).operands:
        share, priced = decomposition(factor_tree, option).operands
        base, seats = decomposition(factor_tree, priced).operands
        assert (share.rsplit("/", 1)[-1], base.rsplit("/", 1)[-1]) == ("share", "base")
        assert [o.rsplit("/", 1)[-1] for o in decomposition(factor_tree, seats).operands] == ["price", "quantity"]


def test_passed_through_causes_are_leaves(factor_tree: GeneratedTree):
    assert [by_name(factor_tree)[c].decompositions for c in ("discount", "fx_changes")] == [[], []]


def test_undefined_factor(factor_tree: GeneratedTree):
    selection = actual(factor_tree, metric="cancel/selection", period=MAR)
    assert (selection, actual(factor_tree, metric="cancel", period=MAR)) == (None, 0)


def test_tree_without_a_split():
    generated = drivers_tree(ledger=saas_translated(period_steps=True))
    assert all(not by_name(generated)[c.name].decompositions for c in saas_translated(period_steps=True).causes)


def test_factors_multiply_to_their_item(factor_tree: GeneratedTree):
    for metric in factor_tree.tree.metrics:
        for d in metric.decompositions:
            for period in factor_tree.actuals.periods:
                parts = [actual(factor_tree, metric=o, period=period) for o in d.operands]
                if d.operator is not Operator.PRODUCT or any(p is None for p in parts):
                    continue
                whole = actual(factor_tree, metric=metric.name, period=period)
                assert whole is not None
                assert (metric.name, period, product(parts)) == (
                    metric.name,
                    period,
                    pytest.approx(-whole if d.negated else whole),
                )


def test_item_keeps_the_ledger_amount(factor_tree: GeneratedTree):
    without = drivers_tree(ledger=saas_translated(period_steps=True))
    items = ["cancel", "purchase", "seats", "tier"]
    assert [actual(factor_tree, metric=i, period=p) for i in items for p in (JAN, MAY)] == [
        pytest.approx(actual(without, metric=i, period=p)) for i in items for p in (JAN, MAY)
    ]


def test_split_of_another_ledger_refused(period_facts: Facts):
    ledger, whole = saas_ledger(period_steps=True), split(facts=period_facts)
    with pytest.raises(ValueError, match="ledger"):
        _ = drivers_tree(ledger=ledger, split=whole)


def test_split_of_a_grouped_ledger_refused(period_facts: Facts):
    ledger = group_causes(ledger=saas_translated(period_steps=True), grouping=saas_grouping())
    whole = split(facts=period_facts)
    with pytest.raises(ValueError, match="group"):
        _ = drivers_tree(ledger=ledger, split=whole)


def test_cut_with_a_matching_split(period_facts: Facts):
    generated = drivers_tree(
        ledger=saas_translated(period_steps=True),
        split=split(facts=period_facts, by=["region"]),
        cut="region",
        storage=SAAS_STORE,
    )
    factors = decomposition(generated, "cancel").operands
    multiplied = product([actual(generated, metric=f, period=MAY, segment="emea") for f in factors])
    assert multiplied == pytest.approx(-value(generated, metric="cancel", period=MAY, segment="emea"))


def test_cut_with_another_split_refused(period_facts: Facts):
    ledger, whole = saas_translated(period_steps=True), split(facts=period_facts)
    with pytest.raises(ValueError, match="region"):
        _ = drivers_tree(ledger=ledger, split=whole, cut="region", storage=SAAS_STORE)


def test_cut_where_cells_do_not_add_up(period_facts: Facts):
    generated = drivers_tree(
        ledger=saas_translated(period_steps=True),
        split=split(facts=period_facts, by=["product"]),
        cut="product",
        storage=SAAS_STORE,
    )
    seats = actual(generated, metric="seats.increase/population", period=MAR, segment="core")
    added = actual(generated, metric="line_added/population", period=APR, segment="addon")
    assert (seats is not None, added, "line_added/population" in by_name(generated)) == (True, None, True)


def test_untranslated_split_refused(tmp_path: Path):
    ledger = saas_ledger(period_steps=True)
    by_currency = split(facts=write_facts(ledger=ledger, storage=SAAS_STORE, target=tmp_path), by=["currency"])
    with pytest.raises(ValueError, match="translated"):
        _ = drivers_tree(ledger=ledger, split=by_currency, cut="currency", storage=SAAS_STORE)


def test_split_of_fewer_periods_refused(period_facts: Facts):
    ledger = saas_translated(period_steps=True)
    longer = ledger.model_copy(update={"periods": [*ledger.periods, date(2027, 1, 1)]})
    whole = split(facts=period_facts)
    with pytest.raises(ValueError, match="another ledger"):
        _ = drivers_tree(ledger=longer, split=whole)


def test_absent_origin_has_population_0(factor_tree: GeneratedTree):
    absent = [p for p in factor_tree.actuals.periods if actual(factor_tree, metric="product/addon", period=p) == 0]
    names = ("product/addon/population", "product/addon/incidence", "product/addon")
    assert [actual(factor_tree, metric=n, period=MAR) for n in names] == [0, None, 0]
    assert MAR in absent


MAR_10 = date(2026, 3, 10)


def one_period_tree() -> GeneratedTree:
    """One account entering `active` in March, the ledger's one period: no trial, so no conversion cohort."""
    accounts = [saas_account(on=date(2026, 3, 5), state="lead"), saas_account(on=MAR_10, state="active")]
    built = saas_facts(accounts=accounts, lines=[saas_line(on=MAR_10, seats=2)])
    return drivers_tree(ledger=built.ledger, split=split(facts=built.facts))


def test_factor_roles_with_one_period():
    generated = one_period_tree()
    roles = [by_name(generated)[n].role for n in ("purchase/arrivals", "cancel/incidence")]
    assert (generated.actuals.periods, roles) == ([MAR], [Role.ENDOGENOUS, Role.ENDOGENOUS])


def test_cohort_takers_without_entrants():
    generated = one_period_tree()
    takers = by_name(generated)["conversion/takers"]
    assert (takers.decompositions, actual(generated, metric="conversion/takers", period=MAR)) == ([], 0)


def purchase_options(*products: str) -> list[str]:
    """The option nodes of accounts entering `active` in March, one per product, with `product` the only choice."""
    machine = declared(saas_machine(currency=None), tier={"role": "controlled"})
    prices = [*read_csv("price.csv")]
    prices += [
        {"product": p, "tier": "basic", "price_version": "v1", "base_fee": "20", "seat_price": "10"} for p in products
    ]
    accounts = [saas_account(account=p, on=JAN, state="lead") for p in products]
    accounts += [saas_account(account=p, on=MAR_10, state="active") for p in products]
    lines = [saas_line(account=p, on=MAR_10, seats=2, product=p) for p in products]
    built = saas_facts(accounts=accounts, lines=lines, tables={"price": prices}, machine=machine)
    generated = drivers_tree(ledger=built.ledger, split=split(facts=built.facts))
    return decomposition(generated, "purchase/options").operands


def test_option_named_like_a_node():
    assert purchase_options("options") == ["purchase/options/options"]


def test_option_holding_a_slash():
    assert purchase_options("x", "x/priced") == ["purchase/options/x", "purchase/options/x\\/priced"]


def test_actual_may_be_undefined():
    actuals = Actuals(grain=Grain.MONTH, periods=[MAR], values=[Actual(metric="x", period=MAR, value=None)])
    assert (actuals.get(metric="x", period=MAR), actuals.get(metric="y", period=MAR)) == (None, 0.0)


def test_factor_tree_sums_add_up(factor_tree: GeneratedTree):
    gaps: list[tuple[str, date]] = []
    for metric in factor_tree.tree.metrics:
        for d in metric.decompositions:
            for period in factor_tree.actuals.periods:
                parts = [actual(factor_tree, metric=o, period=period) for o in d.operands]
                whole = actual(factor_tree, metric=metric.name, period=period)
                defined = [p for p in parts if p is not None]
                if d.operator is Operator.SUM and len(defined) == len(parts) and whole != pytest.approx(sum(defined)):
                    gaps.append((metric.name, period))
    assert gaps == []


# Cut by a grouping field of the facts


def sized(*, cancels: str = "big") -> Built:
    """Simple-machine accounts `big` (worth 150) and `little` (worth 50) active from January, one cancelling in March,
    with the grouping field `size`."""
    worth = {"big": 150, "little": 50}
    accounts = [acct(account=a, on=JAN, state="active") for a in worth]
    accounts.append(acct(account=cancels, on=MAR_10, state="churned"))
    lines = [simple_line(account=a, on=JAN, base=v, seats=0) for a, v in worth.items()]
    return simple_facts(accounts=accounts, lines=lines, fields=[size_field()])


def test_cut_by_a_grouping_field():
    built = sized()
    generated = movements_tree(ledger=built.ledger, cut="size", facts=built.facts)
    found = {
        (m, p, s): actual(generated, metric=m, period=p, segment=s)
        for m, p in (("new", JAN), ("churn", MAR))
        for s in ("large", "small")
    }
    assert found == {("new", JAN, "large"): 0, ("new", JAN, "small"): 200, ("churn", MAR, "large"): -150} | {
        ("churn", MAR, "small"): 0
    }
    assert all(m.partitions == [Partition(dimension="size")] for m in generated.tree.metrics)
    assert_segments_sum(generated)


def test_drivers_cut_by_a_grouping_field():
    built = sized()
    generated = drivers_tree(ledger=built.ledger, cut="size", facts=built.facts)
    assert value(generated, metric="cancel", period=MAR, segment="large") == -150
    assert_segments_sum(generated)
    assert_children_sum(generated)


def test_cut_by_a_grouping_field_with_a_split():
    built = sized()
    generated = drivers_tree(ledger=built.ledger, split=split(facts=built.facts, by=["size"]), cut="size")
    factors = decomposition(generated, "cancel").operands
    multiplied = product([actual(generated, metric=f, period=MAR, segment="large") for f in factors])
    assert multiplied == pytest.approx(150)
    assert value(generated, metric="cancel", period=MAR, segment="large") == -150
    populations = [actual(generated, metric="cancel/population", period=MAR, segment=s) for s in ("large", "small")]
    assert populations == [1, 1]


def test_cut_with_the_splits_own_facts():
    built = sized()
    whole = split(facts=built.facts, by=["size"])
    generated = drivers_tree(ledger=built.ledger, split=whole, cut="size", facts=built.facts)
    assert value(generated, metric="cancel", period=MAR, segment="large") == -150


@pytest.mark.parametrize("tree", [movements_tree, drivers_tree], ids=["movements", "drivers"])
def test_cut_by_a_grouping_field_without_facts_refused(tree: Callable[..., GeneratedTree]):
    built = sized()
    with pytest.raises(ValueError, match=mentions("size", "facts")):
        _ = tree(ledger=built.ledger, cut="size")
    with pytest.raises(ValueError, match=mentions("size", "facts")):
        _ = tree(ledger=built.ledger, cut="size", storage=built.store)


def test_cut_with_facts_of_another_ledger_refused():
    built, other = sized(), sized(cancels="little")
    with pytest.raises(ValueError, match="ledger"):
        _ = movements_tree(ledger=built.ledger, cut="size", facts=other.facts)


def replaced() -> Built:
    """`sized()` whose facts target was then overwritten with the facts of another ledger."""
    built, other = sized(), sized(cancels="little")
    _ = write_facts(ledger=other.ledger, storage=other.store, target=built.facts.target)
    return built


def test_cut_with_replaced_facts_refused():
    built = replaced()
    with pytest.raises(ValueError, match="replaced"):
        _ = movements_tree(ledger=built.ledger, cut="size", facts=built.facts)


def test_split_of_replaced_facts_refused():
    built = replaced()
    with pytest.raises(ValueError, match="replaced"):
        _ = split(facts=built.facts)


def test_split_of_reloaded_facts_after_replacement():
    built = replaced()
    whole = split(facts=Facts.load(built.facts.target), by=["size"])
    assert whole.facts.ledger != built.facts.ledger


def test_cut_with_facts_other_than_the_splits_refused(tmp_path: Path):
    built = sized()
    again = write_facts(ledger=built.ledger, storage=built.store, target=tmp_path)
    whole = split(facts=built.facts, by=["size"])
    with pytest.raises(ValueError, match="split"):
        _ = drivers_tree(ledger=built.ledger, split=whole, cut="size", facts=again)


@pytest.mark.parametrize("tree", [movements_tree, drivers_tree], ids=["movements", "drivers"])
def test_cut_unknown_to_machine_and_facts_refused(tree: Callable[..., GeneratedTree]):
    built = sized()
    with pytest.raises(ValueError, match="plan"):
        _ = tree(ledger=built.ledger, cut="plan", facts=built.facts, storage=built.store)


def test_cut_by_an_attribute_with_facts_given():
    built = sized()
    generated = movements_tree(ledger=built.ledger, cut="region", storage=built.store, facts=built.facts)
    assert actual(generated, metric="churn", period=MAR, segment="(none)") == -150


# Cohort without entry


def test_cohort_without_entry_node():
    machine = anchored_machine(direct=True)
    accounts, lines = unanchored_rows()
    built = simple_facts(accounts=accounts, lines=lines, states=machine.states, transitions=machine.transitions)
    generated = drivers_tree(ledger=built.ledger, split=split(facts=built.facts))
    none = "late_conversion/(none)"
    assert decomposition(generated, "late_conversion/takers").operands == [none]
    assert decomposition(generated, none).operands == [f"{none}/population", f"{none}/incidence"]
    assert [actual(generated, metric=o, period=APR) for o in decomposition(generated, none).operands] == [1, 1]
    rebuilt = product(
        [actual(generated, metric=o, period=APR) for o in decomposition(generated, "late_conversion").operands]
    )
    assert (rebuilt, value(generated, metric="late_conversion", period=APR)) == (pytest.approx(70), pytest.approx(70))
