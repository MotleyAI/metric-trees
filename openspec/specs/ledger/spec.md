# ledger Specification

## Purpose
Turns the steps read from a source into a ledger of signed changes per account, line, step and cause that closes against opening and closing values for every account and period, plus the counts later rate splits need.

## Requirements

### Requirement: Steps and their order
Each account's changes SHALL be grouped into steps by (date, seq) and processed in that order. An account change and
line changes that share account, date and seq SHALL be one step. A dated table's new visible row for a line's keys
SHALL be an implicit step for every line that holds those keys. All table changes on one date SHALL form one step,
ordered before every entity step on that date whatever the entities' seq. A line whose keys match no changed table
row SHALL have no step on that date. An exchange-rate change SHALL NOT be a step.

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

### Requirement: State changes go to their transition
When a step changes an account's state, the state pair MUST be a declared transition, unless the steps were read with
transition paths accepted (see Path steps). The whole change of every line in that step SHALL be booked to the
transition, one entry per line, with the transition's movement. A value-moving transition declared without a movement
SHALL be labelled expansion or contraction by sign. A transition that moves no value SHALL book no entry.

#### Scenario: Conversion with two lines
- **WHEN** an account goes from trial to active with lines worth 30 and 70
- **THEN** the ledger has two `conversion` entries, +30 and +70, with movement new

#### Scenario: Undeclared pair
- **WHEN** consecutive account changes go from trial to churned, no such transition is declared, and the steps were
  read without transition paths
- **THEN** the ledger is refused, naming the account, date and states

#### Scenario: Value-less transition
- **WHEN** an account goes from lead to trial
- **THEN** no ledger entry is booked and the transition is counted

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
- **WHEN** an account's `region` goes from `emea` to `americas` in a step that also changes its line's seats, and a dated table keyed by `region` feeds the formula
- **THEN** the coalition with the new region and old seats is valued at the `americas` row in effect on the step's date

### Requirement: Migration
When the machine declares a `migration` line change, a line stop and a line start on the same account at the same date SHALL be booked as `migration`. With several stops and starts that date, all of them SHALL form one group. Each leg SHALL keep its own amount. Without a declared migration, such pairs SHALL be booked as stopped and added.

#### Scenario: Licence upgrade
- **WHEN** a line worth 50 stops and a line worth 80 starts on the same account on the same date, and migration is declared
- **THEN** two `migration` entries, −50 and +80

#### Scenario: Unequal multi-leg migration
- **WHEN** two lines worth 30 and 40 stop and one line worth 60 starts on the same date
- **THEN** three `migration` entries, −30, −40 and +60, whose net is −10

### Requirement: Residual against booked value
When a line carries a booked value, its value before and after each step SHALL be the booked value. Booked values
SHALL be in the account's currency, as the formula is. In an in-state step, booked delta minus formula delta SHALL
be booked to the cause `residual`. In a state-change step, the transition SHALL take the whole booked change, with no
residual.

#### Scenario: In-state residual
- **WHEN** seats go from 10 to 12 (formula delta +20) and the booked value goes from 200 to 225
- **THEN** `seats` +20 and `residual` +5

#### Scenario: Booked value at conversion
- **WHEN** an account converts and the line's booked value is 105 while the formula gives 100
- **THEN** one `conversion` entry of +105 and no residual

#### Scenario: Booked value in a foreign currency
- **WHEN** a USD account's line has a booked value equal to its formula value throughout, and the USD rate changes
- **THEN** the ledger books no `residual` for that line

### Requirement: Periods and roll-forward
Periods SHALL be keyed by start date and half-open at the machine's grain. A step SHALL belong to the period
containing its date. The periods SHALL run from the period of the first change to the period of the last step, or to
the period containing the read's `through` date when one is given. A `through` date before the last step MUST be
refused, naming both dates. For every account × period, opening (the value after all steps dated before the period
start) plus the period's entries MUST equal closing (the value after all steps dated before the next period start).

#### Scenario: Change on the first day
- **WHEN** a change is dated on Feb 1 with monthly grain
- **THEN** it is in February, and January's closing equals February's opening

#### Scenario: Every account-period closes
- **WHEN** the ledger is computed for the fixture at month, quarter and year grain
- **THEN** every account × period roll-forward closes

#### Scenario: Through a later date
- **WHEN** the fixture's last step is in June 2026 and it is read with `through` 2026-09-15
- **THEN** the periods run to September 2026, and July to September book no entries and close at June's closing

#### Scenario: Through inside the last period
- **WHEN** the fixture is read with `through` on the day of its last step
- **THEN** the periods are those of a read without `through`

#### Scenario: Through before the last step
- **WHEN** the fixture is read with `through` 2026-03-31
- **THEN** the read fails naming 2026-03-31 and the date of the last step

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

#### Scenario: No currency cause
- **WHEN** the ledger is computed for the fixture
- **THEN** it has no `fx_changes` cause and no cause for the currency attribute

### Requirement: Period-start states
Each account's state at each period start SHALL be its state after its last change dated before that start, and the
initial state before its first change. The ledger's stocks and its opening and closing states SHALL come from them.
They SHALL be derived from the account changes the read returns, with no read of their own.

#### Scenario: Stock at period start
- **WHEN** an account turns active on Jan 20 and is suspended on May 5
- **THEN** it counts as active in the stocks of February to May and as suspended in June's

#### Scenario: Change on the first day
- **WHEN** an account's state changes on Feb 1
- **THEN** its state at the start of February is the one before the change

