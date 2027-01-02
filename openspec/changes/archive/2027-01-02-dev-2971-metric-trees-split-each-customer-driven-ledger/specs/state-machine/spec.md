## ADDED Requirements

### Requirement: Split declarations
A machine MAY declare, for the split of its customer-driven items:

- `eligible` on a transition, a line change, an attribute, and each direction of a term: a filter expression that
  narrows the item's population at period start. Without one, everyone in the source state is eligible.
- `unit` on the `stopped` line change, an attribute, and each direction of a term: `line` or `account`. The default
  SHALL be `line`, and `account` for an account attribute. A transition and the `added` and `migration` line changes
  SHALL always have the unit `account`.
- `increase` and `decrease` on a term: the term's two items, each holding `eligible` and `unit`.
- `options` on an attribute: its options in order, which makes it an ordered choice.

A condition SHALL name only the account attributes, `periods_in_state` and `lines`, and for a line-unit item also the
line attributes and the non-lookup terms. Loading a machine MUST refuse, naming the element: a condition that names
anything else; `eligible`, `unit`, `increase`, `decrease` or `options` on an element whose role is not endogenous; `unit` on a
transition or on the `added` or `migration` line change; `unit: line` on an account attribute; `options` on an
attribute that no lookup table is keyed by, or with a repeated option. `periods_in_state` and `lines` SHALL be
reserved names.

#### Scenario: Defaults
- **WHEN** the fixture machine declares nothing for `seats`
- **THEN** its increase and decrease both have the unit `line` and no condition

#### Scenario: Condition on a direction
- **WHEN** a machine declares `"decrease": {"eligible": "seats > 1"}` on the endogenous term `seats`
- **THEN** it loads, and the decrease carries that condition while the increase has none

#### Scenario: Unknown name
- **WHEN** a transition declares `eligible: "plan = 'x'"` and the machine has no account attribute `plan`
- **THEN** loading fails naming the transition and `plan`

#### Scenario: Line field in an account-unit condition
- **WHEN** the transition `cancel` declares `eligible: "seats > 1"`
- **THEN** loading fails naming `cancel` and `seats`

#### Scenario: Declaration on a lever
- **WHEN** the controlled term `discount` declares `increase`
- **THEN** loading fails naming `discount`

#### Scenario: Unit of an added line
- **WHEN** the `added` line change declares `unit: line`
- **THEN** loading fails naming it

#### Scenario: Ordered options
- **WHEN** the key attribute `tier` declares `options: ["basic", "pro"]`
- **THEN** it loads as an ordered choice

#### Scenario: Options on a plain attribute
- **WHEN** the attribute `region`, which keys no table, declares `options`
- **THEN** loading fails naming `region`

#### Scenario: Options on a controlled attribute
- **WHEN** the controlled key attribute `price_version` declares `options`
- **THEN** loading fails naming `price_version`

#### Scenario: Reserved derived names
- **WHEN** a machine declares an attribute named `lines`
- **THEN** loading fails saying the name is reserved

## MODIFIED Requirements

### Requirement: Transition paths
The path of a state pair (source, target), source ≠ target, SHALL be the shortest sequence of declared transitions
leading from the source to the target, each transition's target the next one's source. A declared transition SHALL be
the path of its pair, of length 1. A pair SHALL have no path when the target cannot be reached from the source. When
more than one sequence has the shortest length, the path SHALL be the one declared first: of the tied sequences, the
one whose transitions' positions in the machine's declaration, read in path order, come first. A tie SHALL NOT be
refused. The path SHALL depend on the machine alone.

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
- **WHEN** a machine declares `trial_start` (lead → trial) and `conversion` (trial → active) before `demo_start`
  (lead → demo) and `demo_conversion` (demo → active), and no transition from `lead` to `active`
- **THEN** the path of (`lead`, `active`) is `trial_start` then `conversion`

#### Scenario: Tie broken by declaration order
- **WHEN** the same machine declares the demo transitions before the trial ones
- **THEN** the path of (`lead`, `active`) is `demo_start` then `demo_conversion`

#### Scenario: No path
- **WHEN** the fixture's pair (`churned`, `trial`) is resolved
- **THEN** it has no path
