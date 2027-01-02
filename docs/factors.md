# The exact split into factors

A ledger item such as "churn took 40k in March" mixes things that need different baselines: how many entities could
have taken the event, how many did, which ones, what they chose and how much of it, and what the company charges for
it. The split takes each customer-driven item of a period ledger apart into those factors, exactly: the factors of
every cell multiply (or sum, over options) back to the ledger's amount, with no remainder. It estimates nothing; a
modelled baseline can then be put on each behaviour on its own.

```python
ledger = translate_ledger(ledger=compute_ledger(read_steps(storage=store, machine=machine, period_steps=True)),
                          storage=store)
facts = write_facts(ledger=ledger, storage=store, target="facts")  # DuckDB tables and a SLayer store
whole = split(facts=facts)                      # every item's cells per period and stratum
by_region = split(facts=facts, by=["region"])   # one cell per region as well
by_size = split(facts=facts, by=["size"])       # by a grouping field of the facts
trials = whole.cohort_table(anchor="trial")     # the trial cohorts and every transition anchored on them
drivers = drivers_tree(ledger=ledger, split=whole)  # each item's cause decomposed into its factors
```

## Factor types

Each factor has one type, and the type fixes its role and its form in the split:

| Type | What it describes | Factor | Role |
|---|---|---|---|
| Population | units that could take the event in the period | N | none |
| Arrivals | events with no countable population (purchases from `lead`) | count T | endogenous |
| Incidence | whether an eligible unit takes the event | r = T ÷ N | endogenous |
| Selection | which units take it, where each one's value at stake is known | ρ = takers' average ÷ population's average | endogenous |
| Quantity | a summable count: lines per taker, seats added or cut, seats on entry | q̄ = total ÷ takers | endogenous |
| Choice | which option from those available (product and tier on entry) | s_k = share of lines choosing k | endogenous |
| Ordered choice | a choice among ordered options (a tier declaring its `options`) | s_jk = share moving from j to k | endogenous |
| Known value | the value at stake of the population at period start | v̄ = value ÷ N | none |
| Price | what the company charges, at the terms chosen | b̄_k, p̄_k, p̄ | controlled |
| Amount | a signed amount per taker where no shape fits | ḡ = A ÷ T | none |

A value known per unit at period start enters as the population's average (moved only by levers) times a selection
ratio (behaviour). A price increase then raises the average, while selection says whether the customers who act pay
more or less than average.

## Items and shapes

Every customer event type is one item, derived from the machine. Controlled and exogenous causes, the residual and
`fx_changes` are passed through with their exact amounts.

| Item | Name | Unit | Population | Shape | Sign |
|---|---|---|---|---|---|
| Transition from an unvalued state into a valued one | the transition's | account | accounts in the source state during the period | choice then quantity | + |
| Transition from a valued state into an unvalued one | the transition's | account | accounts in the source state during the period | known value | − |
| Transition between two valued states | the transition's | account | accounts in the source state during the period | gap | + |
| Transition between two unvalued states | the transition's | account | accounts in the source state during the period | incidence only | + |
| Endogenous non-lookup term, rising | `<term>.increase` | declared | lines of accounts in a valued state | quantity | + |
| Endogenous non-lookup term, falling | `<term>.decrease` | declared | lines of accounts in a valued state | quantity | − |
| Endogenous key attribute | the attribute's | declared | lines of accounts in a valued state, per origin | choice by origin | + |
| Added line | the line change's | account | accounts in a valued state | choice then quantity | + |
| Stopped line | the line change's | declared | lines of accounts in a valued state | known value | − |
| Migration | the line change's | account | accounts in a valued state | gap | + |

A transition out of the machine's initial state has no population: its takers are arrivals. A transition with an
entry-cohort basis takes as its population the entry cohorts of its anchor state (its source state unless it names an
`anchor`), and, in a cohort without an entry period, the accounts in its source state during the period that never
entered the anchor. Any other transition's population is
every account in its source state during the period: those in it at period start, and those entering it along their
period's path of transitions, each counted once. An entrant is judged by its attributes, lines and value at period
start, with `periods_in_state` 0, so an account that purchases and cancels in one month is in `cancel`'s population with
a value of 0. Every other item's population is judged at period start. With the unit `account`, a term, attribute or
stopped-line item counts the accounts in a valued state that have a line.

