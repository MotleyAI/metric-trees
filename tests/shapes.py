"""Python references of the table-shape transforms over plain row mappings, and row comparison."""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import cast

Row = dict[str, object]
Key = tuple[object, ...]


def visible(rows: Iterable[Mapping[str, object]], *, recorded_at: str | None, as_of: dt.date | None) -> list[Row]:
    """The rows not recorded after `as_of`; a null `recorded_at` is always visible."""
    out = [dict(r) for r in rows]
    if recorded_at is None or as_of is None:
        return out
    return [r for r in out if r[recorded_at] is None or day(r[recorded_at]) <= as_of]


def intervals_to_changes(
    rows: Iterable[Mapping[str, object]], *, entry: Mapping[str, object], as_of: dt.date | None = None
) -> list[Row]:
    """A change row per interval start, and a stop row where an interval ends and none of its key starts; field
    names from an `intervals_to_changes` mapping entry."""
    keys, levels, start, end = (
        _names(entry, "keys"),
        _names(entry, "levels"),
        _name(entry, "start"),
        _name(entry, "end"),
    )
    stops, recorded_at = entry.get("stops", True), _optional(entry, "recorded_at")
    held = [
        r for r in visible(rows, recorded_at=recorded_at, as_of=as_of) if r[end] is None or day(r[end]) > day(r[start])
    ]
    if recorded_at is not None:
        held = _latest(held, slot=[*keys, start], recorded_at=recorded_at)
    starts = {(_key(r, keys), day(r[start])) for r in held}
    out: list[Row] = []
    for r in held:
        change = {k: r[k] for k in keys} | {"date": day(r[start]), "seq": 0} | {f: r[f] for f in levels}
        out.append(change | ({"stopped": False} if stops else {}))
        if stops and r[end] is not None and (_key(r, keys), day(r[end])) not in starts:
            out.append(change | {"date": day(r[end]), "stopped": True})
    return out


def changes_to_days(
    rows: Iterable[Mapping[str, object]], *, entry: Mapping[str, object], as_of: dt.date | None = None
) -> list[Row]:
    """The last row per key and day, ties kept, without a stop whose key's previous day is missing or a stop; field
    names from a `changes_to_days` mapping entry."""
    return [row for day_rows in _day_level(rows, entry=entry, carried=[], as_of=as_of) for row in day_rows]


def changes_to_intervals(
    rows: Iterable[Mapping[str, object]], *, entry: Mapping[str, object], as_of: dt.date | None = None
) -> list[Row]:
    """Day-level rows merged while their levels stay equal, carried fields from the opening row; field names from a
    `changes_to_intervals` mapping entry. Tied rows have no reference."""
    keys, levels = _names(entry, "keys"), _names(entry, "levels")
    carried = _names(entry, "carried") if "carried" in entry else []
    by_key: dict[Key, list[Row]] = defaultdict(list)
    for day_rows in _day_level(rows, entry=entry, carried=carried, as_of=as_of):
        if len(day_rows) != 1:
            raise ValueError(f"Tied rows have no reference intervals: {day_rows}")
        by_key[_key(day_rows[0], keys)].append(day_rows[0])
    out: list[Row] = []
    for key_rows in by_key.values():
        open_: Row | None = None
        for row in key_rows:
            stop = bool(row.get("stopped"))
            if open_ is not None and not stop and _key(row, levels) == _key(open_, levels):
                continue
            if open_ is not None:
                open_["valid_to"] = row["date"]
            open_ = None
            if not stop:
                open_ = {k: row[k] for k in keys} | {"valid_from": row["date"], "valid_to": None}
                open_ |= {f: row[f] for f in [*levels, *carried]}
                out.append(open_)
    return out


def snapshots_to_changes(
    rows: Iterable[Mapping[str, object]],
    *,
    entry: Mapping[str, object],
    parents: Iterable[Mapping[str, object]] = (),
    as_of: dt.date | None = None,
) -> list[Row]:
    """A change row per snapshot row, dated as given; with a `within` parent, also a stop row on the parent's next
    snapshot date when the row's keys have no snapshot then; with `recorded_at`, only the rows recorded latest per keys
    and date. Field names from a `snapshots_to_changes` entry."""
    keys, levels, date = _names(entry, "keys"), _names(entry, "levels"), _name(entry, "date")
    recorded_at = _optional(entry, "recorded_at")
    own = visible(rows, recorded_at=recorded_at, as_of=as_of)
    if recorded_at is not None:
        own = _latest(own, slot=[*keys, date], recorded_at=recorded_at)
    changes = [{k: r[k] for k in keys} | {"date": day(r[date]), "seq": 0} | {f: r[f] for f in levels} for r in own]
    within = entry.get("within")
    if within is None:
        return changes
    parent = cast(Mapping[str, object], within)
    parent_keys, parent_date = _names(parent, "keys"), _name(parent, "date")
    paired = keys[: len(parent_keys)]
    dates: dict[Key, set[dt.date]] = defaultdict(set)
    for p in visible(parents, recorded_at=_optional(parent, "recorded_at"), as_of=as_of):
        dates[_key(p, parent_keys)].add(day(p[parent_date]))
    held = {(_key(r, keys), day(r[date])) for r in own}
    out: list[Row] = []
    for r, change in zip(own, changes, strict=True):
        out.append(change | {"stopped": False})
        later = [d for d in dates.get(_key(r, paired), set()) if d > day(r[date])]
        if later and (_key(r, keys), min(later)) not in held:
            out.append(change | {"date": min(later), "stopped": True})
    return out


