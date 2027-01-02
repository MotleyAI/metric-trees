"""The shape of the reader's queries: one hop into `levels`, the stored lookups, the joins left, the columns."""

import json
import re
from collections.abc import Callable

import pytest
from builders import (
    JAN,
    MAR_10,
    MAR_20,
    keyless_machine,
    lever_account,
    lever_line,
    lever_machine,
    lever_store,
    list_price,
    saas_machine,
    shape_machine,
    simple_machine,
    surcharge_machine,
)
from slayer.core.models import DatasetRelationship
from slayer.core.query import DatasetExtension
from stores import SAAS_STORE

from metric_trees import Grain, StateMachine
from metric_trees.models import FX_RATES
from metric_trees.source.contract import ACCOUNTS, LINES
from metric_trees.source.queries import FOUND, Queries, Query, currency_rates, lookup_column
from metric_trees.source.run import Runner, open_store, to_date

MACHINES: dict[str, Callable[[], StateMachine]] = {
    "no_table": simple_machine,
    "keyed_undated_line": saas_machine,
    "keyed_dated_account": surcharge_machine,
    "keyless": keyless_machine,
    "keyed_dated_line": lambda: shape_machine(keys="line", dated=True),
    "keyed_undated_account": lambda: shape_machine(keys="account", dated=False),
    "mixed_dated": lambda: shape_machine(keys="mixed", dated=True),
    "mixed_undated": lambda: shape_machine(keys="mixed", dated=False),
    "keyless_dated": lambda: shape_machine(keys="keyless", dated=True),
    "keyless_undated": lambda: shape_machine(keys="keyless", dated=False),
    "quarterly": lambda: shape_machine(keys="mixed", dated=True, grain=Grain.QUARTER),
}
LEVELS, HOP = "levels", "at"
PAIR = ["account", "line"]


every_shape = pytest.mark.parametrize(
    "queries", [Queries(machine=build(), booked_value=False) for build in MACHINES.values()], ids=list(MACHINES)
)


def stage(stages: list[Query], name: str) -> Query:
    found = [s for s in stages if s.get("name") == name]
    assert len(found) == 1, f"{len(found)} stages named {name!r}"
    return found[0]


def aliases(query: Query) -> list[str]:
    dimensions = query.get("dimensions") or []
    assert isinstance(dimensions, list)
    return [str(d["alias"]) for d in dimensions if isinstance(d, dict) and "alias" in d]


def joined(query: Query) -> list[str]:
    """The datasets the query's population joins."""
    population = query.get("population")
    if not isinstance(population, dict):
        return []
    joins = population.get("joins") or []
    assert isinstance(joins, list)
    return [str(j["dataset"]) for j in joins if isinstance(j, dict)]


def relationships(query: Query) -> dict[str, DatasetRelationship]:
    """The query-scoped relationships the query declares on its own population, by target."""
    population = query.get("population")
    source = population.get("dataset") if isinstance(population, dict) else population
    raw = query.get("extensions") or []
    assert isinstance(raw, list)
    extensions = [DatasetExtension.model_validate(e) for e in raw]
    assert all(e.dataset == source for e in extensions), source
    found = [r for e in extensions for r in e.relationships or []]
    assert len({r.to for r in found}) == len(found)
    return {r.to: r for r in found}


def definition(relationship: DatasetRelationship) -> dict[str, object]:
    """What the relationship joins, without its name."""
    return relationship.model_dump(mode="json", exclude={"name"})


def text(query: Query) -> str:
    return json.dumps(query).lower()


# Relationships


def step_query_lists(queries: Queries) -> list[list[Query]]:
    """The step queries and every key-mix query built on them."""
    lists = [queries.spine(), queries.period_spine()]
    for table in queries.machine.tables:
        lists += [queries.combinations(table), queries.period_combinations(table, starting=False)]
        if table.dated:
            lists.append(queries.period_combinations(table, starting=True))
    return lists


def hops(stages: list[Query]) -> list[DatasetRelationship]:
    """Every query-scoped relationship the stages declare."""
    return [r for s in stages for r in relationships(s).values()]


def population(query: Query) -> str | None:
    found = query.get("population")
    return str(found.get("dataset")) if isinstance(found, dict) else None if found is None else str(found)


def dimension_fields(query: Query) -> dict[str, str]:
    """Alias → field of the query's aliased dimensions."""
    dimensions = query.get("dimensions") or []
    assert isinstance(dimensions, list)
    return {str(d["alias"]): str(d["field"]) for d in dimensions if isinstance(d, dict) and "alias" in d}


@every_shape
def test_one_hop_into_levels(queries: Queries):
    for stages in step_query_lists(queries):
        (hop,) = hops(stages)
        assert (hop.name, hop.to) == (HOP, LEVELS)
        assert (hop.from_columns, hop.to_columns) == (PAIR, PAIR)
        assert hop.condition is not None
    event = str(definition(hops(queries.spine())[0])["condition"])
    period = str(definition(hops(queries.period_spine())[0])["condition"])
    assert all(part in event for part in ("next_date", "next_seq"))
    assert "next_date" in period
    assert "seq" not in period


