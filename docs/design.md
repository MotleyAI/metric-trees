# Design: metric trees from a state machine

Working notes that seed this repo. Examples use a generic B2B SaaS subscription business. Which existing formats the
representations borrow from is in [conventions.md](conventions.md).

## 1. What a metric tree is

A metric tree explains a change in a whole by its parts. That needs a baseline for every node, which makes it a
causal model:

- **Identity edges are accounting.** `revenue = orders × AOV` holds by definition. The causal claim hides in the
  attribution: "conversion cost us €100k" assumes conversion could have moved with everything else held fixed.
- **Influence edges are where that assumption fails.** A price change moves churn, so price has a direct effect
  through the identity and an induced effect through the influence edge.

The full object is a structural causal model: identities are the deterministic equations, influences the uncertain
ones.

## 2. Node roles

Each node gets a role, which decides what kind of baseline it has:

| Role | Example | Baseline |
|---|---|---|
| Exogenous | Exchange rate | Last period |
| Controlled | List price, discounts | The plan |
| Endogenous | Churn, seat changes | A model: previous period, wider group, causal estimate |
| Unspecified (default) | Anything not yet labelled | Naive; still gets a contribution, flagged when large |

"Constant" is not a role: in backward explanation every node has an actual and a previous value. Not splitting a
node at all is a choice of tree depth, not a label.

Mixed baselines still add up, but against a hybrid scenario (FX at last period, price at plan, churn at last year).
The clean form is a two-stage bridge: last year → plan, then plan → actual.

## 3. The tree is generated from a state machine

For a subscription business the revenue tree is the aggregate view of a per-customer state machine plus a value
formula.

- **Entity:** the accounting grain, e.g. the account or workspace that revenue is attached to.
- **States:** e.g. lead → trial → active → churned, with reactivation back to active. "Never a customer" and
  "churned" must be distinct states, or new business and reactivation cannot be told apart.
- **Value formula:** inside a valued state, e.g. `value = seats × price[product, tier] × (1 − discount)`; zero in
  every other state. It is an arithmetic expression over the terms, evaluated per line of the entity, and terms may be
  looked up in tables by attributes (a price list by product and tier). Where a booked figure differs from the
  formula, the booked figure wins and the difference is a `residual` cause.
- **Currency:** the formula, booked values, attribution and residual are all in the entity's own currency, named by an
  account attribute (`currency`). The exchange rate is not a term: it is the unit of measurement, not a driver, and
  enters only when a ledger is translated into one reporting currency (section 4).
- **Roles:** on every term and transition (section 2).
- **Attributes as of period start:** used for group cuts. Contract terms (payment period, currency, legacy pricing)
  are state properties outside the formula that gate which levers reach a customer. Attributes derived from the
  machine's own history (tenure, value tier, months since last price change) need no declaration.

| Tree element | State-machine reading |
|---|---|
| Revenue | Sum over entities in a valued state of their value |
| New business, churn, reactivation | Transitions |
| Expansion, contraction | Value changes while staying in a valued state |
| Trials × conversion × AOV | A chain of transitions, then the value at entry |
| Rate on starting revenue | Flow ÷ stock in the source state at period start |
| Driver breakdown (price, seats, discount) | Changes in the formula's terms |
| Exchange-rate effect | The revaluation booked when the ledger is translated |
| Σ changes = end − start | Holds by construction |

Nodes with no entity behind them (costs, headcount, marketing spend) stay plain identity trees. Global effects such
as seasonality are covariates or baseline choices, not states.

## 4. The general algorithm

1. **Write the change per entity:** change = value at period end − value at period start.
2. **Attribute each entity's change to a cause.**
   - If the state changed, the whole change goes to that transition.
   - If the entity stayed in a valued state, split the change over the formula's terms.
3. **The result is a ledger:** one signed `LedgerEntry` per entity × line × step × cause, summed into one
   `PeriodEntry` per entity × line × period × cause. Every entity-period closes as a `RollForward`.
4. **A metric tree is a grouping order over that ledger.**
   - Transition, then sign: the movements tree (new business, expansion, contraction, churn, reactivation).
   - Role of the cause, then cause: the drivers tree.
   - An entity attribute at period start: the per-segment cut.
5. **Each transition node splits further** as stock in the source state × transition rate × average value.

Conventions the machine does not settle, and the choices taken:

