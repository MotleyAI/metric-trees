## ADDED Requirements

### Requirement: Transition paths option
Reading steps SHALL take an option to accept transition paths, off by default, and the steps SHALL carry it to the
ledger. `metric-trees read` SHALL pass it with `--transition-paths`. With the option off, a read and its ledger SHALL
behave as without it. The option SHALL change nothing that is read, only which state pairs the ledger accepts.

#### Scenario: Snapshot store read with paths
- **WHEN** a store maps period snapshots through `snapshots_to_changes`, and an account's snapshots are `trial` on
  Jan 31 and `churned` on Feb 28, and the fixture machine is read with transition paths accepted
- **THEN** the ledger books nothing on Feb 28 for that account, and counts `conversion` and `cancel` in February

#### Scenario: Same store without the option
- **WHEN** the same store is read without the option
- **THEN** computing the ledger is refused, naming the account, Feb 28, `trial` and `churned`

#### Scenario: Command line
- **WHEN** `metric-trees read` is run on that store with and without `--transition-paths`
- **THEN** it succeeds with the flag and fails without it, naming the undeclared pair
