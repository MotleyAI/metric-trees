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
- **WHEN** the fixture's ledger is compared with its hand-computed ground truth in atomic mode
- **THEN** there are no mismatches and no one-sided keys

#### Scenario: Wrong sequential split
- **WHEN** two same-day changes are attributed in the wrong order
- **THEN** atomic mode reports a mismatch on each, while aggregate mode can report none if the per-cause daily totals agree

#### Scenario: Missing entry
- **WHEN** the truth has an entry the ledger lacks
- **THEN** it is reported as present only in the truth
