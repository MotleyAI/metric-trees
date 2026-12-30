"""Table-shape transforms: query-backed datasets between state intervals and a change log, from named fields."""

from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field
from slayer.async_utils import run_sync  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.core.models import SlayerDataset  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
from slayer.storage.yaml_storage import YAMLStorage  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed

from metric_trees.source.contract import AS_OF, AS_OF_PLACEHOLDER, NO_CUTOFF, VALID_FROM, VALID_TO, Json, JsonObject
from metric_trees.source.run import fields_of

DATE, SEQ, STOPPED = "date", "seq", "stopped"


class _Entry(BaseModel):
    """What every transform names: the dataset it writes, the one it reads, and that one's fields."""

    name: str
    dataset: str
    keys: list[str]
    levels: list[str]
    recorded_at: str | None = None

    def _definition(self, *, datasource: str, stages: list[JsonObject]) -> JsonObject:
        del stages[-1]["name"]
        queries: list[Json] = [*stages]
        definition: JsonObject = {"name": self.name, "data_source": datasource, "source_queries": queries}
        if self.recorded_at is not None:
            definition["query_variables"] = {AS_OF: NO_CUTOFF}
        return definition

    def _visible(self) -> list[str]:
        """The filter keeping the rows recorded by `as_of`."""
        if self.recorded_at is None:
            return []
        column = f"{self.dataset}.{self.recorded_at}"
        return [f"{column} IS NULL OR {column} <= '{AS_OF_PLACEHOLDER}'"]


class IntervalsToChanges(_Entry):
    """Intervals → change log: a change row per interval start, and a stop row where none starts at an end."""

    kind: Literal["intervals_to_changes"] = "intervals_to_changes"
    start: str
    end: str
    stops: bool = True

    def named(self) -> list[str]:
        """Every source field the entry names."""
        return [*self.keys, self.start, self.end, *self.levels, *_some(self.recorded_at)]

    def kept(self) -> list[str]:
        """The source fields that keep their names in the output."""
        return [*self.keys, *self.levels]

    def generated(self) -> list[str]:
        return [DATE, SEQ, *([STOPPED] if self.stops else [])]

    def output(self) -> list[str]:
        return [*self.keys, *self.generated(), *self.levels]

    def definition(self, *, datasource: str) -> JsonObject:
        source, kept = self.dataset, self.kept()
        end, rank, following = _fresh("interval_end", "latest_rank", "next_start", taken=[*kept, *self.generated()])
        start_day, end_day = _day(f"{source}.{self.start}"), _day(f"{source}.{self.end}")
        dimensions: list[Json] = [*_columns(source, kept), _as(start_day, DATE), _as(end_day, end)]
        held = [*kept, DATE, end]
        stages = [
            _stage(
                name="visible",
                over=source,
                dimensions=dimensions,
                filters=[*self._visible(), f"{end_day} IS NULL OR {end_day} > {start_day}"],
            )
        ]
        over = "visible"
        if self.recorded_at is not None:
            slot = [*(f"{source}.{k}" for k in self.keys), start_day]
            latest = f"RANK() {_window(partition=slot, order=f'{source}.{self.recorded_at} DESC NULLS LAST')}"
            dimensions.append(_as(latest, rank))
            stages.append(
                _stage(name="latest", over=over, dimensions=_columns(over, held), filters=[f"{over}.{rank} = 1"])
            )
            over = "latest"
        if not self.stops:
            stages.append(_stage(name="changes", over=over, dimensions=self._row(over=over, date=DATE, stopped=None)))
            return self._definition(datasource=datasource, stages=stages)
        lead = f"LEAD({over}.{DATE}) {_window(partition=[f'{over}.{k}' for k in self.keys], order=f'{over}.{DATE}')}"
        ordered = "ordered"
        union: JsonObject = {"name": "rows", "operation": "union", "all": True, "inputs": ["changes", "ends"]}
        stages += [
            _stage(name=ordered, over=over, dimensions=[*_columns(over, held), _as(lead, following)]),
            _stage(name="changes", over=ordered, dimensions=self._row(over=ordered, date=DATE, stopped="FALSE")),
            _stage(
                name="ends",
                over=ordered,
                dimensions=self._row(over=ordered, date=end, stopped="TRUE"),
                filters=[
                    f"{ordered}.{end} IS NOT NULL",
                    f"{ordered}.{following} IS NULL OR {ordered}.{following} <> {ordered}.{end}",
                ],
            ),
            union,
            _stage(name="out", over="rows", dimensions=_columns("rows", self.output())),
        ]
        return self._definition(datasource=datasource, stages=stages)

    def _row(self, *, over: str, date: str, stopped: str | None) -> list[Json]:
        """An output row dated by the stage's `date` column."""
        flag = [] if stopped is None else [_as(stopped, STOPPED)]
        return [
            *_columns(over, self.keys),
            _as(f"{over}.{date}", DATE),
            _as("0", SEQ),
            *flag,
            *_columns(over, self.levels),
        ]


