## ADDED Requirements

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
