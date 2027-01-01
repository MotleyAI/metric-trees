## MODIFIED Requirements

### Requirement: Steps and their order
Each account's changes SHALL be grouped into steps by (date, seq) and processed in that order. An account change and
line changes that share account, date and seq SHALL be one step. A dated table's new visible row for a line's keys
SHALL be an implicit step for every line that holds those keys. All table changes on one date SHALL form one step,
ordered before every entity step on that date whatever the entities' seq. A line whose keys match no changed table
row SHALL have no step on that date. An exchange-rate change SHALL NOT be a step. Steps read at period grain SHALL
follow Period steps instead: there a dated table's change is no step of its own.

#### Scenario: FX before same-day changes
- **WHEN** a rate looked up from a dated table changes on Mar 1 and the same line's seats change on Mar 1 with seq 0
- **THEN** the table step comes first, so the seat change is valued at the new row

#### Scenario: Account and line change at one key
- **WHEN** an account goes from trial to active on Jan 20 with seq 0 and its line's seats change on Jan 20 with seq 0
- **THEN** there is one step, and the line's whole change goes to the transition

#### Scenario: Two dated tables on one day
- **WHEN** two dated tables both have a new row on Mar 1 for a line's keys
- **THEN** the line has one table step on Mar 1, and its change is split between the two tables by Shapley value

#### Scenario: Table change for other keys
- **WHEN** a dated table keyed by `region` changes its `americas` row on Mar 1 and a line's account is in `emea`
- **THEN** the line has no step on Mar 1

### Requirement: In-state changes go to their inputs
Within an unchanged state, per line:
- An added line SHALL book its new value to the `added` line change, with movement expansion.
- A stopped line SHALL book minus its old value to the `stopped` line change, with movement contraction.
- A line present before and after SHALL split its change over the changed inputs: non-lookup terms whose value changed, key attributes that changed, and dated tables whose value changed. One changed input takes the whole change. Several SHALL be split by Ordered attribution.
- A coalition that mixes before and after values of a table's keys SHALL take that table's columns from the source's row for that key combination, as of the step's date for a dated table in an event step, and by Missing key mixes when there is no such row. A step for which such a row is repeated MUST be refused, naming the account, line, date, table and keys.
- Changes while the account is in an unvalued state SHALL book nothing.

#### Scenario: Single term
- **WHEN** seats go from 10 to 12 at a seat price of 10
- **THEN** one `seats` entry of +20

#### Scenario: Unordered two-term step
- **WHEN** in one step seats (endogenous) go from 10 to 12 and the rate (exogenous) from 1.00 to 1.25, with base price 100 and seat price 10, and value = (base + seat × seats) / rate
- **THEN** `seats` gets +20 and `rate`'s cause gets −44, summing to the change of −24

#### Scenario: Same changes, sequenced
- **WHEN** the same two changes arrive as separate steps, seats first
- **THEN** `seats` gets +20 and the rate's cause gets −44

#### Scenario: Tier versus price version
- **WHEN** a line's `tier` changes in one step and its `price_version` in another, both looked up in the price table
- **THEN** the first change is booked to `tier` and the second to `price_version`, with those attributes' roles

#### Scenario: Line added and stopped
- **WHEN** an active account adds a line worth 40, and later stops a line worth 25
- **THEN** +40 is booked to the `added` change and −25 to the `stopped` change

#### Scenario: Two keys of one table in one step
- **WHEN** in one step a line's `tier` and `product`, both endogenous, change, and the price table has rows for all four combinations
- **THEN** `tier` and `product` get their exact Shapley shares, computed from the four rows, and the shares sum to the change

#### Scenario: Missing combination
- **WHEN** a step changes `tier` and `price_version` and the price table has no row for (pro, v1)
- **THEN** the read succeeds, and the step is attributed with (pro, v1) valued at the line's ending row

