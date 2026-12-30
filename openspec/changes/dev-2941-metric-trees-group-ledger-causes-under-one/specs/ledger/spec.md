## ADDED Requirements

### Requirement: Cause list
The ledger SHALL carry its causes in display order, each with a name, a role, a kind and a declared movement where it
has one. For a computed ledger they SHALL be the machine's causes, a transition carrying its declared movement.
Readers of a ledger SHALL take causes from the ledger, not from the machine.

#### Scenario: Computed ledger
- **WHEN** the ledger is computed for the fixture
- **THEN** its causes are the machine's, in the machine's order, `cancel` carries churn, and `seats` carries no movement