- **Input:** a change log is the source of truth: one row per change of an entity or line, keyed by date and `seq`
  and carrying every level after the change, with a line stop as an explicit row, plus lookup tables (dated ones by
  start) and, for a machine naming a currency, the exchange rates. A period snapshot is the special case where every
  change between two snapshots is one unordered step; since it can skip states, it is read with `transition_paths`
  or at period grain.
- **Reading the source:** only through a SLayer store, whose contract datasets have fixed names (`account_changes`,
  `line_changes`, each table's name, `fx_rates`) and hold the mapping from a source schema. SLayer queries build the
  steps, resolve lookups (by key, or as of the step's date for a dated table) and fetch the key mixes the attribution
  needs; the states at period starts follow from the account changes in memory. Rows that are in no database are
  loaded into one first. A read's `through` date runs the periods at least to the period holding it; an earlier date
  changes nothing, so it is not a cut-off, and a source with scheduled future changes can be read through today.
- **Levels in the store:** the store also holds `levels`, a query over the two change logs with one row per account,
  line and change point (a line row, or a row of its account at or after the line's first row). A row holds both
  levels in effect from that point, the stop flag, whether a line row is at the point (`line_changed`) and the next
  point as `(next_date, next_seq)`; its range key over `(account, line)` is bounded by those pairs. It stores one
  relationship per lookup table, `<table>_row`, on the table's keys and, for a dated table, with the condition that
  `as_of()` falls in the row's band. A read hops from its step keys into the `levels` row in effect, at the step's
  date and seq or on the period's last day, and takes levels and lookups through those relationships; only the joins
  that fan by design (a dated table's rows starting inside a span, the key mixes, the rates) stay joins of the read.
  The scaffold writes `levels` last; `metric-trees levels` writes it into an existing store from the machine alone,
  and is re-run after the machine's attributes, terms or tables change. The check refuses a store without it.
- **Each stage reads what it needs:** the ledger carries its results, the machine and the as-of date of the read, not
  the steps. A stage that needs more source data queries the store itself, as of that date: translation reads the
  accounts' currencies and their rates in one query, and a cut tree reads its one attribute.
- **Reading any dataset:** `read_dataset` returns the rows of one dataset of the store, as of a date if asked, with
  no machine or contract involved.
- **Reshaping a source:** a mapping may list transforms, each a query-backed dataset over a dataset of the store,
  written before the contract datasets and taking every field name from its entry. `intervals_to_changes` turns
  state intervals (exclusive ends) into change rows and stop rows; `changes_to_days` keeps the last row per key and
  day, without a stop that closes nothing; `changes_to_intervals` merges day-level rows while their levels stay
  equal, null-safely; `snapshots_to_changes` turns snapshot rows into change rows dated as given and, within a parent's
  snapshots, stops a line on the parent's next snapshot date when the line has none then. A transform filters on `recorded_at` before it derives anything and does not expose it, keeps
  tied rows for the reader to refuse, and chains with other transforms and contract datasets with nothing
  materialised.
- **Several changes at once:** steps run in (date, seq) order, with dated-table changes first in their day.
  Within one step, the change is split over the inputs that changed (terms, key attributes, dated tables) in three
  stages: the customer's choices (endogenous key attributes), the customer's quantities (endogenous terms), and
  everything the customer does not decide (every other term and key attribute, and every dated table whatever its
  role). A stage is valued with earlier stages at their ending values and later ones at their starting values, and
  the inputs of one stage share its change by exact Shapley value, which depends only on the formula's value, not on
  how it is written. This is price-volume-mix, volume at the old price and price at the new volume: seats 5 → 8 and a
  seat price 10 → 12 in one step book seats +30 and the price +16, where Shapley over both books 33 and 13. A machine
  with no endogenous input is split by Shapley over all its inputs.
- **A key mix with no row:** a stage that mixes a step's before and after keys of a table reads the table's row for
  that mix; a mix with no row is valued at the line's ending row, since an option starts at its first price. An
  incomplete price list therefore moves amounts between a step's causes instead of stopping the read; totals still
  close, and a repeated row is still refused.
- **Period read:** `read_steps(..., period_steps=True)` reads one step per account, line and period in which a line
  row, an account row or a dated-table row for the line's keys starts, dated the period's last day and holding the
  levels and lookups in effect at its end. It is a mode of the reader over the same contract datasets, filtering on
  `recorded_at` first like any read. A dated-table change is no step of its own: the table is a last-stage input of
  the period step, its rows of the day before the period against those of its last day, also when its keys change,
  so a lever is valued after the customer's moves. A key mix's starting row is the one in effect the day before the
  period, else the earliest start inside it. The states an account passes through inside the period are kept: each
  differing pair contributes its declared transition, else its shortest path, and loops are removed, so lead → trial
  → active in one month books `trial_start` and `conversion`, and active → churned → active books no transition. A
  snapshot store has one state per period, so the pair falls back to its shortest path. By design the read nets a
  change undone within the period, several changes of one input, a churn and win-back, and a line added and stopped
  in the period. With a declared migration, every stop and start of one account in one period is a migration, since
  the period's steps share a date, as snapshots already behave. The step log and the ledger record the read.
- **Expansion versus contraction:** every cause keeps its own split amount. Movements are a labelling on top, by one
  of three rules: `event` (each entry by its own transition or sign), `term` (gross per entity, period and cause) or
  `account_net` (the default: one label per entity-period from its states at start and end, net sign when it stays
  valued). Each rule sums to closing minus opening.
- **What a rate is measured against:** each transition declares a basis, the stock in its source state at period
  start (default) or the cohort that entered the source state in one period. The ledger counts both; rate nodes are
  not generated yet.
- **Lines:** an entity may have several lines (e.g. subscriptions); adding or stopping one is a line change, and a
  same-day stop and start (in a period read, a stop and start in one period) can be declared a migration.
- **Translation:** `translate_ledger` turns a ledger in each account's currency into the reporting currency. Each
  entry is divided by the rate in effect on its date (units of the account's currency per unit of the reporting
  currency), the residual like any other cause; an account in the reporting currency has a rate of 1. Per account,
  line and period, translated closing − translated opening − the translated entries is booked to `fx_changes`
  (exogenous), dated the period's last day, so every account and period closes in the reporting currency however
  often the rate moves. Openings and closings use the rate on the day before the period and on its last day. The
  entries of a period-read ledger are all translated at their period's opening rate, the rate of the day before the
  period, or the currency's first rate starting inside the period when none is in effect then, so a rate move inside
  a period reaches no customer item and `fx_changes` books it. The translated ledger keeps its periods and counts, and grouping, the trees, the comparator and the display take it
  like any other; it is translated before it is grouped.
- **Backdated rows:** rows may carry `recorded_at`; reading `as_of` a date drops what was recorded later, before any end
  is derived, so a hidden change leaves the earlier levels in effect. For one lookup key and start the latest
  recorded row wins, and an exact tie is refused.
- **Baselines** are set on leaves and summed up, so contributions add up through any tree; a baseline set on a
  parent is refused. A leaf whose scenario has no provider gets no baseline and is flagged; a run may override the
  scenario for all leaves or per leaf.
- **The machine is the contract:** a state change between two changes that no transition declares is refused, and a
  machine declares at most one transition per state pair. A read with `transition_paths` instead books an undeclared
  pair along the shortest path of declared transitions between its states, the one declared first on a tie, refusing
  only a pair with no path. The path is cut at its intermediate unvalued states; a stretch that starts in an
  unvalued state books its change to its first transition, which creates the value, and every other stretch to its
  last. Every transition on the path is counted, entry cohorts included, on the step's date: what a change
  log of that path would give, wherever the data determine it.
- **Grain:** calendar month (default), quarter or year; periods are keyed by their first day and half-open.
- **Ground truth:** `compare_ledger` checks a ledger against an external record of true causes, per step (`atomic`),
  summed over a day (`aggregate`) or over a period of the ledger's grain (`period`), with a mapping between cause
  names. `period` is how a ledger read from snapshots is checked against event-level truth; what nets within a
  period shows as keys on one side only.
- **Alignment:** `align_ledgers` takes the ledger of an event read and the ledger of a period read of one store, read
  alike (machine, as-of date, periods, translation, grouping). Per account and period their openings, closings and
  total changes must agree within the tolerance, else it is refused; it returns the per-cause differences per period,
  which come from netting within a period and from the attribution of merged changes, and are all zero where each
  unit changes at most one input once per period. The caller supplies two reads of one store: a ledger carries no
  store identity, and the refused openings and closings are the guard.
- **Grouping causes:** one business action may change several inputs, and a reader may want "pricing" rather than
  each price term. A `CauseGrouping` maps causes to group names, many to one, and is declared apart from the machine,
  since a display may want several groupings of one ledger. `group_causes` returns a ledger in which entries of one
  group at one entity, line and step are summed, after attribution; a sum within 1e-9 of zero books nothing, and no
  other total changes. The ledger carries its own cause list, so the comparator, the trees and the display read a
  grouped ledger like any other, and a baseline is set on the group's leaf.
  - **Role:** the one the group declares, else the one its members share; members that differ with no declared role
    are refused. Role subtotals equal the ungrouped tree's only where no group declares a role.
  - **Movement:** a summed entry keeps the movement its parts share, else takes the sign of the sum. Under `term`, a
    group carries a declared movement only when all its members are transitions declaring the same one; a group mixing
    new and churn is labelled by sign, and exact movements come from the ungrouped ledger.
  - **Counts** stay keyed by the machine's transitions and line changes, each the rate of its own stock or cohort.
  - A grouped ledger is not grouped again.

What it cannot infer:

- Logged causes with no formula term; they show up only as a residual.
- Baseline values (the role says which kind applies, the values come from elsewhere).
- The sizes of influence edges. The machine can list the candidates (every controlled or exogenous term against every
  endogenous transition or term); estimating them is separate work.

## 5. Decomposing customer-driven items

Each customer-driven item of a period ledger is split exactly into typed factors: the population known at period
start, the incidence and selection of those who act, what they choose and how much, and the price given the choice
and quantity. The factors chain in that fixed order, each a ratio of totals over the units left, so their product
rebuilds the ledger's amount with no remainder. A value known per unit at period start enters as the population's
average (moved only by levers) times a selection ratio (behaviour), so a price increase is not credited to customers
expanding more. The machine declares who can act (`eligible`), the unit counted and the order of options; the split
is computed by SLayer queries on facts written from the ledger. [factors.md](factors.md) has the factor types, the
shapes, the derivation from the machine, strata, association, the facts tables and a worked example.

## 6. Baselines

**One ladder.** A baseline is the rate expected from these entities given what is known about them, estimated on a
reference period:

| Level | Adds | In words |
|---|---|---|
| 0 | Reference-period rate, plus month-of-year | "vs last year" |
| 1 | Per-dimension effects | "…for customers like these" |
| 2 | Timing and exposure: tenure, renewal due, months since a price change | "…at the same point in their contract" |
| 3 | Signals: usage, health score | "…given how they used the product" |

**As a hierarchical Bayesian model.** On the log scale, rate = overall × Π dimension multipliers:

- Each multiplier is estimated from all entities at that level of that one dimension, so adding dimensions does not
  thin the data.
- Each dimension has its own spread parameter learned from the data; a dimension that does not matter shrinks to 1.
  Shrinkage of small groups is a result, not a rule.
- The baseline for any group is the model's rate averaged over the entities actually in it (multilevel regression and
  post-stratification).
- Interactions get a tighter prior and are added only for the dimensions with the largest spreads.
- Allow overdispersion, or large accounts and batch events make the intervals far too narrow. Check calibration on
  past periods.
- Quantities (seats added, sizes) use the same structure with a count or log-scale likelihood.

**Seasonality** needs at least two years of history, and is weak with two; prefer a smooth annual wave over twelve
month effects until the backtest says otherwise. Recurring lever events (annual price increases) get absorbed by a
month effect; separate them by entity-level exposure.

**The intervals** rank findings by what is likely real, say when to act versus wait another period, and put a range
on a lever's net effect.

## 7. Focusing the modelling

1. For each customer behaviour, compute its € leverage: the product of the other factors.
2. With the level 0 baseline, measure its € swing over the last two years.
3. Rank by swing and keep behaviours until about 80% is covered; expect three or four.
4. Climb the ladder for those one level at a time, keeping a level only if an out-of-time backtest improves
   materially.
5. Everything else stays at level 0, labelled as a simple baseline.
6. If a swing is mostly one or two large accounts, name them instead of modelling.
7. A behaviour also earns more modelling when a decision depends on it and its interval is still too wide.
8. Rerun the ranking each quarter.

## Open design questions

- Whether a storage standard (e.g. in Ossie) should store the machine with trees as views, or the tree with the
  machine as a generator pattern. Trees with no entity behind them need the tree format either way.
- How the ledger is computed. Answered: the attribution arithmetic (sequential, ordered stages with Shapley inside
  a stage of an unordered step, migration, residual) and the translation run in this package, because only per-change order makes tier and
  price-list causes separable and the entries exist only in memory; everything read from the source, steps, lookups,
  rates and cut attributes included, is a SLayer query (section 4).
