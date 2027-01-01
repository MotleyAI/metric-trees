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
anything else; `eligible`, `unit`, `increase` or `decrease` on an element whose role is not endogenous; `unit` on a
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

#### Scenario: Reserved derived names
- **WHEN** a machine declares an attribute named `lines`
- **THEN** loading fails saying the name is reserved
