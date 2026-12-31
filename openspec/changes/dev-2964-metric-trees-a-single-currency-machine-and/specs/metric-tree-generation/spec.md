## MODIFIED Requirements

### Requirement: Drivers tree
The drivers tree SHALL have a root `net_change` that is the sum of one node per role. Each role node SHALL be the sum of the ledger's causes with that role: for a computed ledger, transitions, line changes, non-lookup terms, key attributes, dated tables, and `residual` (role unspecified); for a translated ledger, those and `fx_changes` (role exogenous); for a grouped ledger, its groups and the causes left ungrouped. The causes SHALL be the leaves, each carrying its cause's role. Roles with no causes SHALL be left out. A role with one cause SHALL keep its role node.

#### Scenario: Shape
- **WHEN** a drivers tree is generated for the fixture's translated ledger
- **THEN** `seats` sits under `endogenous`, `price_version` under `controlled`, `fx_changes` under `exogenous`, and `residual` under `unspecified`

#### Scenario: One-cause role
- **WHEN** a drivers tree is generated for the fixture's translated ledger, whose only exogenous cause is `fx_changes`
- **THEN** `exogenous` is a sum with the single operand `fx_changes`

#### Scenario: No exogenous cause in a local ledger
- **WHEN** a drivers tree is generated for the fixture's untranslated ledger
- **THEN** it has no `exogenous` node

#### Scenario: Group with a declared role
- **WHEN** a drivers tree is generated from the fixture's ledger grouped with `contract` = `seats` and `discount`, declared controlled
- **THEN** `contract` is a leaf under `controlled`, and neither `seats` nor `discount` is a node

### Requirement: Per-attribute cut
A tree MAY be cut by one attribute. A cut tree SHALL take the store and read that attribute's changes from it, as of
the ledger's as-of date; an uncut tree SHALL read nothing. A cut without a store MUST be refused, and so MUST a cut by
an attribute the machine does not declare. A period entry SHALL fall in the segment of its attribute value at period
start; an account or line first appearing during the period, including one that starts and stops within it, SHALL
use its first value in the period. A null value SHALL fall in the segment `(none)`. Segment totals MUST equal the
uncut node.

#### Scenario: Tier changes mid-period
- **WHEN** a line is `basic` at period start, moves to `pro` mid-period, and has entries both before and after the move
- **THEN** all of the period's entries for that line fall in `basic`

#### Scenario: Null attribute
- **WHEN** an account's region is null
- **THEN** its entries fall in `(none)`

#### Scenario: Segments sum
- **WHEN** any node is cut
- **THEN** its segments sum to the node in every period

#### Scenario: Cut of a translated ledger
- **WHEN** the fixture's translated ledger is cut by `region`
- **THEN** the USD account's `fx_changes` falls in `americas`

#### Scenario: Cut without a store
- **WHEN** a tree is cut by `region` and no store is given
- **THEN** generation fails saying a cut needs the store

#### Scenario: Cut as of the ledger's date
- **WHEN** a line's `tier` change recorded after the ledger's as-of date would move it to another segment
- **THEN** the cut places it by its tier visible at the as-of date
