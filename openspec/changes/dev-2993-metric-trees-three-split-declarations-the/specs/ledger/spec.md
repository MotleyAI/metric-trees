## MODIFIED Requirements

### Requirement: Counts
Per period, the ledger SHALL report:
- transition counts, once per account (line changes once per line);
- the account stock per state at period start;
- for `entry_cohort` transitions, cohort sizes by period of entry into the anchor state, and transition counts by
  (entry period, transition period), with no entry period for an account that never entered the anchor.

#### Scenario: Conversion cohort
- **WHEN** three accounts start trials in January, and two convert in January and one in February
- **THEN** the January trial cohort has size 3, with 2 conversions at age 0 and 1 at age 1

#### Scenario: Anchored cohort
- **WHEN** an account starts a trial in January, expires in February and converts in April by `late_conversion` from `expired`, anchored on `trial`
- **THEN** the January trial cohort has size 1, `late_conversion` has 1 count in April at the entry period January, and no cohort of `expired` is reported

#### Scenario: Count without an anchor entry
- **WHEN** a machine also declares a transition from `lead` to `expired`, and an account takes it in March and converts by `late_conversion` in April
- **THEN** `late_conversion` has 1 count in April with no entry period

### Requirement: Ledger contents
A ledger SHALL carry its entries, period entries, roll-forwards, account periods, counts, the transitions and line
changes it booked, periods and causes, the machine, the as-of date it was read at, whether it was computed from a
period read, the grouping applied if any, and whether it is translated. Grouping and translation SHALL keep the
period-read mark and the booked transitions and line changes. It SHALL NOT carry the steps it was computed from. A
stage that needs anything else from the source SHALL read it from the store as of the ledger's as-of date.

A booked transition SHALL name its account, period and transition and, for a transition with an entry-cohort basis,
the period its account last entered the transition's anchor, and none when it never entered it. A booked line change SHALL name its account, line, period and line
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

#### Scenario: Anchor entry period
- **WHEN** an account starts a trial in January, expires in February and converts in April by `late_conversion`, anchored on `trial`
- **THEN** its booked `late_conversion` names January as its entry period

#### Scenario: Anchor entered again
- **WHEN** a machine also declares a transition from `expired` back to `trial`, and an account starts a trial in January, expires, starts a trial again in March, expires and converts by `late_conversion` in May
- **THEN** its booked `late_conversion` names March as its entry period

#### Scenario: Anchor entered and transition taken in one period
- **WHEN** an account goes lead → trial → expired → active within March, read at period grain
- **THEN** its booked `late_conversion` names March as its entry period

#### Scenario: No anchor entry
- **WHEN** a machine also declares a transition from `lead` to `expired`, and an account takes it in March and converts by `late_conversion` in April
- **THEN** its booked `late_conversion` names no entry period, and nothing is refused

### Requirement: Path step counts
Every transition on a path step's path SHALL be counted once, in the step's period. Entry-cohort tallies SHALL run
over the path's transitions in order, as if each were its own step on the step's date: entering a state that anchors an
`entry_cohort` transition SHALL add to that state's cohort, and an `entry_cohort` transition SHALL be counted
against the cohort of its anchor that its account last entered, or against no entry period when it never entered
the anchor. An account that a path step took through a valued state SHALL have been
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

#### Scenario: Anchored transition on a path
- **WHEN** lead reaches active only through `trial_start`, `trial_expiry` and `late_conversion` (anchored on `trial`), and that path step happens in January
- **THEN** each is counted once in January, the January trial cohort has size 1, and it has 1 `late_conversion` in January
