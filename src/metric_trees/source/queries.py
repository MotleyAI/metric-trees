"""The reader's SLayer query lists over the contract datasets, built from the machine."""

from collections.abc import Callable
from typing import final

from metric_trees.models import FX_RATES, Grain, Level, LookupTable, StateMachine
from metric_trees.source.contract import (
    ACCOUNTS,
    BOOKED_VALUE,
    CURRENCY,
    LINES,
    RATE,
    RECORDED_AT,
    VALID_FROM,
    VALID_TO,
    Json,
    JsonObject,
)

Query = JsonObject
FOUND = "found"  # suffix of the column telling whether a lookup row joined
KEY_PREFIX, COLUMN_PREFIX = "key__", "col__"
AND = " AND "
STEP_DATE = "k.date"
MIX_DATE = "g.date"  # the step date in a key-mix query
STEP_KEY = ["k.account", "k.line", STEP_DATE, "k.seq"]
_LINE_KEY = ["account", "line", "date", "seq"]


def lookup_column(*, table: str, name: str) -> str:
    """A spine column holding a lookup table's column, or FOUND."""
    return f"{table}__{name}"


@final
class Queries:
    """Query lists over one machine's contract datasets."""

    def __init__(self, *, machine: StateMachine, booked_value: bool):
        self.machine = machine
        self.accounts = ACCOUNTS
        self.lines = LINES
        self.tables = {t.name: t.name for t in machine.tables}
        self.account_attributes = [a.name for a in machine.attributes_at(Level.ACCOUNT)]
        self.line_attributes = [a.name for a in machine.attributes_at(Level.LINE)]
        self.terms = [t.name for t in machine.input_terms]
        self.booked_value = booked_value
        self.levels = {a.name: a.level for a in machine.attributes}

    def ties(self, *, rates: bool = False) -> list[tuple[str, list[str], Query]]:
        """(what, grouping fields, query) per change log and lookup table, and the rates when `rates` and the machine
        names a currency: groups of more than one visible row."""
        out = [
            ("account", ["account", "date", "seq"], self.accounts),
            ("line", ["account", "line", "date", "seq"], self.lines),
        ]
        out += [
            (t.name, [*t.keys, *([VALID_FROM] if t.dated else [])], self.tables[t.name]) for t in self.machine.tables
        ]
        if rates and self.machine.currency is not None:
            out.append((FX_RATES, [CURRENCY, VALID_FROM], FX_RATES))
        return [
            (
                what,
                fields,
                {
                    "population": dataset,
                    "dimensions": [f"{dataset}.{f}" for f in fields],
                    "metrics": [{"metric": f"count({dataset}.*)", "alias": "rows"}],
                    "filters": ["rows > 1"],
                },
            )
            for what, fields, dataset in out
        ]

    def nulls(self, *, rates: bool = False) -> list[tuple[str, list[str], list[str], Query]]:
        """(dataset, fields, required fields, query) per change log and lookup table, and the rates when `rates` and
        the machine names a currency: rows with a null required one."""
        account, line = ["account", "date", "seq", "state"], ["account", "line", "date", "seq", "stopped"]
        out = [(self.accounts, account, account), (self.lines, line, line)]
        for t in self.machine.tables:
            required = [*([VALID_FROM] if t.dated else []), *t.columns]
            out.append((self.tables[t.name], [*t.keys, *required], required))
        if rates and self.machine.currency is not None:
            fields = [CURRENCY, VALID_FROM, RATE]
            out.append((FX_RATES, fields, fields))
        return [
            (
                dataset,
                fields,
                required,
                {
                    "population": dataset,
                    "dimensions": [f"{dataset}.{f}" for f in fields],
                    "metrics": [{"metric": f"count({dataset}.*)", "alias": "rows"}],
                    "filters": [" OR ".join(f"{dataset}.{f} IS NULL" for f in required)],
                },
            )
            for dataset, fields, required in out
            if required
        ]

    def account_changes(self) -> Query:
        fields = ["account", "date", "seq", "state", *self.account_attributes]
        return {
            "population": self.accounts,
            "dimensions": [f"{self.accounts}.{f}" for f in fields],
            "distinct_dimension_values": False,
            "order": _order(self.accounts, "account", "date", "seq"),
        }

    def spine(self) -> list[Query]:
        """One row per account, line, date and seq of every step, with levels and lookups after it."""
        return [*self._spine_stages(), self._spine(name=None)]

    def period_spine(self) -> list[Query]:
        """One row per account, line and period start of every period step, with levels and lookups at period end."""
        return [*self._period_stages(), self._period_spine(name=None)]

    def combinations(self, table: LookupTable) -> list[Query]:
        """The table's rows at every mix of before and after keys, for the steps that change its keys."""
        return self._mixes(table=table, spine=[*self._spine_stages(), self._spine(name="spine")], period=False)

    def period_combinations(self, table: LookupTable, *, starting: bool) -> list[Query]:
        """The table's rows at every mix of a period step's before and after keys, in effect at period end, or the
        starting rows of a dated table: in effect the day before the period, else the earliest start inside it. For
        the steps that change its keys, or every step of a present line for a dated table."""
        spine = [*self._period_stages(), self._period_spine(name="spine")]
        return self._mixes(table=table, spine=spine, period=True, starting=starting)

    def _mixes(self, *, table: LookupTable, spine: list[Query], period: bool, starting: bool = False) -> list[Query]:
        keys = table.keys
        lag = "PARTITION BY spine.account, spine.line ORDER BY spine.date, spine.seq"
        lagged: Query = {
            "name": "lagged",
            "population": "spine",
            "dimensions": [
                *(f"spine.{f}" for f in ["account", "line", "date", "seq", "stopped", *keys]),
                *({"field": f"LAG(spine.{k}) OVER ({lag})", "alias": f"prev_{k}"} for k in keys),
                {"field": f"LAG(spine.stopped) OVER ({lag})", "alias": "prev_stopped"},
            ],
            "distinct_dimension_values": False,
        }
        on = [f"(t.{k} = g.{k} OR t.{k} = g.prev_{k})" for k in keys]
        grain = self.machine.grain
        if table.dated and not period:
            on.append(_band(day=MIX_DATE, row="t"))
        elif table.dated:
            band = _band_at_start if starting else _band_at_end
            on.append(band(period=MIX_DATE, row="t", grain=grain))
        filters: list[Json] = ["NOT g.stopped", "NOT g.prev_stopped"]
        if keys and not (period and table.dated):
            filters.append(" OR ".join(f"g.{k} <> g.prev_{k}" for k in keys))
        dimensions: list[Json] = [
            "g.account",
            "g.line",
            MIX_DATE,
            "g.seq",
            *({"field": f"t.{k}", "alias": f"{KEY_PREFIX}{k}"} for k in keys),
            *({"field": f"t.{c}", "alias": f"{COLUMN_PREFIX}{c}"} for c in table.columns),
        ]
        population: Query = {
            "dataset": "lagged",
            "alias": "g",
            "joins": [{"type": "inner", "dataset": self.tables[table.name], "alias": "t", "on": _all(on)}],
        }
        if not starting:
            final: Query = {
                "population": population,
                "dimensions": dimensions,
                "filters": filters,
                "distinct_dimension_values": False,
            }
            return [*spine, lagged, final]
        over = ", ".join(["g.account", "g.line", MIX_DATE, *(f"t.{k}" for k in keys)])
        rank = f"ROW_NUMBER() OVER (PARTITION BY {over} ORDER BY t.{VALID_FROM})"
        ranked: Query = {
            "name": "ranked",
            "population": population,
            "dimensions": [*dimensions, {"field": rank, "alias": "rank"}],
            "filters": filters,
            "distinct_dimension_values": False,
        }
        names = ["account", "line", "date", "seq", *(f"{KEY_PREFIX}{k}" for k in keys)]
        names += [f"{COLUMN_PREFIX}{c}" for c in table.columns]
        first: Query = {
            "population": "ranked",
            "dimensions": [f"ranked.{n}" for n in names],
            "filters": ["ranked.rank = 1"],
            "distinct_dimension_values": False,
        }
        return [*spine, lagged, ranked, first]

    def _spine_stages(self) -> list[Query]:
        l_, a_ = self.lines, self.accounts
        line_fields = ["account", "line", "date", "seq", "stopped", *self._booked(), *self.terms, *self.line_attributes]
        stages: list[Query] = [
            _spans(name="lsp", dataset=l_, fields=line_fields, partition=["account", "line"]),
            _spans(
                name="asp",
                dataset=a_,
                fields=["account", "date", "seq", "state", *self.account_attributes],
                partition=["account"],
            ),
            {"name": "pairs", "population": "lsp", "dimensions": ["lsp.account", "lsp.line"]},
            {
                "name": "line_keys",
                "population": "lsp",
                "dimensions": ["lsp.account", "lsp.line", "lsp.date", "lsp.seq"],
                "distinct_dimension_values": False,
            },
            {
                "name": "account_keys",
                "population": {
                    "dataset": "asp",
                    "alias": "a",
                    "joins": [{"type": "inner", "dataset": "pairs", "alias": "p", "on": "a.account = p.account"}],
                },
                "dimensions": ["a.account", "p.line", "a.date", "a.seq"],
                "distinct_dimension_values": False,
            },
            {"name": "entity_keys", "operation": "union", "inputs": ["line_keys", "account_keys"]},
        ]
        dated = [t for t in self.machine.tables if t.dated]
        dated_keys = sorted({k for t in dated for k in t.keys})
        stages.append(
            {
                "name": "entity",
                "population": {
                    "dataset": "entity_keys",
                    "alias": "k",
                    "joins": [
                        {"type": "inner", "dataset": "lsp", "alias": "l", "on": _in_effect(row="l", entity="line")},
                        {"type": "left", "dataset": "asp", "alias": "a", "on": _in_effect(row="a", entity="account")},
                    ],
                },
                "dimensions": [
                    *STEP_KEY,
                    {"field": "l.stopped", "alias": "stopped"},
                    *({"field": f"{self._alias(k)}.{k}", "alias": k} for k in dated_keys),
                ],
                "filters": ["NOT l.stopped OR (l.date = k.date AND l.seq = k.seq)"],
                "distinct_dimension_values": False,
            }
        )
        stages.append(
            {
                "name": "entity_steps" if dated else "step_keys",
                "population": "entity",
                "dimensions": ["entity.account", "entity.line", "entity.date", "entity.seq"],
                "distinct_dimension_values": False,
            }
        )
        if not dated:
            return stages
        stages.append(
            {
                "name": "spans",
                "population": "entity",
                "dimensions": [
                    *(f"entity.{f}" for f in ["account", "line", "date", "seq", "stopped", *dated_keys]),
                    {
                        "field": "LEAD(entity.date) OVER "
                        + "(PARTITION BY entity.account, entity.line ORDER BY entity.date, entity.seq)",
                        "alias": "next_date",
                    },
                ],
                "distinct_dimension_values": False,
            }
        )
        names: list[str] = []
        for i, table in enumerate(dated):
            on = [f"t.{k} = s.{k}" for k in table.keys]
            on += [f"t.{VALID_FROM} > s.date", f"(s.next_date IS NULL OR t.{VALID_FROM} <= s.next_date)"]
            names.append(f"table_steps_{i}")
            stages.append(
                {
                    "name": names[-1],
                    "population": {
                        "dataset": "spans",
                        "alias": "s",
                        "joins": [{"type": "inner", "dataset": self.tables[table.name], "alias": "t", "on": _all(on)}],
                    },
                    "dimensions": [
                        "s.account",
                        "s.line",
                        {"field": f"t.{VALID_FROM}", "alias": "date"},
                        {"field": "-1", "alias": "seq"},
                    ],
                    "filters": ["NOT s.stopped"],
                }
            )
        inputs: list[Json] = ["entity_steps", *names]
        return [*stages, {"name": "step_keys", "operation": "union", "inputs": inputs}]

    def _period_stages(self) -> list[Query]:
        """The event step keys bucketed into period starts, and each period step's levels and lookups at period end,
        with whether the line was stopped at the end of its previous period step."""
        trunc = _trunc(self.machine.grain)
        keys: Query = {
            "name": "period_keys",
            "population": "step_keys",
            "dimensions": [
                "step_keys.account",
                "step_keys.line",
                {"field": trunc("step_keys.date"), "alias": "date"},
                {"field": "0", "alias": "seq"},
            ],
        }
        levels = self._spine(name="period_levels", period=True)
        assert isinstance(levels["dimensions"], list)
        previous = "LAG(l.stopped) OVER (PARTITION BY k.account, k.line ORDER BY k.date)"
        levels["dimensions"].append({"field": previous, "alias": "prev_stopped"})
        return [*self._spine_stages(), keys, levels]

    def _period_spine(self, *, name: str | None) -> Query:
        """The period steps, without a stop of a line not present at the end of its previous period step."""
        query: Query = {
            "population": "period_levels",
            "dimensions": [f"period_levels.{c}" for c in self._spine_columns()],
            "filters": ["NOT (period_levels.stopped AND COALESCE(period_levels.prev_stopped, TRUE))"],
            "distinct_dimension_values": False,
        }
        if name is None:
            query["order"] = _order("period_levels", "account", "line", "date")
        else:
            query["name"] = name
        return query

    def _spine_columns(self) -> list[str]:
        columns = ["account", "line", "date", "seq", "state", "stopped", *self._booked(), *self.terms]
        columns += [*self.account_attributes, *self.line_attributes]
        for table in self.machine.tables:
            columns += [lookup_column(table=table.name, name=n) for n in [FOUND, *table.columns]]
        return columns

    def _spine(self, *, name: str | None, period: bool = False) -> Query:
        """The levels and lookups after each step key, or at the end of each period key's period."""
        grain = self.machine.grain if period else None
        joins: list[Json] = [
            {"type": "inner", "dataset": "lsp", "alias": "l", "on": _in_effect(row="l", entity="line", grain=grain)},
            {"type": "left", "dataset": "asp", "alias": "a", "on": _in_effect(row="a", entity="account", grain=grain)},
        ]
        dimensions: list[Json] = [
            *STEP_KEY,
            {"field": "a.state", "alias": "state"},
            {"field": "l.stopped", "alias": "stopped"},
            *({"field": f"l.{f}", "alias": f} for f in [*self._booked(), *self.terms]),
            *(
                {"field": f"{self._alias(a)}.{a}", "alias": a}
                for a in [*self.account_attributes, *self.line_attributes]
            ),
        ]
        for i, table in enumerate(self.machine.tables):
            alias = f"t{i}"
            on = [f"{alias}.{k} = {self._alias(k)}.{k}" for k in table.keys]
            if table.dated:
                band = (
                    _band(day=STEP_DATE, row=alias)
                    if grain is None
                    else _band_at_end(period=STEP_DATE, row=alias, grain=grain)
                )
                on.append(band)
            joins.append({"type": "left", "dataset": self.tables[table.name], "alias": alias, "on": _all(on)})
            found = lookup_column(table=table.name, name=FOUND)
            dimensions.append({"field": f"{alias}.{_held(table)}", "alias": found})
            for c in table.columns:
                dimensions.append({"field": f"{alias}.{c}", "alias": lookup_column(table=table.name, name=c)})
        query: Query = {
            "population": {"dataset": "period_keys" if period else "step_keys", "alias": "k", "joins": joins},
            "dimensions": dimensions,
            "distinct_dimension_values": False,
        }
        if name is None:
            query["order"] = _order("k", "account", "line", "date", "seq")
        else:
            query["name"] = name
        return query

    def _alias(self, attribute: str) -> str:
        return "a" if self.levels[attribute] is Level.ACCOUNT else "l"

    def _booked(self) -> list[str]:
        return [BOOKED_VALUE] if self.booked_value else []


