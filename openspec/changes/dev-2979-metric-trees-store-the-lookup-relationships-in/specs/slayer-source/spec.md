## ADDED Requirements

### Requirement: Levels dataset
A store SHALL hold a dataset named `levels` with one row per account, line and change point of the line. A change
point SHALL be the `(date, seq)` of a visible line change row of the line, or of a visible account change row of its
account at or after the line's first row; a line row and an account row sharing a `(date, seq)` SHALL give one row.
Each row SHALL hold `account`, `line`, `date`, `seq`, whether a line change row is at that point (`line_changed`),
and in effect from that point: the account's `state`, the line's `stopped` flag and input terms, every attribute of
both levels and, when the line changes dataset exposes it, `booked_value`. Each row SHALL also hold `next_date` and
`next_seq`, the `(date, seq)` of the next change point of the same account and line, both null on the last one. An
account change after a line's stop SHALL keep its row, with the stop flag set.

The dataset SHALL declare a range key over `account` and `line` that starts at `(date, seq)` and ends at
`(next_date, next_seq)`. It SHALL be defined over the `line_changes` and `account_changes` datasets, so it shows the
rows visible at the read's `as_of` and needs no rebuilding when the source data changes.

No lookup table SHALL be named `levels`. No attribute or term SHALL share a name with a field the change datasets or
`levels` define themselves: `account`, `line`, `date`, `seq`, `state`, `stopped`, `recorded_at`, `booked_value`,
`next_date`, `next_seq` and `line_changed`.

#### Scenario: Both levels at each change point
- **WHEN** a line is added on Jan 1 with tier `basic`, changes to `pro` on Feb 15, and its account moves from region `emea` to `apac` on Mar 10
- **THEN** `levels` holds three rows for the line, dated Jan 1, Feb 15 and Mar 10, with tier and region (`basic`, `emea`), (`pro`, `emea`) and (`pro`, `apac`), each ending at the next one's date and seq, the last with no end

#### Scenario: Account change before the line's first row
- **WHEN** an account has change rows on Jan 1 and Feb 1 and a line added on Feb 10
- **THEN** the line's first `levels` row is dated Feb 10 and carries the account's Feb 1 state and attributes

#### Scenario: Account change after a stop
- **WHEN** a line stops on Mar 5, its account changes state on Mar 20 and the line is added again on Apr 10
- **THEN** `levels` holds rows for the line on Mar 5 and Mar 20, both stopped, the second with the new state and ending on Apr 10

#### Scenario: Line and account rows sharing a date and seq
- **WHEN** a line change row and a change row of its account share a date and seq
- **THEN** `levels` holds one row for that point, with the levels of both rows

#### Scenario: Several rows on one date
- **WHEN** a line has two change rows on one date, with seq 0 and 1
- **THEN** `levels` holds a row for each, the first ending at the second's date and seq

#### Scenario: Booked value
- **WHEN** the line changes dataset exposes `booked_value`
- **THEN** `levels` holds it, and a store whose line changes dataset does not expose it has no such field in `levels`

#### Scenario: Rows recorded after the as-of date
- **WHEN** a line change row dated Feb 1 is recorded on Jun 1 and `levels` is read with `as_of` Mar 1
- **THEN** `levels` has no row for the line on Feb 1, and the row before it ends at the next visible change point

#### Scenario: Cut-off through a dataset-backed change log
- **WHEN** the line changes dataset is mapped from a dataset of the store and exposes `recorded_at`
- **THEN** `levels` read with an `as_of` shows the same rows as a store whose line changes dataset is mapped from a relation

#### Scenario: Table named levels
- **WHEN** a machine declares a lookup table named `levels`
- **THEN** loading fails naming `levels` as the levels dataset's name

#### Scenario: Attribute named like a levels field
- **WHEN** a machine declares an account attribute named `next_date`
- **THEN** loading fails naming `next_date` as a field of the change datasets or `levels`

