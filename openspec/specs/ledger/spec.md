# ledger Specification

## Purpose
Turns an event log into a ledger of signed changes per account, line, step and cause that closes against opening and closing values for every account and period, plus the counts later rate splits need.

## Requirements

### Requirement: Steps and their order
Each account's changes SHALL be grouped into steps by (date, seq) and processed in that order. A dated table's new visible row for a line's keys SHALL be an implicit step for every affected line. All table changes on one date SHALL form one step, ordered before every entity step on that date whatever the entities' seq.

#### Scenario: FX before same-day changes
- **WHEN** an FX rate changes on Mar 1 and the same line's seats change on Mar 1 with seq 0
- **THEN** the FX step comes first, so the seat change is valued at the new rate

### Requirement: State changes go to their transition
When a step changes an account's state, the state pair MUST be a declared transition. The whole change of every line in that step SHALL be booked to the transition, one entry per line, with the transition's movement. A value-moving transition declared without a movement SHALL be labelled expansion or contraction by sign. A transition that moves no value SHALL book no entry.

#### Scenario: Conversion with two lines
- **WHEN** an account goes from trial to active with lines worth 30 and 70
- **THEN** the ledger has two `conversion` entries, +30 and +70, with movement new

#### Scenario: Undeclared pair
- **WHEN** consecutive account intervals go from trial to churned and no such transition is declared
- **THEN** the ledger is refused, naming the account, date and states

#### Scenario: Value-less transition
- **WHEN** an account goes from lead to trial
- **THEN** no ledger entry is booked and the transition is counted

### Requirement: In-state changes go to their inputs
Within an unchanged state, per line:
- An added line SHALL book its new value to the `added` line change, with movement expansion.
- A stopped line SHALL book minus its old value to the `stopped` line change, with movement contraction.
- A line present before and after SHALL split its change over the changed inputs: non-lookup terms whose value changed, key attributes that changed, and dated tables whose value changed under unchanged keys. One changed input takes the whole change. Several SHALL be split by exact Shapley value, where a coalition's value is the expression evaluated with the coalition's inputs at their after-values and the others at their before-values.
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

### Requirement: Migration
When the machine declares a `migration` line change, a line stop and a line start on the same account at the same date SHALL be booked as `migration`. With several stops and starts that date, all of them SHALL form one group. Each leg SHALL keep its own amount. Without a declared migration, such pairs SHALL be booked as stopped and added.

#### Scenario: Licence upgrade
- **WHEN** a line worth 50 stops and a line worth 80 starts on the same account on the same date, and migration is declared
- **THEN** two `migration` entries, −50 and +80

#### Scenario: Unequal multi-leg migration
- **WHEN** two lines worth 30 and 40 stop and one line worth 60 starts on the same date
- **THEN** three `migration` entries, −30, −40 and +60, whose net is −10

### Requirement: Residual against booked value
When a line carries a booked value, its value before and after each step SHALL be the booked value. In an in-state step, booked delta minus formula delta SHALL be booked to the cause `residual`. In a state-change step, the transition SHALL take the whole booked change, with no residual.

#### Scenario: In-state residual
- **WHEN** seats go from 10 to 12 (formula delta +20) and the booked value goes from 200 to 225
- **THEN** `seats` +20 and `residual` +5

#### Scenario: Booked value at conversion
- **WHEN** an account converts and the line's booked value is 105 while the formula gives 100
- **THEN** one `conversion` entry of +105 and no residual

### Requirement: Periods and roll-forward
Periods SHALL be keyed by start date and half-open at the machine's grain. A step SHALL belong to the period containing its date. For every account × period, opening (the value after all steps dated before the period start) plus the period's entries MUST equal closing (the value after all steps dated before the next period start).

#### Scenario: Change on the first day
- **WHEN** a change is dated on Feb 1 with monthly grain
- **THEN** it is in February, and January's closing equals February's opening

#### Scenario: Every account-period closes
- **WHEN** the ledger is computed for the fixture at month, quarter and year grain
- **THEN** every account × period roll-forward closes

### Requirement: Period entries
The ledger SHALL provide one aggregated entry per account × line × period × cause. Summed over lines, that is one entry per account × period × cause.

#### Scenario: Aggregation
- **WHEN** a line has two `seats` entries, +20 and −10, in March
- **THEN** its March period entry for `seats` is +10

### Requirement: Scheduled changes
A change recorded on or before `as_of` whose value date falls after `as_of` SHALL be booked in its own, later period.

#### Scenario: Future decrease
- **WHEN** a seat cut is recorded in March with a value date of May 1, and the ledger is computed with `as_of` Mar 31
- **THEN** the cut is booked in May

### Requirement: Counts
Per period, the ledger SHALL report:
- transition counts, once per account (line changes once per line);
- the account stock per state at period start;
- for `entry_cohort` transitions, cohort sizes by period of entry into the source state, and transition counts by (entry period, transition period).

#### Scenario: Conversion cohort
- **WHEN** three accounts start trials in January, and two convert in January and one in February
- **THEN** the January trial cohort has size 3, with 2 conversions at age 0 and 1 at age 1

### Requirement: Cause list
The ledger SHALL carry its causes in display order, each with a name, a role, a kind and a declared movement where it
has one. For a computed ledger they SHALL be the machine's causes, a transition carrying its declared movement.
Readers of a ledger SHALL take causes from the ledger, not from the machine.

#### Scenario: Computed ledger
- **WHEN** the ledger is computed for the fixture
- **THEN** its causes are the machine's, in the machine's order, `cancel` carries churn, and `seats` carries no movement
