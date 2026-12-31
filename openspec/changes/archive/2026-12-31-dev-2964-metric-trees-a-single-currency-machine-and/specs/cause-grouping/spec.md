## MODIFIED Requirements

### Requirement: Summed entries
Entries that share account, line, date, seq and group SHALL become one entry carrying the group's name and the sum of
their amounts, in the place of the first of them. A sum within 1e-9 of zero SHALL book no entry.

#### Scenario: Two terms in one step
- **WHEN** the fixture's step of 2026-04-10 books `seats` +17.5 and `discount` −20 for one line, and both are members of `contract`
- **THEN** the grouped ledger has one `contract` entry of −2.5 at that account, line, date and seq

#### Scenario: A table step and an entity step at one key
- **WHEN** a dated table's step and a seat change book +20 and +30 for one line on one date with seq 0, and both causes are members of one group
- **THEN** the grouped ledger has one entry of +50 at that key

#### Scenario: Different steps stay apart
- **WHEN** two members of a group are booked for one line at different seq on one date
- **THEN** the grouped ledger has two entries, one per seq

#### Scenario: Cancelling parts
- **WHEN** two members of a group are booked +18 and −18 for one line at one step
- **THEN** the grouped ledger has no entry at that key

#### Scenario: Several lines
- **WHEN** one step books two members of a group on each of two lines
- **THEN** the grouped ledger has one entry per line, in the order of each line's first part
