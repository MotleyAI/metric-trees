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
