# baselines Specification

## Purpose
Gives every leaf of a metric tree a reference value through pluggable, scenario-keyed providers, and rolls the leaves up so that contributions add up through the tree.

## Requirements

### Requirement: Pluggable providers
A baseline provider SHALL declare its scenario and return a leaf's (and segment's) reference value for a period from the actuals. `PreviousPeriod` (PP, one grain step back) and `PreviousYear` (PY, the same period a year earlier) SHALL be provided. A reference period inside the data range SHALL yield a number, 0 when nothing was booked there, except for a factor node that is undefined in the reference period, which SHALL yield None. None SHALL mean only that the reference period lies outside the data range or that the factor is undefined there.

#### Scenario: Previous period
- **WHEN** `churn` was −300 in April, and May is evaluated with PP
- **THEN** May's `churn` baseline is −300

#### Scenario: Previous year at quarterly grain
- **WHEN** the grain is quarter and 2026-Q2 is evaluated with PY
- **THEN** the baseline is the 2025-Q2 value

#### Scenario: Before the data
- **WHEN** the first period of the data is evaluated with PP
- **THEN** the baseline is None, flagged "no data"

#### Scenario: Custom provider
- **WHEN** a caller registers its own provider for scenario PL
- **THEN** leaves resolved to PL use it

#### Scenario: Reference period with an undefined factor
- **WHEN** a selection node had no actual in April and May is evaluated with PP
- **THEN** its baseline is None, flagged "no data"

### Requirement: Leaf scenarios
A leaf's scenario SHALL be the run's override when given (one scenario for all leaves, or a map per leaf), else the leaf's effective baseline (its own setting, else its role's default). A leaf whose scenario has no registered provider SHALL have no baseline or contribution, flagged with the missing scenario.

#### Scenario: No provider
- **WHEN** an endogenous leaf (default MD) is evaluated with only PP and PY registered and no override
- **THEN** its baseline and contribution are None, flagged "no provider: MD"

#### Scenario: Override
- **WHEN** the same tree is evaluated with override PP
- **THEN** every leaf has a PP baseline

### Requirement: Roll-up from the leaves
A parent's baseline SHALL be the sum of its children's baselines, and every node's contribution SHALL be actual minus baseline, so children's contributions sum to their parent's. A parent with any child lacking a baseline SHALL have none, flagged with the number of leaves lacking one. A partitioned leaf's scenario SHALL apply to each of its segments. For this roll-up, a node whose decomposition is not a sum SHALL count as a leaf, with a baseline from its own scenario's provider. The nodes below such a node SHALL each get their actual and a baseline from their own scenario's provider, and no contribution; they SHALL NOT enter any parent's baseline or its count of leaves lacking one.

#### Scenario: Mixed leaves add up
- **WHEN** one leaf uses PP and its sibling PY
- **THEN** the parent's baseline is their sum and its contribution is the sum of theirs

#### Scenario: Missing leaf propagates
- **WHEN** one of three children has no baseline
- **THEN** the parent has none, flagged "1 leaf without baseline"

#### Scenario: Product node as a leaf
- **WHEN** `cancel` is a product of factor nodes and the tree is evaluated with override PP
- **THEN** `cancel` has the previous period's amount as its baseline and a contribution, which enters `endogenous` like any leaf's

#### Scenario: Factor nodes
- **WHEN** the same tree is evaluated
- **THEN** the incidence node of `cancel` has its rate as actual, the previous period's rate as baseline and no contribution

#### Scenario: Factor without a provider
- **WHEN** the same tree is evaluated with no override and only PP and PY registered
- **THEN** the incidence node, endogenous by role, has no baseline, flagged "no provider: MD", and the flag does not reach `net_change`'s count

#### Scenario: Undefined factor
- **WHEN** a factor node has no actual in the evaluated period
- **THEN** it has no actual and no contribution, and its baseline is whatever its provider returns

### Requirement: Baselines only on leaves
An explicit baseline on a node that has a sum decomposition MUST be refused, naming the node. A tree with a decomposition of any operator SHALL be evaluated.

#### Scenario: Baseline on a parent
- **WHEN** a tree sets `baseline: PY` on `net_change`
- **THEN** evaluation fails naming `net_change`

#### Scenario: Product decomposition
- **WHEN** a tree to be evaluated contains a product decomposition
- **THEN** it is evaluated, the product node being a leaf of the roll-up
