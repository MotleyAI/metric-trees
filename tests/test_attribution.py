"""Ordered attribution of an unordered step, and missing key mixes, on hand-made step logs."""

from datetime import date

import pytest
from builders import (
    FEB,
    JAN,
    by_cause,
    change,
    lever_machine,
    lever_mix,
    lever_step,
    mentions,
    simple_machine,
)

from metric_trees import Combination, LineStep, Role, StepLog, Term, compute_ledger


def simple_step(
    *, on: date, seats: float, seat_price: float, base: float = 0, rate: float = 1, booked: float | None = None
) -> LineStep:
    return LineStep(
        account="a1",
        line="main",
        date=on,
        terms={"base": base, "seat_price": seat_price, "seats": seats, "rate": rate},
        booked_value=booked,
    )


def simple_split(*steps: LineStep, **updates: object) -> dict[str, float]:
    """February's amounts per cause of one active simple-machine account."""
    log = StepLog(machine=simple_machine(**updates), accounts=[change(on=JAN, state="active")], steps=[*steps])
    return by_cause(compute_ledger(log), date=FEB)


def lever_split(*steps: LineStep, combinations: list[Combination]) -> dict[str, float]:
    """February's amounts per cause of one active account under the lever machine with an undated price table."""
    log = StepLog(
        machine=lever_machine(dated=False),
        accounts=[change(on=JAN, state="active")],
        steps=[*steps],
        combinations=combinations,
    )
    return by_cause(compute_ledger(log), date=FEB)


# Ordered attribution


def test_volume_at_the_old_price_price_at_the_new_volume():
    split = simple_split(simple_step(on=JAN, seats=5, seat_price=10), simple_step(on=FEB, seats=8, seat_price=12))
    assert split == pytest.approx({"seats": 30, "seat_price": 16})


def test_all_three_stages():
    split = lever_split(
        lever_step(on=JAN, seats=5, price=10),
        lever_step(on=FEB, tier="pro", seats=8, discount=0.5, price=20),
        combinations=[lever_mix(on=FEB, tier="basic", price=10), lever_mix(on=FEB, tier="pro", price=20)],
    )
    assert split == pytest.approx({"tier": 50, "seats": 60, "discount": -80})


def test_two_inputs_in_the_last_stage():
    split = lever_split(
        lever_step(on=JAN, seats=5, price=10),
        lever_step(on=FEB, seats=8, discount=0.5, price_version="v2", price=12),
        combinations=[lever_mix(on=FEB, price=10), lever_mix(on=FEB, price_version="v2", price=12)],
    )
    # Seats at v1 and no discount: 50 → 80; then at 8 seats, discount and price_version by Shapley: 80 → 48.
    assert split == pytest.approx({"seats": 30, "discount": -44, "price_version": 12})


def test_no_endogenous_input():
    terms = [Term(name=n, role=Role.CONTROLLED) for n in ("base", "seat_price", "seats")]
    split = simple_split(
        simple_step(on=JAN, base=100, seats=10, seat_price=10),
        simple_step(on=FEB, base=150, seats=12, seat_price=10, rate=1.25),
        value_terms=[*terms, Term(name="rate", role=Role.EXOGENOUS)],
    )
    # Exact Shapley values of (base + 10 × seats) / rate over the three, 200 → 216.
    assert split == pytest.approx({"base": 45, "seats": 18, "rate": -47})


def test_residual_under_the_ordered_rule():
    split = simple_split(
        simple_step(on=JAN, seats=5, seat_price=10, booked=50),
        simple_step(on=FEB, seats=8, seat_price=12, booked=100),
    )
    assert split == pytest.approx({"seats": 30, "seat_price": 16, "residual": 4})


# Missing key mixes


def test_option_new_under_the_new_keys():
    split = lever_split(
        lever_step(on=JAN, seats=1, price=10),
        lever_step(on=FEB, seats=1, tier="pro", price_version="v2", price=20),
        combinations=[lever_mix(on=FEB, price=10), lever_mix(on=FEB, tier="pro", price_version="v2", price=20)],
    )
    assert split == pytest.approx({"tier": 10})


def product_and_tier(*, core_pro: float | None) -> dict[str, float]:
    """Core basic (10) → suite pro (30) at 1 seat, with the core pro row only when given."""
    rows = [lever_mix(on=FEB, price=10), lever_mix(on=FEB, product="suite", tier="pro", price=30)]
    if core_pro is not None:
        rows.append(lever_mix(on=FEB, tier="pro", price=core_pro))
    return lever_split(
        lever_step(on=JAN, seats=1, price=10),
        lever_step(on=FEB, seats=1, product="suite", tier="pro", price=30),
        combinations=rows,
    )


def test_no_mix_of_one_stage_exists():
    assert product_and_tier(core_pro=None) == pytest.approx({"product": 10, "tier": 10})


def test_one_mix_of_one_stage_exists():
    split = product_and_tier(core_pro=25)
    # Suite basic is absent and valued at the ending row, 30.
    assert split == pytest.approx({"product": 12.5, "tier": 7.5})
    assert sum(split.values()) == pytest.approx(20)


def test_repeated_mix_refused():
    rows = [lever_mix(on=FEB, tier="pro", price=15), lever_mix(on=FEB, tier="pro", price=16)]
    with pytest.raises(ValueError, match=mentions("a1", "l1", "2026-02-01", "list_price", "pro", "v1")):
        _ = lever_split(
            lever_step(on=JAN, price=10),
            lever_step(on=FEB, tier="pro", price_version="v2", price=20),
            combinations=[*rows, lever_mix(on=FEB, price=10)],
        )


def test_row_for_unchanged_keys_refused():
    with pytest.raises(ValueError, match=mentions("l1", "a1", "2026-02-01", "list_price")):
        _ = lever_split(
            lever_step(on=JAN, price=10),
            lever_step(on=FEB, seats=8, price=10),
            combinations=[lever_mix(on=FEB, price=10)],
        )
