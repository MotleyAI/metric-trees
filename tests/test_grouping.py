from collections import defaultdict
from datetime import date

import pytest
from builders import (
    APR,
    FEB,
    JAN,
    MAR,
    MAY,
    STEP,
    acct,
    amounts,
    group,
    grouped,
    grouped_saas_ledger,
    grouping,
    path_ledger,
    roll_forward,
    saas_account,
    saas_grouping,
    saas_ledger,
    saas_line,
    saas_machine,
    simple_ledger,
    simple_line,
    small_saas_store,
    surcharge_machine,
    surcharge_row,
    three_line_ledger,
)
from stores import read_csv

import metric_trees
from metric_trees import CauseKind, Ledger, Movement, Role, compute_ledger
from metric_trees.source import read_steps

LEDGER = saas_ledger()
PRICING = ("pricing", "discount", "custom_seat_price", "price_version")
GROUPED_ORDER = [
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
    "pricing",
    "product",
    "tier",
    "residual",
]


def cause(ledger: Ledger, name: str):
    return next(c for c in ledger.causes if c.name == name)


def entries_at(ledger: Ledger, *, account: str, day: date) -> list[tuple[str, int, str, float, Movement | None]]:
    """(line, seq, cause, amount, movement) of one account's entries on one date, in ledger order."""
    return [
        (e.line_id, e.seq, e.cause, e.amount, e.movement)
        for e in ledger.entries
        if (e.entity_id, e.date) == (account, day)
    ]


def one_step_ledger(*, base: float, seats: float, seat_price: float = 10) -> Ledger:
    """Base 100 → `base` and seats 10 → `seats` in one step on Feb 1."""
    lines = [
        simple_line(on=JAN, seat_price=seat_price),
        simple_line(on=FEB, base=base, seats=seats, seat_price=seat_price),
    ]
    return simple_ledger(accounts=[acct(on=JAN, state="active")], lines=lines)


def test_exported():
    assert {"CauseGroup", "CauseGrouping", "group_causes"} <= set(metric_trees.__all__)


# Declaration


def test_loaded_from_a_file():
    loaded = saas_grouping()
    assert loaded.name == "business_actions"
    assert [(g.name, g.members, g.role) for g in loaded.groups] == [
        ("pricing", ["discount", "custom_seat_price", "price_version"], None),
        ("lost", ["cancel", "suspend"], None),
        ("regained", ["win_back", "unsuspend"], None),
    ]


def test_role_and_description_load_from_json():
    declared = {"name": "contract", "members": ["seats", "discount"], "role": "controlled", "description": "One deal"}
    loaded = metric_trees.CauseGrouping.model_validate({"name": "deals", "groups": [declared]})
    assert (loaded.groups[0].role, loaded.groups[0].description) == (Role.CONTROLLED, "One deal")


def test_cause_in_two_groups_refused():
    groups = [group("pricing", "seats", "discount"), group("usage", "seats")]
    with pytest.raises(ValueError, match="seats"):
        _ = grouping(*groups)


def test_cause_twice_in_one_group_refused():
    with pytest.raises(ValueError, match="seats"):
        _ = group("usage", "seats", "seats")


def test_empty_group_refused():
    with pytest.raises(ValueError, match="pricing"):
        _ = group("pricing")


def test_two_groups_sharing_a_name_refused():
    groups = [group("pricing", "discount"), group("pricing", "price_version")]
    with pytest.raises(ValueError, match="pricing"):
        _ = grouping(*groups)


@pytest.mark.parametrize("name", ["net_change", "residual", *Role, *Movement])
def test_reserved_group_name_refused(name: str):
    with pytest.raises(ValueError, match=name):
        _ = group(name, "seats")


def test_one_member_accepted():
    assert grouping(group("usage", "seats")).groups[0].members == ["seats"]


# Application


def test_unknown_member_refused():
    pricing = group("pricing", "discount", "seat_count")
    with pytest.raises(ValueError, match=r"(?s)pricing.*seat_count|seat_count.*pricing"):
        _ = grouped(LEDGER, pricing)


@pytest.mark.parametrize("members", [("discount",), ("seats", "discount")])
def test_group_named_like_a_cause_refused(members: tuple[str, ...]):
    seats = group("seats", *members, role=Role.CONTROLLED)
    with pytest.raises(ValueError, match="seats"):
        _ = grouped(LEDGER, seats)


def test_already_grouped_refused():
    once = grouped(LEDGER, group("lost", "cancel", "suspend"))
    regained = group("regained", "win_back", "unsuspend")
    with pytest.raises(ValueError, match="grouped"):
        _ = grouped(once, regained)


def test_grouping_recorded():
    assert LEDGER.grouping is None
    assert grouped_saas_ledger().grouping == saas_grouping()


