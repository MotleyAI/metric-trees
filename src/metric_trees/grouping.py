"""Reading several ledger causes as one: a grouping applied to a ledger after attribution."""

import datetime as dt

from metric_trees.ledger import Ledger, aggregate_entries
from metric_trees.models import (
    Cause,
    CauseGroup,
    CauseGrouping,
    CauseKind,
    LedgerEntry,
    Movement,
    PeriodEntry,
    RollForward,
)
from metric_trees.movements import sign


def group_causes(*, ledger: Ledger, grouping: CauseGrouping) -> Ledger:
    """The ledger with grouped causes replaced by their groups and same-step entries of a group summed."""
    if ledger.grouping is not None:
        raise ValueError(f"The ledger is already grouped by {ledger.grouping.name!r}")
    causes = _grouped_causes(causes=ledger.causes, grouping=grouping)
    entries = _summed(entries=ledger.entries, groups={m: g.name for g in grouping.groups for m in g.members})
    period_entries = aggregate_entries(entries=entries, causes=causes)
    by_period: dict[tuple[str, dt.date], list[PeriodEntry]] = {}
    for e in period_entries:
        by_period.setdefault((e.entity_id, e.period), []).append(e)
    roll_forwards = [
        RollForward(
            entity_id=r.entity_id,
            period=r.period,
            opening=r.opening,
            closing=r.closing,
            entries=by_period.get((r.entity_id, r.period), []),
            tolerance=r.tolerance,
        )
        for r in ledger.roll_forwards
    ]
    return ledger.model_copy(
        update={
            "causes": causes,
            "grouping": grouping,
            "entries": entries,
            "period_entries": period_entries,
            "roll_forwards": roll_forwards,
        }
    )


def _grouped_causes(*, causes: list[Cause], grouping: CauseGrouping) -> list[Cause]:
    """Each group in the place of its first member, in the ledger's order."""
    by_name = {c.name: c for c in causes}
    group_of: dict[str, CauseGroup] = {}
    for group in grouping.groups:
        if group.name in by_name:
            raise ValueError(f"Group {group.name!r} is named like a cause of the ledger")
        for member in group.members:
            if member not in by_name:
                raise ValueError(f"Group {group.name!r}: {member!r} is not a cause of the ledger")
            group_of[member] = group
    grouped: list[Cause] = []
    placed: set[str] = set()
    for cause in causes:
        group = group_of.get(cause.name)
        if group is None:
            grouped.append(cause)
        elif group.name not in placed:
            placed.add(group.name)
            grouped.append(_group_cause(group=group, members=[by_name[m] for m in group.members]))
    return grouped


def _group_cause(*, group: CauseGroup, members: list[Cause]) -> Cause:
    roles = {m.role for m in members}
    if group.role is None and len(roles) > 1:
        raise ValueError(
            f"Group {group.name!r} declares no role and its members differ: {sorted(r.value for r in roles)}"
        )
    movements = {m.movement if m.kind is CauseKind.TRANSITION else None for m in members}
    return Cause(
        name=group.name,
        role=group.role or roles.pop(),
        kind=CauseKind.GROUP,
        movement=movements.pop() if len(movements) == 1 else None,
    )


def _summed(*, entries: list[LedgerEntry], groups: dict[str, str]) -> list[LedgerEntry]:
    """Entries sharing account, line, date, seq and group become one, in the place of the first."""
    parts: dict[tuple[str, str, dt.date, int, str], list[LedgerEntry]] = {}
    slots: list[LedgerEntry | list[LedgerEntry]] = []
    for e in entries:
        group = groups.get(e.cause)
        if group is None:
            slots.append(e)
            continue
        key = (e.entity_id, e.line_id, e.date, e.seq, group)
        if key not in parts:
            parts[key] = []
            slots.append(parts[key])
        parts[key].append(e.model_copy(update={"cause": group}))
    summed: list[LedgerEntry] = []
    for slot in slots:
        if isinstance(slot, LedgerEntry):
            summed.append(slot)
        elif len(slot) == 1:
            summed.append(slot[0])
        elif (entry := _sum(slot)) is not None:
            summed.append(entry)
    return summed


def _sum(parts: list[LedgerEntry]) -> LedgerEntry | None:
    """One entry for the parts: their shared movement, else the sign of the sum; None when they cancel."""
    amount = sum(p.amount for p in parts)
    by_sign = sign(amount)
    if by_sign is None:
        return None
    movements: set[Movement | None] = {p.movement for p in parts}
    movement = movements.pop() if len(movements) == 1 else by_sign
    return parts[0].model_copy(update={"amount": amount, "movement": movement})
