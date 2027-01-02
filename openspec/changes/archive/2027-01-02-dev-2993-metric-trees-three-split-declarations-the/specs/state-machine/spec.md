## MODIFIED Requirements

### Requirement: Rate basis
Each transition SHALL have a rate basis, `period_stock` (default) or `entry_cohort`. A transition with the
entry-cohort basis MAY name an `anchor`: the state whose entry starts its cohort, its own source state when it
names none. Several transitions MAY share an anchor. Loading a machine MUST refuse, naming the transition: an
anchor on a transition without the entry-cohort basis, an anchor that is no state of the machine, and an anchor
from which no chain of declared transitions reaches the transition's source state.

#### Scenario: Default basis
- **WHEN** a transition declares no rate basis
- **THEN** its rate basis is `period_stock`

#### Scenario: Anchor on an earlier state
- **WHEN** `trial_expiry` goes from `trial` to `expired`, and `late_conversion` from `expired` to `active` declares the entry-cohort basis and `anchor: trial`
- **THEN** the machine loads and `late_conversion` is anchored on `trial`

#### Scenario: Default anchor
- **WHEN** `conversion` from `trial` to `active` declares the entry-cohort basis and no anchor
- **THEN** it is anchored on `trial`, its source state

#### Scenario: Shared anchor
- **WHEN** `conversion`, `trial_expiry` and `late_conversion` all declare the entry-cohort basis, the last with `anchor: trial`
- **THEN** the machine loads and all three are anchored on `trial`

#### Scenario: Unknown anchor
- **WHEN** `late_conversion` declares `anchor: pilot` and the machine has no state `pilot`
- **THEN** loading fails naming `late_conversion` and `pilot`

#### Scenario: Anchor without the entry-cohort basis
- **WHEN** `cancel`, with the period-stock basis, declares `anchor: trial`
- **THEN** loading fails naming `cancel`

#### Scenario: Source out of the anchor's reach
- **WHEN** `conversion` from `trial` declares `anchor: churned`, and no chain of declared transitions leads from `churned` to `trial`
- **THEN** loading fails naming `conversion` and `churned`

### Requirement: Split declarations
A machine MAY declare, for the split of its customer-driven items:

- `eligible` on a transition, a line change, an attribute, and each direction of a term: a filter expression that
  narrows the item's population at period start. Without one, everyone in the source state is eligible.
- `unit` on the `stopped` line change, an attribute, and each direction of a term: `line` or `account`. The default
  SHALL be `line`, and `account` for an account attribute. A transition and the `added` and `migration` line changes
  SHALL always have the unit `account`.
- `increase` and `decrease` on a term: the term's two items, each holding `eligible` and `unit`.
- `options` on an attribute: its options in order, which makes it an ordered choice.

A condition SHALL be a SLayer expression on the unit's state at period start. It SHALL name only the account
attributes, `periods_in_state` and `lines`, and for a line-unit item also the line attributes and the non-lookup
terms. Where the unit is the account, it MAY also aggregate over the account's lines at period start, naming a
line's field as `line_periods.<name>`, the name being a line attribute, a non-lookup term, `value` (the line's value at
period start) or `*`. Loading a machine
MUST refuse, naming the element: a condition that names anything else, a `line_periods` name in a line-unit
condition included; `eligible`, `unit`, `increase`, `decrease` or `options` on an element whose role is not endogenous; `unit` on a
transition or on the `added` or `migration` line change; `unit: line` on an account attribute; `options` on an
attribute that no lookup table is keyed by, or with a repeated option. `periods_in_state`, `lines` and
`line_periods` SHALL be reserved names.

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

#### Scenario: Line test in an account-unit condition
- **WHEN** the `added` line change declares `eligible: "count_distinct(line_periods.product) < 3"`
- **THEN** the machine loads with that condition

#### Scenario: Line test beside an account attribute
- **WHEN** `cancel` declares `eligible: "payment_period <> 'annual' AND count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0"`
- **THEN** the machine loads with that condition

#### Scenario: Line test on a term direction counted per account
- **WHEN** `seats` declares `"decrease": {"unit": "account", "eligible": "count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0"}`
- **THEN** the machine loads with that condition

#### Scenario: Line value in a line test
- **WHEN** `migration` declares `eligible: "count(line_periods.*) FILTER (WHERE line_periods.product = 'addon' AND line_periods.value > 0) > 0"`
- **THEN** the machine loads with that condition

#### Scenario: Unknown line field
- **WHEN** `cancel` declares `eligible: "max(line_periods.plan) = 'x'"` and the machine has no line attribute or term `plan`
- **THEN** loading fails naming `cancel` and `line_periods.plan`

#### Scenario: Lookup term as a line field
- **WHEN** `cancel` declares `eligible: "max(line_periods.seat_price) > 5"` and `seat_price` is a lookup term
- **THEN** loading fails naming `cancel` and `line_periods.seat_price`

#### Scenario: Line test in a line-unit condition
- **WHEN** `seats` declares `"decrease": {"eligible": "count(line_periods.*) > 1"}` with the unit `line`
- **THEN** loading fails naming `seats` and `line_periods`

#### Scenario: Reserved dataset name
- **WHEN** a machine declares an attribute named `line_periods`
- **THEN** loading fails saying the name is reserved
