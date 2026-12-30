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

A mapping MAY also list transforms (see `source-transforms`). The scaffold SHALL write them in list order before the
contract datasets and report every dataset it wrote, and a contract dataset's mapping MAY name a transform's output
as its dataset. Before writing anything the scaffold MUST refuse, naming the transform and what is wrong, a mapping
in which:
- two transforms share a name, or a transform is named like a contract dataset or like its own source;
- a transform's source is neither a dataset in the store nor a transform listed before it;
- a transform names a field its source does not have, names no key, or names a field twice;
- a key, level or carried field has the name of a field the transform generates;
- a contract dataset's mapping names a column a transform's output does not have.

A refused mapping SHALL leave the store unchanged.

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
data check). `scaffold` SHALL write the mapping's transforms with its contract datasets and print the name of each
dataset it wrote. `check` SHALL exit non-zero and print what is wrong when the store does not conform.

#### Scenario: Scaffold then check
- **WHEN** `scaffold` is run for the fixture into an empty store and `check` is run on it
- **THEN** both exit zero

#### Scenario: Non-conforming store
- **WHEN** `check` is run on a store lacking a contract dataset
- **THEN** it exits non-zero and names the dataset

#### Scenario: Scaffold with transforms
- **WHEN** `scaffold` is run with a mapping that lists a transform feeding the line contract dataset, and `check` is run on the store
- **THEN** both exit zero and `scaffold` prints the transform's dataset name

### Requirement: Mapping skill
The repository SHALL ship a skill that maps a source to the contract: it inspects the source's schema through
SLayer, asks which relations and columns hold account changes, line changes and each lookup table, asks about rows
that move no value, how a line stop is recognised and corrected rows, runs the scaffold, edits the datasets for what
a name mapping cannot express, and runs the conformance check, the data check and a ledger read. The skill SHALL say
when each transform applies (a source of state intervals, a source with several changes per day, a consumer wanting
intervals), what a transform expects of its source (exclusive ends, no overlapping intervals of one key, a dataset
and not a bare relation), and show a mapping with a transform. Every command the skill names SHALL exist.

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
- **WHEN** the fixture's `fx` dataset is read with no fields named
- **THEN** four rows come back, each with `currency`, `valid_from`, `valid_to`, `rate` and `recorded_at`

#### Scenario: Chosen fields
- **WHEN** `fx` is read for `currency` and `rate`
- **THEN** each row has exactly those two keys

#### Scenario: As of a date
- **WHEN** `fx` is read with `as_of` Jun 1 2026
- **THEN** three rows come back, without the rate recorded on Jun 15

#### Scenario: Repeated rows kept
- **WHEN** `line_changes` is read for `account` only
- **THEN** there is one row per line change, not one per account

#### Scenario: Unknown dataset
- **WHEN** a dataset the store does not hold is read
- **THEN** the read fails naming it

#### Scenario: Unknown field
- **WHEN** `fx` is read for a field it does not have
- **THEN** the read fails naming the dataset and the field

#### Scenario: Decimal column
- **WHEN** a dataset's field is stored as a decimal
- **THEN** its values come back as floats

#### Scenario: Fields that cannot be told
- **WHEN** a query-backed dataset whose last stage is a union is read with no fields named
- **THEN** the read fails naming the dataset and asking for fields; with fields named it returns rows
