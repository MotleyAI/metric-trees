# period-facts Specification

## Purpose
Materializes a period ledger and the state of every account and line at each period start as tables in a local
DuckDB file with a SLayer store over them, so that the split into factors, and any other question about who could
act and who did, is a SLayer query.

## Requirements

### Requirement: Writing the facts
Writing the facts SHALL take a ledger, the store it was read from and a target directory, and SHALL write a DuckDB
file and a SLayer store into the target, replacing facts already there. It SHALL read the period steps from the store
as of the ledger's as-of date, and the exchange rates when the ledger is translated. It MUST refuse a ledger that was
not computed from a period read, and a grouped ledger. It SHALL return, and save in the target so that it can be
loaded again, the machine, the periods, the as-of date and whether the facts are translated.

#### Scenario: Written and loaded
- **WHEN** the fixture's translated period ledger is written to an empty directory
- **THEN** the directory holds the DuckDB file and the store, and loading the facts from it gives the same machine, periods, as-of date and translated mark

#### Scenario: Event ledger
- **WHEN** a ledger computed from an event read is written
- **THEN** writing fails saying the facts need a period read

#### Scenario: Grouped ledger
- **WHEN** a grouped period ledger is written
- **THEN** writing fails saying to write the facts before grouping

#### Scenario: Rewritten
- **WHEN** facts are written twice to one directory, the second time from a ledger with one period fewer
- **THEN** the tables hold only the second ledger's periods

### Requirement: Period-start tables
The facts SHALL hold:

- `account_periods`: one row per account and period, from the period of the account's first change to the ledger's
  last, with its state, account attributes and value at period start, `periods_in_state` (the number of periods from
  the one in which it last entered that state to this one, so 1 in the period after) and `lines` (its lines present
  at period start). In the period of its first change the row SHALL hold the machine's initial state, a null
  `periods_in_state`, no lines, a value of 0, and the account's first attribute values in the period.
- `state_periods`: one row per account, period and state the account was in during the period: its state at period
  start, and every state its booked transitions of the period entered, in the path's order, each once. A row SHALL
  carry whether its state was entered during the period, the account's attributes, value and `lines` at period start,
  and `periods_in_state`, 0 for an entered state.
- `line_periods`: one row per line present at period start and period, with its account, line attributes,
  non-lookup terms and value at period start, and for each endogenous term the line's price per unit of that term.
- `cohort_periods`: for each source state of a transition with an entry-cohort basis, one row per entry of an account
  into that state and period, from the entry's period to the ledger's last, with the entry period, the age in periods
  and the account's attributes at entry. A re-entry SHALL be a new membership, and rows SHALL continue after the
  account leaves the state.

An account's value SHALL be the sum of its lines' values. A line's value SHALL be its booked value when it has one,
and 0 while its account is in an unvalued state. The price per unit of a term SHALL be the value expression at the term equal to 1 minus at the
term equal to 0, with the line's other levels as they are. The values at period start SHALL be those the ledger
closes the previous period with.

#### Scenario: Account row
- **WHEN** an account entered `active` in January with two lines worth 60 and 40, and nothing changed since
- **THEN** its March row has state `active`, `periods_in_state` 2, `lines` 2 and value 100

#### Scenario: Line absent at period start
- **WHEN** a line is added on Mar 10
- **THEN** it has no March row and has an April row

#### Scenario: Price per unit
- **WHEN** a line's value is (base fee 20 + seat price 10 × seats) × (1 − discount 0.25), and `seats` is endogenous
- **THEN** its price per unit of `seats` is 7.5

#### Scenario: Unvalued account
- **WHEN** an account is `churned` at period start and still has a line recorded
- **THEN** the line's value and the account's value are 0

#### Scenario: First period
- **WHEN** an account's first change is on Jan 10, to `active` in region `emea`
- **THEN** its January row has the initial state, region `emea`, no lines and a value of 0, and its February row has state `active`

