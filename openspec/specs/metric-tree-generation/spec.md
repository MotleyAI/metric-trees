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
A tree MAY be cut by one attribute of the machine or by one grouping field of the facts. A tree cut by an attribute
SHALL take the store and read that attribute's changes from it, as of the ledger's as-of date; an uncut tree SHALL
read nothing. A cut by an attribute without a store MUST be refused. A tree cut by a grouping field SHALL take the
facts, those of its split when it has one and else the facts given to it, and read the field on each account's
row per period: a period entry SHALL fall in the segment of its account's value in its period, and in `(none)`
where the account has no row. A cut by a grouping field MUST be refused without facts, with facts of another
ledger, and with facts other than its split's. A cut by a name that is neither an attribute of the machine nor a
grouping field of the facts MUST be refused, naming it. A period entry SHALL fall in the segment of its attribute value at period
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

#### Scenario: Cut by a grouping field
- **WHEN** the facts hold the field `size` and the movements tree is cut by `size` with those facts
- **THEN** each entry falls in the segment of its account's `size` at the start of its period, and the segments sum to the node in every period

#### Scenario: Cut by a grouping field with a split
- **WHEN** the drivers tree is cut by `size` with a split grouped by `size` and no facts are given
- **THEN** it reads `size` from the split's facts

#### Scenario: Cut by a grouping field without facts
- **WHEN** a tree is cut by `size` with neither a split nor facts
- **THEN** generation fails saying a cut by `size` needs the facts

#### Scenario: Unknown cut
- **WHEN** a tree is cut by `plan`, which is neither an attribute of the machine nor a grouping field of the facts
- **THEN** generation fails naming `plan`

### Requirement: Actuals series
The actuals SHALL cover every generated leaf and every segment seen, in every period of the data range, with 0 where nothing was booked. Parents SHALL be the sum of their children. Periods outside the data range SHALL have no actuals. In a tree generated with a split, a factor node SHALL have no actual in a period or segment where the factor is undefined or not given, and a node decomposed by a product SHALL equal that product of its operands, negated where the decomposition says so.

#### Scenario: Cause absent in a period
- **WHEN** no account changes seats in February
- **THEN** `seats` has an actual of 0 in February

#### Scenario: Children sum to parent
- **WHEN** the actuals of any generated tree are computed
- **THEN** every parent decomposed by a sum equals the sum of its children in every period

#### Scenario: Factors multiply to their item
- **WHEN** the actuals of a drivers tree generated with a split are computed
- **THEN** every node decomposed by a product equals the product of its operands in every period in which all of them have an actual

### Requirement: Factors under the drivers tree
A drivers tree MAY be generated with a split of the same ledger's facts. Each cause that is an item, or the two
items of a term, SHALL then be decomposed into the split's factors:

- a term's cause SHALL be the sum of its increase and its decrease;
- an item with a condition SHALL be the sum of its eligible and its not-eligible stratum;
- a stratum SHALL be the product of its factors in the chain's order, negated for an item with the sign −;
- the takers of a cohort-basis item SHALL be the sum over its cohorts of N_c × r_c, the cohort without entry
  named `(none)`;
- a choice then quantity SHALL be the sum over options of s_k × (b̄_k + the sum over terms of p̄_tk × q̄_tk);
- a choice by origin SHALL be the sum over origins of N_j × r_j × the sum over destinations of s_jk × ḡ_jk.

An item of the incidence-only shape SHALL stay a leaf: no product of its factors rebuilds its amount of 0.

Every factor and every intermediate SHALL be a node named by its item and its path, a factor node carrying the
factor's role. The actual of a factor node SHALL be the factor's value, with no actual where it is undefined; the
actual of a product or sum node SHALL be that product or sum of its operands, and the item's SHALL remain the
ledger's amount. A split of facts from another ledger, and a split of a grouped ledger's tree, MUST be refused.

With a cut, the split MUST be grouped by the cut's attribute or grouping field alone, and is refused otherwise. An item whose cells
add up to its ungrouped cell SHALL have its factors in every segment; any other item SHALL have its factors on the
whole node only.

#### Scenario: Churn
- **WHEN** the fixture's drivers tree is generated with its split
- **THEN** `cancel` is a negated product of its population, incidence, known value and selection nodes, whose actuals multiply to minus the node's actual

#### Scenario: Term
- **WHEN** the same tree is generated
- **THEN** `seats` is the sum of `seats.increase` and `seats.decrease`, each a product of its factors

#### Scenario: Choice
- **WHEN** the same tree is generated
- **THEN** `purchase` is the product of its count, lines per taker and a sum over the options taken, each option the product of its share and the sum of its base and its seat price times its seats

#### Scenario: Passed-through cause
- **WHEN** the same tree is generated
- **THEN** `discount` and `fx_changes` are leaves

#### Scenario: Undefined factor
- **WHEN** no account cancels in the evaluated period
- **THEN** the selection node of `cancel` has no actual in that period, and `cancel` has an actual of 0

#### Scenario: Tree without a split
- **WHEN** a drivers tree is generated without a split
- **THEN** every cause is a leaf, as before

#### Scenario: Cut with a matching split
- **WHEN** the tree is cut by `region` with a split grouped by `region`
- **THEN** each segment of `cancel` has its own factor actuals, which multiply to minus the segment's amount

#### Scenario: Cut with another split
- **WHEN** the tree is cut by `region` with an ungrouped split
- **THEN** generation fails saying the split must be grouped by `region`

#### Scenario: Cut where cells do not add up
- **WHEN** the tree is cut by `product` with a split grouped by `product`
- **THEN** `seats.increase` has factors in every segment, and `line_added` has them on the whole node only

#### Scenario: Cohort without entry
- **WHEN** an account that never entered `trial` converts by `late_conversion`, anchored on `trial`, and the drivers tree is generated with the split
- **THEN** the takers of `late_conversion` have a `(none)` cohort node with its population and incidence, and the cause's factors rebuild its amount
