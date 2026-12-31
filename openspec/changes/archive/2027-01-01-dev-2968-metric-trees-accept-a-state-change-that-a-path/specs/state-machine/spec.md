## ADDED Requirements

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
