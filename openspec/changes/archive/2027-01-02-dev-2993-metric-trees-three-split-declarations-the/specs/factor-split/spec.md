## ADDED Requirements

### Requirement: Conditions on the account's lines
Where an item's condition aggregates over `line_periods`, a population unit SHALL be eligible by that aggregate over
the lines its account holds at period start, an account without lines having none. Each unit SHALL fall in exactly
one stratum, and the line totals of a stratum (its v̄, p̄ and ℓ̄) SHALL be taken over all the lines of its units,
whether or not a line satisfies the line's part of the condition. An entrant into a transition's source state and a
cohort membership SHALL be judged by the account's lines at period start.

#### Scenario: Any line satisfies
- **WHEN** the `stopped` line change declares `unit: account` and `eligible: "count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0"`, three accounts each hold one line with 2 seats worth 20, a fourth holds lines with 1 and 2 seats worth 10 and 20, and a fifth one line with 1 seat worth 10
- **THEN** the eligible cell has N 4 and v̄ 18, over five lines worth 90, and the not-eligible cell has N 1 and v̄ 10

#### Scenario: No line of a product
- **WHEN** the `added` line change declares `eligible: "count(line_periods.*) FILTER (WHERE line_periods.product = 'addon') = 0"`, and of three active accounts one holds an `addon` line
- **THEN** the eligible cell has N 2 and the not-eligible cell N 1

#### Scenario: Line test beside an account attribute
- **WHEN** `cancel` declares `eligible: "payment_period <> 'annual' AND count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0"`, and of three active accounts one pays annually with a 5-seat line, one monthly with a 5-seat line and one monthly with a 1-seat line
- **THEN** the eligible cell has N 1 and the not-eligible cell N 2

#### Scenario: Taker failing a line test
- **WHEN** under the same condition the monthly account with the 1-seat line, worth 30, cancels
- **THEN** the not-eligible cell has T 1 and amount −30, the eligible cell T 0, and nothing is refused

#### Scenario: Entrant judged by its lines at period start
- **WHEN** `cancel` declares `eligible: "count(line_periods.*) > 0"`, and an account in lead at period start purchases a line and cancels within March
- **THEN** it is in March's not-eligible cell of `cancel`

### Requirement: Cohort table
A split SHALL give, for an anchor state, one row per group, period and entry period with a membership, carrying the
cohort's size (the memberships entered in that period, over both strata) once and, for each transition anchored on
that state, its takers and its incidence, the takers ÷ the size. Memberships without entry SHALL NOT appear in it.
A state that anchors no transition MUST be refused, naming it.

#### Scenario: Shared anchor
- **WHEN** three accounts start a trial in January, one converts in January, two expire in February and one of those converts by `late_conversion` in April, all three transitions anchored on `trial`
- **THEN** the table of `trial` has for the January cohort the size 3 in every period, in January `conversion` with 1 taker and incidence 1/3, in February `trial_expiry` with 2 takers and incidence 2/3, and in April `late_conversion` with 1 taker and incidence 1/3

#### Scenario: Strata summed
- **WHEN** `late_conversion` declares a condition that one of the three January memberships fails
- **THEN** the table still has the size 3 for the January cohort

#### Scenario: Not an anchor
- **WHEN** the table of `active` is asked for and no transition is anchored on `active`
- **THEN** it fails naming `active`

## MODIFIED Requirements

### Requirement: Items
The split SHALL derive its items from the machine. Each is one customer event type with a name, a unit, a sign and a
shape:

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

Only endogenous transitions and line changes SHALL be items. A transition whose source is the machine's initial
state SHALL have no population: its takers are arrivals. A transition with an entry-cohort basis SHALL take as its
population the entry cohorts of its anchor, and the accounts in its source state during the period that never
entered the anchor. Any other transition's population SHALL be the accounts in its
source state at period start and those entering it during the period along their period's path of transitions, each
counted once; an entrant SHALL be judged by its attributes, lines and value at period start, with `periods_in_state`
0. Every other item's population SHALL be judged at period start. With the unit `account`, the population of a term, attribute
or stopped-line item SHALL be the accounts in a valued state that have a line. Every cause of the ledger that is no
item SHALL be passed through.

#### Scenario: Items of the fixture machine
- **WHEN** the items of the fixture machine are derived
- **THEN** they are its seven transitions, `seats.increase`, `seats.decrease`, `product`, `tier`, `line_added`, `line_stopped` and `migration`, and `discount`, `custom_seat_price`, `price_version`, `residual` and `fx_changes` are passed through

#### Scenario: Arrivals
- **WHEN** the fixture's `purchase` (lead → active) and `trial_start` (lead → trial) are derived
- **THEN** both have no population, `purchase` has the shape choice then quantity and `trial_start` incidence only

#### Scenario: Entrant into the source state
- **WHEN** of four accounts active at the start of March one cancels, and an account in lead at period start purchases
  and then cancels within March
- **THEN** March's `cancel` cell has N 5 and T 2

#### Scenario: Controlled transition
- **WHEN** a machine declares a transition with the role controlled
- **THEN** it is passed through and is no item

#### Scenario: Population of an anchored transition
- **WHEN** three accounts start a trial in January, one converts in January and two expire in February, and in April one of the expired converts by `late_conversion`, anchored on `trial`
- **THEN** April's `late_conversion` cell has N 3 and T 1 for the January cohort