### Requirement: Stored lookup relationships
The `levels` dataset SHALL declare one relationship per lookup table of the machine, named after the table with the
suffix `_row`, joining at most one row of the table's dataset and keeping a `levels` row that finds none. Its key
pairs SHALL be the table's keys; a keyless table SHALL have none. A dated table's relationship SHALL hold the
condition that the date of the hop into `levels` is on or after the row's `valid_from` and before its `valid_to`, an
empty `valid_to` never ending. Reading a lookup column through the relationship from a hop into `levels` at a step
SHALL give the column this specification requires for that step, for every shape of table: keyed or keyless, dated or
undated, with account-level keys, line-level keys or both.

#### Scenario: Table keyed by both levels
- **WHEN** a dated table is keyed by the account attribute `region` and the line attributes `product` and `tier`
- **THEN** `levels` declares one relationship to it on those three keys, and a read returns each step's row for its region, product and tier in effect on the step's date

#### Scenario: Keyless dated table
- **WHEN** a dated table has no keys and rows from Jan 1 and from Feb 20
- **THEN** its relationship has no key pairs, and a step on Mar 10 reads the Feb 20 row

#### Scenario: Keyless undated table
- **WHEN** an undated table has no keys and one row
- **THEN** every step reads that row through the table's relationship

#### Scenario: Undated keyed table
- **WHEN** an undated table is keyed by `region` and `tier`
- **THEN** its relationship has those key pairs and no condition

#### Scenario: Period grain
- **WHEN** a dated table's row for a line's keys changes on Jan 20 and the store is read at a monthly grain
- **THEN** the line's January step reads the row in effect on Jan 31 through the same relationship

#### Scenario: Machine without lookup tables
- **WHEN** a machine declares no lookup table
- **THEN** `levels` declares no relationship and the store reads as before

### Requirement: Levels command
Writing contract datasets from a mapping SHALL also write `levels` with its relationships, after the contract
datasets, and name it among the datasets written. The `metric-trees` command SHALL offer `levels` (machine, store),
which writes `levels` with its relationships into an existing store from the machine and the store's line changes
dataset, replacing any `levels` dataset there, and prints its name. Neither SHALL need a mapping for `levels`, nor a
reachable database. The written dataset SHALL be stored with its fields and their types.

#### Scenario: Scaffolded store
- **WHEN** the fixture's contract datasets are scaffolded into an empty store
- **THEN** the store holds `levels`, the scaffold names it last among the datasets it wrote, and the store conforms

#### Scenario: Store written before levels existed
- **WHEN** a conforming store's `levels` dataset is deleted and the `levels` command is run on it
- **THEN** the command exits zero, prints `levels`, and the store conforms and reads the same steps as before

#### Scenario: Machine changed after scaffolding
- **WHEN** a machine gains a lookup table whose dataset the store holds, and the `levels` command is run
- **THEN** `levels` declares a relationship to that table and the store conforms

#### Scenario: Booked value added
- **WHEN** the line changes dataset gains `booked_value` after `levels` was written, and the `levels` command is run
- **THEN** `levels` holds `booked_value`

#### Scenario: No database
- **WHEN** the `levels` command is run on a store whose database file is absent
- **THEN** it exits zero and the stored `levels` declares a typed field for every one of its columns

#### Scenario: Fixture store
- **WHEN** the fixture is scaffolded into an empty store
- **THEN** its `levels` dataset equals the one checked in under `examples/saas/store`

## MODIFIED Requirements

### Requirement: Store conformance
Every read MUST first check the store against the machine and refuse, naming the dataset and what is missing, when:
- a contract dataset or a required field is absent;
- a dated table's dataset declares no as-of key over its keys and start;
- a dataset exposes `recorded_at` without filtering on `as_of`;
- a contract dataset names a datasource the store does not hold;
- a contract field is served with another type than the contract's: `date`, `valid_from`, `valid_to` and
  `recorded_at` a date without a time of day, `seq` an integer, `stopped` a boolean, a term, a lookup column,
  `booked_value` and `rate` a number of any numeric type, every other field a string. The refusal SHALL name the
  dataset, the field, the type expected and the type served;
- the `levels` dataset is absent, the refusal naming the `levels` command;
- the `levels` dataset lacks one of its fields (`booked_value` being one exactly when the line changes dataset
  exposes it), or serves one with another type, `next_date` a date, `next_seq` an integer and `line_changed` a
  boolean;
- the `levels` dataset declares no range key over `account` and `line` from `(date, seq)` to
  `(next_date, next_seq)`;
