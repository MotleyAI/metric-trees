# event-log Specification

## Purpose
Accepts the dated, level-carrying history of accounts and their lines plus dated lookup tables, validated against a state machine, as the single source the ledger is computed from.

## Requirements

### Requirement: Level-carrying intervals
The input SHALL consist of account intervals (account, valid_from, optional valid_to, seq, state, account attributes, optional recorded_at), line intervals (account, line, valid_from, optional valid_to, seq, non-lookup terms, line attributes, optional booked value, optional recorded_at), and lookup rows (table, keys, columns, valid_from and valid_to for dated tables, optional recorded_at). Each interval start SHALL be an event carrying the full state after it. `valid_from` SHALL be the value date, and intervals SHALL be half-open, `[valid_from, valid_to)`.

#### Scenario: Valid log accepted
- **WHEN** every row names known states, terms, attributes and tables, and every lookup resolves
- **THEN** the event log is constructed

#### Scenario: Unknown column or name
- **WHEN** a row carries a column that is not a known field, term or attribute, or names an unknown state
- **THEN** construction fails with an error identifying the row

### Requirement: Interval consistency
An account's intervals MUST be contiguous from its first one, with no overlaps. A line's intervals MUST NOT overlap. A gap between a line's intervals means the line stopped at the earlier interval's `valid_to`; the line MAY reappear later. Line intervals MUST lie within the account's existence. A non-lookup term MAY be null only where the expression reads it inside `coalesce`.

#### Scenario: Account gap
- **WHEN** an account's intervals leave a gap
- **THEN** construction fails naming the account and the gap

#### Scenario: Line reappears
- **WHEN** a line has intervals [Jan 1, Mar 1) and [May 1, open)
- **THEN** the line is stopped from Mar 1 and present again from May 1

#### Scenario: Null term outside coalesce
- **WHEN** a line interval has `seats` null and the expression uses `seats` outside `coalesce`
- **THEN** construction fails naming the row and term

### Requirement: As-of visibility
Given an `as_of` date, rows with `recorded_at` after it MUST be dropped before any validation. Without `as_of`, all rows SHALL be visible. A dated lookup row SHALL apply from its `valid_from` until the next visible row's `valid_from` for the same keys, ignoring its stored `valid_to`. For the same table, keys and `valid_from`, the visible row with the latest `recorded_at` SHALL win. Two visible rows with identical `recorded_at` MUST be refused.

#### Scenario: Backdated rate
- **WHEN** an FX row with valid_from Mar 1 is recorded on Dec 15, and the log is read with `as_of` Jun 30 and then without `as_of`
- **THEN** with `as_of` Jun 30 the previous rate stays in effect after Mar 1; without `as_of` the new rate applies from Mar 1

#### Scenario: Correction recorded after the cutoff
- **WHEN** a correction recorded after `as_of` would make the full row set inconsistent, but the visible rows are consistent
- **THEN** the as-of log is constructed

#### Scenario: Corrected lookup row
- **WHEN** two rows share table, keys and valid_from, recorded on Apr 1 and May 1
- **THEN** the May 1 row applies to readers whose as_of is on or after May 1, and the Apr 1 row to readers between Apr 1 and May 1

#### Scenario: Ambiguous duplicate
- **WHEN** two visible rows share table, keys, valid_from and recorded_at
- **THEN** construction fails naming them

### Requirement: Period snapshots
A period snapshot, with one row per account (and line) × period giving the state at that period's end, SHALL be convertible to an event log. Each row becomes an interval starting on the period's first day with seq 0, so all changes between consecutive period ends form one unordered step in the later period.

#### Scenario: Snapshot to log
- **WHEN** a snapshot has an account active with 10 seats in January and 12 seats with a new rate in February
- **THEN** the event log has one step on February 1 changing both seats and rate

### Requirement: Loaders
Rows SHALL load from any iterable of mappings with flat columns: the fixed field names plus one column per term or attribute. An empty string SHALL be read as null. An optional `duckdb` extra SHALL read the same layout from DuckDB relations whose names are parameters with documented defaults.

#### Scenario: CSV rows
- **WHEN** the fixture's CSV files are read with `csv.DictReader` and passed to the loader
- **THEN** the event log equals the one built from the equivalent typed rows

#### Scenario: DuckDB file
- **WHEN** a DuckDB file holds the fixture in the documented relations
- **THEN** the DuckDB loader returns the same event log as the CSV loader
