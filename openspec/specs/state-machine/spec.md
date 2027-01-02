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
