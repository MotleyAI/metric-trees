## ADDED Requirements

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
