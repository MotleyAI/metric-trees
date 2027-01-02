# slayer-source Specification

## Purpose
Reads a source database through a SLayer store in embedded local mode, so that the mapping from a source schema lives
in SLayer datasets and everything the ledger needs from the source is a SLayer query.

## Requirements

### Requirement: Contract datasets
A store SHALL expose one dataset for account changes, one for line changes, one per lookup table the machine
declares and, when the machine names a currency, one for exchange rates, with fields named after the change log's
fixed fields and the machine's terms, attributes, keys and columns. The dataset names SHALL be fixed:
`account_changes`, `line_changes`, each table's own name and `fx_rates`. A machine read from a database another
machine also reads SHALL have a store of its own. A dataset that exposes `recorded_at` SHALL filter on the read's
`as_of` before anything is derived from its rows. A dated table's dataset SHALL also expose each row's end, the next
visible start for the same keys, and declare its keys, start and end as an as-of key. The `fx_rates` dataset SHALL
expose `currency`, `valid_from` and `rate`, and MAY expose `recorded_at`; it SHALL keep, per currency and start, the
visible row recorded latest, and needs no end and no as-of key. How a dataset obtains its fields from the source is
the mapper's concern.

#### Scenario: Fixture store
- **WHEN** the SaaS fixture is loaded into DuckDB and read through its checked-in store
- **THEN** the example prints its golden output

#### Scenario: End derived after the as-of filter
- **WHEN** a dated lookup table has rows for one key from Mar 1 and from May 1, the latter recorded on Jun 15, and the store is read with `as_of` Jun 1
- **THEN** the Mar 1 row is in effect on May 10

#### Scenario: Renamed datasets
- **WHEN** a store names its line changes dataset `lin` and has no `line_changes`
- **THEN** the read fails naming `line_changes` as missing

#### Scenario: Rates without a currency
- **WHEN** a machine names no currency
- **THEN** its contract has no `fx_rates` dataset

### Requirement: Store conformance
Every read MUST first check the store against the machine and refuse, naming the dataset and what is missing, when:
- a contract dataset or a required field is absent;
- a dated table's dataset declares no as-of key over its keys and start;
- a dataset exposes `recorded_at` without filtering on `as_of`;
- a contract dataset names a datasource the store does not hold;
- a contract field is served with another type than the contract's: `date`, `valid_from`, `valid_to` and
  `recorded_at` a date without a time of day, `seq` an integer, `stopped` a boolean, a term, a lookup column,
  `booked_value` and `rate` a number of any numeric type, every other field a string. The refusal SHALL name the
  dataset, the field, the type expected and the type served.

The types checked SHALL be the ones the store serves for the dataset's fields, whether or not its definition declares
them.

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

### Requirement: Steps and lookups resolved in the source
A read SHALL return, for every line and every step that touches it, the account's and line's levels after the step
and the columns of every lookup table for those levels: by key for an undated table, as of the step's date for a
dated one. Each account, line, date and seq SHALL appear once. A dated-table change SHALL appear as the first step of
its day for exactly the lines that hold the changed row's keys while it starts. A present line whose lookup finds no
row MUST be refused, naming the account, line, date, table and keys; a null key finds no row. A read whose joins
return a repeated step MUST be refused. The read SHALL NOT read `fx_rates`. Returned values SHALL be dates,
integers, floats, strings and nulls.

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

### Requirement: Ties refused
Every read MUST refuse, naming the rows, visible lookup rows that share table, keys and start, and visible change
rows that share their key. Translation MUST refuse, naming the rows, visible `fx_rates` rows that share currency,
start and `recorded_at`.

#### Scenario: Tied dated rows
- **WHEN** two visible rows of a dated table share keys, start and `recorded_at`
- **THEN** the read fails naming them

#### Scenario: Tied undated rows
- **WHEN** two visible price rows share product, tier and price version, with the same `recorded_at`
- **THEN** the read fails naming them

#### Scenario: Tied rates
- **WHEN** two visible `fx_rates` rows share currency, start and `recorded_at`
- **THEN** translation fails naming them, and the data check reports them

### Requirement: Scaffold
Given a machine and a mapping (a datasource name and, per contract dataset, a source relation or a dataset already in
the store, and the source column of each contract field), the scaffold SHALL write datasets that conform. Where the
mapping names a `recorded_at` column, the dataset SHALL filter on `as_of`, and a lookup or `fx_rates` dataset SHALL
keep the latest `recorded_at` per key and start. The checked-in fixture store SHALL equal what the scaffold writes
from the fixture's mapping. For a dataset source the scaffold SHALL write a query-backed contract dataset over it,
mapping contract fields to that dataset's fields, and generate the `as_of` condition, the latest-`recorded_at` dedupe,
the derived end and the as-of key exactly as for a relation, with the `as_of` filter applied before the end is
derived. Every dataset the scaffold writes SHALL carry its fields and their types in the store, a query-backed one
included.