#### Scenario: States of a period
- **WHEN** an account in lead at the start of March purchases on Mar 5 and cancels on Mar 20
- **THEN** its March `state_periods` rows are `lead` (not entered), `active` and `churned` (both entered, with
  `periods_in_state` 0), each with the account's period-start value of 0

#### Scenario: Cohort membership
- **WHEN** an account enters `trial` in January, converts in February, and `conversion` has an entry-cohort basis
- **THEN** it has `cohort_periods` rows for January, February and every later period, with entry period January and ages 0, 1, 2, …

#### Scenario: Re-entry
- **WHEN** an account enters a cohort state in January, leaves it, and enters it again in April
- **THEN** it has two memberships, with entry periods January and April

### Requirement: Takings
`takings` SHALL hold one row per account, line, period and item that the account or line took in the period, with the
line null for an event that has no line. Items SHALL be those of the factor split: a transition, `<term>.increase` or
`<term>.decrease`, an endogenous key attribute, and a line change. A row SHALL carry the amount the ledger booked for
it, 0 when it booked none, and:

- for a term item, the quantity: the absolute change of the term over the period;
- for an attribute item, the destination: the attribute's value at period end;
- for a line of a transition into a valued state or of an added line, the line's choice (its endogenous key
  attributes at period end), its quantity per endogenous term, and its base amount and price per unit of each term,
  such that base plus price times quantity over the terms equals the row's amount;
- for a transition, its source state, and for one with an entry-cohort basis, the entry period.

The rows SHALL come from the ledger's period entries and its booked transitions and line changes: a transition and
each of its lines, a booked line change, and each in-state entry of an endogenous term or key attribute. A term
entry SHALL be an increase when the term rose over the period and a decrease when it fell. In a period in which an
account's transition is booked, its lines SHALL have no term, attribute or line-change takings. Causes that are no
item SHALL have no takings. Per period and item, the takings' amounts SHALL sum to the ledger's amount for that item.

A line's base and prices SHALL be the value expression at every endogenous term equal to 0, and the change from
setting one term to 1, at the line's other levels at period end; when the line has a booked value, all of them SHALL
be scaled by booked value ÷ formula value, and when the formula value is 0 the booked value SHALL be the base and
the prices 0.

#### Scenario: Churn
- **WHEN** an account with lines worth 60 and 40 cancels in March
- **THEN** March has two `cancel` takings for it, −60 and −40, one per line

#### Scenario: Value-less transition
- **WHEN** an account goes from lead to trial in January
- **THEN** January has one `trial_start` taking for it with a null line and amount 0

#### Scenario: Seat increase
- **WHEN** a line's seats go from 10 to 13 in March and the ledger books `seats` +60 for it
- **THEN** March has a `seats.increase` taking for the line with amount 60 and quantity 3, and no `seats.decrease` taking

#### Scenario: Tier change
- **WHEN** a line moves from `basic` to `pro` in March and the ledger books `tier` +30
- **THEN** March has a `tier` taking for the line with amount 30 and destination `pro`

#### Scenario: Entry line
- **WHEN** an account purchases a `core` `basic` line with 5 seats, base fee 20, seat price 10 and no discount
- **THEN** its `purchase` taking has choice `core`, `basic`, quantity 5, base 20, price 10 and amount 70

#### Scenario: Booked entry value
- **WHEN** the same line has a booked value of 77
- **THEN** its taking has amount 77, base 22 and price 11

#### Scenario: Booked value with a zero formula
- **WHEN** an entering line has a formula value of 0 and a booked value of 15
- **THEN** its taking has base 15 and price 0

#### Scenario: Transition suppresses line items
- **WHEN** in March an account churns and one of its lines had added seats earlier in the month
- **THEN** March has `cancel` takings for its lines and no `seats.increase` taking

#### Scenario: Lever has no takings
- **WHEN** a line's controlled discount changes in March
- **THEN** March has no taking for it

#### Scenario: Takings close to the ledger
- **WHEN** the fixture's facts are written
- **THEN** for every period and item, the takings' amounts sum to the ledger's period entries of that item