class _Changes(_Entry):
    """A change log's fields, and its day-level stages."""

    date: str
    seq: str
    stopped: str | None = None

    def _named(self) -> list[str]:
        return [*self.keys, self.date, self.seq, *self.levels, *_some(self.stopped), *_some(self.recorded_at)]

    def _day_fields(self) -> list[str]:
        return [DATE, SEQ, *([] if self.stopped is None else [STOPPED])]

    def _day_stages(self, *, carried: Sequence[str]) -> list[JsonObject]:
        """Stages ending in `days`: the last row per keys and day, without a stop that closes nothing."""
        source, kept = self.dataset, [*self.keys, *self.levels, *carried]
        rank, before = _fresh("day_rank", "previous_stopped", taken=[*kept, DATE, SEQ, STOPPED, VALID_FROM, VALID_TO])
        day = _day(f"{source}.{self.date}")
        partition = [*(f"{source}.{k}" for k in self.keys), day]
        dimensions: list[Json] = [*_columns(source, kept), _as(day, DATE), _as(f"{source}.{self.seq}", SEQ)]
        if self.stopped is not None:
            dimensions.append(_as(f"COALESCE({source}.{self.stopped}, FALSE)", STOPPED))
        dimensions.append(_as(f"RANK() {_window(partition=partition, order=f'{source}.{self.seq} DESC')}", rank))
        visible = _stage(name="visible", over=source, dimensions=dimensions, filters=self._visible())
        out = [*self.keys, *self._day_fields(), *self.levels, *carried]
        last = [f"visible.{rank} = 1"]
        if self.stopped is None:
            return [visible, _stage(name="days", over="visible", dimensions=_columns("visible", out), filters=last)]
        window = _window(partition=[f"visible.{k}" for k in self.keys], order=f"visible.{DATE}")
        lag = _as(f"LAG(visible.{STOPPED}) {window}", before)
        return [
            visible,
            _stage(name="last", over="visible", dimensions=[*_columns("visible", out), lag], filters=last),
            _stage(
                name="days",
                over="last",
                dimensions=_columns("last", out),
                filters=[f"NOT last.{STOPPED} OR NOT last.{before}"],
            ),
        ]


class ChangesToDays(_Changes):
    """Change log → day level: the last row per keys and day."""

    kind: Literal["changes_to_days"] = "changes_to_days"

    def named(self) -> list[str]:
        """Every source field the entry names."""
        return self._named()

    def kept(self) -> list[str]:
        """The source fields that keep their names in the output."""
        return [*self.keys, *self.levels]

    def generated(self) -> list[str]:
        return self._day_fields()

    def output(self) -> list[str]:
        return [*self.keys, *self.generated(), *self.levels]

    def definition(self, *, datasource: str) -> JsonObject:
        return self._definition(datasource=datasource, stages=self._day_stages(carried=[]))


class ChangesToIntervals(_Changes):
    """Change log → intervals: day-level rows merged while their levels stay equal."""

    kind: Literal["changes_to_intervals"] = "changes_to_intervals"
    carried: list[str] = []

    def named(self) -> list[str]:
        """Every source field the entry names."""
        return [*self._named(), *self.carried]

    def kept(self) -> list[str]:
        """The source fields that keep their names in the output."""
        return [*self.keys, *self.levels, *self.carried]

    def generated(self) -> list[str]:
        """The output's generated fields, and the day-level ones made on the way."""
        return [VALID_FROM, VALID_TO, *self._day_fields()]

    def output(self) -> list[str]:
        return [*self.keys, VALID_FROM, VALID_TO, *self.levels, *self.carried]

    def definition(self, *, datasource: str) -> JsonObject:
        kept = [*self.levels, *self.carried]
        held = [*self.keys, *self._day_fields(), *kept]
        (opens,) = _fresh("opens", taken=[*self.kept(), DATE, SEQ, STOPPED, VALID_FROM, VALID_TO])
        window = _window(partition=[f"days.{k}" for k in self.keys], order=f"days.{DATE}")
        breaks = [f"LAG(days.{DATE}) {window} IS NULL"]
        if self.stopped is not None:
            breaks += [f"days.{STOPPED}", f"LAG(days.{STOPPED}) {window}"]
        breaks += [f"days.{f} IS DISTINCT FROM LAG(days.{f}) {window}" for f in self.levels]
        flag = f"CASE WHEN {' OR '.join(f'({b})' for b in breaks)} THEN 1 ELSE 0 END"
        ends = _window(partition=[f"flagged.{k}" for k in self.keys], order=f"flagged.{DATE}")
        stages = [
            *self._day_stages(carried=self.carried),
            _stage(name="flagged", over="days", dimensions=[*_columns("days", held), _as(flag, opens)]),
            _stage(
                name="opened",
                over="flagged",
                dimensions=[*_columns("flagged", held), _as(f"LEAD(flagged.{DATE}) {ends}", VALID_TO)],
                filters=[f"flagged.{opens} = 1"],
            ),
            _stage(
                name="intervals",
                over="opened",
                dimensions=[
                    *_columns("opened", self.keys),
                    _as(f"opened.{DATE}", VALID_FROM),
                    f"opened.{VALID_TO}",
                    *_columns("opened", kept),
                ],
                filters=[] if self.stopped is None else [f"NOT opened.{STOPPED}"],
            ),
        ]
        definition = self._definition(datasource=datasource, stages=stages)
        keys: list[Json] = [*self.keys]
        definition["range_keys"] = [{"key": keys, "start": VALID_FROM, "end": VALID_TO}]
        return definition


