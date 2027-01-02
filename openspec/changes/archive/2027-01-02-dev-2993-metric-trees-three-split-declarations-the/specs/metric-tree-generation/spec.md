## MODIFIED Requirements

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