#### Scenario: Repeated combination
- **WHEN** a step changes `tier` and `price_version` and the price table has two visible rows for (pro, v1)
- **THEN** the read fails naming the account, line, date, the price table and (pro, v1)

#### Scenario: Key of a dated table changes
- **WHEN** an account's `region` (unspecified role) goes from `emea` to `americas` in an event step that also changes its line's seats (endogenous), and a dated table keyed by `region` feeds the formula
- **THEN** seats are valued at the `emea` row, and `region` at the new seats between the `emea` and `americas` rows in effect on the step's date

#### Scenario: Fixture step
- **WHEN** the fixture's account `a3` changes seats from 5 to 7 and discount from 0 to 0.25 in one row on 2026-04-10
- **THEN** `seats` gets +20.00 and `discount` −22.50

### Requirement: Periods and roll-forward
Periods SHALL be keyed by start date and half-open at the machine's grain. A step SHALL belong to the period
containing its date. The periods SHALL run from the period of the first change to the period of the last step, or to
the period containing the read's `through` date when that is later. A `through` date before the last step SHALL
change nothing: it is not a cut-off. For every account × period, opening (the value after all steps dated before the
period start) plus the period's entries MUST equal closing (the value after all steps dated before the next period
start).

#### Scenario: Change on the first day
- **WHEN** a change is dated on Feb 1 with monthly grain
- **THEN** it is in February, and January's closing equals February's opening

#### Scenario: Every account-period closes
- **WHEN** the ledger is computed for the fixture at month, quarter and year grain, from an event read and from a period read
- **THEN** every account × period roll-forward closes

#### Scenario: Through a later date
- **WHEN** the fixture's last step is in June 2026 and it is read with `through` 2026-09-15
- **THEN** the periods run to September 2026, and July to September book no entries and close at June's closing

#### Scenario: Through inside the last period
- **WHEN** the fixture is read with `through` on the day of its last step
- **THEN** the periods are those of a read without `through`

#### Scenario: Through before the last step
- **WHEN** the fixture is read with `through` 2026-03-31
- **THEN** the read succeeds, and its ledger equals that of a read without `through`

### Requirement: Ledger contents
A ledger SHALL carry its entries, period entries, roll-forwards, account periods, counts, periods and causes, the
machine, the as-of date it was read at, whether it was computed from a period read, the grouping applied if any, and
whether it is translated. Grouping and translation SHALL keep the period-read mark. It SHALL NOT carry the steps it
was computed from. A stage that needs anything else from the source SHALL read it from the store as of the ledger's
as-of date.

#### Scenario: No steps on the ledger
- **WHEN** the fixture's ledger is computed with `as_of` 2026-06-01
- **THEN** it records that as-of date and its machine, it is not translated, it is not marked as a period read, and it carries no steps

#### Scenario: Period read recorded
- **WHEN** the fixture's ledger is computed from a period read, then translated and grouped
- **THEN** each of the three ledgers is marked as a period read

## ADDED Requirements

### Requirement: Ordered attribution
The changed inputs of a line in an unordered in-state step SHALL be attributed in three stages:
1. the customer's choices: changed key attributes whose role is endogenous;
2. the customer's quantities: changed non-lookup terms whose role is endogenous;
3. everything the customer does not decide: every other changed term and key attribute, and every changed dated
   table, whatever its role.

A stage's inputs SHALL be valued with every input of an earlier stage at its after-value and every input of a later
stage at its before-value. Several inputs of one stage SHALL be split by exact Shapley value among them, where a
coalition's value is the expression evaluated with the coalition's inputs at their after-values and the stage's other
inputs at their before-values. The shares of all stages SHALL sum to the formula's change. The rule SHALL apply to
every unordered step, of an event read and of a period read alike. A step whose changed inputs are all of one stage
SHALL be split as by Shapley value over all of them.

#### Scenario: Volume at the old price, price at the new volume
- **WHEN** in one step seats (endogenous) go from 5 to 8 and a controlled seat price from 10 to 12, with value = seats × seat price
- **THEN** `seats` gets +30 and the seat price's cause +16

