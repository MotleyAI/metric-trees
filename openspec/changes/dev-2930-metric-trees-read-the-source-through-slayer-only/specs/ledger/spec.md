## MODIFIED Requirements

### Requirement: Steps and their order
Each account's changes SHALL be grouped into steps by (date, seq) and processed in that order. An account change and
line changes that share account, date and seq SHALL be one step. A dated table's new visible row for a line's keys
SHALL be an implicit step for every line that holds those keys. All table changes on one date SHALL form one step,
ordered before every entity step on that date whatever the entities' seq. A line whose keys match no changed table
row SHALL have no step on that date.

#### Scenario: FX before same-day changes
- **WHEN** an FX rate changes on Mar 1 and the same line's seats change on Mar 1 with seq 0
- **THEN** the FX step comes first, so the seat change is valued at the new rate

#### Scenario: Account and line change at one key
- **WHEN** an account goes from trial to active on Jan 20 with seq 0 and its line's seats change on Jan 20 with seq 0
- **THEN** there is one step, and the line's whole change goes to the transition

#### Scenario: Two dated tables on one day
- **WHEN** two dated tables both have a new row on Mar 1 for a line's keys
- **THEN** the line has one table step on Mar 1, and its change is split between the two tables by Shapley value

#### Scenario: Table change for other keys
- **WHEN** the USD rate changes on Mar 1 and a line's account is in EUR
- **THEN** the line has no step on Mar 1

### Requirement: In-state changes go to their inputs
Within an unchanged state, per line:
- An added line SHALL book its new value to the `added` line change, with movement expansion.
- A stopped line SHALL book minus its old value to the `stopped` line change, with movement contraction.
- A line present before and after SHALL split its change over the changed inputs: non-lookup terms whose value changed, key attributes that changed, and dated tables whose value changed under unchanged keys. One changed input takes the whole change. Several SHALL be split by exact Shapley value, where a coalition's value is the expression evaluated with the coalition's inputs at their after-values and the others at their before-values.
- A coalition that mixes before and after values of a table's keys SHALL take that table's columns from the source's row for that key combination, as of the step's date for a dated table. A step for which such a row is missing or repeated MUST be refused, naming the account, line, date, table and keys.
- Changes while the account is in an unvalued state SHALL book nothing.

#### Scenario: Single term
- **WHEN** seats go from 10 to 12 at a seat price of 10
- **THEN** one `seats` entry of +20

#### Scenario: Unordered two-term step
- **WHEN** in one step seats go from 10 to 12 and the rate from 1.00 to 1.25, with base price 100 and seat price 10, and value = (base + seat × seats) / rate
- **THEN** `seats` gets +18 and `rate`'s cause gets −42, summing to the change of −24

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
- **WHEN** in one step a line's `tier` goes from basic to pro and its `price_version` from v1 to v2, and the price table has rows for all four combinations
- **THEN** `tier` and `price_version` get their exact Shapley shares, computed from the four rows, and the shares sum to the change

#### Scenario: Missing combination
- **WHEN** the same step is read and the price table has no row for (pro, v1)
- **THEN** the read fails naming the account, line, date, the price table and (pro, v1)

#### Scenario: Key of a dated table changes
- **WHEN** an account's `currency` goes from EUR to USD in a step that also changes its line's seats
- **THEN** the coalition with the new currency and old seats is valued at the USD rate in effect on the step's date
