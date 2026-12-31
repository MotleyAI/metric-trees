# cause-grouping Specification

## Purpose
Lets several ledger causes be read as one named cause, so that a business action that changes several inputs, or a
set of causes a reader thinks of together, appears once in a comparison, a tree and a display.

## Requirements

### Requirement: Grouping declaration
A cause grouping SHALL be a named list of groups, declared apart from the state machine and loadable from JSON. A
group SHALL have a name, one or more member cause names, and optionally a role and a description. Construction MUST
fail, naming the offender, when:
- a group has no members;
- two groups share a name;
- a cause is a member of two groups, or twice of one group;
- a group is named `residual`, `net_change`, a role name or a movement name.

#### Scenario: Loaded from a file
- **WHEN** the example's grouping file is loaded
- **THEN** it has the groups `pricing`, `lost` and `regained` with their members

#### Scenario: Cause in two groups
- **WHEN** `seats` is a member of both `pricing` and `usage`
- **THEN** construction fails naming `seats`

#### Scenario: Empty group
- **WHEN** a group has no members
- **THEN** construction fails naming the group

#### Scenario: Reserved group name
- **WHEN** a group is named `churn`, `endogenous`, `net_change` or `residual`
- **THEN** construction fails naming the clash

#### Scenario: One member
- **WHEN** a group has a single member
- **THEN** it is accepted

### Requirement: Applying a grouping
A grouping SHALL be applied to a ledger by one function that returns a ledger. Each grouped cause SHALL be replaced by
its group; a cause in no group SHALL keep its name, role, kind and position. A group SHALL take the position of its
first member in the ledger's cause order. `residual` MAY be a member. The returned ledger SHALL record the grouping
that was applied. Applying MUST fail, naming the group and the cause, when:
- a member is not a cause of the ledger;
- a group's name equals a cause of the ledger, its own members included;
- the ledger is already grouped.

An empty grouping SHALL return a ledger with the same entries, period entries, roll-forwards and causes.

#### Scenario: Unknown member
- **WHEN** a group lists `seat_count` and the ledger's machine has no such cause
- **THEN** applying fails naming the group and `seat_count`

#### Scenario: Group named like a cause
- **WHEN** a group is named `seats` and the ledger has a cause `seats`, whether or not it is a member
- **THEN** applying fails naming `seats`

#### Scenario: Already grouped
- **WHEN** a grouping is applied to a ledger that a grouping was already applied to
- **THEN** applying fails

#### Scenario: Ungrouped causes are untouched
- **WHEN** the fixture's ledger is grouped by `pricing` only
- **THEN** every entry whose cause is not a member of `pricing` is unchanged, and `seats` keeps its role and position

#### Scenario: Cause order
- **WHEN** `lost` groups `cancel` and `suspend` in the fixture
- **THEN** `lost` stands where `cancel` stood in the cause order, and `suspend` is gone from it

#### Scenario: Empty grouping
- **WHEN** a grouping with no groups is applied to the fixture's ledger
- **THEN** its entries, period entries, roll-forwards and causes equal the ungrouped ledger's

#### Scenario: Residual in a group
- **WHEN** a group with a declared role has `residual` and `seats` as members
- **THEN** the fixture's `residual` entry of +7 and `seats` entry of +20 at one step become one entry of +27

### Requirement: Summed entries
Entries that share account, line, date, seq and group SHALL become one entry carrying the group's name and the sum of
their amounts, in the place of the first of them. A sum within 1e-9 of zero SHALL book no entry.

#### Scenario: Two terms in one step
- **WHEN** the fixture's step of 2026-04-10 books `seats` +17.5 and `discount` −20 for one line, and both are members of `contract`
- **THEN** the grouped ledger has one `contract` entry of −2.5 at that account, line, date and seq

#### Scenario: A table step and an entity step at one key
- **WHEN** a dated table's step and a seat change book +20 and +30 for one line on one date with seq 0, and both causes are members of one group
- **THEN** the grouped ledger has one entry of +50 at that key

#### Scenario: Different steps stay apart
- **WHEN** two members of a group are booked for one line at different seq on one date
- **THEN** the grouped ledger has two entries, one per seq

#### Scenario: Cancelling parts
- **WHEN** two members of a group are booked +18 and −18 for one line at one step
- **THEN** the grouped ledger has no entry at that key

#### Scenario: Several lines
- **WHEN** one step books two members of a group on each of two lines
- **THEN** the grouped ledger has one entry per line, in the order of each line's first part