The factors chain in a fixed order, population → incidence → selection or choice → quantity given the choice → price
given the choice and quantity. Each is a ratio of totals over the units left at that point, so the product
telescopes to the ledger's amount:

| Shape | Amount |
|---|---|
| Known value | A = − N × r × [ℓ̄ ×] v̄ × ρ |
| Quantity | A = ± N × r × [ℓ̄ ×] q̄ × p̄ × ρ |
| Choice then quantity | A = N × r × ℓ̄ × Σ_k s_k × (b̄_k + Σ_t p̄_tk × q̄_tk) |
| Choice by origin | A = Σ_j N_j × r_j × Σ_k s_jk × ḡ_jk |
| Gap | A = N × r × ḡ |
| Incidence only | no factor after incidence; A = 0 |

For arrivals the count takes the place of N × r; for an entry cohort, Σ_c N_c × r_c does, one incidence per entry
period and one for the cohort without an entry period. ℓ̄ is lines per taker, where an account-unit item's takings are per line.

- **Conditioning.** A quantity is averaged per option it belongs to, and its price per option and quantity: seats on
  entry are averaged per product and tier, because seat prices differ by product. An overall seat average times an
  overall price would leave a mix term.
- **Prices follow the formula.** On entry, a line's base is the value expression with every endogenous term at 0, and
  the price of a term is the change from setting that term to 1. Affinity is checked by evaluation at each line's
  levels: writing the facts refuses a line whose value is not its base plus each price times its quantity, and a
  term read only inside `coalesce`. A line booked at a value
  the formula does not give has its base and prices scaled by booked ÷ formula.
- **Price gaps.** A choice by origin carries, per origin and destination, the average amount booked per taker: the
  gap between the two options at the mover's own terms, as ordered attribution values it.

## Exactness

The split runs on a ledger read at period grain (`read_steps(..., period_steps=True)`), where ordered attribution
puts every customer cause's amount at period-start lever terms. Every factor is then a plain ratio of ledger totals,
and each cell closes as `ledger amount = sign × factors`; a cell that does not is refused, naming its item, period,
group and stratum. Without a grouping, the cells' amounts plus the passed-through causes' equal the ledger's total
change in every period.

- **No takers.** Every factor taken over the takers is undefined (None, not 0) and the amount is 0, while N, r and the
  population averages v̄ and p̄ stay defined.
- **Zero population average.** Where v̄ or p̄ is 0 and there are takers, the average and its selection ratio are
  replaced by one factor, the takers' own average, of the average's type.
- **Signs.** Factors are positive where they can be; the item carries the sign. A gap is signed.
- **Netting at period grain.** Takers are units with a taking in the period, always counted in their item's
  population: a transition's taker that entered the source state during the period is there as an entrant. A change
  undone within the period is invisible at period grain, so incidence is net. An account that enters a valued state
  and moves on within the period books the value to the transition that created it: lead → `monthly` → `annual` in
  one month books the line's value to `purchase`, while `to_annual` counts the account as a taker with an amount of 0.
  `align_ledgers` says how far the period read's causes differ from the event read's.
- **Every taking falls in a cell.** Without a grouping, the split checks that each item's cells hold all its
  takings, so a history the machine allows is never dropped or refused.

## Declaring the split

The declarations live on the machine. Without any, everyone in the source state is eligible and the units take
their defaults:

```json
{"name": "cancel", "source": "active", "target": "churned", "movement": "churn",
 "eligible": "payment_period <> 'annual' OR periods_in_state % 12 = 0"},
{"name": "win_back", "source": "churned", "target": "active", "eligible": "periods_in_state <= 12"},
{"name": "late_conversion", "source": "expired", "target": "active", "movement": "new",
 "rate_basis": "entry_cohort", "anchor": "trial", "eligible": "periods_in_state <= 3"},
{"name": "seats", "role": "endogenous", "decrease": {"eligible": "seats > 1"}},
{"name": "tier", "role": "endogenous", "options": ["basic", "pro"]},
"added": {"name": "line_added", "eligible": "count_distinct(line_periods.product) < 3"}
```

