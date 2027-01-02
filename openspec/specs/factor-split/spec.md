# factor-split Specification

## Purpose
Splits each customer-driven item of a period ledger exactly into typed factors (population, incidence, selection,
choice, quantity and price), so that every behaviour can later be given a baseline of its own and every lever keeps
its exact amount.

## Requirements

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

### Requirement: Cells, takers and strata
The split SHALL return, per item, period, group and stratum, one cell with the population count N, the takers T, the
factors and the ledger's amount A. A taker SHALL be a unit of the cell's population with a taking of the item in the
period; for arrivals, an account with one. The strata SHALL be the population units that satisfy the item's
condition and those that do not; an item without a condition SHALL have the one stratum. A taker that fails the
condition SHALL be counted in the not-eligible stratum, and nothing SHALL be refused for it. Cells SHALL exist for
every period of the facts, for every stratum, and for every group with a population unit or a taking. Every taking of
an item SHALL fall in one of its cells: the split SHALL refuse no history that the machine allows.

#### Scenario: Taker outside the window
- **WHEN** `win_back` declares `eligible: "periods_in_state <= 12"`, three accounts churned within 12 periods and none returns, and one that churned 14 periods ago returns with a line worth 28
- **THEN** the eligible cell has N 3, T 0 and amount 0, and the not-eligible cell has N 1, T 1 and amount 28

#### Scenario: One stratum
- **WHEN** `suspend` declares no condition
- **THEN** it has one cell per period and group

#### Scenario: Empty period
- **WHEN** no account cancels in February
- **THEN** February's `cancel` cell has its population, T 0 and amount 0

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

### Requirement: Known value shape
A known-value cell SHALL carry v̄ (type known value) and ρ (type selection), with A = − N × r × [ℓ̄ ×] v̄ × ρ. For a
transition, v̄ SHALL be the period-start value of the cell's population ÷ N and ρ = (−A ÷ T) ÷ v̄. For a stopped
line, v̄ SHALL be the period-start value of the population's lines ÷ their number and ρ = (−A ÷ L) ÷ v̄.

#### Scenario: Churn
- **WHEN** four active accounts are worth 100, 300, 50 and 150 at the start of March and the one worth 100 cancels
- **THEN** `cancel` has N 4, r 0.25, v̄ 150, ρ 2/3 and amount −100

#### Scenario: Stopped line per account
- **WHEN** `line_stopped` declares `unit: account`, five accounts hold ten lines worth 20 each, and one account stops two of its lines
- **THEN** the cell has N 5, r 0.2, ℓ̄ 2, v̄ 20, ρ 1 and amount −40

### Requirement: Quantity shape
A quantity cell SHALL carry q̄ (type quantity), p̄ (type price) and ρ (type selection), with
A = sign × N × r × [ℓ̄ ×] q̄ × p̄ × ρ. Q SHALL be the takings' quantity, q̄ = Q ÷ L, p̄ the population's lines' price
per unit of the term at period start ÷ their number, and ρ = (sign × A ÷ Q) ÷ p̄.

#### Scenario: Seat increase
- **WHEN** five lines have seat prices 10, 20, 10, 20 and 5 at the start of March, and the two at 20 add 3 and 2 seats, booked +60 and +40
- **THEN** `seats.increase` has N 5, r 0.4, q̄ 2.5, p̄ 13, ρ 20/13 and amount 100

#### Scenario: Seat decrease
- **WHEN** of four lines with a seat price of 10 one cuts 2 seats, booked −20
- **THEN** `seats.decrease` has N 4, r 0.25, q̄ 2, p̄ 10, ρ 1 and amount −20

#### Scenario: Price after the choice
- **WHEN** two lines are `basic` at a seat price of 10 at the start of March, and one moves to `pro` at 20 and adds 3 seats, booked `seats` +60
- **THEN** `seats.increase` has p̄ 10 and ρ 2

### Requirement: Choice then quantity shape
A cell of this shape SHALL carry ℓ̄ = L ÷ T and, per option k taken (the tuple of a line's endogenous key
attributes), s_k = L_k ÷ L (type choice), b̄_k = the lines' base ÷ L_k (type price) and, per endogenous term t,
q̄_tk = Q_tk ÷ L_k (type quantity) and p̄_tk = the lines' price × quantity ÷ Q_tk (type price, undefined when Q_tk is
0, its product then counting as 0), with

A = N × r × ℓ̄ × Σ_k s_k × (b̄_k + Σ_t p̄_tk × q̄_tk),

the count taking the place of N × r for arrivals. The choice SHALL have the type ordered choice when the machine has
one endogenous key attribute and it declares its options.

#### Scenario: New business
- **WHEN** in March one account purchases a `core` `basic` line with 5 seats (base 20, seat price 10), and another a `core` `basic` line with 3 seats and an `addon` `basic` line with 2 seats (base 10, seat price 5)
- **THEN** `purchase` has the count 2, ℓ̄ 1.5, for `core` `basic` s 2/3, b̄ 20, q̄ 4 and p̄ 10, for `addon` `basic` s 1/3, b̄ 10, q̄ 2 and p̄ 5, and amount 140

#### Scenario: Entry with no line
- **WHEN** an account enters a valued state in March with no line
- **THEN** its cell has T 1, ℓ̄ 0, no options and amount 0

#### Scenario: Booked entry value
- **WHEN** the only purchase of March is a line with base 20, seat price 10 and 5 seats, booked at 77
- **THEN** `purchase` has b̄ 22, p̄ 11 and amount 77

#### Scenario: Two quantity terms
- **WHEN** a machine has the endogenous terms `seats` and `storage`, and the one line purchased has base 10, 2 seats at 5 and 4 units of storage at 1
- **THEN** its cell has b̄ 10, q̄ 2 and p̄ 5 for `seats`, q̄ 4 and p̄ 1 for `storage`, and amount 24

