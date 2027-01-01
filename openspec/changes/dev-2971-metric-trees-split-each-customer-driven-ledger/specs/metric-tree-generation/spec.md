## ADDED Requirements

### Requirement: Factors under the drivers tree
A drivers tree MAY be generated with a split of the same ledger's facts. Each cause that is an item, or the two
items of a term, SHALL then be decomposed into the split's factors:

- a term's cause SHALL be the sum of its increase and its decrease;
- an item with a condition SHALL be the sum of its eligible and its not-eligible stratum;
- a stratum SHALL be the product of its factors in the chain's order, negated for an item with the sign −;
- the takers of a cohort-basis item SHALL be the sum over entry periods of N_c × r_c;
- a choice then quantity SHALL be the sum over options of s_k × (b̄_k + the sum over terms of p̄_tk × q̄_tk);
- a choice by origin SHALL be the sum over origins of N_j × r_j × the sum over destinations of s_jk × ḡ_jk.

An item of the incidence-only shape SHALL stay a leaf: no product of its factors rebuilds its amount of 0.

Every factor and every intermediate SHALL be a node named by its item and its path, a factor node carrying the
factor's role. The actual of a factor node SHALL be the factor's value, with no actual where it is undefined; the
actual of a product or sum node SHALL be that product or sum of its operands, and the item's SHALL remain the
ledger's amount. A split of facts from another ledger, and a split of a grouped ledger's tree, MUST be refused.

With a cut, the split MUST be grouped by the cut's attribute alone, and is refused otherwise. An item whose cells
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

## MODIFIED Requirements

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