def currency_rates(*, currency: str, recorded_at: bool) -> list[Query]:
    """Each account's distinct currency codes, left-joined to every visible `fx_rates` row of the code."""
    a = ACCOUNTS
    rate_fields = [VALID_FROM, RATE, *([RECORDED_AT] if recorded_at else [])]
    return [
        {
            "name": "codes",
            "population": a,
            "dimensions": [f"{a}.account", {"field": f"{a}.{currency}", "alias": CURRENCY}],
        },
        {
            "population": {
                "dataset": "codes",
                "alias": "c",
                "joins": [{"type": "left", "dataset": FX_RATES, "alias": "r", "on": f"r.{CURRENCY} = c.{CURRENCY}"}],
            },
            "dimensions": ["c.account", f"c.{CURRENCY}", *(f"r.{f}" for f in rate_fields)],
            "distinct_dimension_values": False,
        },
    ]


def attribute_changes(*, machine: StateMachine, attribute: str) -> Query:
    """The changes of one attribute: per account change, or per line change with its stop flag."""
    level = next(a.level for a in machine.attributes if a.name == attribute)
    dataset, fields = (ACCOUNTS, ["account", "date", "seq"]) if level is Level.ACCOUNT else (LINES, _LINE_KEY)
    flags = [] if level is Level.ACCOUNT else ["stopped"]
    return {
        "population": dataset,
        "dimensions": [f"{dataset}.{f}" for f in [*fields, *flags, attribute]],
        "distinct_dimension_values": False,
        "order": _order(dataset, *fields),
    }