A mapping entry MAY carry `meta`. The scaffold SHALL copy onto each contract dataset it writes the `meta.metric_trees`
of the dataset the mapping names, followed back through transforms to the dataset the first transform reads, else the
`meta.metric_trees` of the mapping entry. A mapping entry that carries `meta.metric_trees` while the dataset it names
also has one MUST be refused, naming the contract dataset.

A mapping MAY also list transforms (see `source-transforms`). The scaffold SHALL write them in list order before the
contract datasets and report every dataset it wrote, and a contract dataset's mapping MAY name a transform's output
as its dataset. Before writing anything the scaffold MUST refuse, naming the transform and what is wrong, a mapping
in which:
- two transforms share a name, or a transform is named like a contract dataset or like its own source;
- a transform's source, or the `within` dataset of a snapshot transform, is neither a dataset in the store nor a
  transform listed before it;
- a transform names a field its source does not have, names no key, or names a field twice;
- a key, level or carried field has the name of a field the transform generates;
- a contract dataset's mapping names a column a transform's output does not have.

A refused mapping SHALL leave the store unchanged.

#### Scenario: Scaffolded store reads
- **WHEN** datasets are scaffolded over the fixture's tables under other column names, with a mapping naming them
- **THEN** the store conforms and its ledger and translated ledger equal the fixture's

#### Scenario: Fixture store is scaffold output
- **WHEN** the scaffold is run with the fixture's machine and mapping
- **THEN** the datasets it writes, `fx_rates` included, equal the checked-in ones

#### Scenario: Source without recorded_at
- **WHEN** a mapping names no `recorded_at` column
- **THEN** the datasets have no `as_of` condition, conform, and a read with `as_of` returns every row

#### Scenario: Scaffold over a dataset
- **WHEN** the fixture's tables are exposed through intermediate datasets that rename columns and drop some rows, and the mapping names those datasets
- **THEN** the store conforms and its ledger equals the fixture's, and the "End derived after the as-of filter" scenario holds on that store

#### Scenario: Latest recorded rate
- **WHEN** two rates rows share currency and start, recorded on Apr 1 and May 1, and the scaffolded `fx_rates` dataset is read with `as_of` Apr 15 and then without
- **THEN** with `as_of` it holds the Apr 1 row, and without it the May 1 row

#### Scenario: Transforms written first
- **WHEN** a mapping lists a transform and maps the line contract dataset onto its output
- **THEN** the scaffold reports the transform's dataset and every contract dataset, and the store conforms

#### Scenario: Unknown transform source
- **WHEN** a transform reads a dataset that is neither in the store nor an earlier transform
- **THEN** the scaffold fails naming the transform and the dataset, and the store is unchanged

#### Scenario: Unknown transform field
- **WHEN** a transform names a level its source dataset does not have
- **THEN** the scaffold fails naming the transform and the field, and the store is unchanged

#### Scenario: Transform name taken
- **WHEN** a transform is named `line_changes`, or two transforms share a name, or a transform is named like its source
- **THEN** the scaffold fails naming the transform, and the store is unchanged

#### Scenario: No key
- **WHEN** a transform names no key
- **THEN** the scaffold fails naming the transform

#### Scenario: Generated name taken
- **WHEN** an intervals → change log transform lists a level named `date`
- **THEN** the scaffold fails naming the transform and `date`

#### Scenario: Contract column missing from a transform
- **WHEN** a contract dataset's mapping names a column its transform's output does not have
- **THEN** the scaffold fails naming the contract dataset and the column, and the store is unchanged

#### Scenario: Query-backed dataset carries its field types
- **WHEN** datasets are scaffolded over intermediate datasets, with and without a transform
- **THEN** every written dataset's definition lists its fields with their types, and each contract field's type is the contract's

#### Scenario: Grouping fields carried from the mapped dataset
- **WHEN** the dataset a mapping names for `account_changes` declares the field `size` under `meta.metric_trees.account_periods.fields`, and the store is scaffolded twice
- **THEN** the scaffolded `account_changes` carries that `meta`, and facts written from the store record `size`

#### Scenario: Grouping fields in the mapping entry
- **WHEN** the fixture's mapping entry for `account_changes`, over a relation, carries the field `size` under `meta.metric_trees.account_periods.fields`
- **THEN** the scaffolded `account_changes` carries that `meta`

#### Scenario: Grouping fields declared twice
- **WHEN** a mapping entry carries `meta.metric_trees` and the dataset it names has one too
- **THEN** the scaffold fails naming the contract dataset, and the store is unchanged

### Requirement: Data check
A data check SHALL report, without raising, tied rows and what SLayer's own dataset validation finds, including
repeated starts of an as-of key.

