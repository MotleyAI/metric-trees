# event-log Specification

## Purpose
Accepts the dated, level-carrying history of accounts and their lines plus dated lookup tables, validated against a state machine, as the single source the ledger is computed from.

## Requirements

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

### Requirement: Change log
The input SHALL be a change log:
- account changes: account, date, seq, state, account attributes, optional recorded_at;
- line changes: account, line, date, seq, a stopped flag, non-lookup terms, line attributes, optional booked value,
  optional recorded_at;
- lookup rows per table: keys, columns, a start date for a dated table, optional recorded_at.

Each change row SHALL carry every level after the change and no end. The date SHALL be the value date. `seq` SHALL
order the same-day changes of one account across the account and its lines, and need not be dense. A line stop SHALL
be a row with the stopped flag set, whose other levels are ignored. A level SHALL stay in effect until the next
visible change row of the same account or line.

#### Scenario: Same-day changes keep their order
- **WHEN** a line has change rows on Feb 15 with seq 1 (seats 5 to 8) and seq 2 (tier basic to pro)
- **THEN** there are two steps on Feb 15, the seats step first

#### Scenario: Explicit stop and return
- **WHEN** a line has a change row on Jan 1, a stop row on Mar 1 and a change row on May 1
- **THEN** the line is stopped from Mar 1 and present again from May 1

#### Scenario: Sparse seq
- **WHEN** an account's changes on one day have seq 2 and seq 7
- **THEN** they are two steps in that order

### Requirement: Change-log consistency
Reading a change log MUST fail, naming the account, the line where there is one, and the date, when:
- a row names an unknown state, or sets an attribute to the reserved value `(none)`;
- a change row has a null account, line, date, seq, state or stopped, or a lookup row a null start or column;
- two visible rows share account, date and seq in the account log, or account, line, date and seq in the line log;
- a line change is dated before its account's first change, or its account has no change;
- a non-stop line row has a null non-lookup term that the expression reads outside `coalesce`;
- a stop row is given for a line that is not present;
- the machine declares no lines and an account has more than one line, a line that starts after the account, a
  stopped line, or no line.

#### Scenario: Unknown state
- **WHEN** an account change names a state the machine does not declare
- **THEN** the read fails naming the account, date and state

#### Scenario: Repeated key
- **WHEN** two visible line rows share account, line, date and seq
- **THEN** the read fails naming them

#### Scenario: Null identifier
- **WHEN** a line change row has a null `line`
- **THEN** the read fails naming the dataset, the row's other identifiers and the null field

#### Scenario: Line before its account
- **WHEN** a line change is dated before its account's first change
- **THEN** the read fails naming the line and both dates

#### Scenario: Null term outside coalesce
- **WHEN** a non-stop line row has `seats` null and the expression uses `seats` outside `coalesce`
- **THEN** the read fails naming the row and term

#### Scenario: Stop of an absent line
- **WHEN** a line's first row is a stop row, or a stop row follows a stop row
- **THEN** the read fails naming the line and date

#### Scenario: Stop without declared lines
- **WHEN** the machine declares no lines and a line has a stop row
- **THEN** the read fails saying line changes cannot occur
