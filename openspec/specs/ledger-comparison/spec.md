# ledger-comparison Specification

## Purpose
Checks a computed ledger against an externally produced ground truth, such as a simulator's record of true causes, using a generic row model so that no customer data is needed in this repository.

## Requirements

### Requirement: Ground-truth rows
A ground-truth row SHALL carry account, optional line, value date, seq, cause, amount and optional movement. Ground-truth causes SHALL be mapped to ledger causes through a list of (truth cause, ledger cause) pairs. Unmapped causes SHALL compare by name. Zero-amount truth rows SHALL be ignored.

#### Scenario: Cause mapping
- **WHEN** the truth has `discount_started` −15 and `discount_ended` +15, with both mapped to `discount_pct`
- **THEN** they compare with the ledger's `discount_pct` entries

### Requirement: Atomic and aggregate comparison
In `atomic` mode (the default), amounts SHALL be compared per (account, line, date, seq, cause). In `aggregate` mode, they SHALL be compared per (account, line, date, cause), summed over seq. The result SHALL list mismatches beyond the tolerance, keys present on only one side, and totals; it SHALL be empty of mismatches exactly when the two agree.

#### Scenario: Fixture agrees
- **WHEN** the fixture's translated ledger is compared with its hand-computed ground truth in atomic mode
- **THEN** there are no mismatches and no one-sided keys

#### Scenario: Wrong sequential split
- **WHEN** two same-day changes are attributed in the wrong order
- **THEN** atomic mode reports a mismatch on each, while aggregate mode can report none if the per-cause daily totals agree

#### Scenario: Missing entry
- **WHEN** the truth has an entry the ledger lacks
- **THEN** it is reported as present only in the truth

### Requirement: Grouped ledgers
A grouped ledger SHALL be compared like any other, by the cause names it carries. A ground-truth cause SHALL map to a
group name through the same list of (truth cause, ledger cause) pairs, and a truth cause named like a group SHALL
compare by name.

#### Scenario: Two terms, one truth cause
- **WHEN** the fixture's ledger is grouped with `contract` = `seats` and `discount`, and the truth has one `contract` row of −2.5 on 2026-04-10 in place of its `seats` and `discount` rows of that step
- **THEN** atomic mode reports no mismatch and no one-sided key at that step

#### Scenario: Several transitions, one truth cause
- **WHEN** the fixture's ledger is grouped with `lost` = `cancel` and `suspend`, and the truth records both as `left`, mapped to `lost`
- **THEN** atomic mode reports no mismatches and no one-sided keys

#### Scenario: Ungrouped ledger against a grouped truth
- **WHEN** the same truth with the `contract` row is compared with the ungrouped ledger
- **THEN** `contract` is reported as present only in the truth, and `seats` and `discount` at that step only in the ledger

### Requirement: Period comparison
In `period` mode, amounts SHALL be compared per (account, line, period, cause), summed over dates and seq. A truth row
SHALL fall in the period of the ledger's grain that holds its date. A truth row without a line SHALL compare with the
account's entries of that period and cause summed over lines. Mismatches, one-sided keys and totals SHALL be reported
as in the other modes; a key's date SHALL be its period's start.

#### Scenario: Fixture agrees by period
- **WHEN** the fixture's translated ledger is compared with its hand-computed ground truth in `period` mode
- **THEN** there are no mismatches and no one-sided keys

#### Scenario: Several dates in one period
- **WHEN** the truth has `seats` +20 on Mar 3 with seq 0 and `seats` −5 on Mar 20 with seq 2 for one line, and the
  ledger has `seats` +15 for that line on Mar 31
- **THEN** `period` mode reports no mismatch, keyed by Mar 1

#### Scenario: Unlined truth row
- **WHEN** the truth has one unlined `conversion` row of +100 in January, and the ledger has `conversion` entries of
  +30 and +70 on two lines of that account in January
- **THEN** `period` mode reports no mismatch

#### Scenario: Snapshot ledger against event-level truth
- **WHEN** a ledger read from monthly snapshots with transition paths accepted is compared with an event-level truth
  in which an account goes `lead → trial → active` in January and another goes `lead → active → churned` in February
- **THEN** the first account's `conversion` agrees, and the second's `purchase` and `cancel` are reported as present
  only in the truth

### Requirement: Ledger alignment
An alignment check SHALL take the ledger of an event read and the ledger of a period read of one source. It MUST
refuse, saying why, a pair that is not one event ledger and one period ledger, or whose machines, as-of dates,
periods, translation or grouping differ. It MUST refuse, naming the account, the period and both figures, any account
and period whose opening, closing or total change differ between the two by more than the tolerance. It SHALL return
the per-cause differences: per period and cause, the period ledger's amount minus the event ledger's, summed over
accounts and lines, in period and cause order, leaving out differences within the tolerance. That the two ledgers come
from one source is the caller's to ensure; the refused comparison of openings and closings is its guard.

#### Scenario: One change per period
- **WHEN** a store in which every line and account changes at most one input once per period is read both ways
- **THEN** the check returns no difference

#### Scenario: Fixture aligns
- **WHEN** the fixture is read both ways, and both ledgers are translated
- **THEN** the check refuses neither pair

#### Scenario: Merged changes
- **WHEN** a dated seat price goes from 10 to 12 on Mar 3 and a line's seats from 5 to 8 on Mar 20
- **THEN** the check returns `seats` −6 and the table +6 for March

#### Scenario: Netting within a period
- **WHEN** an account with a line worth 100 cancels on Mar 5 and is won back on Mar 20
- **THEN** the check returns `cancel` +100 and `win_back` −100 for March

#### Scenario: Different sources
- **WHEN** the period ledger comes from a store in which one account closes March at another value
- **THEN** the check is refused, naming that account, March and the two closings

#### Scenario: Two event ledgers
- **WHEN** both ledgers come from event reads
- **THEN** the check is refused, saying it needs one event and one period ledger

#### Scenario: One translated
- **WHEN** only one of the two ledgers is translated
- **THEN** the check is refused, saying so