def _spans(*, name: str, dataset: str, fields: list[str], partition: list[str]) -> Query:
    """The dataset's rows with the key of the entity's next row."""
    over = f"PARTITION BY {', '.join(f'{dataset}.{p}' for p in partition)} ORDER BY {dataset}.date, {dataset}.seq"
    return {
        "name": name,
        "population": dataset,
        "dimensions": [
            *(f"{dataset}.{f}" for f in fields),
            {"field": f"LEAD({dataset}.date) OVER ({over})", "alias": "next_date"},
            {"field": f"LEAD({dataset}.seq) OVER ({over})", "alias": "next_seq"},
        ],
        "distinct_dimension_values": False,
    }


def _in_effect(*, row: str, entity: str, grain: Grain | None = None) -> str:
    """Row `row` of the entity is the one in effect at the step key `k`: its key ≤ k < the next row's key; with a
    grain, at the end of the period starting on `k.date`."""
    same = f"k.account = {row}.account" + (f" AND k.line = {row}.line" if entity == "line" else "")
    if grain is not None:
        trunc = _trunc(grain)
        ends = f"({row}.next_date IS NULL OR {trunc(f'{row}.next_date')} > k.date)"
        return f"{same} AND {trunc(f'{row}.date')} <= k.date AND {ends}"
    starts = "(k.date > {r}.date OR (k.date = {r}.date AND k.seq >= {r}.seq))"
    ends = "({r}.next_date IS NULL OR k.date < {r}.next_date OR (k.date = {r}.next_date AND k.seq < {r}.next_seq))"
    return f"{same} AND {starts.format(r=row)} AND {ends.format(r=row)}"


