## MODIFIED Requirements

### Requirement: As-of visibility
Given an `as_of` date, rows with `recorded_at` after it MUST be dropped before anything else is derived or checked.
Without `as_of`, all rows SHALL be visible. A row with no `recorded_at` SHALL always be visible. A change row's
levels SHALL stay in effect until the next visible change row of the same account or line. A dated lookup row SHALL
apply from its start until the next visible row's start for the same keys. For the same table, keys and start, the
visible row with the latest `recorded_at` SHALL win. Two visible lookup rows with the same table, keys, start and
`recorded_at` MUST be refused.

#### Scenario: Backdated rate
- **WHEN** a row of a dated rate table with valid_from Mar 1 is recorded on Dec 15, and the source is read with `as_of` Jun 30 and then without `as_of`
- **THEN** with `as_of` Jun 30 the previous row stays in effect after Mar 1; without `as_of` the new row applies from Mar 1

#### Scenario: Correction recorded after the cutoff
- **WHEN** a correction recorded after `as_of` would make the full row set inconsistent, but the visible rows are consistent
- **THEN** the as-of read succeeds

#### Scenario: Corrected lookup row
- **WHEN** two rows share table, keys and valid_from, recorded on Apr 1 and May 1
- **THEN** the May 1 row applies to readers whose as_of is on or after May 1, and the Apr 1 row to readers between Apr 1 and May 1

#### Scenario: Ambiguous duplicate
- **WHEN** two visible rows share table, keys, valid_from and recorded_at
- **THEN** the read fails naming them

#### Scenario: Hidden later change
- **WHEN** a line's change row dated Jun 1 is recorded on Apr 20 and the source is read with `as_of` Apr 1
- **THEN** the line's previous levels stay in effect past Jun 1 and the line does not stop

## REMOVED Requirements

### Requirement: Period snapshots
**Reason**: Reshaping a source belongs in the store, as a query-backed dataset, not in a Python reader that builds a
temporary store.
**Migration**: Map period snapshots through the `snapshots_to_changes` transform (see `source-transforms`), with
the account snapshots as the line snapshots' `within` dataset.

### Requirement: Rows input
**Reason**: Rows that are in no database are loaded into one first, as a step outside the package; the reader then
reads that database like any other, and no temporary store is needed.
**Migration**: Load the rows into DuckDB (for CSV files, `read_csv`), add a datasource and scaffold the contract
datasets over its tables with a mapping, then read the store.