type Transform = Annotated[IntervalsToChanges | ChangesToDays | ChangesToIntervals, Field(discriminator="kind")]


def intervals_to_changes(*, storage: str | Path, datasource: str, entry: IntervalsToChanges) -> None:
    """Write the entry's intervals → change log dataset into the store."""
    _write(storage=storage, datasource=datasource, entry=entry)


def changes_to_days(*, storage: str | Path, datasource: str, entry: ChangesToDays) -> None:
    """Write the entry's change log → day level dataset into the store."""
    _write(storage=storage, datasource=datasource, entry=entry)


def changes_to_intervals(*, storage: str | Path, datasource: str, entry: ChangesToIntervals) -> None:
    """Write the entry's change log → intervals dataset into the store."""
    _write(storage=storage, datasource=datasource, entry=entry)


def check_entry(*, entry: Transform, fields: Collection[str] | None) -> None:
    """Refuse an entry that cannot be written over a source with these fields (None: they cannot be told)."""
    what = f"Transform {entry.name!r}"
    if entry.name == entry.dataset:
        raise ValueError(f"{what} is named like the dataset it reads")
    if not entry.keys:
        raise ValueError(f"{what} names no key")
    named = entry.named()
    twice = sorted({f for f in named if named.count(f) > 1})
    if twice:
        raise ValueError(f"{what} names {twice} more than once")
    taken = sorted(set(entry.kept()) & set(entry.generated()))
    if taken:
        raise ValueError(f"{what} generates {taken}: no key, level or carried field can have that name")
    unknown = [] if fields is None else [f for f in named if f not in fields]
    if unknown:
        raise ValueError(f"{what} names field(s) {unknown} that dataset {entry.dataset!r} does not have")


def _write(*, storage: str | Path, datasource: str, entry: Transform) -> None:
    store = YAMLStorage(base_dir=str(storage), embeddings=False)
    source = run_sync(store.get_dataset(entry.dataset))
    if source is None:
        raise ValueError(f"Transform {entry.name!r} reads {entry.dataset!r}, which the store does not hold")
    check_entry(entry=entry, fields=fields_of(source))
    run_sync(store.save_dataset(SlayerDataset.model_validate(entry.definition(datasource=datasource))))


def _stage(*, name: str, over: str, dimensions: list[Json], filters: Sequence[str] = ()) -> JsonObject:
    stage: JsonObject = {"name": name, "population": over, "distinct_dimension_values": False, "dimensions": dimensions}
    if filters:
        stage["filters"] = [*filters]
    return stage


def _columns(over: str, names: Sequence[str]) -> list[Json]:
    return [f"{over}.{n}" for n in names]


def _as(expression: str, alias: str) -> JsonObject:
    return {"field": expression, "alias": alias}


def _day(column: str) -> str:
    return f"CAST({column} AS DATE)"


def _window(*, partition: Sequence[str], order: str) -> str:
    return f"OVER (PARTITION BY {', '.join(partition)} ORDER BY {order})"


def _fresh(*names: str, taken: Collection[str]) -> list[str]:
    """The names, each lengthened until no field has it."""
    out: list[str] = []
    for name in names:
        while name in taken:
            name += "_"
        out.append(name)
    return out


def _some(name: str | None) -> list[str]:
    return [] if name is None else [name]
