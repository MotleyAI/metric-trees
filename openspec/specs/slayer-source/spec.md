# slayer-source Specification

## Purpose
Reads a source database through a SLayer store in embedded local mode, so that the mapping from a source schema lives
in SLayer datasets and everything the ledger needs from the source is a SLayer query.

## Requirements

### Requirement: Optional extra
Reading a source SHALL need the `slayer` extra. The package SHALL import, and the ledger, trees, evaluation and
display SHALL work on already-read steps, with pydantic alone. Importing the source reader without the extra MUST
fail with an error naming `metric-trees[slayer]`.

#### Scenario: Base install
- **WHEN** SLayer is not installed and `metric_trees` is imported
- **THEN** the import succeeds

#### Scenario: Reader without the extra
- **WHEN** SLayer is not installed and the source reader is imported
- **THEN** an ImportError names `metric-trees[slayer]`

### Requirement: Contract datasets
A store SHALL expose one dataset for account changes, one for line changes and one per lookup table the machine
declares, with fields named after the change log's fixed fields and the machine's terms, attributes, keys and
columns. Default dataset names SHALL be `account_changes`, `line_changes` and each table's own name; each SHALL be
overridable per read. A dataset that exposes `recorded_at` SHALL filter on the read's `as_of` before anything is
derived from its rows. A dated table's dataset SHALL also expose each row's end, the next visible start for the same
keys, and declare its keys, start and end as an as-of key. How a dataset obtains its fields from the source is the
mapper's concern.

#### Scenario: Fixture store
- **WHEN** the SaaS fixture is loaded into DuckDB and read through its checked-in store
- **THEN** the ledger equals the ledger of the same rows given to the rows input, and the example prints its golden output

#### Scenario: Renamed datasets
- **WHEN** a store names its datasets `acc`, `lin`, `p` and `x`, and a read is given those names
- **THEN** the steps equal those of the default names

#### Scenario: End derived after the as-of filter
- **WHEN** the USD rate has rows from Mar 1 and from May 1, the latter recorded on Jun 15, and the store is read with `as_of` Jun 1
- **THEN** the Mar 1 rate is in effect on May 10

### Requirement: Store conformance
Every read MUST first check the store against the machine and refuse, naming the dataset and what is missing, when:
- a contract dataset or a required field is absent;
- a dated table's dataset declares no as-of key over its keys and start;
- a dataset exposes `recorded_at` without filtering on `as_of`.

The check SHALL also be runnable on its own, without reading any rows.

#### Scenario: Missing field
- **WHEN** the line changes dataset lacks the `discount` field of a machine that declares the term `discount`
- **THEN** the read fails naming the dataset and `discount`

#### Scenario: Dated table without an as-of key
- **WHEN** the `fx` dataset has no range key
- **THEN** the read fails naming `fx` and the missing as-of key

#### Scenario: recorded_at without as_of
- **WHEN** a dataset exposes `recorded_at` and its source has no `as_of` condition
- **THEN** the read fails naming the dataset

#### Scenario: Missing dataset
- **WHEN** the store has no dataset for a table the machine declares
- **THEN** the read fails naming the table

### Requirement: Steps and lookups resolved in the source
A read SHALL return, for every line and every step that touches it, the account's and line's levels after the step
and the columns of every lookup table for those levels: by key for an undated table, as of the step's date for a
dated one. Each account, line, date and seq SHALL appear once. A dated-table change SHALL appear as the first step of
its day for exactly the lines that hold the changed row's keys while it starts. A present line whose lookup finds no
row MUST be refused, naming the account, line, date, table and keys; a null key finds no row. A read whose joins
return a repeated step MUST be refused. Returned values SHALL be dates, integers, floats, strings and nulls.

#### Scenario: Levels and lookups on every step
- **WHEN** the fixture is read
- **THEN** every step of every line carries the state, terms, attributes, base fee, seat price and FX rate in effect after it

#### Scenario: Dated-table step only for matching lines
- **WHEN** the USD rate changes on Mar 1 and May 1
- **THEN** the USD account's line has a first-of-day step on each date, and no EUR line has a step from them

#### Scenario: Unresolved lookup
- **WHEN** a present line has `price_version` v9 and the price table has no such row
- **THEN** the read fails naming the account, line, date, `price` and the keys

#### Scenario: Null lookup key
- **WHEN** a present line's account has a null `currency`, a key of `fx`
- **THEN** the read fails as an unresolved lookup