#### Scenario: Repeated start reported
- **WHEN** a dated table's dataset does not dedupe and its source has two rows with one key and start
- **THEN** the data check reports the table, key and start

#### Scenario: Clean fixture
- **WHEN** the data check runs on the fixture store
- **THEN** it reports nothing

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

### Requirement: Mapping skill
The repository SHALL ship a skill that maps a source to the contract: it inspects the source's schema through
SLayer, asks which relations and columns hold account changes, line changes, each lookup table and, when the machine
names a currency, the exchange rates, asks about rows that move no value, how a line stop is recognised and corrected
rows, runs the scaffold, edits the datasets for what a name mapping cannot express, and runs the conformance check,
the data check and a ledger read. The skill SHALL say when each transform applies (a source of state intervals, a
source with several changes per day, a consumer wanting intervals, a source of period snapshots), what a transform
expects of its source (exclusive ends, no overlapping intervals of one key, a dataset and not a bare relation), and
show a mapping with a transform. It SHALL say that the exchange rates convert into one reporting currency, divided,
and that an account in the reporting currency needs a rate of 1. Every command the skill names SHALL exist.

#### Scenario: Skill commands exist
- **WHEN** the skill's text is scanned for `metric-trees` commands
- **THEN** each one is a subcommand the command line accepts

#### Scenario: Skill names every transform
- **WHEN** the skill's text is scanned for transform kinds
- **THEN** it names each kind the mapping accepts, and no other

### Requirement: Dataset reader
The rows of any dataset in a store SHALL be readable by its name, with no machine, contract or conformance check
involved. A read SHALL return one mapping per row of the dataset, keyed by field name, without removing repeated
rows. A read MAY name the fields to return; without them it SHALL return every field of the dataset. A read MAY
give an `as_of` date, passed to the dataset as for a ledger read; a dataset that does not use `as_of` SHALL return
all its rows. Decimals SHALL be returned as floats. An unknown dataset or field MUST be refused, naming it. A read
without fields of a dataset whose fields cannot be told from its definition MUST be refused, naming the dataset and
asking for the fields. The store opener and the query runner the reader uses SHALL be public alongside it.

#### Scenario: All fields
- **WHEN** the fixture's `fx_rates` dataset is read with no fields named
- **THEN** four rows come back, each with `currency`, `valid_from`, `rate` and `recorded_at`

#### Scenario: Chosen fields
- **WHEN** `fx_rates` is read for `currency` and `rate`
- **THEN** each row has exactly those two keys

#### Scenario: As of a date
- **WHEN** `fx_rates` is read with `as_of` Jun 1 2026
- **THEN** three rows come back, without the rate recorded on Jun 15

#### Scenario: Repeated rows kept
- **WHEN** `line_changes` is read for `account` only
- **THEN** there is one row per line change, not one per account

#### Scenario: Unknown dataset
- **WHEN** a dataset the store does not hold is read
- **THEN** the read fails naming it

#### Scenario: Unknown field
- **WHEN** `fx_rates` is read for a field it does not have
- **THEN** the read fails naming the dataset and the field

#### Scenario: Decimal column
- **WHEN** a dataset's field is stored as a decimal
- **THEN** its values come back as floats

#### Scenario: Fields that cannot be told
- **WHEN** a query-backed dataset whose last stage is a union is read with no fields named
- **THEN** the read fails naming the dataset and asking for fields; with fields named it returns rows

### Requirement: Required dependency
SLayer SHALL be a dependency of the package. The source reader SHALL import with the package's own dependencies, and
there SHALL be no `slayer` extra.

#### Scenario: Reader imports
- **WHEN** the package is installed with its dependencies and the source reader is imported
- **THEN** the import succeeds

### Requirement: Transition paths option
Reading steps SHALL take an option to accept transition paths, off by default, and the steps SHALL carry it to the
ledger. `metric-trees read` SHALL pass it with `--transition-paths`. With the option off, a read and its ledger SHALL
behave as without it. The option SHALL change nothing that is read, only which state pairs the ledger accepts.

#### Scenario: Snapshot store read with paths
- **WHEN** a store maps period snapshots through `snapshots_to_changes`, and an account's snapshots are `trial` on
  Jan 31 and `churned` on Feb 28, and the fixture machine is read with transition paths accepted
- **THEN** the ledger books nothing on Feb 28 for that account, and counts `conversion` and `cancel` in February

#### Scenario: Same store without the option
- **WHEN** the same store is read without the option
- **THEN** computing the ledger is refused, naming the account, Feb 28, `trial` and `churned`

#### Scenario: Command line
- **WHEN** `metric-trees read` is run on that store with and without `--transition-paths`
- **THEN** it succeeds with the flag and fails without it, naming the undeclared pair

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