### Requirement: Datasets over the facts
The store SHALL hold one dataset per table, with `takings` related to `line_periods` by account, line and period and
to `account_periods` by account and period, `line_periods` related to `account_periods` by account and period,
`cohort_periods` related to `account_periods` by account and period, `state_periods` related to `account_periods` by
account and period, `takings` related to `cohort_periods` by account, state, entry period and period, and `takings`
related to `state_periods` by account, period and state. The population of a transition with a state population SHALL
be its source state's `state_periods` rows. A taking whose line
was not present at period start SHALL have no `line_periods` row. For every item with a population, the dataset of
its population SHALL carry a boolean field telling whether the row satisfies the item's condition, true for every
row when none is declared; a null in the condition SHALL count as not satisfied. A condition that the store cannot
parse MUST be refused when the facts are written, naming the item.

#### Scenario: Eligibility field
- **WHEN** `cancel` declares `eligible: "payment_period <> 'annual' OR periods_in_state % 12 = 0"` and the facts are written
- **THEN** an annual payer's `account_periods` row with `periods_in_state` 5 is not eligible for `cancel`, and a monthly payer's is

#### Scenario: No condition
- **WHEN** `suspend` declares no condition
- **THEN** every `account_periods` row is eligible for `suspend`

#### Scenario: Null in a condition
- **WHEN** `cancel` declares `eligible: "payment_period = 'monthly'"` and an account's payment period is null
- **THEN** that account is not eligible for `cancel`

#### Scenario: Unparseable condition
- **WHEN** `cancel` declares `eligible: "payment_period ="`
- **THEN** writing the facts fails naming `cancel`

#### Scenario: Entry line without a period-start row
- **WHEN** an account purchases a line in March
- **THEN** its `purchase` taking joins to no `line_periods` row

### Requirement: Currency of the facts
Every monetary column SHALL be in the ledger's currency. For a translated ledger, every value, price and base SHALL
be the local amount divided by the rate that translates the period's entries: the rate on the day before the
period, else the currency's first rate starting inside the period. A non-zero amount with neither MUST be refused,
naming the account, the currency and the period; a zero amount SHALL need no rate.

#### Scenario: Opening rate
- **WHEN** a USD account holds a line worth 100 at the start of March and the USD rate on the last day of February is 1.25
- **THEN** its March `account_periods` value is 80, equal to the translated ledger's opening for it

#### Scenario: Price follows the entry's rate
- **WHEN** a USD account purchases a line with base 20 and price 10 in January and its currency's first rate starts on Jan 10 at 1.25
- **THEN** the taking has base 16 and price 8

#### Scenario: Untranslated ledger
- **WHEN** the facts are written from an untranslated ledger
- **THEN** every monetary column is in each account's own currency and the facts are marked as not translated

### Requirement: Terms the facts cannot price
Writing the facts MUST refuse a machine whose value expression reads an endogenous term only inside `coalesce`,
naming the term, and a line whose value is not affine in its endogenous terms jointly, naming the account, the line,
the period and the terms. Affinity SHALL be checked by evaluation at the line's levels: the value at the terms'
actual quantities MUST equal the base plus each price times its quantity.

#### Scenario: Nullable quantity
- **WHEN** the value expression is `coalesce(seats, 1) * price` and `seats` is endogenous
- **THEN** writing the facts fails naming `seats`

#### Scenario: Not affine
- **WHEN** the value expression is `seats * seats * price` and `seats` is endogenous
- **THEN** writing the facts fails naming the account, the line, the period and `seats`

#### Scenario: Two quantities with a cross term
- **WHEN** the value expression is `seats * storage * price` and both terms are endogenous
- **THEN** writing the facts fails naming both terms

#### Scenario: Two additive quantities
- **WHEN** the value expression is `base + seats * seat_price + storage * storage_price` and both terms are endogenous
- **THEN** the facts are written, with a price per unit of each