@every_shape
def test_lookups_read_through_the_stored_relationships(queries: Queries):
    tables = queries.machine.tables
    for stages in (queries.spine(), queries.period_spine()):
        fields = {a: f for s in stages for a, f in dimension_fields(s).items()}
        for table in tables:
            for column in [FOUND, *table.columns]:
                field = fields[lookup_column(table=table.name, name=column)]
                assert re.search(rf"(^|\.){HOP}\.{table.name}_row\.\w+$", field), field
        assert {r.to for r in hops(stages)}.isdisjoint(t.name for t in tables)


@every_shape
def test_no_stage_over_the_change_logs(queries: Queries):
    for stages in step_query_lists(queries):
        for s in stages:
            assert {population(s), *joined(s)}.isdisjoint({LINES, ACCOUNTS}), s.get("name")


@every_shape
def test_fields_read_through_a_relationship_are_aliased(queries: Queries):
    for stages in step_query_lists(queries):
        for query in stages:
            dimensions = query.get("dimensions") or []
            assert isinstance(dimensions, list)
            for d in dimensions:
                field = d if isinstance(d, str) else str(d["field"]) if isinstance(d, dict) else ""
                if re.search(rf"(^|\.){HOP}\.", field):
                    assert isinstance(d, dict), field
                    assert d.get("alias"), field


@every_shape
def test_only_the_fanning_joins_are_joined_populations(queries: Queries):
    tables = queries.machine.tables
    dated = [t for t in tables if t.dated]
    fanning = {f"table_steps_{i}": [t.name] for i, t in enumerate(dated)}
    for spine in (queries.spine(), queries.period_spine()):
        assert {str(s.get("name")): joined(s) for s in spine if joined(s)} == fanning
    for table in tables:
        mixes = [queries.combinations(table), queries.period_combinations(table, starting=False)]
        if table.dated:
            mixes.append(queries.period_combinations(table, starting=True))
        for stages in mixes:
            others = [joined(s) for s in stages if joined(s) and s.get("name") not in fanning]
            assert others == [[table.name]]
    plain = [queries.account_changes(), *(q for *_, q in queries.ties(rates=True)), *(q[-1] for q in queries.nulls())]
    assert all(joined(q) == [] for q in plain)


def test_rates_stay_a_joined_population():
    assert [joined(q) for q in currency_rates(currency="currency", recorded_at=True)] == [[], [FX_RATES]]


@every_shape
def test_only_period_keys_truncates_dates(queries: Queries):
    lists = [queries.period_spine()]
    for table in queries.machine.tables:
        lists += [queries.period_combinations(table, starting=s) for s in ((False, True) if table.dated else (False,))]
    for stages in lists:
        keys = stage(stages, "period_keys")
        assert "date_trunc" in text(keys)
        assert "instant" in aliases(keys)
        assert [s.get("name") for s in stages if s is not keys and "date_trunc" in text(s)] == []


# Columns


def columns(rows: list[dict[str, object]]) -> list[str]:
    assert rows
    return sorted(rows[0])


def period_starts(rows: list[dict[str, object]], *, machine: StateMachine) -> bool:
    return all(to_date(row["date"]) == machine.grain.start(to_date(row["date"])) for row in rows)


SPINE = [
    *("account", "line", "date", "seq", "state", "stopped", "booked_value", "seats", "discount", "custom_seat_price"),
    *("currency", "region", "payment_period", "product", "tier", "price_version"),
    *("price__found", "price__base_fee", "price__seat_price"),
]
MIX = ["account", "line", "date", "seq", "key__product", "key__tier", "key__price_version"]


def test_fixture_query_columns():
    machine = saas_machine()
    fixture = Queries(machine=machine, booked_value=True)
    runner = Runner(store=open_store(SAAS_STORE), as_of=None)
    assert columns(runner.run(fixture.spine())) == sorted(SPINE)
    period = runner.run(fixture.period_spine())
    assert columns(period) == sorted(SPINE)
    assert period_starts(period, machine=machine)
    assert {to_date(row["date"]) for row in runner.run(fixture.spine())} - {to_date(row["date"]) for row in period}
    price = machine.tables[0]
    mix = sorted([*MIX, "col__base_fee", "col__seat_price"])
    assert columns(runner.run(fixture.combinations(price))) == mix
    assert columns(runner.run(fixture.period_combinations(price, starting=False))) == mix


def test_dated_mix_columns():
    prices = [list_price(price=10), list_price(tier="pro", price=20), list_price(price=12, valid_from=MAR_10)]
    lines = [lever_line(on=JAN, seats=1), lever_line(on=MAR_20, seats=1, tier="pro")]
    store = lever_store(accounts=[lever_account(on=JAN)], lines=lines, prices=prices)
    machine = lever_machine()
    dated = Queries(machine=machine, booked_value=False)
    runner = Runner(store=open_store(store), as_of=None)
    mix = sorted([*MIX, "col__seat_price"])
    assert columns(runner.run(dated.combinations(machine.tables[0]))) == mix
    for starting in (False, True):
        rows = runner.run(dated.period_combinations(machine.tables[0], starting=starting))
        assert columns(rows) == mix
        assert period_starts(rows, machine=machine)
