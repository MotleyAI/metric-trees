# metric-tree-generation Specification

## Purpose
Generates metric trees as grouping orders over the ledger (movements, and drivers by role and cause), with optional per-attribute cuts and an actuals series per node, segment and period.

## Requirements

### Requirement: Movement rules
Movements SHALL be labelled by one of three rules, with `account_net` the default:
- `event`: each entry's own movement;
- `term`: per account × period × cause, the cause's declared movement where it has one, and the sign of the sum otherwise. Transitions carry the movement they declare; a group carries one only as the cause-grouping capability defines; in-state causes carry none;
- `account_net`: per account × period, by the account's state at period start and end. Unvalued to valued is reactivation if the account was valued in any earlier period, else new. Valued to unvalued is churn. Valued at both ends is expansion or contraction by the sign of the net change, and nothing when it is zero.

Under every rule, the movements MUST sum to closing minus opening, for a grouped ledger as for any other.

#### Scenario: First-month expansion is new under account_net
- **WHEN** an account converts in March at 100 and adds seats worth 20 later in March
- **THEN** `account_net` gives new +120; `event` gives new +100 and expansion +20

#### Scenario: Suspension inside a month
- **WHEN** an active account is suspended and unsuspended within April, at the same value
- **THEN** `account_net` books no movement for April; `event` books churn and reactivation that cancel

#### Scenario: Return after a month at zero
- **WHEN** an account is suspended through May and unsuspended in June
- **THEN** `account_net` labels June as reactivation

#### Scenario: Gross per term
- **WHEN** seats add +20 and the rate's cause gives −30 in one month for one account
- **THEN** `term` gives expansion +20 and contraction −30; `account_net` gives contraction −10

#### Scenario: Migration under event
- **WHEN** a migration has legs −30, −40 and +60
- **THEN** under `event` all three legs are labelled contraction

#### Scenario: Rules sum to the change
- **WHEN** the movements are computed for the fixture under each rule
- **THEN** in every period the five movements sum to Σ closing − Σ opening

#### Scenario: Group of churn transitions under term
- **WHEN** the fixture's ledger is grouped with `lost` = `cancel` and `suspend`
- **THEN** `term` labels every `lost` sum as churn

#### Scenario: Mixed group under term
- **WHEN** a group has `cancel` and `win_back`, and an account's sum for it in one period is −28
- **THEN** `term` labels it contraction

#### Scenario: Mixed group under event
- **WHEN** the same grouped ledger is labelled by `event`
- **THEN** the cancellation is churn and the win-back is reactivation

#### Scenario: Rules sum to the change when grouped
- **WHEN** the movements are computed for the fixture grouped by the example's grouping, under each rule
- **THEN** in every period the five movements sum to Σ closing − Σ opening

### Requirement: Movements tree
The movements tree SHALL have a root `net_change` that is the sum of `new`, `expansion`, `contraction`, `churn` and `reactivation`, under a chosen movement rule.

#### Scenario: Shape
- **WHEN** a movements tree is generated
- **THEN** it is a valid metric tree with `net_change` decomposed by sum into the five movements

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

### Requirement: Actuals series
The actuals SHALL cover every generated leaf and every segment seen, in every period of the data range, with 0 where nothing was booked. Parents SHALL be the sum of their children. Periods outside the data range SHALL have no actuals.

#### Scenario: Cause absent in a period
- **WHEN** no account changes seats in February
- **THEN** `seats` has an actual of 0 in February

#### Scenario: Children sum to parent
- **WHEN** the actuals of any generated tree are computed
- **THEN** every parent equals the sum of its children in every period
