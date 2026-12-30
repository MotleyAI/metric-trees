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
- **Value formula:** inside a valued state, e.g. `value = seats × price[product, tier] × (1 − discount) × FX`;
  zero in every other state. It is an arithmetic expression over the terms, evaluated per line of the entity, and
  terms may be looked up in tables by attributes (a price list by product and tier, FX rates by currency). Where a
  booked figure differs from the formula, the booked figure wins and the difference is a `residual` cause.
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
| Driver breakdown (price, seats, discount, FX) | Changes in the formula's terms |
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
  start). A period snapshot is the special case where every change between two period ends is one unordered step.
- **Reading the source:** only through a SLayer store. Contract datasets hold the mapping from a source schema; SLayer
  queries build the steps, resolve lookups (by key, or as of the step's date for a dated table), fetch the key
  combinations Shapley needs and the states at period starts. Rows that are in no database are read the same way,
  through a temporary DuckDB file.
- **Reading any dataset:** `read_dataset` returns the rows of one dataset of the store, as of a date if asked, with
  no machine or contract involved.
- **Reshaping a source:** a mapping may list transforms, each a query-backed dataset over a dataset of the store,
  written before the contract datasets and taking every field name from its entry. `intervals_to_changes` turns
  state intervals (exclusive ends) into change rows and stop rows; `changes_to_days` keeps the last row per key and
  day, without a stop that closes nothing; `changes_to_intervals` merges day-level rows while their levels stay
  equal, null-safely. A transform filters on `recorded_at` before it derives anything and does not expose it, keeps
  tied rows for the reader to refuse, and chains with other transforms and contract datasets with nothing
  materialised.
- **Several changes at once:** steps run in (date, seq) order, with dated-table changes (FX) first in their day.
  Within one step, the change is split over the inputs that changed (terms, key attributes, dated tables) by exact
  Shapley value, which depends only on the formula's value, not on how it is written.
- **Expansion versus contraction:** every cause keeps its own split amount. Movements are a labelling on top, by one
  of three rules: `event` (each entry by its own transition or sign), `term` (gross per entity, period and cause) or
  `account_net` (the default: one label per entity-period from its states at start and end, net sign when it stays
  valued). Each rule sums to closing minus opening.
- **What a rate is measured against:** each transition declares a basis, the stock in its source state at period
  start (default) or the cohort that entered the source state in one period. The ledger counts both; rate nodes are
  not generated yet.
- **Lines:** an entity may have several lines (e.g. subscriptions); adding or stopping one is a line change, and a
  same-day stop and start can be declared a migration.
- **Backdated rows:** rows may carry `recorded_at`; reading `as_of` a date drops what was recorded later, before any end
  is derived, so a hidden change leaves the earlier levels in effect. For one lookup key and start the latest
  recorded row wins, and an exact tie is refused.
- **Baselines** are set on leaves and summed up, so contributions add up through any tree; a baseline set on a
  parent is refused. A leaf whose scenario has no provider gets no baseline and is flagged; a run may override the
  scenario for all leaves or per leaf.
- **The machine is the contract:** a state change between two changes that no transition declares is refused.
- **Grain:** calendar month (default), quarter or year; periods are keyed by their first day and half-open.
- **Ground truth:** `compare_ledger` checks a ledger against an external record of true causes, per step (`atomic`)
  or summed over a day (`aggregate`), with a mapping between cause names.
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

Each customer-driven item is population × rate × value. As arithmetic this always holds; as something to put a
baseline on it needs care:

- **Population is known:** the machine's state at period start. The work is defining who could act this period
  (e.g. only accounts with more than one seat can cut seats; annual payers churn only at renewal).
- **Rate is the customer behaviour,** where the modelled baseline goes.
- **Value contains the levers.** The € value of a seat added is seats × net price, so split it into the customer's
  quantity (behavioural baseline) and the net price (plan baseline). Otherwise a price increase is credited to
  customers expanding more.
- **Churn value depends on the base:** average value of those at risk × relative size of churners. Only the second
  factor is a behaviour.

Stylized formulas (customer behaviours in *italics*; net price = price × (1 − discount) × FX):

| Item | Value moved in the period |
|---|---|
| Trial starts | *trial starts* (a count; moves no value) |
| New business | trials started × *share of cohort converting* × *seats on entry* × net price[*product, tier chosen*] |
| Churn | − at risk × *churn rate* × average value of those at risk × *relative size of churners* |
| Reactivation | recently churned × *return rate* × *seats on re-entry* × net price[*product, tier chosen*] |
| Seat increase | active × *share adding seats* × *seats added* × net price per seat |
| Seat decrease | − active with > 1 seat × *share cutting seats* × *seats cut* × net price per seat |
| Tier up / down | ± eligible × *share changing tier* × their seats × net price gap[*tier chosen*] |
| Products added / stopped | ± eligible × *share adding / stopping* × their seats × net price[*product*] |

Multiplying averages is exact only per entity; in aggregate each product hides a mix term.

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
- How the ledger is computed. Answered: the attribution arithmetic (sequential, Shapley within an unordered step,
  migration, residual) runs in this package, because only per-change order makes FX, tier and price-list causes
  separable; everything read from the source, steps and lookups included, is a SLayer query (section 4).