#### Scenario: All three stages
- **WHEN** in one step `tier` (endogenous) goes from basic to pro, seats (endogenous) from 5 to 8 and discount (controlled) from 0 to 0.5, with seat price 10 for basic and 20 for pro and value = seat price × seats × (1 − discount)
- **THEN** `tier` gets +50, `seats` +60 and `discount` −80, summing to the change of +30

#### Scenario: Two inputs in the last stage
- **WHEN** in one step seats (endogenous) change together with a controlled discount and a controlled key attribute
- **THEN** seats are valued at the starting discount and key, and the discount and the key share the rest by Shapley value at the ending seats

#### Scenario: No endogenous input
- **WHEN** a machine labels no term or attribute endogenous and a step changes three inputs
- **THEN** the shares are the exact Shapley values over the three

#### Scenario: Residual under the ordered rule
- **WHEN** seats go from 5 to 8 and a controlled seat price from 10 to 12 in one step, and the booked value goes from 50 to 100
- **THEN** `seats` +30, the seat price's cause +16 and `residual` +4

### Requirement: Missing key mixes
A key mix a stage needs that has no row in its table SHALL be valued at the line's ending row of that table: an
option starts at its first price. A missing mix SHALL NOT refuse a read. A present line whose own keys find no row
MUST still be refused.

#### Scenario: Option new under the new keys
- **WHEN** in one step `tier` (endogenous) goes from basic to pro and `price_version` (controlled) from v1 to v2, the seat price is 10 for (basic, v1) and 20 for (pro, v2), there is no (pro, v1) row, and the line has 1 seat
- **THEN** `tier` gets +10 and `price_version` gets no entry

#### Scenario: No mix of one stage exists
- **WHEN** in one step `product` and `tier`, both endogenous, change, the price table has rows only for the before and the after combination, and the value goes from 10 to 30
- **THEN** `product` and `tier` get +10 each

#### Scenario: One mix of one stage exists
- **WHEN** the same step is read and the price table also has the row for the new tier under the old product
- **THEN** the shares are the Shapley values with the absent mix valued at the ending row, and they sum to +20

### Requirement: Period steps
A step log read at period grain SHALL hold, per account and line, at most one step per period, dated the period's
last day with seq 0 and carrying the levels and lookups in effect at the end of that day; a log marked as a period
read that holds any other step, or an account change not dated so, MUST be refused. Its ledger SHALL record that it
was read this way, and SHALL accept transition paths whether or not the read asked for them. Every entry SHALL carry
the step's date.

A period step SHALL be attributed like any unordered step. A dated table SHALL be an input of the step, in the last
stage, whenever a row it supplies to that stage differs between the day before the period and the period's last day,
also when the table's keys change in the step. A key mix's starting row in a dated table SHALL be the row in effect
on the day before the period, else the row of those keys with the earliest start inside the period, else the line's
ending row; its ending row SHALL be the row in effect on the period's last day, else the line's ending row.

A line stop and a line start of one account in one period SHALL be booked as a migration when the machine declares
one, whatever their days.

#### Scenario: Several changes of one input
- **WHEN** a line's seats go from 5 to 7 on Mar 3 and from 7 to 6 on Mar 20 at a seat price of 10, read at period grain
- **THEN** the ledger has one `seats` entry of +10 dated Mar 31

#### Scenario: Change undone within the period
- **WHEN** a line's seats go from 5 to 7 on Mar 3 and back to 5 on Mar 20
- **THEN** the period read books nothing for the line in March

#### Scenario: Lever valued after the customer's move
- **WHEN** a dated seat price goes from 10 to 12 on Mar 3 and the line's seats (endogenous) from 5 to 8 on Mar 20
- **THEN** the period read books `seats` +30 and the table +16 on Mar 31, where the event read books the table +10 on Mar 3 and `seats` +36 on Mar 20

