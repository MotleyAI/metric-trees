## Context

See proposal.md for the motivation. The factor split writes period-start facts into a DuckDB database with a SLayer
store over it, and computes every cell by SLayer queries on that store. Today each condition is a boolean field on
the item's population dataset, cohorts start at the transition's source state, and `split(by=...)` takes machine
attributes only.

Constraints that shape the design:

- Everything is evaluated by SLayer on the facts: no in-memory evaluation, no raw SQL.
- A SLayer field expression cannot aggregate; a saved metric can.
- A history the machine allows is never refused.
- Whatever can be said in SLayer's own terms is: no syntax of metric-trees' own inside a condition.

## Goals / Non-Goals

**Goals:**

- One way of evaluating every condition, with or without a line test.
- One cohort mechanism for source-anchored and earlier-anchored transitions.
- Groupings defined once, in the semantic model, and read by the split and the trees alike.

**Non-Goals:**

- Line tests in a line-unit condition.
- Grouping fields on datasets other than `account_periods`, and saved metrics as groupings.
- Customer-specific rules and checks (DEV-2972).
- State the source does not hold at period start.

## Decisions

### Mechanics

- **Condition as a saved metric.** `write_facts` saves, per item with a condition, the metric `eligible__<item>` on
  the population dataset: `coalesce(<condition>, false)`, the condition as declared. Bare names are the dataset's own
  fields. On `state_periods` and `cohort_periods`, `line_periods.` is written `account_periods.line_periods.`: from
  there `line_periods` is reached by several routes and SLayer asks for the path; on `account_periods` it is left as
  written.
- **Unit stage.** Each item's split query becomes a query list. The stage `units` has the population dataset as its
  population, its primary key as dimensions and the saved metric aliased `eligible`; an aggregate in a stage keyed by
  the unit runs per unit, so no `partition_by=` is added. The last stage is today's query with an `extensions`
  relationship from the population dataset to `units` on the key, and the stratum dimension `units.eligible`. An item
  without a condition keeps today's single query.

  | Population dataset | Key of the stage | Path to the lines |
  |---|---|---|
  | `account_periods` | account, period | `line_periods` |
  | `state_periods` | account, period, state | `account_periods.line_periods` |
  | `cohort_periods` | account, membership key, period | `account_periods.line_periods` |
  | `line_periods` | account, line, period | none (line tests are refused) |

- **Checking a condition at write time.** `_check_conditions` runs each item's unit stage once; a failure is
  reported naming the item. SLayer refuses a `line_periods` field outside an aggregate there.
- **Name checking at load.** `condition_names` reads `line_periods.<name>` (and `line_periods.*`) as one qualified
  name. `_check_event` checks bare names against the unit's allowed set as today, and the part after the dot against
  the line attributes, non-lookup terms and `value`, only where the unit is the account. `line_periods` joins
  `RESERVED_NAMES`.
- **Anchor in the ledger.** `cohort_states(machine)` becomes the anchor states (a transition's `anchor`, else its
  source). `_AccountSteps.entered` records the period of every entry into an anchor state; `_count` books an
  entry-cohort transition with `entered.get(anchor)`, None when absent. The first-period fallback goes.
  `CohortTransitionCount.entry_period` becomes optional.
