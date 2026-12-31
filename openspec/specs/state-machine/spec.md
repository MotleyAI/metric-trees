# state-machine Specification

## Purpose
Declares the per-account lifecycle, its lines and the per-line value formula from which the ledger and the metric trees are generated, and rejects inconsistent declarations at construction.

## Requirements

### Requirement: Initial state
A machine MUST declare an `initial` state that exists and is not valued. Before its first change, every account SHALL be in the initial state.

#### Scenario: Valid initial state
- **WHEN** a machine declares `initial: lead` and `lead` is an unvalued state
- **THEN** the machine is accepted

#### Scenario: Missing, unknown or valued initial state
- **WHEN** a machine omits `initial`, names an undeclared state, or names a valued state
- **THEN** construction fails with an error naming the problem

### Requirement: Value expression
The per-line value SHALL be the machine's `value` expression over its value terms. Only `+`, `-`, `*`, `/`, unary minus, numeric constants, declared term names and `coalesce(a, b)` (the first non-null argument) are allowed. When `value` is omitted, the value SHALL be the product of all value terms.

#### Scenario: Expression evaluates
- **WHEN** a machine has `value: "(coalesce(custom_seat, seat_price) * seats) * (1 - discount) / rate"` and a line has `custom_seat` null, `seat_price` 10, `seats` 4, `discount` 0.5 and `rate` 2
- **THEN** the line's value is 10

#### Scenario: Default product
- **WHEN** a machine declares the terms `seats`, `list_price` and `fx` and no `value`
- **THEN** a line's value is seats × list_price × fx

#### Scenario: Disallowed syntax
- **WHEN** the expression contains anything outside the allowed set (e.g. `seats ** 2`, `max(a, b)`, `a.b`, `a if b else c`, a comparison, or a string literal)
- **THEN** construction fails with an error naming the offending construct

#### Scenario: Unknown or unused term
- **WHEN** the expression names an undeclared term, or a declared value term does not appear in the expression
- **THEN** construction fails with an error naming the term

#### Scenario: Non-finite value
- **WHEN** evaluating the expression for a line yields a non-finite number (e.g. division by a zero rate)
- **THEN** an error names the account, line and date

### Requirement: Lines
A machine MAY declare `lines`, with an `added` and a `stopped` line change and an optional `migration` line change, each with a name and a role (default endogenous). An account's value SHALL be the sum of its present lines' values while the account is in a valued state, and 0 otherwise. A machine without `lines` SHALL give each account exactly one implicit line.

#### Scenario: Account value sums its lines
- **WHEN** an account in a valued state has two present lines with values 30 and 70
- **THEN** the account's value is 100

#### Scenario: Unvalued state zeroes all lines
- **WHEN** the same account is in an unvalued state
- **THEN** the account's value is 0

#### Scenario: No lines block
- **WHEN** a machine has no `lines` block
- **THEN** each account has one implicit line, and line changes cannot occur

### Requirement: Attributes
Attributes SHALL have a name, a role (default unspecified) and a level (`account` or `line`; the default is `line` when `lines` is declared, else `account`). A plain string SHALL be accepted as an attribute with that name.

#### Scenario: Plain string attribute
- **WHEN** a machine declares `attributes: [payment_period]`
- **THEN** it has an attribute `payment_period` with role unspecified

### Requirement: Lookup tables and lookup terms
A machine MAY declare lookup tables, each with a name, key attributes, value columns, whether it is dated, and a role. A value term MAY take its value from a table column at the line's key attribute values, as of the step's date when the table is dated. Tables, keys and columns referenced MUST be declared.

#### Scenario: Lookup resolves
- **WHEN** the term `seat_price` looks up `price` by `[product, tier]` and a line has product `core` and tier `pro`
- **THEN** the term's value is the `seat_price` column of the `price` row for (`core`, `pro`)

#### Scenario: Undeclared table, key or column
- **WHEN** a lookup names an undeclared table, a key that is not a declared attribute, or a column the table lacks
- **THEN** construction fails with an error naming it

### Requirement: Rate basis
Each transition SHALL have a rate basis, `period_stock` (default) or `entry_cohort`.

#### Scenario: Default basis
- **WHEN** a transition declares no rate basis
- **THEN** its rate basis is `period_stock`

### Requirement: Grain
The grain SHALL be `month` (default), `quarter` or `year`. Any other value MUST be refused.

#### Scenario: Unsupported grain
- **WHEN** a machine declares `grain: week`
- **THEN** construction fails

### Requirement: One cause namespace
Transition names, line-change names, term names, key-attribute names, table names and the reserved names `residual`
and `fx_changes` MUST be distinct from each other. They MUST also differ from the generated node names `net_change`,
the role names and the movement names. No table SHALL be named `fx_rates`.

#### Scenario: Clashing cause names
- **WHEN** a term and a transition share a name, or a cause is named `residual`, `fx_changes`, `net_change`, `endogenous` or `churn`
- **THEN** construction fails with an error naming the clash

#### Scenario: Table named like the rates dataset
- **WHEN** a machine declares a lookup table named `fx_rates`
- **THEN** construction fails naming `fx_rates`

### Requirement: Currency attribute
A machine MAY name a `currency`: one of its account-level attributes, whose value on each account's changes is that
account's currency code. Every line of an account SHALL be in the account's currency, and the value formula, booked
values, attribution and residual SHALL be in it. The machine SHALL declare nothing else about currencies or rates.
Naming an undeclared attribute or a line-level one MUST be refused.

#### Scenario: Currency named
- **WHEN** a machine declares the account attribute `currency` and names it as its currency
- **THEN** the machine is accepted and its currency attribute is `currency`

#### Scenario: Undeclared or line-level attribute
- **WHEN** a machine names as its currency an attribute it does not declare, or a line-level attribute
- **THEN** construction fails naming the attribute

#### Scenario: No currency
- **WHEN** a machine names no currency
- **THEN** it is accepted, and its ledger cannot be translated

### Requirement: One transition per state pair
A machine MUST NOT declare two transitions with the same source and target. Construction SHALL fail, naming the pair
and both transitions.

#### Scenario: Two transitions on one pair
- **WHEN** a machine declares `cancel` and `non_payment`, both from `active` to `churned`
- **THEN** construction fails naming `active`, `churned`, `cancel` and `non_payment`

### Requirement: Transition paths
The path of a state pair (source, target), source ≠ target, SHALL be the shortest sequence of declared transitions
leading from the source to the target, each transition's target the next one's source. A declared transition SHALL be
the path of its pair, of length 1. A pair SHALL have no path when the target cannot be reached from the source, and
SHALL be tied when more than one sequence has the shortest length. The path SHALL depend on the machine alone.

#### Scenario: Declared pair
- **WHEN** the fixture's pair (`lead`, `active`) is resolved
- **THEN** its path is `purchase`, though `trial_start` then `conversion` also leads there

#### Scenario: Path through an intermediate state
- **WHEN** the fixture's pair (`trial`, `churned`) is resolved
- **THEN** its path is `conversion` then `cancel`

#### Scenario: Shortest of several paths
- **WHEN** the fixture's pair (`lead`, `churned`) is resolved
- **THEN** its path is `purchase` then `cancel`, not `trial_start`, `conversion` then `cancel`

#### Scenario: Tied paths
- **WHEN** a machine declares `lead → demo → active` and `lead → trial → active`, and no transition from `lead` to
  `active`
- **THEN** the pair (`lead`, `active`) is tied between the two paths

#### Scenario: No path
- **WHEN** the fixture's pair (`churned`, `trial`) is resolved
- **THEN** it has no path
