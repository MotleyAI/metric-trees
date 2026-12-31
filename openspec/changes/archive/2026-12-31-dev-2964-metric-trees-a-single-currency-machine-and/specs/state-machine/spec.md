## ADDED Requirements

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

## MODIFIED Requirements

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