#### Scenario: Several changes on the day before
- **WHEN** an account goes active with seq 0 and suspended with seq 1 on Jan 31
- **THEN** its state at the start of February is suspended

### Requirement: Ledger contents
A ledger SHALL carry its entries, period entries, roll-forwards, account periods, counts, periods and causes, the
machine, the as-of date it was read at, the grouping applied if any, and whether it is translated. It SHALL NOT carry
the steps it was computed from. A stage that needs anything else from the source SHALL read it from the store as of
the ledger's as-of date.

#### Scenario: No steps on the ledger
- **WHEN** the fixture's ledger is computed with `as_of` 2026-06-01
- **THEN** it records that as-of date and its machine, it is not translated, and it carries no steps

### Requirement: Path steps
When the steps were read with transition paths accepted, a step that changes an account's state SHALL be booked along
the path of its state pair (see the state-machine's Transition paths). A pair with no path MUST be refused, naming the
account, date and states; a tied pair MUST be refused, naming the account, date, states and every tied path. A declared
pair SHALL be booked as without the option.

Per line, the value in an unvalued state SHALL be 0. The path SHALL be cut at its intermediate unvalued states into
stretches. A stretch's change SHALL be its end value minus its start value: the line's value before the step at the
path's start, its value after the step at the path's end, and 0 at a cut. Each stretch's whole change SHALL be booked
to the stretch's last transition, with that transition's declared movement, else by sign; a zero amount SHALL book
nothing. A booked value SHALL be taken whole, with no residual. Every entry of a path step SHALL carry the step's date,
seq and period, and the entries SHALL follow the path's order.

#### Scenario: One value-moving transition
- **WHEN** a machine declares `trial_start` (lead → trial) and `conversion` (trial → active, movement new) and no
  transition from lead to active, and an account goes from lead to active with lines worth 30 and 70
- **THEN** the ledger has two `conversion` entries, +30 and +70, with movement new, on the step's date

#### Scenario: Declared pair wins
- **WHEN** the fixture's account goes from lead to active with transition paths accepted
- **THEN** its entries are booked to `purchase`

#### Scenario: Through a valued state between unvalued ones
- **WHEN** a fixture account goes from trial to churned in one step, with a line worth 50 in the step's after levels
- **THEN** no entry is booked

#### Scenario: Leave and re-enter
- **WHEN** a machine has valued states `monthly` and `annual`, transitions `cancel` (monthly → churned, churn) and
  `win_back` (churned → annual, reactivation), and a line goes from 100 in `monthly` to 300 in `annual` in one step
- **THEN** the ledger has `cancel` −100 with movement churn, then `win_back` +300 with movement reactivation, both on
  the step's date

#### Scenario: Run through an intermediate valued state
- **WHEN** valued states `monthly`, `annual` and `enterprise` are joined by `to_annual` and `to_enterprise`, declared
  without movements, and a line goes from 100 in `monthly` to 300 in `enterprise` in one step
- **THEN** `to_enterprise` gets +200 with movement expansion and `to_annual` gets no entry

#### Scenario: Leaving through an intermediate valued state
- **WHEN** valued states `monthly` and `annual` are joined by `to_annual`, `annual` leads to `churned` by `cancel`
  (churn), and a line worth 100 goes from `monthly` to `churned` in one step
- **THEN** `cancel` gets −100 with movement churn and `to_annual` gets no entry

#### Scenario: Booked value on a path step
- **WHEN** the same lead-to-active path step is read with a booked value of 105 where the formula gives 100
- **THEN** `conversion` gets +105 and no residual is booked

#### Scenario: No path
- **WHEN** a fixture account goes from churned to trial with transition paths accepted
- **THEN** the ledger is refused, naming the account, date and states

#### Scenario: Tied paths
- **WHEN** a machine declares `lead → demo → active` and `lead → trial → active` and no transition from lead to active,
  and an account goes from lead to active with transition paths accepted
- **THEN** the ledger is refused, naming the account, date, states and both paths

#### Scenario: Movement rules close
- **WHEN** a ledger with path steps is labelled under `event`, `term` and `account_net`
- **THEN** under each rule every account and period's labelled amounts sum to closing minus opening

#### Scenario: Grouped and translated
- **WHEN** a ledger with path steps is grouped and translated
- **THEN** every account and period closes, and its trees are built

### Requirement: Path step counts
Every transition on a path step's path SHALL be counted once, in the step's period. Entry-cohort tallies SHALL run
over the path's transitions in order, as if each were its own step on the step's date: entering a state that an
`entry_cohort` transition leaves SHALL add to that state's cohort, and an `entry_cohort` transition SHALL be counted
against the cohort its account last entered. An account that a path step took through a valued state SHALL have been
in a valued state before every later period.

#### Scenario: Conversion counted at age 0
- **WHEN** the lead-to-active path step through `trial_start` and `conversion` (entry cohort) happens in January
- **THEN** `trial_start` and `conversion` are each counted once in January, the January trial cohort has size 1, and
  it has 1 conversion in January

#### Scenario: Nothing booked, both counted
- **WHEN** a fixture account goes from trial to churned in one step with transition paths accepted
- **THEN** `conversion` and `cancel` are each counted once in the step's period

#### Scenario: Suspended to churned
- **WHEN** a fixture account goes from suspended to churned in one step with transition paths accepted
- **THEN** no entry is booked, and `unsuspend` and `cancel` are each counted once

#### Scenario: Reactivation after a path through a valued state
- **WHEN** a fixture account goes from lead to churned in January by a path step, and back to active by `win_back` in
  March
- **THEN** under `account_net` the March amounts are labelled reactivation
