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
