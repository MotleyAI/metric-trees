## Context

See proposal.md for the motivation. This change stands on DEV-2976, which is planned but was not merged when this
plan was written (its change folder: `openspec/changes/dev-2976-metric-trees-ordered-attribution-of-an/` on branch
`egor/dev-2976-metric-trees-ordered-attribution-of-an`). What this design relies on from it:

- `read_steps(..., period_steps=True)`: at most one step per account and line per period, only in periods in which
  something changed, dated the period's last day; `AccountChange.states` holds the in-period state path.
- `Ledger.period_steps`, kept through translation and grouping.
- Ordered attribution: endogenous key attributes, then endogenous terms, then everything else, so every customer
  cause's amount is at period-start lever terms.
- A period ledger's entries translated at the period's opening rate, else the currency's first rate inside the
  period; openings and closings never use that fallback.
- A missing key mix is valued at the line's ending row; nothing is refused for it.

If DEV-2976 merges with any of these changed, stop and bring the difference to the user before writing tests.

Today `evaluate` refuses any non-sum decomposition, `Actual.value` is a float, `drivers_tree` makes every cause a
leaf, and DuckDB is a dev dependency used only by the example and the tests.

## Goals / Non-Goals

**Goals:**

- Every cell closes as `sign × factors = ledger amount`, with no remainder term.
- One definition of period-start state, in tables any SLayer query can read.
- The split's grouping, strata, cohorts and origins are query dimensions, not code.

**Non-Goals:**

- Any model or modelled baseline; contributions through product nodes; the variance bridge.
- Customer-specific rules and checks.
- A command-line entry for writing the facts or for the split (approved scope cut: the issue asks for none).
- Deriving the availability of options from lookup tables (user decision 10).
- LMDI or any other attribution of a change between two periods (noted for DEV-2974).

## Decisions

### Mechanics

- **Modules.** `facts.py`: `Facts`, `write_facts(*, ledger, storage, target) -> Facts`, `Facts.load(target)`.
  `items.py`: `Item`, `Shape`, `Population`, `PassedThrough`, `items(machine)`. `factors.py`: `FactorType`, `Factor`,
  `Cell`, `Split`, `split(*, facts, by=()) -> Split`. `factor_tree.py`: the factor nodes that `drivers_tree` adds.
  All exported from `metric_trees`. The target holds `facts.duckdb`,
  `facts.json` (the `Facts` model) and `store/`.
