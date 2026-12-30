# baselines Specification

## Purpose
Gives every leaf of a metric tree a reference value through pluggable, scenario-keyed providers, and rolls the leaves up so that contributions add up through the tree.

## Requirements

### Requirement: Pluggable providers
A baseline provider SHALL declare its scenario and return a leaf's (and segment's) reference value for a period from the actuals. `PreviousPeriod` (PP, one grain step back) and `PreviousYear` (PY, the same period a year earlier) SHALL be provided. A reference period inside the data range SHALL yield a number, 0 when nothing was booked there. None SHALL mean only that the reference period lies outside the data range.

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

### Requirement: Leaf scenarios
A leaf's scenario SHALL be the run's override when given (one scenario for all leaves, or a map per leaf), else the leaf's effective baseline (its own setting, else its role's default). A leaf whose scenario has no registered provider SHALL have no baseline or contribution, flagged with the missing scenario.

#### Scenario: No provider
- **WHEN** an endogenous leaf (default MD) is evaluated with only PP and PY registered and no override
- **THEN** its baseline and contribution are None, flagged "no provider: MD"

#### Scenario: Override
- **WHEN** the same tree is evaluated with override PP
- **THEN** every leaf has a PP baseline

### Requirement: Roll-up from the leaves
A parent's baseline SHALL be the sum of its children's baselines, and every node's contribution SHALL be actual minus baseline, so children's contributions sum to their parent's. A parent with any child lacking a baseline SHALL have none, flagged with the number of leaves lacking one. A partitioned leaf's scenario SHALL apply to each of its segments.

#### Scenario: Mixed leaves add up
- **WHEN** one leaf uses PP and its sibling PY
- **THEN** the parent's baseline is their sum and its contribution is the sum of theirs

#### Scenario: Missing leaf propagates
- **WHEN** one of three children has no baseline
- **THEN** the parent has none, flagged "1 leaf without baseline"

### Requirement: Baselines only on leaves
An explicit baseline on a node that has decomposition children MUST be refused, naming the node. Only sum decompositions SHALL be evaluated; any other operator MUST be refused as unsupported.

#### Scenario: Baseline on a parent
- **WHEN** a tree sets `baseline: PY` on `net_change`
- **THEN** evaluation fails naming `net_change`

#### Scenario: Product decomposition
- **WHEN** a tree to be evaluated contains a product decomposition
- **THEN** evaluation fails, saying only sum decompositions are supported