### Requirement: Choice by origin shape
A cell of this shape SHALL carry, per origin j (the attribute's value at period start), N_j, T_j and r_j, and per
destination k (its value at period end) taken from j, s_jk = T_jk ÷ T_j (type choice, or ordered choice when the
attribute declares its options) and ḡ_jk = A_jk ÷ T_jk (type price, signed), with A = Σ_j N_j × r_j × Σ_k s_jk × ḡ_jk.
A line that ends on its origin SHALL be no taker. A value of an attribute with declared options that is not among
them MUST be refused, naming the attribute and the value.

#### Scenario: Tier change
- **WHEN** three lines are `basic` and two `pro` at the start of March, and one `basic` line moves to `pro`, booked `tier` +30
- **THEN** `tier` has for `basic` N 3, r 1/3, s 1 and ḡ 30 to `pro`, for `pro` N 2 and r 0, and amount 30

#### Scenario: Two destinations
- **WHEN** of four `basic` lines one moves to `pro`, booked +30, and one to `enterprise`, booked +90
- **THEN** `basic` has r 0.5, s 0.5 and ḡ 30 to `pro`, s 0.5 and ḡ 90 to `enterprise`

#### Scenario: Undeclared option
- **WHEN** `tier` declares `options: ["basic", "pro"]` and a line is `enterprise`
- **THEN** the split fails naming `tier` and `enterprise`

### Requirement: Gap and incidence-only shapes
A gap cell SHALL carry ḡ = A ÷ T (type amount, signed), with A = N × r × ḡ. An incidence-only cell SHALL carry no
factor after incidence and an amount of 0.

#### Scenario: Migration
- **WHEN** of ten active accounts one stops a line worth 50 and starts one worth 80 in March, booked as a migration
- **THEN** `migration` has N 10, r 0.1, ḡ 30 and amount 30

#### Scenario: Trial expiry
- **WHEN** a machine has an endogenous transition from `trial` to `expired`, both unvalued, and one of four trials expires
- **THEN** its cell has N 4, r 0.25, no further factor and amount 0

### Requirement: Exact closure
Every factor SHALL be the ratio of totals stated for it, over the units left at that point. With no taker, every
factor taken over the takers SHALL be undefined and the amount 0, while N, r and the population averages v̄ and p̄
stay defined. Where a population average (v̄ or p̄) is 0 and the
amount is not, the average and its selection ratio SHALL be replaced by one factor, the takers' own average
(sign × A ÷ T, ÷ L or ÷ Q, as the shape divides), of the average's type. A cell whose shape's expression, times its
sign, differs from its amount by more than the tolerance MUST be refused, naming the item, period, group and
stratum. Without a grouping, the cells' amounts plus the passed-through causes' amounts SHALL equal the ledger's
total change in every period, and each passed-through cause SHALL carry its exact amount per period.

#### Scenario: No takers
- **WHEN** no line adds seats in March
- **THEN** `seats.increase` has its N, r 0, its p̄, an undefined q̄ and ρ, and amount 0

#### Scenario: Zero population average
- **WHEN** every line is on a free option with a seat price of 0 at the start of March, and one moves to a paid option at 20 and adds 3 seats, booked `seats` +60
- **THEN** `seats.increase` carries no p̄ and no ρ but one price factor of 20, and its product is 60

#### Scenario: Every cell closes
- **WHEN** the fixture's facts are split
- **THEN** every cell's expression times its sign equals its amount within the tolerance

#### Scenario: Split closes to the ledger
- **WHEN** the fixture's facts are split without a grouping
- **THEN** in every period the cells' amounts plus the passed-through amounts equal the ledger's total change, and `fx_changes` and `discount` carry the ledger's amounts

#### Scenario: Path within the period
- **WHEN** valued states `monthly` and `annual` are joined by `to_annual`, and an account in lead at period start with a
  line worth 200 purchases `monthly` on Mar 5 and moves to `annual` on Mar 20, read at period grain
- **THEN** March's `purchase` cell has the count 1 and amount 200, its `to_annual` cell has the account in its
  population as an entrant and as its taker with amount 0, every cell closes, and nothing is refused

### Requirement: Factor types and roles
Each factor SHALL carry its name, type and value and, where it has one, its option, origin, term or entry period.
The types SHALL be population, arrivals, incidence, selection, quantity, choice, ordered choice, known value, price
and amount. Arrivals, incidence, selection, quantity, choice and ordered choice SHALL have the role endogenous,
price the role controlled, and population, known value and amount no role.

#### Scenario: Roles of a churn cell
- **WHEN** a `cancel` cell is returned
- **THEN** its N has the type population and no role, r incidence and endogenous, v̄ known value and no role, ρ selection and endogenous

#### Scenario: Ordered choice
- **WHEN** `tier` declares its options and a `tier` cell is returned
- **THEN** its shares have the type ordered choice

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

### Requirement: Currency of a split
Facts written from an untranslated ledger of a machine that names a currency MUST be refused unless the grouping
contains the currency attribute.

#### Scenario: Untranslated and ungrouped
- **WHEN** the fixture's untranslated facts are split without a grouping
- **THEN** the split fails saying to translate the ledger or to group by `currency`

#### Scenario: Untranslated by currency
- **WHEN** the same facts are split by `currency`
- **THEN** each currency's cells are in that currency and close

#### Scenario: Translated
- **WHEN** the fixture's translated facts are split without a grouping
- **THEN** the split succeeds, and `cancel`'s N × v̄ in a period equals the translated ledger's opening value of the accounts in its population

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