def _band(*, day: str, row: str) -> str:
    """The dated lookup row `row` applies on `day`."""
    return f"{day} >= {row}.{VALID_FROM} AND ({row}.{VALID_TO} IS NULL OR {day} < {row}.{VALID_TO})"


def _band_at_end(*, period: str, row: str, grain: Grain) -> str:
    """The dated lookup row `row` applies on the last day of the period starting on `period`."""
    trunc = _trunc(grain)
    ends = f"({row}.{VALID_TO} IS NULL OR {trunc(f'{row}.{VALID_TO}')} > {period})"
    return f"{trunc(f'{row}.{VALID_FROM}')} <= {period} AND {ends}"


def _band_at_start(*, period: str, row: str, grain: Grain) -> str:
    """The dated lookup row `row` applies on the day before the period starting on `period`, or starts inside it."""
    start = _trunc(grain)(f"{row}.{VALID_FROM}")
    before = f"{start} < {period} AND ({row}.{VALID_TO} IS NULL OR {row}.{VALID_TO} >= {period})"
    return f"(({before}) OR {start} = {period})"


def _trunc(grain: Grain) -> Callable[[str], str]:
    """SLayer's bucket of a date to the start of its period."""
    return lambda field: f"date_trunc('{grain.value}', {field})"


def _all(conditions: list[str]) -> str:
    """The conditions' conjunction; none join every row, as for a keyless undated table."""
    return AND.join(conditions) or "TRUE"


def _held(table: LookupTable) -> str:
    """A field every row of the table holds: a key, else the start of a dated table, else a column."""
    return [*table.keys, *([VALID_FROM] if table.dated else []), *table.columns][0]


def _order(prefix: str, *fields: str) -> list[Json]:
    return [{"field": f"{prefix}.{f}", "direction": "asc"} for f in fields]