### Requirement: Entry movement
A summed entry SHALL carry the movement its parts share. When the parts differ, it SHALL carry expansion or
contraction by the sign of the sum. An entry that was not summed with another SHALL keep its movement.

#### Scenario: Shared movement
- **WHEN** two parts of +10 and +5 are both expansion
- **THEN** the summed entry is +15, expansion

#### Scenario: Differing movements
- **WHEN** the parts are +17.5 expansion and −20 contraction
- **THEN** the summed entry is −2.5, contraction

#### Scenario: Transitions keep their movements
- **WHEN** `cancel` and `win_back` are members of one group in the fixture
- **THEN** the cancellation's entry stays churn and the win-back's entry stays reactivation, because they are different steps

### Requirement: Group role
A group SHALL carry its declared role. Without one it SHALL carry the role its members share. Applying a grouping MUST
fail, naming the group, when its members differ in role and it declares none.

#### Scenario: Shared role
- **WHEN** `pricing` groups `discount`, `custom_seat_price` and `price_version`, all controlled, and declares no role
- **THEN** `pricing` is controlled

#### Scenario: Mixed roles with a declared role
- **WHEN** `contract` groups `seats` (endogenous) and `discount` (controlled) and declares controlled
- **THEN** `contract` is controlled

#### Scenario: Mixed roles without a declared role
- **WHEN** `contract` groups `seats` and `discount` and declares no role
- **THEN** applying fails naming `contract`

### Requirement: Group movement
A group SHALL carry a declared movement only when every member is a transition and all of them declare the same
movement. Otherwise it SHALL carry none.

#### Scenario: Transitions with one movement
- **WHEN** `lost` groups `cancel` and `suspend`, both declared churn
- **THEN** `lost` carries churn

#### Scenario: Transitions with different movements
- **WHEN** a group has `cancel` (churn) and `win_back` (reactivation)
- **THEN** it carries no movement

#### Scenario: A transition without a movement
- **WHEN** a group has `cancel` (churn) and `trial_start` (no declared movement)
- **THEN** it carries no movement

#### Scenario: A transition and a term
- **WHEN** a group has `cancel` and `seats`
- **THEN** it carries no movement

### Requirement: What a grouped ledger keeps
Period entries and each roll-forward's entries SHALL be aggregated from the grouped entries, one per account × line ×
period × cause, in the grouped cause order. Opening and closing values, periods, account periods and counts SHALL
equal the ungrouped ledger's; counts SHALL stay keyed by the machine's transitions and line changes. The ledger's
input SHALL pass through unchanged, so a tree built from a grouped ledger can be cut by an attribute.

#### Scenario: Roll-forwards close
- **WHEN** the fixture's ledger is grouped by the example's grouping
- **THEN** every account × period roll-forward closes, with the same opening and closing as before

#### Scenario: Counts
- **WHEN** `lost` groups `cancel` and `suspend`
- **THEN** the grouped ledger's counts equal the ungrouped ledger's, with `cancel` and `suspend` counted separately

#### Scenario: Cut on a grouped ledger
- **WHEN** a drivers tree built from a grouped fixture ledger is cut by `region`
- **THEN** the segments of every node, group nodes included, sum to the node in every period

### Requirement: Totals are preserved
Grouping MUST NOT change the sum of amounts per account × line × date × seq, per account × period, or overall, beyond
1e-9 per dropped entry. Per-role sums MUST be equal where no group declares a role.

#### Scenario: Totals
- **WHEN** the fixture's ledger is grouped by the example's grouping
- **THEN** the sums per account × line × date × seq, per account × period and overall equal the ungrouped ledger's

#### Scenario: Role sums
- **WHEN** the fixture's ledger is grouped by the example's grouping, in which no group declares a role
- **THEN** the sum per role and period equals the ungrouped ledger's

### Requirement: Trees and display of a grouped ledger
A tree generated from a grouped ledger SHALL treat each group as one cause: the drivers tree SHALL have one leaf per
group under the group's role, with its baseline evaluated on that leaf, and the plain-text display SHALL show one row
per group.

#### Scenario: Grouped drivers tree
- **WHEN** a drivers tree is generated from the fixture's ledger grouped by the example's grouping
- **THEN** `pricing` is a leaf under `controlled`, `lost` and `regained` are leaves under `endogenous`, and no member of a group is a node

#### Scenario: Baseline on the group
- **WHEN** that tree is evaluated for June 2026
- **THEN** `pricing` has one baseline, taken from its own series under the scenario of its role

#### Scenario: Rendered
- **WHEN** that evaluated tree is rendered
- **THEN** the output has one row per group and matches the golden file
