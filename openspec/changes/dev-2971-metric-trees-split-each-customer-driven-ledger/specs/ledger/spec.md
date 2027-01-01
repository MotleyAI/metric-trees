## MODIFIED Requirements

### Requirement: Ledger contents
A ledger SHALL carry its entries, period entries, roll-forwards, account periods, counts, the transitions and line
changes it booked, periods and causes, the machine, the as-of date it was read at, whether it was computed from a
period read, the grouping applied if any, and whether it is translated. Grouping and translation SHALL keep the
period-read mark and the booked transitions and line changes. It SHALL NOT carry the steps it was computed from. A
stage that needs anything else from the source SHALL read it from the store as of the ledger's as-of date.

A booked transition SHALL name its account, period and transition and, for a transition with an entry-cohort basis,
the period its account entered the source state. A booked line change SHALL name its account, line, period and line
change, a migration leg under the migration's name. Both SHALL be recorded whether or not an amount was booked, and
the counts SHALL equal their numbers per period and cause.

#### Scenario: No steps on the ledger
- **WHEN** the fixture's ledger is computed with `as_of` 2026-06-01
- **THEN** it records that as-of date and its machine, it is not translated, it is not marked as a period read, and it carries no steps

#### Scenario: Period read recorded
- **WHEN** the fixture's ledger is computed from a period read, then translated and grouped
- **THEN** each of the three ledgers is marked as a period read

#### Scenario: Value-less transition booked
- **WHEN** an account goes from lead to trial in January
- **THEN** the ledger has no entry for it and one booked `trial_start` for that account in January

#### Scenario: Path transitions booked
- **WHEN** a fixture account goes lead → trial → active within January, read at period grain
- **THEN** the ledger has a booked `trial_start` and a booked `conversion` for it in January, the conversion naming January as its entry period, and no booked `purchase`

#### Scenario: Migration legs booked
- **WHEN** an account's line stops and another starts in one step and the machine declares a migration
- **THEN** both lines have a booked `migration` and neither a booked `line_stopped` nor `line_added`

#### Scenario: Booked changes match the counts
- **WHEN** the fixture's ledger is computed
- **THEN** for every period and cause, the count equals the number of booked transitions or line changes

#### Scenario: Kept through translation and grouping
- **WHEN** the fixture's ledger is translated and grouped
- **THEN** both ledgers carry the same booked transitions and line changes as the computed one

### Requirement: Path steps
When the steps were read with transition paths accepted, a step that changes an account's state SHALL be booked along
the path of its state pair (see the state-machine's Transition paths). A pair with no path MUST be refused, naming the
account, date and states; a tied pair SHALL be booked along the path declared first. A declared pair SHALL be booked
as without the option. A period read's step SHALL always be booked along the path of its period's states.

Per line, the value in an unvalued state SHALL be 0. The path SHALL be cut at its intermediate unvalued states into
stretches. A stretch's change SHALL be its end value minus its start value: the line's value before the step at the
path's start, its value after the step at the path's end, and 0 at a cut. Each stretch's whole change SHALL be booked
to one of its transitions, with that transition's declared movement, else by sign: a stretch that starts in an
unvalued state SHALL be booked to its first transition, which creates its value, and every other stretch to its last
transition. A zero amount SHALL book nothing. A booked value SHALL be taken whole, with no residual. Every entry of a
path step SHALL carry the step's date, seq and period, and the entries SHALL follow the path's order.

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
- **WHEN** a machine declares `lead → trial → active` before `lead → demo → active` and no transition from lead to
  active, and an account goes from lead to active with transition paths accepted
- **THEN** the ledger books the step along `trial_start` and `conversion`, and refuses nothing

#### Scenario: Entry then a move within one period
- **WHEN** valued states `monthly` and `annual` are joined by `to_annual`, `purchase` leads from lead to `monthly`,
  and an account in lead on Jan 1 with a line worth 200 goes to `monthly` on Mar 5 and to `annual` on Mar 20, read at
  period grain
- **THEN** March has `purchase` +200 with movement new and no `to_annual` entry, and both transitions are booked in
  March

#### Scenario: Entry then a move in one event step
- **WHEN** the same account goes from lead to `annual` in one step of an event read with transition paths accepted
- **THEN** `purchase` gets +200 with movement new and `to_annual` gets no entry

#### Scenario: Movement rules close
- **WHEN** a ledger with path steps is labelled under `event`, `term` and `account_net`
- **THEN** under each rule every account and period's labelled amounts sum to closing minus opening

#### Scenario: Grouped and translated
- **WHEN** a ledger with path steps is grouped and translated
- **THEN** every account and period closes, and its trees are built