def test_input_ledger_unchanged():
    ledger = saas_ledger()
    _ = grouped(ledger, group(*PRICING))
    assert ledger == LEDGER


def test_ungrouped_causes_untouched():
    ledger = grouped(LEDGER, group(*PRICING))
    members = set(PRICING[1:])
    assert [e for e in ledger.entries if e.cause != "pricing"] == [e for e in LEDGER.entries if e.cause not in members]
    assert cause(ledger, "seats") == cause(LEDGER, "seats")
    assert [c.name for c in ledger.causes].index("seats") == [c.name for c in LEDGER.causes].index("seats")
    assert [c for c in ledger.causes if c.name != "pricing"] == [c for c in LEDGER.causes if c.name not in members]


def test_group_stands_where_its_first_member_stood():
    names = [c.name for c in grouped(LEDGER, group("lost", "cancel", "suspend")).causes]
    assert names[:6] == ["trial_start", "conversion", "purchase", "lost", "win_back", "unsuspend"]
    assert "suspend" not in names
    assert "cancel" not in names


def test_first_member_is_the_first_in_the_ledger_s_order():
    names = [c.name for c in grouped(LEDGER, group("lost", "suspend", "cancel")).causes]
    assert names[:6] == ["trial_start", "conversion", "purchase", "lost", "win_back", "unsuspend"]


def test_example_grouping_cause_order():
    ledger = grouped_saas_ledger()
    assert [c.name for c in ledger.causes] == GROUPED_ORDER
    assert {c.name for c in ledger.causes if c.kind is CauseKind.GROUP} == {"pricing", "lost", "regained"}


def test_empty_grouping():
    ledger = grouped(LEDGER)
    assert ledger.entries == LEDGER.entries
    assert ledger.period_entries == LEDGER.period_entries
    assert ledger.roll_forwards == LEDGER.roll_forwards
    assert ledger.causes == LEDGER.causes
    assert ledger.grouping == grouping()


def test_residual_in_a_group():
    ledger = grouped(LEDGER, group("booked", "residual", "seats", role=Role.ENDOGENOUS))
    assert entries_at(ledger, account="a5", day=date(2026, 2, 10)) == [("a5-l1", 0, "booked", 27, Movement.EXPANSION)]
    assert "residual" not in {c.name for c in ledger.causes}


# Summed entries


def test_two_terms_in_one_step():
    ledger = grouped(LEDGER, group("contract", "seats", "discount", role=Role.CONTROLLED))
    (entry,) = entries_at(ledger, account="a3", day=date(2026, 4, 10))
    assert entry == ("a3-l1", 0, "contract", pytest.approx(-2.5), Movement.CONTRACTION)


def test_a_table_step_and_an_entity_step_at_one_key():
    machine = surcharge_machine()
    rows = [surcharge_row(valid_from=date(2025, 1, 1), factor=1), surcharge_row(valid_from=MAR, factor=1.5)]
    store = small_saas_store(
        accounts=[saas_account(on=JAN, state="active")],
        lines=[saas_line(on=JAN, seats=2), saas_line(on=MAR, seats=4)],
        tables={"price": read_csv("price.csv"), "surcharge": rows},
        machine=machine,
    )
    ledger = compute_ledger(read_steps(storage=store, machine=machine))
    assert amounts(ledger, date=MAR) == [("seats", 30), ("surcharge", 20)]
    volume = grouped(ledger, group("volume", "surcharge", "seats", role=Role.EXOGENOUS))
    assert entries_at(volume, account="a1", day=MAR) == [("l1", 0, "volume", 50, Movement.EXPANSION)]


def test_different_steps_stay_apart():
    ledger = grouped(LEDGER, group("plan", "seats", "tier"))
    assert entries_at(ledger, account="a1", day=date(2026, 2, 15)) == [
        ("a1-l1", 1, "plan", 30, Movement.EXPANSION),
        ("a1-l1", 2, "plan", 60, Movement.EXPANSION),
    ]


def test_cancelling_parts_book_nothing():
    ledger = one_step_ledger(base=118, seats=8, seat_price=9)
    assert amounts(ledger, date=FEB) == [("base", 18), ("seats", -18)]
    deal = grouped(ledger, group("deal", "base", "seats", role=Role.CONTROLLED))
    assert entries_at(deal, account="a1", day=FEB) == []
    assert [p for p in deal.period_entries if p.period == FEB] == []


def test_near_zero_lone_part_books_nothing():
    ledger = one_step_ledger(base=105, seats=10)
    assert amounts(ledger, date=FEB) == [("base", 5)]
    tiny = [e.model_copy(update={"amount": 1e-12}) if e.date == FEB else e for e in ledger.entries]
    rolls = [
        r.model_copy(update={"closing": r.opening + 1e-12}) if r.period == FEB else r for r in ledger.roll_forwards
    ]
    residue = ledger.model_copy(update={"entries": tiny, "roll_forwards": rolls})
    deal = grouped(residue, group("deal", "base", role=Role.CONTROLLED))
    assert entries_at(deal, account="a1", day=FEB) == []