- the `levels` dataset declares, for a lookup table, no relationship named after it with the suffix `_row` to the
  table's dataset, on exactly the table's keys, that keeps a `levels` row finding none; or, for a dated table, one
  whose condition does not read the date of the hop into `levels`.

The types checked SHALL be the ones the store serves for the dataset's fields, whether or not its definition declares
them.

A `levels` dataset that meets these checks SHALL be accepted however it is defined, and however its conditions are
spelled. Datasets the contract does not name SHALL be ignored.

The check SHALL also be runnable on its own, without reading any rows.

#### Scenario: Missing field
- **WHEN** the line changes dataset lacks the `discount` field of a machine that declares the term `discount`
- **THEN** the read fails naming the dataset and `discount`

#### Scenario: Dated table without an as-of key
- **WHEN** a dated lookup table's dataset has no range key
- **THEN** the read fails naming the dataset and the missing as-of key

#### Scenario: recorded_at without as_of
- **WHEN** a dataset exposes `recorded_at` and its source has no `as_of` condition
- **THEN** the read fails naming the dataset

#### Scenario: Missing dataset
- **WHEN** the store has no dataset for a table the machine declares
- **THEN** the read fails naming the table

#### Scenario: Missing rates dataset
- **WHEN** the machine names a currency and the store has no `fx_rates` dataset, or it lacks `rate`
- **THEN** the check fails naming `fx_rates` and what is missing

#### Scenario: Missing datasource
- **WHEN** a contract dataset names a datasource the store does not hold
- **THEN** the check fails naming the dataset and the datasource

#### Scenario: Date served with a time of day
- **WHEN** a dated lookup table's dataset serves `valid_from` as a timestamp
- **THEN** the read fails naming the dataset, `valid_from`, a date as expected and the timestamp type served

#### Scenario: Decimal column
- **WHEN** a lookup table's dataset serves a column as a decimal
- **THEN** the store conforms and the read returns the column as a float

#### Scenario: Types not declared in the definition
- **WHEN** a query-backed contract dataset's definition declares no field types and its stages yield the contract's types
- **THEN** the store conforms

#### Scenario: Wrong type behind a query-backed dataset
- **WHEN** a query-backed line changes dataset's definition declares no field types and its stages yield `seq` as a string
- **THEN** the check fails naming the dataset, `seq`, an integer as expected and the string type served, without reading any rows

#### Scenario: Missing levels dataset
- **WHEN** a store holds every contract dataset and no `levels`
- **THEN** the read fails naming `levels` as missing and the `levels` command

#### Scenario: Levels without a field
- **WHEN** a machine gains an attribute its change log dataset exposes, and `levels` was written before
- **THEN** the check fails naming `levels` and the attribute

#### Scenario: Levels without the booked value
- **WHEN** the line changes dataset exposes `booked_value` and `levels` does not
- **THEN** the check fails naming `levels` and `booked_value`

#### Scenario: Levels field of the wrong type
- **WHEN** `levels` serves `next_seq` as a string
- **THEN** the check fails naming `levels`, `next_seq`, an integer as expected and the string type served

#### Scenario: Levels without its range key
- **WHEN** the range key of `levels` starts at `date` alone
- **THEN** the check fails naming `levels` and the missing range key

#### Scenario: Levels without a table's relationship
- **WHEN** `levels` declares no relationship to a lookup table of the machine
- **THEN** the check fails naming `levels` and the table

#### Scenario: Relationship on other keys
- **WHEN** a table is keyed by `product` and `tier` and its relationship in `levels` pairs `product` alone
- **THEN** the check fails naming `levels`, the table and its keys

#### Scenario: Relationship dropping unresolved rows
- **WHEN** a table's relationship in `levels` drops the `levels` rows that find no row of the table
- **THEN** the check fails naming `levels` and the table

#### Scenario: Dated relationship without the hop's date
- **WHEN** a dated table's relationship in `levels` has no condition
- **THEN** the check fails naming `levels` and the table

#### Scenario: Condition spelled another way
- **WHEN** a dated table's relationship tests `valid_from` at or before the hop's date, written with the operands swapped
- **THEN** the store conforms

