# source-transforms Specification

## Purpose
Reshapes a source dataset between state intervals and a change log, and reduces a change log to day level, as
query-backed SLayer datasets written from a mapping of field names, so that no consumer hand-writes that logic and
nothing is materialised.

## Requirements

### Requirement: Transform entries
A transform SHALL be described by an entry giving its kind, the name of the dataset it writes, the dataset it reads
and the names of that dataset's fields it uses. Every field name SHALL come from the entry; no transform SHALL know
a particular source's schema. A transform SHALL read a dataset in the store or the output of a transform listed
before it, never a bare relation. Its output SHALL be a query-backed dataset over its source, with nothing
materialised. Key, level and carried fields SHALL keep their source names in the output; generated fields SHALL be
named `date`, `seq`, `stopped`, `valid_from` and `valid_to`.

#### Scenario: Other field names
- **WHEN** a source dataset names its key, start, end and levels differently from the contract, and the entry names them
- **THEN** the transform's rows equal those computed in Python from the same source rows

#### Scenario: Chained transforms
- **WHEN** a mapping lists a change log → intervals transform and then an intervals → change log transform reading its output
- **THEN** both datasets are written and the second returns rows

#### Scenario: Empty source
- **WHEN** a transform's source dataset holds no rows
- **THEN** the transform returns no rows and still exposes its output fields

### Requirement: Intervals to change log
Given keys, a start, an end and levels, the transform SHALL return one change row per interval with the keys,
`date` equal to the start, `seq` 0 and the levels. An end SHALL be exclusive: the first day the interval no longer
holds; a null end is an open interval. An interval whose end is on or before its start SHALL NOT exist. With stops
on, which is the default, every change row SHALL carry `stopped` false, and every interval whose end is not null and
on whose end date no interval of the same keys starts SHALL also give a stop row: `date` equal to the end, `seq` 0,
`stopped` true and the ended interval's levels. With stops off the transform SHALL return no stop rows and no
`stopped` field. Intervals of one key that overlap are outside what the transform defines.

#### Scenario: Fixture intervals
- **WHEN** the fixture's line history is given as intervals and transformed
- **THEN** the rows equal the change and stop rows computed in Python from those intervals

#### Scenario: Adjacent intervals
- **WHEN** a key has intervals Jan 1 to Mar 1 and Mar 1 to open
- **THEN** there are change rows on Jan 1 and Mar 1 and no stop row

#### Scenario: Gap
- **WHEN** a key has intervals Jan 1 to Mar 1 and May 1 to open
- **THEN** there are a change row on Jan 1, a stop row on Mar 1 and a change row on May 1

#### Scenario: Open interval
- **WHEN** a key's only interval has a null end
- **THEN** there is one change row and no stop row

#### Scenario: Stops off
- **WHEN** a key has one interval Jan 1 to Mar 1 and the entry turns stops off
- **THEN** there is one row, on Jan 1, and the output has no `stopped` field

#### Scenario: Zero-length interval
- **WHEN** a key has an interval from Jan 1 to Jan 1 and no other
- **THEN** the transform returns no row for the key

### Requirement: Change log to day level
Given keys, a date, a seq and levels, the transform SHALL return, per keys and day, the row with the highest seq,
with its keys, `date` as a date, `seq` and levels. When the entry names a stopped field, the output SHALL carry
`stopped`, and a day whose last row is a stop SHALL be returned only when the key's previous day-level row exists
and is not a stop.

#### Scenario: Fixture day level
- **WHEN** the fixture's line changes are transformed
- **THEN** the rows equal the last row per account, line and day computed in Python

#### Scenario: Several changes on one day
- **WHEN** a key has rows on Feb 15 with seq 1 (seats 8) and seq 2 (seats 9)
- **THEN** the day-level row for Feb 15 has seq 2 and seats 9

#### Scenario: Opened and stopped on one day
- **WHEN** a key's only rows are a change with seq 1 and a stop with seq 2 on Jan 10
- **THEN** the transform returns no row for the key

#### Scenario: Stop, reopen and stop within one day
- **WHEN** a key has a change on Jan 1, a stop on Mar 1, and on May 1 a change with seq 1 and a stop with seq 2
- **THEN** the day-level rows are the change on Jan 1 and the stop on Mar 1

#### Scenario: No stopped field
- **WHEN** the entry names no stopped field
- **THEN** the output has no `stopped` field and holds the last row of every key and day