def test_several_lines():
    ungrouped = three_line_ledger()
    ledger = grouped(ungrouped, group("plan", "seats", "tier"))
    parts = {(e.line_id, e.cause): e.amount for e in ungrouped.entries if e.date == STEP}
    assert 1e-10 < abs(parts[("l2", "seats")] + parts[("l2", "tier")]) < 1e-9
    assert entries_at(ledger, account="a1", day=STEP) == [
        ("l1", 0, "plan", 55, Movement.EXPANSION),
        ("l3", 0, "plan", pytest.approx(parts[("l3", "seats")] + parts[("l3", "tier")]), Movement.EXPANSION),
        ("l3", 0, "discount", parts[("l3", "discount")], Movement.CONTRACTION),
    ]


def test_several_lines_period_entries_and_roll_forward():
    ungrouped = three_line_ledger()
    ledger = grouped(ungrouped, group("plan", "seats", "tier"))
    february = [(p.line_id, p.cause) for p in ledger.period_entries if p.period == FEB]
    assert february == [("l1", "plan"), ("l3", "plan"), ("l3", "discount")]
    roll, before = (roll_forward(x, account="a1", period=FEB) for x in (ledger, ungrouped))
    assert (roll.opening, roll.closing) == (before.opening, before.closing)
    assert roll.entries == [p for p in ledger.period_entries if p.period == FEB]
    assert roll.opening + sum(e.amount for e in roll.entries) == pytest.approx(roll.closing, abs=1e-9)


# Entry movement


def test_shared_movement():
    ledger = grouped(one_step_ledger(base=105, seats=11), group("deal", "base", "seats", role=Role.CONTROLLED))
    assert entries_at(ledger, account="a1", day=FEB) == [("main", 0, "deal", 15, Movement.EXPANSION)]


def test_differing_movements_follow_the_sign_of_the_sum():
    ledger = grouped(one_step_ledger(base=130, seats=9), group("deal", "base", "seats", role=Role.CONTROLLED))
    assert entries_at(ledger, account="a1", day=FEB) == [("main", 0, "deal", 20, Movement.EXPANSION)]


def test_transitions_keep_their_movements():
    ledger = grouped(LEDGER, group("came_and_went", "cancel", "win_back"))
    assert entries_at(ledger, account="a6", day=MAY) == [("a6-l1", 0, "came_and_went", -28, Movement.CHURN)]
    assert entries_at(ledger, account="a6", day=date(2026, 6, 10)) == [
        ("a6-l1", 0, "came_and_went", 28, Movement.REACTIVATION)
    ]


def test_unsummed_entry_keeps_its_movement():
    ledger = grouped(LEDGER, group("line_moves", "migration", "line_added"))
    legs = entries_at(ledger, account="a4", day=MAR)
    assert sorted((amount, movement) for _, _, _, amount, movement in legs) == [
        (-40, Movement.CONTRACTION),
        (-30, Movement.CONTRACTION),
        (60, Movement.CONTRACTION),
    ]


# Group role


def test_shared_role():
    pricing = cause(grouped(LEDGER, group(*PRICING)), "pricing")
    assert (pricing.role, pricing.kind, pricing.movement) == (Role.CONTROLLED, CauseKind.GROUP, None)


def test_shared_role_with_residual():
    terms = [
        t.model_copy(update={"role": Role.UNSPECIFIED}) if t.name == "discount" else t
        for t in saas_machine().value_terms
    ]
    ledger = saas_ledger(value_terms=terms)
    assert cause(grouped(ledger, group("unexplained", "residual", "discount")), "unexplained").role is Role.UNSPECIFIED


def test_mixed_roles_with_a_declared_role():
    ledger = grouped(LEDGER, group("contract", "seats", "discount", role=Role.CONTROLLED))
    assert cause(ledger, "contract").role is Role.CONTROLLED


def test_declared_role_overrides_a_shared_one():
    ledger = grouped(LEDGER, group("lost", "cancel", "suspend", role=Role.EXOGENOUS))
    assert cause(ledger, "lost").role is Role.EXOGENOUS


def test_mixed_roles_without_a_declared_role_refused():
    contract = group("contract", "seats", "discount")
    with pytest.raises(ValueError, match="contract"):
        _ = grouped(LEDGER, contract)


# Group movement