#### Scenario: Decimal column
- **WHEN** a term is stored as a decimal
- **THEN** the step carries it as a float

### Requirement: Mixed combinations from the source
For every step in which a lookup table's keys change, a read SHALL return that table's row for every mix of the
before and after values of the changed keys, as of the step's date for a dated table. Each expected combination
SHALL appear exactly once.

#### Scenario: Two changed keys
- **WHEN** a step changes `tier` and `price_version`
- **THEN** the read returns four price rows for the step: (basic, v1), (pro, v1), (basic, v2), (pro, v2)

#### Scenario: One changed key
- **WHEN** a step changes only `tier`
- **THEN** the read returns the before and the after price rows

### Requirement: Period-start states from the source
A read SHALL return each account's state at each period start of the machine's grain, taken as the state at the end
of the day before. The ledger's stocks and its opening and closing states SHALL come from them.

#### Scenario: Stock at period start
- **WHEN** an account turns active on Jan 20 and is suspended on May 5
- **THEN** it counts as active in the stocks of February to May and as suspended in June's

#### Scenario: Change on the first day
- **WHEN** an account's state changes on Feb 1
- **THEN** its state at the start of February is the one before the change

### Requirement: Ties refused
Every read MUST refuse, naming the rows, visible lookup rows that share table, keys and start, and visible change
rows that share their key.

#### Scenario: Tied dated rows
- **WHEN** two visible FX rows share currency, start and `recorded_at`
- **THEN** the read fails naming them

#### Scenario: Tied undated rows
- **WHEN** two visible price rows share product, tier and price version, with the same `recorded_at`
- **THEN** the read fails naming them

### Requirement: Scaffold
Given a machine and a mapping (a datasource name and, per contract dataset, a source relation or a dataset already in
the store, and the source column of each contract field), the scaffold SHALL write datasets that conform. Where the
mapping names a `recorded_at` column, the dataset SHALL filter on `as_of` and a lookup dataset SHALL keep the latest
`recorded_at` per key and start. The checked-in fixture store SHALL equal what the scaffold writes from the fixture's
mapping. For a dataset source the scaffold SHALL write a query-backed contract dataset over it, mapping contract
fields to that dataset's fields, and generate the `as_of` condition, the latest-`recorded_at` dedupe, the derived end
and the as-of key exactly as for a relation, with the `as_of` filter applied before the end is derived.

#### Scenario: Scaffolded store reads
- **WHEN** datasets are scaffolded over the fixture's tables under other column names, with a mapping naming them
- **THEN** the store conforms and its ledger equals the fixture's

#### Scenario: Fixture store is scaffold output
- **WHEN** the scaffold is run with the fixture's machine and mapping
- **THEN** the datasets it writes equal the checked-in ones

#### Scenario: Source without recorded_at
- **WHEN** a mapping names no `recorded_at` column
- **THEN** the datasets have no `as_of` condition, conform, and a read with `as_of` returns every row

#### Scenario: Scaffold over a dataset
- **WHEN** the fixture's tables are exposed through intermediate datasets that rename columns and drop some rows, and the mapping names those datasets
- **THEN** the store conforms and its ledger equals the fixture's, and the "End derived after the as-of filter" scenario holds on that store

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
A `metric-trees` command SHALL offer `scaffold` (machine, mapping, store) and `check` (machine, store, optionally the
data check). `check` SHALL exit non-zero and print what is wrong when the store does not conform.

#### Scenario: Scaffold then check
- **WHEN** `scaffold` is run for the fixture into an empty store and `check` is run on it
- **THEN** both exit zero

#### Scenario: Non-conforming store
- **WHEN** `check` is run on a store lacking a contract dataset
- **THEN** it exits non-zero and names the dataset

### Requirement: Mapping skill
The repository SHALL ship a skill that maps a source to the contract: it inspects the source's schema through
SLayer, asks which relations and columns hold account changes, line changes and each lookup table, asks about rows
that move no value, how a line stop is recognised and corrected rows, runs the scaffold, edits the datasets for what
a name mapping cannot express, and runs the conformance check, the data check and a ledger read. Every command the
skill names SHALL exist.

#### Scenario: Skill commands exist
- **WHEN** the skill's text is scanned for `metric-trees` commands
- **THEN** each one is a subcommand the command line accepts