#### Scenario: Only a table row changes
- **WHEN** in March nothing of a line or its account changes and a dated table has a new row for the line's keys from Mar 10
- **THEN** the period read books the line's change to the table on Mar 31

#### Scenario: Table and its key change
- **WHEN** a dated seat price keyed by `tier` holds 10 for basic throughout and 20 for pro until it becomes 25 on Mar 10, and a line with 1 seat moves from basic to pro (endogenous) on Mar 20
- **THEN** the period read books `tier` +10 and the table +5

#### Scenario: Option launched inside the period
- **WHEN** pro's first seat-price row starts on Mar 10 at 20, a second starts on Mar 25 at 25, basic holds 10, and a line with 1 seat moves from basic to pro on Mar 20
- **THEN** the period read books `tier` +10 and the table +5, and does not refuse the read

#### Scenario: Key, term and table together
- **WHEN** in one period a line's `tier` and seats (both endogenous) and a controlled discount change, and the dated price table gets new rows for both tiers
- **THEN** `tier` is valued at the rows of the day before the period and the starting seats, seats at the new tier and those rows, and the discount and the table share the rest by Shapley value at the ending tier and seats; the four amounts sum to the line's change

#### Scenario: Migration on different days
- **WHEN** a machine declares a migration, and an account stops a line worth 50 on Mar 5 and starts one worth 80 on Mar 20
- **THEN** the period read books two `migration` entries, −50 and +80, on Mar 31, where the event read books `line_stopped` and `line_added`

#### Scenario: Line added and stopped within a period
- **WHEN** an active account adds a line on Mar 5 and stops it on Mar 20
- **THEN** the period read books nothing for that line

#### Scenario: Mid-period step refused
- **WHEN** a step log marked as a period read holds a line step dated Mar 20
- **THEN** it is refused, naming the line, the account and the date

### Requirement: Period step state path
The account change of a period step SHALL carry the state of every account row of the period, in order, repeats
kept, without the state the account opened the period in, and ending in the step's state. The path of the step SHALL
be built from the opening state through those states: each pair of differing consecutive states SHALL contribute its
declared transition, else its unique shortest path (a pair with no path or with tied paths MUST be refused, as for a
path step); the chain SHALL then have its loops removed, dropping on each return to a state everything since that
state's first visit. A non-empty path SHALL be booked and counted as a path step (see Path steps and Path step
counts). An empty path SHALL make the step an in-state step: no transition is booked or counted, and the lines'
changes go to their inputs. An event log MUST be refused when an account change carries such states.

#### Scenario: Trial and conversion in one month
- **WHEN** a fixture account goes lead → trial on Jan 5 and trial → active on Jan 20 with a line worth 50, read at period grain
- **THEN** the step carries the states trial and active, `conversion` gets +50 on Jan 31 and `purchase` nothing, `trial_start` and `conversion` are each counted once in January, and the January trial cohort has size 1 with 1 conversion in January

#### Scenario: Churn and win-back in one month
- **WHEN** an active fixture account cancels on Mar 5 and is won back on Mar 20, and its line's seats (endogenous) go from 5 to 8 at a seat price of 10 on Mar 20
- **THEN** the step carries the states churned and active, no transition is booked or counted in March, and `seats` gets +30

#### Scenario: Loop inside a path
- **WHEN** a fixture account goes lead → trial → active → churned → active within January
- **THEN** its path is `trial_start`, `conversion`: `conversion` takes the whole change, and `cancel` and `win_back` are not counted

#### Scenario: One state per period
- **WHEN** a store of monthly snapshots is read at period grain and an account's snapshots are `trial` on Jan 31 and `churned` on Feb 28
- **THEN** February's step carries the state churned, nothing is booked, and `conversion` and `cancel` are counted in February

#### Scenario: States on an event log
- **WHEN** a step log not marked as a period read holds an account change carrying such states
- **THEN** it is refused, naming the account and the date
