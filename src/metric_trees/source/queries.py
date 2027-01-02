"""The reader's SLayer query lists over the contract datasets, built from the machine."""

from typing import final

from metric_trees.models import FX_RATES, LEVELS, Level, LookupTable, StateMachine
from metric_trees.source.contract import (
    ACCOUNTS,
    BOOKED_VALUE,
    CURRENCY,
    LINE_CHANGED,
    LINES,
    NEXT_DATE,
    NEXT_SEQ,
    RATE,
    RECORDED_AT,
    VALID_FROM,
    VALID_TO,
    Json,
    JsonObject,
    row_edge,
)

Query = JsonObject
FOUND = "found"  # suffix of the column telling whether a lookup row joined
KEY_PREFIX, COLUMN_PREFIX = "key__", "col__"
AND = " AND "
INSTANT = "instant"  # the day a step's rows are in effect: the step date, or its period's last day
MIX_DATE = "g.date"  # the step date in a key-mix query
HOP = "at"  # the step keys' relationship to the `levels` row in effect
PAIR = ["account", "line"]
POINT = [*PAIR, "date", "seq"]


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
        return [*self._spine_stages(), *self._spine(name=None)]

    def period_spine(self) -> list[Query]:
        """One row per account, line and period start of every period step, with levels and lookups at period end."""
        return [*self._period_stages(), self._period_spine(name=None)]

    def combinations(self, table: LookupTable) -> list[Query]:
        """The table's rows at every mix of before and after keys, for the steps that change its keys."""
        return self._mixes(table=table, spine=[*self._spine_stages(), *self._spine(name="spine")], period=False)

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
                *(f"spine.{f}" for f in ["account", "line", "date", "seq", INSTANT, "stopped", *keys]),
                *({"field": f"LAG(spine.{k}) OVER ({lag})", "alias": f"prev_{k}"} for k in keys),
                {"field": f"LAG(spine.stopped) OVER ({lag})", "alias": "prev_stopped"},
            ],
            "distinct_dimension_values": False,
        }
        on = [f"(t.{k} = g.{k} OR t.{k} = g.prev_{k})" for k in keys]
        if table.dated:
            on.append(_band_at_start(row="t") if starting else band(day=f"g.{INSTANT}", row="t"))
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
        # Joined: a step takes the table's rows at its keys before and after, several rows by design.
        population: Query = {
            "dataset": "lagged",
            "alias": "g",
            "joins": [{"type": "inner", "dataset": self.tables[table.name], "alias": "t", "on": all_of(on)}],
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
        """The step keys: the `levels` rows of a line not stopped or holding a line change, then every dated table row
        starting inside a span of a line not stopped."""
        dated = [t for t in self.machine.tables if t.dated]
        stages: list[Query] = [
            {
                "name": "entity_steps" if dated else "step_keys",
                "population": LEVELS,
                "dimensions": [f"{LEVELS}.{f}" for f in POINT],
                "filters": [f"NOT {LEVELS}.stopped OR {LEVELS}.{LINE_CHANGED}"],
                "distinct_dimension_values": False,
            },
        ]
        if not dated:
            return stages
        names: list[str] = []
        for i, table in enumerate(dated):
            on = [f"t.{k} = s.{k}" for k in table.keys]
            on += [f"t.{VALID_FROM} > s.date", f"(s.{NEXT_DATE} IS NULL OR t.{VALID_FROM} <= s.{NEXT_DATE})"]
            names.append(f"table_steps_{i}")
            join: Query = {"type": "inner", "dataset": self.tables[table.name], "alias": "t", "on": all_of(on)}
            stages.append(
                {
                    "name": names[-1],
                    # Joined: every row of the table starting inside a span is a step.
                    "population": {
                        "dataset": LEVELS,
                        "alias": "s",
                        "joins": [join],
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
        """The event step keys bucketed into period starts with the period's last day, and each period step's levels
        and lookups at period end, with whether the line was stopped at the end of its previous period step."""
        grain = self.machine.grain
        start = f"date_trunc('{grain.value}', step_keys.date)"
        last = f"CAST({start} + INTERVAL {grain.months} MONTH - INTERVAL 1 DAY AS DATE)"
        keys: Query = {
            "name": "period_keys",
            "population": "step_keys",
            "dimensions": [
                "step_keys.account",
                "step_keys.line",
                {"field": start, "alias": "date"},
                {"field": "0", "alias": "seq"},
                {"field": last, "alias": INSTANT},
            ],
        }
        return [*self._spine_stages(), keys, self._levels(period=True)]

    def _levels(self, *, period: bool) -> Query:
        """Each step key with its instant and the levels and lookups in effect then, through the hop into `levels`."""
        k = "period_keys" if period else "step_keys"
        at = f"{k}.{HOP}"
        dimensions: list[Json] = [
            *(f"{k}.{f}" for f in POINT),
            {"field": f"{k}.{INSTANT if period else 'date'}", "alias": INSTANT},
            *({"field": f"{at}.{f}", "alias": f} for f in self._held()),
        ]
        for table in self.machine.tables:
            row = f"{at}.{row_edge(table)}"
            for c in [FOUND, *table.columns]:
                field = _held(table) if c == FOUND else c
                dimensions.append({"field": f"{row}.{field}", "alias": lookup_column(table=table.name, name=c)})
        if period:
            previous = f"LAG({at}.stopped) OVER (PARTITION BY {k}.account, {k}.line ORDER BY {k}.date)"
            dimensions.append({"field": previous, "alias": "prev_stopped"})
        return {
            "name": "period_levels" if period else "step_levels",
            "population": k,
            "extensions": [{"dataset": k, "relationships": [_hop(period=period)]}],
            "dimensions": dimensions,
            "distinct_dimension_values": False,
        }

    def _period_spine(self, *, name: str | None) -> Query:
        """The period steps, without a stop of a line not present at the end of its previous period step."""
        query = self._steps(levels="period_levels", name=name)
        query["filters"] = ["NOT (period_levels.stopped AND COALESCE(period_levels.prev_stopped, TRUE))"]
        return query

    def _held(self) -> list[str]:
        """The levels a step carries."""
        return ["state", "stopped", *self._booked(), *self.terms, *self.account_attributes, *self.line_attributes]

    def _spine(self, *, name: str | None) -> list[Query]:
        return [self._levels(period=False), self._steps(levels="step_levels", name=name)]

    def _steps(self, *, levels: str, name: str | None) -> Query:
        """The levels stage's columns; a named stage keeps the instant, an unnamed one is ordered."""
        columns = [*POINT, *self._held()]
        columns += [lookup_column(table=t.name, name=c) for t in self.machine.tables for c in [FOUND, *t.columns]]
        if name is not None:
            columns.append(INSTANT)
        query: Query = {
            "population": levels,
            "dimensions": [f"{levels}.{c}" for c in columns],
            "distinct_dimension_values": False,
        }
        if name is None:
            query["order"] = _order(levels, *POINT)
        else:
            query["name"] = name
        return query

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
                # Joined: a code has a rate per start date.
                "joins": [{"type": "left", "dataset": FX_RATES, "alias": "r", "on": f"r.{CURRENCY} = c.{CURRENCY}"}],
            },
            "dimensions": ["c.account", f"c.{CURRENCY}", *(f"r.{f}" for f in rate_fields)],
            "distinct_dimension_values": False,
        },
    ]


def attribute_changes(*, machine: StateMachine, attribute: str) -> Query:
    """The changes of one attribute: per account change, or per line change with its stop flag."""
    level = next(a.level for a in machine.attributes if a.name == attribute)
    dataset, fields = (ACCOUNTS, ["account", "date", "seq"]) if level is Level.ACCOUNT else (LINES, POINT)
    flags = [] if level is Level.ACCOUNT else ["stopped"]
    return {
        "population": dataset,
        "dimensions": [f"{dataset}.{f}" for f in [*fields, *flags, attribute]],
        "distinct_dimension_values": False,
        "order": _order(dataset, *fields),
    }


def _hop(*, period: bool) -> Query:
    """The step keys' relationship to the `levels` row in effect at the step's date and seq, or at period grain on
    its instant."""
    if period:
        condition = f"{INSTANT} >= {HOP}.date AND ({HOP}.{NEXT_DATE} IS NULL OR {INSTANT} < {HOP}.{NEXT_DATE})"
    else:
        condition = pair_test(row=HOP)
    return {
        "name": HOP,
        "to": LEVELS,
        "from_columns": [*PAIR],
        "to_columns": [*PAIR],
        "join_type": "inner",
        "condition": condition,
    }


def pair_test(*, row: str) -> str:
    """Row `row`'s (date, seq) ≤ the population's (date, seq) < the row's next change point."""
    starts = f"(date > {row}.date OR (date = {row}.date AND seq >= {row}.seq))"
    ends = f"date < {row}.{NEXT_DATE} OR (date = {row}.{NEXT_DATE} AND seq < {row}.{NEXT_SEQ})"
    return f"{starts} AND ({row}.{NEXT_DATE} IS NULL OR {ends})"


def to_one(*, name: str, to: str, keys: list[str], condition: str | None, join: str) -> Query:
    """A relationship to at most one row; trusted, so rows breaking that repeat the step and are refused."""
    edge: Query = {
        "name": name,
        "to": to,
        "from_columns": [*keys],
        "to_columns": [*keys],
        "join_type": join,
        "cardinality": "many_to_one",
        "trusted": True,
    }
    if condition is not None:
        edge["condition"] = condition
    return edge


def band(*, day: str, row: str) -> str:
    """The dated lookup row `row` applies on `day`."""
    return f"{day} >= {row}.{VALID_FROM} AND ({row}.{VALID_TO} IS NULL OR {day} < {row}.{VALID_TO})"


def _band_at_start(*, row: str) -> str:
    """The dated lookup row `row` applies on the day before step `g`'s period, or starts inside it."""
    before = f"{row}.{VALID_FROM} < {MIX_DATE} AND ({row}.{VALID_TO} IS NULL OR {row}.{VALID_TO} >= {MIX_DATE})"
    inside = f"{row}.{VALID_FROM} >= {MIX_DATE} AND {row}.{VALID_FROM} <= g.{INSTANT}"
    return f"(({before}) OR ({inside}))"


def all_of(conditions: list[str]) -> str:
    """The conditions' conjunction; none join every row, as for a keyless undated table."""
    return AND.join(conditions) or "TRUE"


def _held(table: LookupTable) -> str:
    """A field every row of the table holds: a key, else the start of a dated table, else a column."""
    return [*table.keys, *([VALID_FROM] if table.dated else []), *table.columns][0]


def _order(prefix: str, *fields: str) -> list[Json]:
    return [{"field": f"{prefix}.{f}", "direction": "asc"} for f in fields]