- **Cohort memberships in the facts.** `_cohort_rows` walks each account's booked transitions in order. An entry
  into an anchor state opens an entered membership. For each entry-cohort transition, a period in which the account
  is in the source state (at period start, or entered along the period's path) before any entry into the anchor
  gives a membership without entry for that period. `cohort_periods` columns: account, `cohort` (the membership
  key), `state` (the anchor), `source` (null on an entered membership), `entry_period`, `period`, `age`, the account
  attributes, `periods_in_state`, `lines`. Key: account, `cohort`, period. The key is text: anchor and entry period,
  or anchor and source state, in forms that cannot collide. `takings` carries `cohort` on the takings of
  entry-cohort transitions, and the relationship between the two is account, `cohort`, period.
- **Population of a cohort item.** The filter on `cohort_periods` is `state = <anchor> AND (source IS NULL OR source
  = <the item's source>)`.
- **Cohort without entry in a cell.** A `population` and an `incidence` factor with `entry_period` None, present
  when the cell holds such a membership. `Cell._takers` already sums over the population factors. In the factor
  tree the cohort's node is named `(none)` (`NONE_SEGMENT`), where `_cohort_takers` skips it today.
- **Cohort table.** `Split.cohort_table(anchor) -> list[CohortRow]`, built from the cells of the items anchored on
  that state. `CohortRow`: `group`, `period`, `entry_period`, `size`, and `transitions`, a list of
  `CohortIncidence(transition, takers, incidence)`. The size is the sum over strata of any one sharing transition's
  N_c; they are equal by construction.
- **Grouping fields.** `write_facts` reads `meta["metric_trees"]["account_periods"]["fields"]` of the source store's
  `account_changes` dataset, checks the names against the facts' columns, the machine's attributes and the reserved
  names, saves them as fields of `account_periods`, and reads each once. `Facts.fields` records their names.
- **Grouping by a field.** In `split`, a `by` name is a machine attribute or one of `facts.fields`. A field is read
  at `<path to account_periods>.<field>` from the item's population dataset (the dataset itself for
  `account_periods`), and counts as an account-level attribute in `_adds_up`. Arrivals read it the same way.