@pytest.mark.parametrize(
    ("members", "movement"),
    [
        (("cancel", "suspend"), Movement.CHURN),
        (("cancel",), Movement.CHURN),
        (("cancel", "win_back"), None),
        (("cancel", "trial_start"), None),
        (("cancel", "seats"), None),
        (("seats", "tier"), None),
    ],
)
def test_group_movement(members: tuple[str, ...], movement: Movement | None):
    assert cause(grouped(LEDGER, group("grouped", *members)), "grouped").movement is movement


# What a grouped ledger keeps


def test_roll_forwards_close():
    ledger = grouped_saas_ledger()
    assert len(ledger.roll_forwards) == len(LEDGER.roll_forwards)
    for roll, before in zip(ledger.roll_forwards, LEDGER.roll_forwards, strict=True):
        assert (roll.entity_id, roll.period, roll.opening, roll.closing) == (
            before.entity_id,
            before.period,
            before.opening,
            before.closing,
        )
        assert roll.opening + sum(e.amount for e in roll.entries) == pytest.approx(roll.closing)
        assert roll.entries == [
            p for p in ledger.period_entries if (p.entity_id, p.period) == (roll.entity_id, roll.period)
        ]


def test_period_entries_in_grouped_cause_order():
    ledger = grouped_saas_ledger()
    may = [(p.line_id, p.cause, p.amount) for p in ledger.period_entries if (p.entity_id, p.period) == ("a4", MAY)]
    assert may == [("a4-l3", "lost", -60), ("a4-l3", "regained", 60), ("a4-l4", "lost", -20), ("a4-l4", "regained", 20)]
    april = [
        (p.entity_id, p.cause, p.amount) for p in ledger.period_entries if p.period == APR and p.cause == "pricing"
    ]
    assert april == [("a1", "pricing", 34), ("a3", "pricing", -22.5)]
    order = {c.name: i for i, c in enumerate(ledger.causes)}
    keys = [(p.entity_id, p.period, p.line_id, order[p.cause]) for p in ledger.period_entries]
    assert keys == sorted(set(keys))


def test_counts_periods_and_input_pass_through():
    ledger = grouped(LEDGER, group("lost", "cancel", "suspend"))
    assert ledger.counts == LEDGER.counts
    may = {t.cause: t.count for t in ledger.counts.transitions if t.period == MAY}
    assert (may["cancel"], may["suspend"]) == (1, 1)
    assert "lost" not in may
    assert ledger.periods == LEDGER.periods
    assert ledger.account_periods == LEDGER.account_periods
    assert (ledger.machine, ledger.as_of, ledger.translated) == (LEDGER.machine, LEDGER.as_of, LEDGER.translated)


# Totals


def totals(ledger: Ledger, *fields: str) -> dict[tuple[object, ...], float]:
    sums: dict[tuple[object, ...], float] = defaultdict(float)
    for e in ledger.entries:
        sums[tuple(getattr(e, f) for f in fields)] += e.amount
    return dict(sums)


@pytest.mark.parametrize("fields", [("entity_id", "line_id", "date", "seq"), ("entity_id", "period"), ()])
def test_totals_preserved(fields: tuple[str, ...]):
    assert totals(grouped_saas_ledger(), *fields) == pytest.approx(totals(LEDGER, *fields))


def test_totals_preserved_up_to_the_dropped_entry():
    ungrouped = three_line_ledger()
    ledger = grouped(ungrouped, group("plan", "seats", "tier"))
    assert totals(ledger)[()] == pytest.approx(totals(ungrouped)[()], abs=1e-9)
    assert totals(ledger, "line_id", "date")[("l1", STEP)] == totals(ungrouped, "line_id", "date")[("l1", STEP)]
    assert ("l2", STEP) not in totals(ledger, "line_id", "date")


def test_role_sums_preserved():
    def by_role(ledger: Ledger) -> dict[tuple[Role, date], float]:
        roles = {c.name: c.role for c in ledger.causes}
        sums: dict[tuple[Role, date], float] = defaultdict(float)
        for e in ledger.period_entries:
            sums[(roles[e.cause], e.period)] += e.amount
        return dict(sums)

    assert all(g.role is None for g in saas_grouping().groups)
    assert by_role(grouped_saas_ledger()) == pytest.approx(by_role(LEDGER))


def test_ledger_with_path_steps_grouped():
    ledger = path_ledger()
    grouped_ledger = metric_trees.group_causes(ledger=ledger, grouping=saas_grouping())
    assert [(r.entity_id, r.period, r.opening, r.closing) for r in grouped_ledger.roll_forwards] == [
        (r.entity_id, r.period, r.opening, r.closing) for r in ledger.roll_forwards
    ]
    for r in grouped_ledger.roll_forwards:
        assert r.opening + sum(e.amount for e in r.entries) == pytest.approx(r.closing)
    assert grouped_ledger.counts == ledger.counts