- `eligible`, on a transition, a line change, an attribute and each direction of a term: a SLayer filter expression
  on the unit's state at period start. It may name the account attributes, `periods_in_state` (periods since the unit
  entered its state; 0 for an account entering a transition's source state during the period; the cohort age for an
  entry-cohort basis, the age since the entry into its anchor) and `lines` (the account's lines at period start), and
  for a line-unit item also the line attributes and the non-lookup terms. A null counts as not eligible.
- **Line tests.** Where the unit is the account, a condition may aggregate over the account's lines at period start
  with SLayer's aggregates, naming a line's field as `line_periods.<name>`: a line attribute, a non-lookup term,
  `value` (the line's value at period start) or `*`. "Any line with more than one seat" is
  `count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0`, "no `addon` line" is
  `count(line_periods.*) FILTER (WHERE line_periods.product = 'addon') = 0`, and "a `legacy` line worth something"
  is `count(line_periods.*) FILTER (WHERE line_periods.product = 'legacy' AND line_periods.value > 0) > 0`. An
  account without lines counts 0. A line field outside an aggregate, and a line test where the unit is the line, are
  refused.
- `anchor`, on a transition with the entry-cohort basis: the state whose entry starts its cohort, when that is an
  earlier state than its source. Transitions sharing an anchor are counted on the same cohorts and ages, and
  `Split.cohort_table(anchor=...)` gives, per group, period and entry period, the cohort's size and each sharing
  transition's takers and incidence. An account that reaches the source without entering the anchor is in the
  cohort without an entry period, with a null age, so an age condition counts it as not eligible.
- `unit`, `line` or `account`, on the stopped line change, an attribute and each direction of a term. A transition and
  the added and migration line changes are always per account.
- `increase` and `decrease` on a term, each holding `eligible` and `unit`.
- `options` on an attribute a lookup table is keyed by: its options in order, which makes its shares ordered choices.
  A value outside them is refused.

Declarations are made only on endogenous elements; loading the machine refuses anything else. The `declare-machine`
skill interviews for them.

**Strata.** A condition splits the population into those who satisfy it and those who do not. A taker that fails the
condition counts in the not-eligible stratum; nothing is refused for it. An item without a condition has one stratum.
A line test decides which stratum a unit is in, but a stratum's line totals (v̄, p̄, ℓ̄) run over all its units'
lines, whether or not a line satisfies the line's part of the condition.

## Grouping and association

`split(facts=..., by=[...])` groups the cells by machine attributes at period start. A unit falls in the cell of its
value, a line taking its account's value for an account attribute, and a null in `(none)`. Arrivals use the account's
first value in the period.

Where the unit is the account and the attribute is a line's, an account is counted once in the cell of every value its
period-start lines hold, as SLayer's association does. A taking on a line present at period start falls in that
line's cell; any other taking counts in every cell of its account. Each cell still closes, but the cells need not add
up. Churn by product, with four active accounts, three holding one `core` line worth 100 and the fourth a `core` line
worth 60 and an `addon` line worth 40, the fourth cancelling:

| Product | N | T | v̄ | ρ | Amount |
|---|---|---|---|---|---|
| core | 4 | 1 | 90 | 2/3 | −60 |
| addon | 1 | 1 | 40 | 1 | −40 |

The amounts add up to −100, the counts to 5 accounts, not 4. `Split.adds_up(item)` says which items' cells add up to
their ungrouped cell: those whose unit determines every grouping attribute, and, in amount, the known-value, quantity
and choice-by-origin shapes, whose amounts sit on period-start lines. A drivers tree cut by an attribute shows segment
factors only for those items.

**Grouping fields.** A grouping the source does not record, such as the size of an account, is a field of the facts:
a SLayer expression over the columns of `account_periods` (the account attributes, `state`, `value`,
`periods_in_state` and `lines`), declared in the source store under `meta.metric_trees.account_periods.fields` of
`account_changes`:

```json
{"metric_trees": {"account_periods": {"fields": [
  {"name": "size", "datatype": "String", "expression": "CASE WHEN value >= 100 THEN 'large' ELSE 'small' END"}]}}}
```

`write_facts` adds it to `account_periods` and records it in `Facts.fields`. `split(by=["size"])` and a tree's
`cut="size"` read it on the account's row of each period, for every item's units and for arrivals (whose value at
period start is 0), and a grouping field counts as an account attribute for where the cells add up. A tree cut by a
grouping field reads it from its split's facts or from `facts=`. In a store the scaffold writes, the declaration sits
on the dataset the mapping names for `account_changes`, or, over a relation, in the mapping entry's own `meta`.

## Currency

The split runs on the translated ledger, with every monetary factor in the reporting currency at the rate that
translates the period's entries: the rate on the day before the period, else the currency's first rate inside it.
Facts from an untranslated ledger of a machine naming a currency split only when grouped by the currency attribute.

## The facts

`write_facts` re-reads the period steps from the store as of the ledger's date and writes, into the target directory,
`facts.duckdb`, `facts.json` (the `Facts` model, loaded again by `Facts.load`) and a SLayer store over the tables. The
facts are derived and rebuildable: writing replaces the target's facts.

| Table | One row per | Columns |
|---|---|---|
| `account_periods` | account and period, from its first change | state, account attributes, value, `periods_in_state` and `lines` at period start |
| `state_periods` | account, period and state it was in during the period: at period start, and each state its booked transitions entered | `entered`, and the account's columns at period start, with `periods_in_state` 0 for an entered state |
| `line_periods` | line present at period start, and period | the account's columns, line attributes, non-lookup terms, value, `price__<term>` |
| `cohort_periods` | cohort membership and period: each entry into an anchor state from its period on, and each period an account is in an entry-cohort transition's source state before entering its anchor | the membership key `cohort`, the anchor `state`, `source` (for a membership without entry), entry period, age, account attributes at entry |
| `takings` | account, line, period and item taken | amount, `at_start`, `quantity__<term>`, destination, choice, base and `price__<term>` on entry, a transition's source state, an entry-cohort transition's `cohort` key |

Each item with a condition has a saved metric `eligible__<item>` on its population's dataset: `state_periods` for a
transition's source state, `cohort_periods` for an entry cohort, `account_periods` or `line_periods` for the rest. Read
with one row per unit, it says whether the unit satisfies the condition; the split reads it in a first query stage
keyed by the unit. A transition's takings join their source state's `state_periods` row, and an entry-cohort
transition's its `cohort_periods` row by the membership key. The split is a set of SLayer queries on these datasets,
so any other question about who could act and who did is one too.

## Worked example

The SaaS example (`uv run python examples/saas_tree.py`) declares the split in `examples/saas/machine_declared.json`,
reads the fixture at period grain, writes its facts and splits them. Its March cells with takers:

```text
  conversion  N 4, T 1, amount +70.00
      population population              2  2026-01-01
      incidence  incidence               0  2026-01-01
      population population              2  2026-02-01
      incidence  incidence             0.5  2026-02-01
      lines      quantity                1
      share      choice                  1  core|basic
      base       price                  20  core|basic
      quantity   quantity                5  core|basic, seats
      price      price                  10  core|basic, seats
  trial_expiry  N 4, T 1, amount +0.00
      population population              2  2026-01-01
      incidence  incidence               0  2026-01-01
      population population              2  2026-02-01
      incidence  incidence             0.5  2026-02-01
  migration  N 5, T 1, amount -10.00
      population population              5
      incidence  incidence             0.2
      gap        amount                -10
  seats.increase  N 6, T 1, amount +24.00
      population population              6
      incidence  incidence          0.1667
      quantity   quantity                2  seats
      price      price               10.83  seats
      selection  selection           1.108  seats
```

- `conversion` counts its trials per start cohort: of the two January trials none converted in March, and of the two
  February trials one did, so T = 2 × 0 + 2 × 0.5 = 1. The converting line is `core` `basic` with 5 seats: 1 × 1 ×
  (20 + 10 × 5) = 70.
- `trial_expiry` shares those cohorts: the other February trial expired, an incidence-only item with an amount of 0.
- `migration` is a gap: one of five active accounts swapped a line for one worth 10 less, 5 × 0.2 × −10 = −10.
- `seats.increase`: one of six lines added 2 seats. The average seat price of the six lines at period start is 10.83;
  the line that added seats pays 12, so selection is 12 ÷ 10.83 = 1.108, and 6 × 1/6 × 2 × 10.83 × 1.108 = 24.

`line_added` declares a line test, fewer than three products held, which every active account passes in March:

```text
  line_added (eligible)  N 5, T 0, amount +0.00
  line_added (not eligible)  N 0, T 0, amount +0.00
```

`conversion`, `trial_expiry` and `late_conversion` are all anchored on `trial`, the last through `anchor: trial` from
`expired`, so the cohort table of `trial` counts all three on the same cohorts. The February trial that expired in
March converts late in May, at age 3:

```text
  2026-01  entered 2026-01, size 2: conversion 1 (0.5), trial_expiry 0 (0), late_conversion 0 (0)
  2026-02  entered 2026-01, size 2: conversion 1 (0.5), trial_expiry 0 (0), late_conversion 0 (0)
  2026-02  entered 2026-02, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 0 (0)
  2026-03  entered 2026-01, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 0 (0)
  2026-03  entered 2026-02, size 2: conversion 1 (0.5), trial_expiry 1 (0.5), late_conversion 0 (0)
  2026-04  entered 2026-01, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 0 (0)
  2026-04  entered 2026-02, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 0 (0)
  2026-05  entered 2026-01, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 0 (0)
  2026-05  entered 2026-02, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 1 (0.5)
  2026-06  entered 2026-01, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 0 (0)
  2026-06  entered 2026-02, size 2: conversion 0 (0), trial_expiry 0 (0), late_conversion 0 (0)
```

The example's mapping declares the grouping field `size` (`large` from a value of 100 at period start), and
`split(by=["size"])` cuts `seats.increase` by it:

```text
  seats.increase [large]  N 2, T 0, amount +0.00
  seats.increase [small]  N 4, T 1, amount +24.00
```

In the drivers tree with the split, each item's cause is the product of its factors, negated for a sign −, and a
condition's item the sum of its two strata:

```text
│  │  └─ seats.decrease                                                               0.00      0.00         +0.00  PP
│  │     ├─ seats.decrease/eligible                                                   0.00      0.00         +0.00  PP
│  │     │  ├─ seats.decrease/eligible/population                                     4.00      5.00             —  PP
│  │     │  ├─ seats.decrease/eligible/incidence                                      0.00      0.00             —  PP
│  │     │  ├─ seats.decrease/eligible/quantity                                          —         —             —  PP        no data
│  │     │  ├─ seats.decrease/eligible/price                                         11.75      9.40             —  PP
│  │     │  └─ seats.decrease/eligible/selection                                         —         —             —  PP        no data
│  │     └─ seats.decrease/not_eligible                                               0.00      0.00         +0.00  PP
│  │        ├─ seats.decrease/not_eligible/population                                 2.00      1.00             —  PP
│  │        ├─ seats.decrease/not_eligible/incidence                                  0.00      0.00             —  PP
│  │        ├─ seats.decrease/not_eligible/quantity                                      —         —             —  PP        no data
│  │        ├─ seats.decrease/not_eligible/price                                      9.00     10.00             —  PP
│  │        └─ seats.decrease/not_eligible/selection                                     —         —             —  PP        no data
```

No line cut seats in March, so the factors after incidence are undefined (`—`) while the population and its average
seat price stay defined. In the roll-up, a node decomposed by a product is a leaf with its own baseline; the factor
nodes below it get an actual and a baseline from their own scenario's provider, but no contribution. Contributions
through product nodes belong to the variance bridge. An incidence-only item stays a leaf, since no product of its
factors rebuilds its amount of 0.
