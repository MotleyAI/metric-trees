# metric-tree-generation Specification

## Purpose
Generates metric trees as grouping orders over the ledger (movements, and drivers by role and cause), with optional per-attribute cuts and an actuals series per node, segment and period.

## Requirements

### Requirement: Movement rules
Movements SHALL be labelled by one of three rules, with `account_net` the default:
- `event`: each entry's own movement;
- `term`: per account × period × cause, the declared movement for transition causes, and the sign of the sum for in-state causes;
- `account_net`: per account × period, by the account's state at period start and end. Unvalued to valued is reactivation if the account was valued in any earlier period, else new. Valued to unvalued is churn. Valued at both ends is expansion or contraction by the sign of the net change, and nothing when it is zero.

Under every rule, the movements MUST sum to closing minus opening.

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

### Requirement: Movements tree
The movements tree SHALL have a root `net_change` that is the sum of `new`, `expansion`, `contraction`, `churn` and `reactivation`, under a chosen movement rule.

#### Scenario: Shape
- **WHEN** a movements tree is generated
- **THEN** it is a valid metric tree with `net_change` decomposed by sum into the five movements

### Requirement: Drivers tree
The drivers tree SHALL have a root `net_change` that is the sum of one node per role. Each role node SHALL be the sum of the causes with that role: transitions, line changes, non-lookup terms, key attributes, dated tables, and `residual` (role unspecified). The causes SHALL be the leaves, each carrying its cause's role. Roles with no causes SHALL be left out. A role with one cause SHALL keep its role node.

#### Scenario: Shape
- **WHEN** a drivers tree is generated for the fixture machine
- **THEN** `seats` sits under `endogenous`, `price_version` under `controlled`, the FX table under `exogenous`, and `residual` under `unspecified`

#### Scenario: One-cause role
- **WHEN** a drivers tree is generated for the fixture machine, whose only exogenous cause is the FX table
- **THEN** `exogenous` is a sum with the single operand `fx`

### Requirement: Per-attribute cut
A tree MAY be cut by one attribute. A period entry SHALL fall in the segment of its attribute value at period start; an account or line first appearing during the period, including one that starts and stops within it, SHALL use its first value in the period. A null value SHALL fall in the segment `(none)`. Segment totals MUST equal the uncut node.

#### Scenario: Tier changes mid-period
- **WHEN** a line is `basic` at period start, moves to `pro` mid-period, and has entries both before and after the move
- **THEN** all of the period's entries for that line fall in `basic`

#### Scenario: Null attribute
- **WHEN** an account's region is null
- **THEN** its entries fall in `(none)`

#### Scenario: Segments sum
- **WHEN** any node is cut
- **THEN** its segments sum to the node in every period

### Requirement: Actuals series
The actuals SHALL cover every generated leaf and every segment seen, in every period of the data range, with 0 where nothing was booked. Parents SHALL be the sum of their children. Periods outside the data range SHALL have no actuals.

#### Scenario: Cause absent in a period
- **WHEN** no account changes seats in February
- **THEN** `seats` has an actual of 0 in February

#### Scenario: Children sum to parent
- **WHEN** the actuals of any generated tree are computed
- **THEN** every parent equals the sum of its children in every period
