## MODIFIED Requirements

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

## ADDED Requirements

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
