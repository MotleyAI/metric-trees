"""Period facts and factor splits built from small stores, and readers of their tables and cells."""

import tempfile
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import cast

import duckdb
from builders import Row, read, rows_store, saas_machine, saas_translated, simple_machine, small_saas_store
from pydantic import BaseModel
from stores import SAAS_STORE

from metric_trees import (
    Cell,
    Factor,
    Facts,
    GeneratedTree,
    Ledger,
    Split,
    StateMachine,
    compute_ledger,
    drivers_tree,
    split,
    translate_ledger,
    write_facts,
)


class Built(BaseModel):
    """A store, the period ledger read from it, and its facts."""

    store: Path
    ledger: Ledger
    facts: Facts


def period_ledger(
    *, machine: StateMachine, store: Path, as_of: date | None = None, through: date | None = None
) -> Ledger:
    return compute_ledger(read(storage=store, machine=machine, as_of=as_of, through=through, period_steps=True))


def build(
    *,
    machine: StateMachine,
    store: Path,
    translated: bool = False,
    as_of: date | None = None,
    through: date | None = None,
) -> Built:
    """The store's period ledger, translated when asked, written to a fresh facts directory."""
    ledger = period_ledger(machine=machine, store=store, as_of=as_of, through=through)
    if translated:
        ledger = translate_ledger(ledger=ledger, storage=store)
    target = Path(tempfile.mkdtemp(prefix="metric-trees-facts-"))
    return Built(store=store, ledger=ledger, facts=write_facts(ledger=ledger, storage=store, target=target))


def simple_facts(
    *, accounts: Iterable[Row], lines: Iterable[Row], through: date | None = None, **updates: object
) -> Built:
    machine = simple_machine(**updates)
    store = rows_store(machine=machine, accounts=accounts, lines=lines)
    return build(machine=machine, store=store, through=through)


def saas_facts(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    tables: Mapping[str, Iterable[Mapping[str, object]]] | None = None,
    machine: StateMachine | None = None,
    translated: bool = False,
    through: date | None = None,
) -> Built:
    """Fixture-machine rows, the machine naming no currency unless given."""
    machine = machine or saas_machine(currency=None)
    store = small_saas_store(accounts=accounts, lines=lines, tables=tables, machine=machine)
    return build(machine=machine, store=store, translated=translated, through=through)


def simple_split(*, accounts: Iterable[Row], lines: Iterable[Row], by: Sequence[str] = (), **updates: object) -> Split:
    machine = simple_machine(**updates)
    store = rows_store(machine=machine, accounts=accounts, lines=lines)
    return split(facts=build(machine=machine, store=store).facts, by=by)


def saas_split(
    *,
    accounts: Iterable[Row],
    lines: Iterable[Row],
    by: Sequence[str] = (),
    machine: StateMachine | None = None,
    through: date | None = None,
) -> Split:
    return split(facts=saas_facts(accounts=accounts, lines=lines, machine=machine, through=through).facts, by=by)


def declared(machine: StateMachine, **changes: Mapping[str, object]) -> StateMachine:
    """The machine with fields merged into named transitions, attributes or value terms, revalidated."""
    data: dict[str, object] = machine.model_dump()

    def merged(element: object) -> object:
        if not isinstance(element, dict):
            return element
        fields = cast(dict[str, object], element)
        return fields | dict(changes.get(str(fields["name"]), {}))

    for kind in ("transitions", "attributes", "value_terms"):
        data[kind] = [merged(e) for e in cast(list[object], data[kind])]
    lines = data.get("lines")
    if isinstance(lines, dict):
        roles = cast(dict[str, object], lines)
        for role in ("added", "stopped", "migration"):
            roles[role] = merged(roles.get(role))
    return StateMachine.model_validate(data)


def cells(result: Split, *, item: str, period: date | None = None, **match: object) -> list[Cell]:
    found = [c for c in result.cells if c.item == item and (period is None or c.period == period)]
    return [c for c in found if all(getattr(c, k) == v for k, v in match.items())]


def cell(result: Split, *, item: str, period: date, group: tuple[str, ...] = (), eligible: bool | None = None) -> Cell:
    (found,) = cells(result, item=item, period=period, group=group, eligible=eligible)
    return found


def factor(found: Cell, name: str, **match: object) -> Factor | None:
    """The cell's factor of that name whose other fields equal `match`; None when it has none."""
    hits = [f for f in found.factors if f.name == name and all(getattr(f, k) == v for k, v in match.items())]
    assert len(hits) <= 1, f"{len(hits)} factors {name!r} match {match}"
    return hits[0] if hits else None


def value(found: Cell, name: str, **match: object) -> float | None:
    """The value of the cell's matching factor; fails when the cell has no such factor."""
    hit = factor(found, name, **match)
    assert hit is not None, f"No factor {name!r} {match} in {[f.name for f in found.factors]}"
    return hit.value


def table(facts: Facts, name: str, *, where: str = "true") -> list[dict[str, object]]:
    """The rows of one facts table, read straight from its DuckDB file."""
    with duckdb.connect(str(facts.target / "facts.duckdb"), read_only=True) as con:
        cursor = con.execute(f'SELECT * FROM "{name}" WHERE {where}')
        columns = [d[0] for d in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def row(facts: Facts, name: str, **match: object) -> dict[str, object]:
    (found,) = [r for r in table(facts, name) if all(r.get(k) == v for k, v in match.items())]
    return found


def fixture_factor_tree(target: Path) -> GeneratedTree:
    """The fixture's translated period ledger's drivers tree with its ungrouped split."""
    ledger = saas_translated(period_steps=True)
    facts = write_facts(ledger=ledger, storage=SAAS_STORE, target=target)
    return drivers_tree(ledger=ledger, split=split(facts=facts))