#### Scenario: Dataset outside the contract
- **WHEN** a conforming store also holds a dataset the machine's contract does not name
- **THEN** the store conforms

### Requirement: Steps and lookups resolved in the source
A read SHALL return, for every line and every step that touches it, the account's and line's levels after the step
and the columns of every lookup table for those levels: by key for an undated table, as of the step's date for a
dated one. Each account, line, date and seq SHALL appear once. A dated-table change SHALL appear as the first step of
its day for exactly the lines that hold the changed row's keys while it starts. A present line whose lookup finds no
row MUST be refused, naming the account, line, date, table and keys; a null key finds no row. A read whose joins
return a repeated step MUST be refused. The read SHALL NOT read `fx_rates`. Returned values SHALL be dates,
integers, floats, strings and nulls.

The read SHALL take each step's levels from the `levels` row in effect at the step, reached by one relationship the
read declares from its step keys to `levels`: at the step's date and seq for an event read, on the period's last day
for a period read. It SHALL take each lookup column through the relationship `levels` stores for the table. It SHALL
declare no relationship to a lookup table of its own and SHALL NOT rebuild the change logs' spans. The joins that
return several rows for one row by design SHALL stay joins of the read: a dated table's rows starting inside a span,
the rows at a mix of before and after keys, and a currency's rates.

#### Scenario: Levels and lookups on every step
- **WHEN** the fixture is read
- **THEN** every step of every line carries the state, terms, attributes, base fee and seat price in effect after it, and no exchange rate

#### Scenario: Dated-table step only for matching lines
- **WHEN** a dated table keyed by `region` has a new row for `americas` on Mar 1 and May 1
- **THEN** each line of an `americas` account has a first-of-day step on each date, and no other line has a step from them

#### Scenario: No step from a rate change
- **WHEN** the USD rate changes on Mar 1 and no USD line changes that day
- **THEN** no line has a step on Mar 1

#### Scenario: Unresolved lookup
- **WHEN** a present line has `price_version` v9 and the price table has no such row
- **THEN** the read fails naming the account, line, date, `price` and the keys

#### Scenario: Null lookup key
- **WHEN** a present line has a null `tier`, a key of `price`
- **THEN** the read fails as an unresolved lookup

#### Scenario: Decimal column
- **WHEN** a term is stored as a decimal
- **THEN** the step carries it as a float

#### Scenario: One hop and the stored relationships
- **WHEN** the event and the period step queries of a machine with lookup tables are built
- **THEN** each declares one relationship, from its step keys to `levels`, reads every lookup column through a relationship `levels` stores, and has no stage over `line_changes` or `account_changes`

#### Scenario: Same steps as before
- **WHEN** the fixture store and every table-shape store are read at event and at period grain
- **THEN** the steps, combinations and ledgers equal the ones read before `levels` existed

#### Scenario: Stop, later account change and reactivation
- **WHEN** a line stops on Mar 5, its account changes state on Mar 20 and the line is added again on Apr 10
- **THEN** the event read has steps for the line on Mar 5 and Apr 10 and none on Mar 20, and the monthly read's March step is a stop carrying the account's state at the end of March

#### Scenario: Dated-table step between change points
- **WHEN** a dated table's row for a line's keys starts on Jan 20, between the line's change points on Jan 1 and Feb 15
- **THEN** the line has a step on Jan 20 with seq -1 carrying the levels of Jan 1 and the row starting on Jan 20

#### Scenario: Machine without account attributes
- **WHEN** a machine declares no account-level attribute
- **THEN** the read returns each step with the account's state and the line's levels

### Requirement: Data check
A data check SHALL report, without raising, tied rows and what SLayer's own dataset validation finds, including
repeated starts of an as-of key. It SHALL validate the `levels` dataset with the contract datasets.

#### Scenario: Repeated start reported
- **WHEN** a dated table's dataset does not dedupe and its source has two rows with one key and start
- **THEN** the data check reports the table, key and start

#### Scenario: Clean fixture
- **WHEN** the data check runs on the fixture store
- **THEN** it reports nothing

#### Scenario: Keyless table
- **WHEN** the data check runs on a clean store of a machine with a keyless dated table and a keyless undated table
- **THEN** it reports nothing