### Requirement: Incidence
Every cell with a population SHALL carry N (type population) and r = T ÷ N (type incidence), with r undefined when
N is 0. A cell of arrivals SHALL carry T as its count (type arrivals) in their place. For an entry-cohort basis the
cell SHALL carry, per entry period c with a membership in the cell, N_c (the memberships entered in c), T_c (those
taking the item in the period) and r_c = T_c ÷ N_c; where the cell holds memberships without entry, it SHALL carry
their N, T and r likewise, with no entry period; T SHALL be the sum over all of them, and the cell's other factors
SHALL be taken over all its takers. Where the unit is the account and the item's takings are per line, the cell SHALL carry
ℓ̄ = L ÷ T (type quantity), L being the takers' lines with a taking, except for the known-value shape of a
transition.

#### Scenario: Rate
- **WHEN** four accounts are active at the start of March and one cancels
- **THEN** March's `cancel` cell has N 4, T 1 and r 0.25

#### Scenario: Cohorts
- **WHEN** four accounts started a trial in January and two in February, and in February one of each converts
- **THEN** February's `conversion` cell has N 4, T 1, r 0.25 for the January cohort, N 2, T 1, r 0.5 for the February cohort, and T 2

#### Scenario: Arrivals count
- **WHEN** two accounts purchase in March
- **THEN** March's `purchase` cell has the count 2, no N and no r

#### Scenario: Empty population
- **WHEN** no account is suspended at the start of March
- **THEN** March's `unsuspend` cell has N 0, T 0, an undefined r and amount 0

#### Scenario: Lines per taker
- **WHEN** `seats.increase` declares `unit: account`, ten accounts have lines, and two of them add seats, one on two lines
- **THEN** the cell has N 10, T 2, r 0.2 and ℓ̄ 1.5

#### Scenario: Transitions sharing an anchor
- **WHEN** three accounts start a trial in January, one converts in January and two expire in February, with `conversion`, `trial_expiry` and `late_conversion` all anchored on `trial`
- **THEN** January's `conversion` cell has N 3, T 1 and r 1/3 for the January cohort, and February's `trial_expiry` cell has N 3, T 2 and r 2/3 for it

#### Scenario: Account without an anchor entry
- **WHEN** an account that never entered `trial` is in `expired` at the start of April and converts by `late_conversion` in April with a line worth 70
- **THEN** April's `late_conversion` cell carries a population of 1 and an incidence of 1 with no entry period, counts the account among its takers, has the amount 70 and closes

#### Scenario: Age condition without an anchor entry
- **WHEN** `late_conversion` declares `eligible: "periods_in_state <= 3"` and the same account converts
- **THEN** it is in the not-eligible stratum with its taking, and nothing is refused

### Requirement: Grouping and association
The split MAY be grouped by attributes of the machine and by grouping fields of the facts, together or apart;
another name MUST be refused. A population unit SHALL fall in
the cell of its attribute value at period start, a line taking its account's value for an account attribute, and a
null value falling in `(none)`. Arrivals SHALL use the account's first value in the period. A grouping field
SHALL be read on the account's `account_periods` row of the period, for the units of every item and for arrivals,
and SHALL count as an account attribute for where the cells add up. Where the unit is the
account and the attribute is a line's, the account SHALL be counted once in the cell of every value its period-start
lines hold, and in `(none)` when it has no line. A taking on a line present at period start SHALL fall in that
line's cell; any other taking SHALL be counted in every cell of its account. Each cell SHALL close exactly. The
cells of an item SHALL add up to its ungrouped cell in N, T and amount where the unit determines every grouping
attribute, and in amount also where every taking is on a line present at period start.

#### Scenario: By region
- **WHEN** churn is grouped by `region`, with three active accounts in `emea` and one in `americas`, and one `emea` account worth 100 cancels
- **THEN** `emea` has N 3, T 1 and amount −100, `americas` has N 1 and T 0, and they add up to the ungrouped cell

#### Scenario: Associated counts, partitioned amounts
- **WHEN** churn is grouped by `product`, four accounts are active, three hold one `core` line worth 100 each, and the fourth holds a `core` line worth 60 and an `addon` line worth 40 and cancels
- **THEN** `core` has N 4, T 1, v̄ 90, ρ 2/3 and amount −60, `addon` has N 1, T 1, v̄ 40, ρ 1 and amount −40, and the amounts add up to −100 while the N add up to 5, not 4

#### Scenario: Associated amounts
- **WHEN** `line_added` is grouped by `product`, and an account holding `core` and `addon` adds a line worth 30
- **THEN** both the `core` and the `addon` cell count it as a taker with an amount of 30, and each cell closes

#### Scenario: Account without lines
- **WHEN** `win_back` is grouped by `product` and the churned accounts have no lines
- **THEN** all of them, and the item's whole amount, are in the `(none)` cell

#### Scenario: Unknown attribute
- **WHEN** the split is grouped by `plan`, which the machine does not declare
- **THEN** it fails naming `plan`

#### Scenario: By a grouping field
- **WHEN** the facts hold the field `size`, `small` below 100 and `large` from 100, churn is grouped by `size`, four active accounts are worth 100, 300, 50 and 150, and the one worth 100 cancels
- **THEN** `large` has N 3, T 1 and amount −100, `small` has N 1 and T 0, and they add up to the ungrouped cell

#### Scenario: Line-unit item by a grouping field
- **WHEN** `seats.increase` is grouped by `size`, and an account worth 150 holds two lines of which one adds seats
- **THEN** both lines are in the `large` cell, which has N 2 and T 1

#### Scenario: Arrival by a grouping field
- **WHEN** `purchase` is grouped by `size` and an account purchases a line worth 300 in March
- **THEN** it is counted in `small`, the class of its value of 0 at period start

#### Scenario: Attribute and field together
- **WHEN** churn is grouped by `region` and `size`
- **THEN** each cell holds the accounts of one region and one size, each cell closes, and the cells add up to the ungrouped cell