### Requirement: Change log to intervals
Given the entry of a day-level transform plus carried fields, the transform SHALL build intervals from the
day-level rows defined above. A non-stop day-level row SHALL open an interval, unless the key's previous day-level
row is a non-stop row with equal levels, in which case it continues that row's interval; "previous" is by day-level
row, whatever the calendar gap. `valid_from` SHALL be the opening row's date. `valid_to` SHALL be the date of the
key's next day-level row that is a stop or has different levels, and null when there is none. Carried fields SHALL
take the opening row's values and SHALL NOT affect merging. The output SHALL hold the keys, `valid_from`,
`valid_to`, the levels and the carried fields, and declare a range key over the keys from `valid_from` to
`valid_to`.

#### Scenario: Fixture intervals from the change log
- **WHEN** the fixture's line changes are transformed
- **THEN** the rows equal the intervals computed in Python, and the dataset declares a range key over account and line

#### Scenario: Equal levels across a gap in the calendar
- **WHEN** a key has change rows on Jan 1 and Mar 1 with equal levels and one on May 1 with other levels
- **THEN** there are two intervals: Jan 1 to May 1, and May 1 to open

#### Scenario: Stop closes the interval
- **WHEN** a key has a change on Jan 1 and a stop on Mar 1
- **THEN** there is one interval, Jan 1 to Mar 1

#### Scenario: Reopened with equal levels
- **WHEN** a key has a change on Jan 1, a stop on Mar 1 and a change on May 1 with the levels of Jan 1
- **THEN** there are two intervals: Jan 1 to Mar 1, and May 1 to open

#### Scenario: Opened and stopped on one day
- **WHEN** a key's only rows are a change and a later stop on Jan 10
- **THEN** there is no interval for the key

#### Scenario: Carried fields
- **WHEN** a key has change rows on Jan 1 and Feb 1 with equal levels and a carried field holding `a` and then `b`
- **THEN** there is one interval from Jan 1 carrying `a`

#### Scenario: Round trip
- **WHEN** the fixture's line changes are transformed to intervals and those to a change log
- **THEN** the rows equal, ignoring `seq` and the levels of stop rows, the day-level rows computed in Python without the rows that repeat the previous row's levels

### Requirement: Null levels
Levels SHALL be compared null-safely: two nulls are equal, and a null differs from any value.

#### Scenario: Null equals null
- **WHEN** a key has change rows on Jan 1 and Feb 1 whose levels are equal and include a null in the same field
- **THEN** change log → intervals returns one interval

#### Scenario: Null differs from a value
- **WHEN** a key has change rows on Jan 1 with a null level and on Feb 1 with a value in that field
- **THEN** change log → intervals returns two intervals

### Requirement: Recorded rows in a transform
An entry MAY name a `recorded_at` field. The transform SHALL then drop the rows recorded after the read's `as_of`
before anything else is derived, SHALL NOT expose `recorded_at`, and SHALL return every row when a read gives no
`as_of`. The `as_of` of a read SHALL reach a transform through any dataset built over it. Intervals → change log
SHALL also keep, per keys and start, the visible row recorded latest. Change rows SHALL NOT be deduplicated.

#### Scenario: Change hidden by as_of
- **WHEN** a key's change row dated May 1 is recorded on Jun 15 and change log → intervals is read with `as_of` Jun 1 and then without
- **THEN** with `as_of` the interval before May 1 stays open; without it, it ends on May 1

#### Scenario: Corrected interval
- **WHEN** two interval rows share keys and start, recorded on Apr 1 and May 1 with different levels
- **THEN** intervals → change log gives the May 1 row's levels without `as_of`, and the Apr 1 row's with `as_of` Apr 15

#### Scenario: as_of through a contract dataset
- **WHEN** a contract dataset is scaffolded over a transform that names `recorded_at`, and the store is read with `as_of`
- **THEN** the steps equal those of the rows visible at `as_of`

### Requirement: Ties pass through
A transform SHALL NOT choose between tied rows. Rows sharing keys, day and the highest seq SHALL all be returned at
day level, and SHALL each be used by change log → intervals; interval rows sharing keys, start and the latest
`recorded_at` SHALL all be used by intervals → change log.

#### Scenario: Tied change rows at day level
- **WHEN** two rows share keys, date and seq, and are the last of their day
- **THEN** the day-level transform returns both, and a ledger read through a contract dataset over it is refused naming them

#### Scenario: Tied change rows into intervals
- **WHEN** two rows with different levels share keys, date and seq, and are the last of their day
- **THEN** change log → intervals returns a row for each

### Requirement: Ledger through transforms
A contract dataset SHALL be mappable onto a transform's output, and a read through it SHALL give the ledger of the
transformed rows.

#### Scenario: Ledger through a transformed source
- **WHEN** the fixture's line changes go through change log → intervals and intervals → change log, and the line contract dataset is scaffolded over the result
- **THEN** the store conforms and its ledger equals the ledger of the rows input given the same two transforms' rows computed in Python, with and without `as_of`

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