def without_repeats(rows: Iterable[Mapping[str, object]], *, keys: Sequence[str], levels: Sequence[str]) -> list[Row]:
    """Day-level rows without each non-stop row whose key's previous row is a non-stop row of equal levels."""
    out: list[Row] = []
    previous: dict[Key, Mapping[str, object]] = {}
    for row in sorted(rows, key=lambda r: (repr(_key(r, keys)), day(r["date"]))):
        before = previous.get(_key(row, keys))
        previous[_key(row, keys)] = row
        repeats = before is not None and not before.get("stopped") and _key(before, levels) == _key(row, levels)
        if row.get("stopped") or not repeats:
            out.append(dict(row))
    return out


def canon(rows: Iterable[Mapping[str, object]], *, without: Sequence[str] = ()) -> list[list[tuple[str, object]]]:
    """The rows in a fixed order with dates, numbers and field order normalised, for comparing as multisets."""
    normal = [sorted((k, _normal(v)) for k, v in r.items() if k not in without) for r in rows]
    return sorted(normal, key=repr)


def _day_level(
    rows: Iterable[Mapping[str, object]], *, entry: Mapping[str, object], carried: Sequence[str], as_of: dt.date | None
) -> list[list[Row]]:
    """The day-level rows of each key and day, in key and day order, under the output names."""
    keys, levels, date, seq = _names(entry, "keys"), _names(entry, "levels"), _name(entry, "date"), _name(entry, "seq")
    stopped = _optional(entry, "stopped")
    by_day: dict[tuple[Key, dt.date], list[Row]] = defaultdict(list)
    for r in visible(rows, recorded_at=_optional(entry, "recorded_at"), as_of=as_of):
        by_day[(_key(r, keys), day(r[date]))].append(r)
    last: dict[Key, list[list[Row]]] = defaultdict(list)
    for (key, on), day_rows in sorted(by_day.items(), key=lambda item: (repr(item[0][0]), item[0][1])):
        highest = max(_number(r[seq]) for r in day_rows)
        kept: list[Row] = []
        for r in day_rows:
            if _number(r[seq]) == highest:
                row = {k: r[k] for k in keys} | {"date": on, "seq": r[seq]} | {f: r[f] for f in [*levels, *carried]}
                kept.append(row | ({} if stopped is None else {"stopped": bool(r[stopped])}))
        last[key].append(kept)
    out: list[list[Row]] = []
    for key_days in last.values():
        for i, day_rows in enumerate(key_days):
            before = key_days[i - 1] if i else []
            closes = bool(before) and not any(r.get("stopped") for r in before)
            live = [r for r in day_rows if closes or not r.get("stopped")]
            if live:
                out.append(live)
    return out


def _names(entry: Mapping[str, object], field: str) -> list[str]:
    names = entry[field]
    assert isinstance(names, list), field
    return [str(n) for n in cast(list[object], names)]


def _name(entry: Mapping[str, object], field: str) -> str:
    return str(entry[field])


def _optional(entry: Mapping[str, object], field: str) -> str | None:
    name = entry.get(field)
    return None if name is None else str(name)


def _latest(rows: list[Row], *, slot: Sequence[str], recorded_at: str) -> list[Row]:
    """Per slot, the rows recorded latest (a null is the earliest), ties kept."""

    def rank(row: Row) -> dt.date:
        return dt.date.min if row[recorded_at] is None else day(row[recorded_at])

    latest: dict[Key, dt.date] = {}
    for r in rows:
        latest[_key(r, slot)] = max(rank(r), latest.get(_key(r, slot), dt.date.min))
    return [r for r in rows if rank(r) == latest[_key(r, slot)]]


def _key(row: Mapping[str, object], fields: Sequence[str]) -> Key:
    return tuple(_normal(row[f]) for f in fields)


def day(value: object) -> dt.date:
    """A date, the day of a timestamp, or an ISO date string as a date."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value)[:10])


def _number(value: object) -> float:
    assert isinstance(value, int | float | Decimal), value
    return float(value)


def _normal(value: object) -> object:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int | float | Decimal):
        return float(value)
    return day(value)