- **Models.** `Transition.eligible`, `LineChange.eligible` and `.unit`, `Attribute.eligible`, `.unit` and
  `.options`, `Term.increase` and `.decrease` (a small `Event` model with `eligible` and `unit`). The condition is a
  plain string on the model behind one accessor, so its form can change without touching the split (user: "for
  now"). Name checking at load tokenizes identifiers outside string literals and compares them with the allowed
  names; SLayer keywords and functions are not names. `periods_in_state` and `lines` join `RESERVED_NAMES`.
- **Booked occurrences.** `Ledger.transitions_booked` and `Ledger.line_changes_booked`, filled where
  `_AccountSteps._count` and `_line_changes` tally today; `Counts` is then computed from them, so the two cannot
  disagree.
- **Writing the facts.** Re-read the period step log through `Source.read(period_steps=True)` as of
  `ledger.as_of`; walk accounts and lines per period for the period-start rows (a unit with no step in a period
  keeps its last levels). `takings` rows come from `ledger.period_entries` joined to the booked occurrences and to
  the step diff (direction and quantity of a term, destination of an attribute, choice and quantities of an entry
  line). Prices come from `machine.expression` evaluated at 0 and 1. Rates: `translate._Rates` made public and given
  the period-entry rule as one method, used by both `translate_ledger` and `write_facts`. Tables are written with
  the DuckDB Python client; datasets with `YAMLStorage.save_dataset`, as the scaffold does.
- **Datasets.** Primary keys: `account_periods` (account, period); `state_periods` (account, period, state);
  `line_periods` (account, line, period); `cohort_periods` (account, state, entry_period, period); `takings` (account,
  line, period, item). A transition with a state population queries `state_periods` as its population, filtered to
  its source state; its takings carry that state, so they join to the row. Eligibility fields are named
  `eligible__<item>` with `.` in an item name written `__`, defined as `coalesce(<condition>, false)`. Syntax is
  checked by running one query per field when the facts are written.
- **Queries.** One query list per item and shape, built in `factors.py`, with the population dataset as the query's
  `population`, the period, the stratum field and the `by` attributes as dimensions, and every total as a metric.
  A probe on a scratch database settled these points:
  - takings are reachable from `account_periods` by two paths, and SLayer refuses an unspelled one: account-unit
    items read `account_periods.takings.*`, and a line attribute in `by` is read as
    `account_periods.line_periods.<attribute>` with line-held takings as `account_periods.line_periods.takings.*`;
  - takers and amounts are `... FILTER (WHERE <takings>.item = '<item>')`; an empty filter gives NULL for sums and
    0 for counts, which maps to an undefined factor and T = 0;
  - shares against an origin's or the cell's total use `partition_by=`;
  - association works with the default `to_many_handling`, with an `associated` warning that the split ignores.
  The ratios themselves are computed in Python from the returned totals, so a zero denominator is handled in one
  place.
- **Where the cells add up.** Known for each item from its shape and unit: amounts sit on period-start lines for the
  known-value shape, the quantity shape and the choice by origin; through the account for choice then quantity, gap
  and incidence only. `Split` records per item whether its cells add up for the given `by`, and the tree reads that.
- **Tree.** `drivers_tree(*, ledger, split=None, cut=None, storage=None)`. Node names: `<item>/<path>/<factor>`,
  e.g. `cancel/eligible/incidence`, `tier/basic/pro/share`, `purchase/core|basic/seats/price`; a single stratum has
  no stratum segment. `Decomposition.negated: bool = False`. `Actual.value: float | None`; `Actuals.get` returns
  None for an explicit None row and 0.0 for a missing row inside the periods, as now.
- **Evaluate.** `_check_evaluable` stops refusing operators; `_Evaluator.roll` treats a non-sum node as a leaf, and
  a second pass gives every node below one its actual and provider baseline with `contribution=None`.
- **Example.** The fixture is small, so its printed split is short; the worked example in `docs/factors.md` is
  generated by running the example, never typed by hand.

### Decisions log

1. **One change or two.** Taken: two, the accounting first as DEV-2976. (user)
2. **Grain of the split: event-level actuals against period-start factors, or period slices throughout.** Taken:
   period slices; the event ledger is checked against the period ledger by DEV-2976's `align_ledgers`. (user)
3. **Closing the identity: an additive remainder, realized ratios, a closing ratio, or changing the accounting.**
   Taken: change the accounting (DEV-2976's ordered attribution), so the factors are plain ratios of ledger totals
   with no remainder. (user)
4. **Booked entry values.** Scaled into the base and the prices by booked ÷ formula. (user)
5. **Currency: the rate as the last stage, closing rate, or local currency only.** Taken: last stage; monetary
   factors at the opening rate; an untranslated ledger only when grouped by the currency attribute or when the
   machine names none. (user)
6. **Where declarations live: the machine or a separate split spec.** Taken: the machine. (user)
7. **Form of a condition.** First a Python-style expression evaluated in memory, "for now"; superseded, once the
   facts existed as datasets, by a SLayer filter expression evaluated in the store. (user)
8. **Events that fit no shape of the issue (migration, valued-to-valued transition).** Taken: N × r × ḡ; splitting a
   migration by legs and passing both through were rejected. (user)
9. **A taker that fails the declared condition.** Taken: the condition stratifies the population; counting the
   taker as eligible and refusing were rejected. (user)
10. **Availability of options: derived from lookup tables or declared.** Taken: declared as a condition. (user)
11. **A grouping the unit does not determine.** Taken: SLayer's association. (user)
12. **Where the split is computed.** Taken: facts in a local DuckDB, the split as SLayer queries. (user)
13. **The setup interview.** Taken: a new `declare-machine` skill that runs before `map-source`. (user)
14. **LMDI for the remainder.** Not used: no symmetric method removes a cross-term share; noted as a candidate for
    contributions through product nodes in DEV-2974. (user)
15. **Items and unit defaults** as in the `factor-split` spec; a transition out of the initial state is arrivals.
    (default)
16. **On entry, the choice is the tuple of endogenous key attributes and every endogenous term is a quantity,**
    jointly affine. Extends the issue's single quantity term, approved with the spec. (default)
17. **Cohort incidence per cohort, later factors pooled.** Per-cohort choice and quantity factors would be too thin
    to read and are not needed for exactness. (default)
18. **Booked occurrences on the ledger,** not re-derived by the facts writer. (default)
19. **Facts in a directory of their own,** not in the source store, which is checked-in configuration. (default)
20. **`write_facts` and `split` are separate calls,** one materialization serving several groupings. (default)
21. **`evaluate`: a non-sum node is an additive leaf; nodes below it get an actual and a baseline but no
    contribution.** (default)
22. **`docs/factors.md` is new; `docs/design.md` §5 is cut to a summary.** (default)
23. **No command-line entry.** (default)
24. **The unit of `added` and `migration` is fixed to the account.** A line that does not exist yet cannot be
    counted. (default)
25. **Every account has a row in the period of its first change,** in the initial state, so arrivals can be grouped
    by an account attribute with the cut trees' "first value in the period" rule. (default)
26. **Codex: booked occurrences collide with DEV-2976's "Ledger contents".** Folded: this change's delta is a
    MODIFIED "Ledger contents" written on DEV-2976's text; see task 1.1. (codex)
27. **Codex: the shapes did not prove closure.** Folded: every factor's numerator, denominator and null rule is in
    the `factor-split` spec, with the closure requirement stated for sum-of-product shapes. (codex)
28. **Codex: a transition and a line item in one period.** Folded: a booked transition leaves its account's lines
    with no term, attribute or line-change takings that period. (codex)
29. **Codex: takings of lines absent at period start have no parent.** Folded: stated as intended; such a taking
    carries its own choice, quantities, base and prices. (codex)
30. **Codex: association does not always partition amounts.** Folded: every cell is an exact split of a slice;
    cells add up only where the unit determines the attribute or the takings are on period-start lines; a cut tree
    shows segment factors only for those items. (codex)
31. **Codex: facts with no opening rate.** Folded: monetary facts use the period-entry rate rule, and refuse a
    non-zero amount with no rate. (codex)
32. **Codex: nullable terms and zero prices in the quantity shape.** Folded: an endogenous term read only inside
    `coalesce` is refused when the facts are written; a zero population average collapses the average and its
    selection ratio into the takers' own average. (codex)
33. **Codex: cohort membership.** Folded: one membership per entry, a re-entry is a new one, rows continue after
    exit, age 0 included. (codex)
34. **Codex: booked-value scaling.** Folded: only for entry lines, at the entry's one endpoint; a zero formula value
    makes the booked value the base. (codex)
35. **Codex: units of line changes.** Folded: `added` and `migration` fixed to the account, `stopped` declarable,
    with validation. (codex)
36. **Principle: the split refuses no history the machine allows.** Found in implementation: an account in lead at
    period start that purchases `monthly` and moves to `annual` in one month had its +200 booked to `to_annual`,
    whose population (accounts in `monthly` at period start) did not hold it. Refusing it was rejected. (user)
37. **Within-period paths, one coherent rule.** Taken: (1) a stretch that starts in an unvalued state is booked to its
    first transition, which creates its value, in event and period reads alike; every other stretch keeps its last
    transition. Existing path scenarios are unchanged by it. (2) A transition's population is every account in its
    source state during the period: at period start, or entered along the period's path, judged at period start
    with `periods_in_state` 0 (`state_periods`). Cohorts already count age 0. Rejected: an "entered in the period"
    cell of arrivals (a new concept in the tree), and booking only at period grain to the first transition (leaves
    later stretches outside any population). (user)
38. **Tied shortest paths resolve to the one declared first,** by the positions of their transitions in the machine,
    in path order, instead of being refused; the booked transitions record the path taken. (user)
39. **CodeRabbit: options on a non-endogenous attribute.** Taken: refused at load, like `eligible` and `unit`. (user)

## Risks / Trade-offs

- [DEV-2976 merges with a changed contract] → task 1.1 re-validates and stops for the user on any difference.
- [A SLayer shape that the probe did not cover fails (cohort relation on four keys, several `by` attributes with
  association)] → task 4.1 probes each shape first; a shape that does not fit is brought to the user, not worked
  around with raw SQL.
- [The facts directory is a persistent artefact that can go stale] → `Facts` records the as-of date and periods;
  `write_facts` replaces the whole target; the docs say it is derived and rebuildable.
- [Published ledger JSON gains two lists] → additive; readers that ignore unknown fields are unaffected.
- [An item with a condition doubles its cells and tree nodes] → a single stratum is emitted when no condition is
  declared; the docs say so.
- [Association cells are read as additive] → `Split` says per item whether its cells add up, the tree hides segment
  factors where they do not, and the docs show the churn-by-product example.
