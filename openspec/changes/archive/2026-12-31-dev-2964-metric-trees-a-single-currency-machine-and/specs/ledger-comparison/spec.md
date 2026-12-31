## MODIFIED Requirements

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
