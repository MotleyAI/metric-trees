## ADDED Requirements

### Requirement: Snapshots to change log
Given keys, a date, levels and optionally a `within` parent (a dataset, its keys and its date), the transform SHALL
return one change row per snapshot row with the keys, `date` equal to the snapshot's date as given, `seq` 0 and the
levels. Without `within` it SHALL return no stop rows and no `stopped` field. With `within`, the parent's keys SHALL
pair in order with the first of the entry's keys, every change row SHALL carry `stopped` false, and for every
snapshot row whose parent has a later snapshot date, the earliest such date being one on which the row's keys have no
snapshot row, the transform SHALL also return a stop row on that date with `seq` 0, `stopped` true and the row's
levels. Nothing SHALL stop after the parent's last snapshot date. Dates SHALL be kept as given, whatever the
machine's grain. The parent MAY name its own `recorded_at`, which SHALL filter its rows as the entry's does, so a
parent snapshot recorded after the read's `as_of` gives no stop. With `recorded_at`, the transform SHALL keep, per
keys and date, the visible rows recorded latest. Rows of one key and date that remain SHALL be returned as they are,
ties included.

#### Scenario: Snapshot to log
- **WHEN** an account's snapshots are active with 10 seats on Jan 1 and 12 seats on Feb 1
- **THEN** there are change rows on Jan 1 and Feb 1, and the ledger has one step on Feb 1 for the seat change

#### Scenario: Line leaves and returns
- **WHEN** a line has snapshot rows on Jan 1 and Mar 1 and its account has snapshots on Jan 1, Feb 1 and Mar 1
- **THEN** the line has change rows on Jan 1 and Mar 1 and a stop row on Feb 1

#### Scenario: Last snapshot
- **WHEN** an account's last snapshot is on Mar 1
- **THEN** its lines with a row on Mar 1 get no stop row

#### Scenario: Gap in the account's snapshots
- **WHEN** an account has snapshots on Jan 1 and Mar 1 and its line only on Jan 1
- **THEN** the line stops on Mar 1

#### Scenario: Date not at a period start
- **WHEN** a snapshot row is dated Jan 15
- **THEN** its change row is dated Jan 15

#### Scenario: Hidden parent snapshot
- **WHEN** an account's Feb 1 snapshot is recorded after the read's `as_of`, and its line has no Feb 1 row
- **THEN** the line has no stop row on Feb 1

#### Scenario: Revised snapshot row
- **WHEN** a line's Jan 1 snapshot row is recorded on Jan 2 with 10 seats and again on Jan 20 with 12 seats, and
  the transform is read with `as_of` Feb 1
- **THEN** it returns one change row on Jan 1, with 12 seats

#### Scenario: Account snapshots without a parent
- **WHEN** account snapshots are transformed with no `within`
- **THEN** the output has no `stopped` field and one row per snapshot row

#### Scenario: Tied snapshot rows
- **WHEN** two snapshot rows share keys and date
- **THEN** the transform returns both, and a ledger read through a contract dataset over it is refused naming them

#### Scenario: Unknown parent field
- **WHEN** the `within` parent names a date its dataset does not have
- **THEN** the scaffold fails naming the transform and the field, and the store is unchanged

#### Scenario: Fixture through snapshots
- **WHEN** the fixture's month-end states are given as account and line snapshots on each period's first day, transformed and scaffolded into a store
- **THEN** its ledger equals the ledger of those snapshot rows taken as one unordered step per period