- **Grouping fields in a scaffolded store.** `_definition` adds the `meta.metric_trees` of the mapped dataset
  (through a transform, of the transform's input) to the contract dataset's definition, else the entry's own `meta`;
  both is refused.
- **Cut by a field.** `movements_tree` and `drivers_tree` take `facts: Facts | None`. A cut naming an attribute goes
  through `_segmenter` and the source store as today. A cut naming a field of the facts queries `account_periods`
  for account, period and the field, and segments each period entry by its account and period, `(none)` without a
  row. Facts come from the split when given; a `facts=` that is not the split's, or whose ledger digest is not the
  ledger's, is refused.
- **Example.** `machine.json` and `machine_declared.json` gain the state `expired`, `trial_expiry` (trial →
  expired, entry cohort) and `late_conversion` (expired → active, movement new, entry cohort); the declared machine
  sets `anchor: trial` and `eligible: "periods_in_state <= 3"` on `late_conversion`, and
  `eligible: "count_distinct(line_periods.product) < 3"` on `line_added`. The fixture gains one account that starts
  a trial, expires and converts late, with its line. The mapping's `account_changes` entry gains the `size` field in
  `meta`, which the scaffold writes into the checked-in store. `saas_tree.py` prints the cohort table of `trial` and one item by `size`.

### Decisions log

1. **Form of a line test.** Weighed: functions of metric-trees' own (`any_line(...)`, `count_lines(...)`), named
   line tests declared beside the attributes, SLayer aggregates written in the condition. Taken: SLayer aggregates,
   so that nothing metric-trees-specific is parsed and every aggregate SLayer has is available. (user)
2. **Where a condition is evaluated.** Weighed: a stored field (cannot aggregate), a saved query of counts read by a
   stored field, the condition passed as text in each split query, a saved metric on the population dataset read in
   a per-unit stage. Taken: the saved metric. It needs no `partition_by=` added to the condition and no renaming
   beyond one path, and the definition stays in the facts' semantic model. (default, after the user's "shouldn't it
   be saved on the semantic model")
3. **SLayer's existence filter for "any line".** Weighed and rejected: as a filter it narrows the stratum's line
   totals to the matching lines, as a dimension it counts an account with matching and non-matching lines in both
   strata, and it cannot say "no line" or a count. (default, probed)
4. **Name for the lines in a condition.** `line_periods`, the facts' own dataset name, over an alias. (default)
5. **Item without a condition.** No metric and one query, where today a field is true on every row. (default)
6. **Account that reaches the source state without entering the anchor.** Weighed: refusing at load a machine with
   such a route, a cohort without entry period, falling back to the entry into the source state. Refusing was
   rejected by the user: data that follows the machine is processed, never refused. Of the other two, the cohort
   without entry was taken, since the fallback mixes two bases under one label. (user for the rule; default for the
   choice between the remaining two, stated to the user)
7. **Membership without entry: who and when.** An account in the transition's source state at some point of the
   period, having never entered the anchor before that point; per anchor, source state and period. An account that
   then enters the anchor in the same period has both memberships in it. (user, approved with the Codex findings)
8. **Transitions sharing an anchor.** Weighed: nothing added, one derived cohort table per anchor, one cohort node
   per anchor in the drivers tree. Taken: the derived table; cells and tree stay per transition. (user)
9. **Value bands.** No banding model: a grouping is a field of the facts' semantic model, a SLayer expression.
   (user)
10. **Where a grouping field is authored.** Weighed: on the machine, a definitions file handed to `write_facts`,
    `write_facts` keeping fields it did not write, the source store's `meta` copied by `write_facts`. Taken: the
    source store's `meta`. (user)
11. **Scope of grouping fields.** Fields of `account_periods` only; no saved metrics as groupings. (default: the
    issue asks for value bands)
12. **Arrivals under a field grouping.** Read on the period-start row, where the value is 0. (default)
13. **Cut by a field.** Read from the facts, through the split or `facts=`. (default)
14. **Codex: a null entry period does not join.** Folded: a membership key that is never null, on `cohort_periods`
    and `takings`. (codex)
15. **Codex: cohort factors exist only for entry periods.** Folded: the cohort without entry is a population and
    incidence pair with no entry period, named `(none)` in the tree. (codex)
16. **Codex: the ledger tracks entries only into source states of cohort transitions.** Folded: it tracks entries
    into every anchor state; scenarios for re-entry and for entry and transition in one period. (codex)
17. **Codex: identity of a cohort row with shared anchors and different sources.** Folded: entered memberships per
    anchor, memberships without entry per anchor and source state, and the item's filter over both. (codex)
18. **Codex: the name checker splits qualified names.** Folded: `line_periods.<name>` is read as one name.
    (codex)
19. **Codex: the two-stage query in outline only.** Folded: the stage, key and path per population dataset, above.
    (codex)
20. **Codex: `split` assumes every `by` name is an attribute.** Folded: `Facts.fields`, and a field as an
    account-level grouping in validation, paths and adding up. (codex)
21. **Codex: `facts=` and its precedence.** Folded: the split's facts, else `facts=`; differing facts refused.
    (codex)
22. **Codex: the cohort table's result.** Folded: `CohortRow` and `CohortIncidence`. (codex)
23. **Line value in a line test.** `line_periods.value` is allowed beside the line attributes and non-lookup terms,
    for the consumer's rule on a line's value. (user)
24. **Grouping fields in a scaffolded store.** The scaffold copies `meta.metric_trees` from the mapped dataset, so
    the definition is authored once and survives a re-scaffold; nothing is added to the source datasets' own
    fields. (user)
25. **Grouping fields over a relation.** A mapping entry may carry `meta`, so a source read from a table can declare
    grouping fields and the checked-in fixture store stays the scaffold's output. (user)

## Risks / Trade-offs

- [Facts written before this change have fields where metrics are now expected, and the old cohort key] → `Facts`
  are documented as derived and rebuildable; `split` on them fails in SLayer naming the missing metric. Write them
  again.
- [A unit stage per item doubles the stages SLayer plans] → only items with a condition get one.
- [A saved metric's expression is the condition verbatim, so a machine name that is a SLayer keyword or function
  misreads] → unchanged from today's field; `_check_machine` already refuses names that clash with the facts'
  columns.
- [Query shapes not yet run: the relationship on the membership key with memberships without entry, and a field
  read through `cohort_periods.account_periods`] → task 1.1 probes them before anything is built on them; a shape
  SLayer cannot express is a stop for the user, not a reason for raw SQL.
- [The example's fixture changes, so every figure quoted in the docs moves] → the goldens and the docs are
  regenerated in one task from the example's output.
