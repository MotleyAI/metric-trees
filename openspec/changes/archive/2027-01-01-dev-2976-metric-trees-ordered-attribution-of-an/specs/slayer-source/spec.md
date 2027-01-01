## MODIFIED Requirements

### Requirement: Mixed combinations from the source
For every step in which a lookup table's keys change, a read SHALL return that table's row for every mix of the
before and after values of the changed keys that has one, as of the step's date for a dated table. A mix with no row
SHALL be absent from the read and SHALL NOT refuse it. A mix with more than one visible row MUST be refused.

#### Scenario: Two changed keys
- **WHEN** a step changes `tier` and `price_version`
- **THEN** the read returns four price rows for the step: (basic, v1), (pro, v1), (basic, v2), (pro, v2)

#### Scenario: One changed key
- **WHEN** a step changes only `tier`
- **THEN** the read returns the before and the after price rows

#### Scenario: Absent mix
- **WHEN** a step changes `tier` and `price_version` and the price table has no row for (pro, v1)
- **THEN** the read succeeds and returns the other three rows for the step

### Requirement: Command line
A `metric-trees` command SHALL offer `scaffold` (machine, mapping, store), `check` (machine, store, optionally the
data check) and `read` (machine, store, optionally `--as-of`, `--through` and `--period-steps`). `scaffold` SHALL
write the mapping's transforms with its contract datasets and print the name of each dataset it wrote. `check` SHALL
exit non-zero and print what is wrong when the store does not conform. `read` SHALL print the number of accounts,
steps and entries and the ledger's first and last period; with `--period-steps` it SHALL read at period grain.

#### Scenario: Scaffold then check
- **WHEN** `scaffold` is run for the fixture into an empty store and `check` is run on it
- **THEN** both exit zero

#### Scenario: Non-conforming store
- **WHEN** `check` is run on a store lacking a contract dataset
- **THEN** it exits non-zero and names the dataset

#### Scenario: Scaffold with transforms
- **WHEN** `scaffold` is run with a mapping that lists a transform feeding the line contract dataset, and `check` is run on the store
- **THEN** both exit zero and `scaffold` prints the transform's dataset name

#### Scenario: Read through a date
- **WHEN** `read` is run on the fixture store with `--through 2026-09-15`
- **THEN** it exits zero and prints 2026-09-01 as the last period

#### Scenario: Read at period grain
- **WHEN** `read` is run on the fixture store with `--period-steps`
- **THEN** it exits zero and prints the same accounts and periods as without the flag, and fewer steps

## ADDED Requirements

### Requirement: Period read
Reading steps SHALL take an option to read at period grain, off by default, and the steps SHALL carry it to the
ledger. It SHALL be a mode of the reader over the same contract datasets, needing no transform in the mapping. With
the option on, a read SHALL return, per account and line, one step for every period of the machine's grain that holds
a line row, a row of its account, or the start of a dated-table row for keys the line holds when that row starts. The
step SHALL be dated the period's last day with seq 0 and carry the account's and line's levels in effect at the end
of that day and the lookups for those levels as of that day. A line that is not present at the end of a period and was
not present at the end of the period before SHALL have no step in it. Each account SHALL have one account change per
period that holds any of its rows, dated likewise, carrying its last state and attributes of the period and the
states of its rows in the period, in order. A dated-table change SHALL NOT be a step of its own.

For every period step in which a lookup table's keys change, and for every dated table, a read SHALL return the rows
the ledger's stages need: per mix of before and after key values, the row in effect on the period's last day and, for
a dated table, the starting row (in effect on the day before the period, else the earliest start inside the period),
each marked with which of the two it is. A mix without a row SHALL be absent.

A dataset that exposes `recorded_at` SHALL be filtered on the read's `as_of` before a period step is derived from its
rows. The store checks, the refusal of ties and of unresolved lookups SHALL apply as in an event read. With the option
off, a read SHALL behave as without it.

#### Scenario: Fixture at period grain
- **WHEN** the fixture is read at period grain
- **THEN** every step is dated the last day of a month with seq 0, no account and line has two steps in one month, and each step carries the levels and lookups of the last event-read step of that line in that month

#### Scenario: Step only where something changed
- **WHEN** a line changes in January and in April only, and no dated table changes for its keys
- **THEN** the period read returns two steps for it, dated Jan 31 and Apr 30

#### Scenario: Step from a table row
- **WHEN** a dated table keyed by `region` has a new `americas` row from Mar 10 and nothing else changes in March
- **THEN** each line of an `americas` account has a step dated Mar 31 carrying the new row, and no other line has a step in March

#### Scenario: States inside the period
- **WHEN** an account has rows `trial` on Jan 5 and `active` on Jan 20
- **THEN** its account change for January is dated Jan 31, has state `active` and carries the states trial, active

#### Scenario: Starting and ending rows
- **WHEN** a line moves from basic to pro on Mar 20 and the dated price table has a pro row from Jan 1 and another from Mar 10
- **THEN** the read returns for the step the pro row of Jan 1 as the starting row and the pro row of Mar 10 as the ending row

#### Scenario: First row inside the period
- **WHEN** pro's first row starts on Mar 10 and another starts on Mar 25, and a line moves to pro on Mar 20
- **THEN** the starting row returned for pro is the one from Mar 10

#### Scenario: Row recorded after the as-of date
- **WHEN** a line's seat change dated Mar 20 is recorded on Apr 15 and the store is read at period grain with `as_of` Apr 1
- **THEN** March's step, if any, carries the seats before that change

#### Scenario: Command line
- **WHEN** `metric-trees read` is run on a store whose account goes lead → trial → active within one month, with `--period-steps` and no `--transition-paths`
- **THEN** it exits zero
