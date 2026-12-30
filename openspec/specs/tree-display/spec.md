# tree-display Specification

## Purpose
Renders an evaluated metric tree as readable plain text, so a person can see the actual, baseline and contribution of every node without any extra tooling.

## Requirements

### Requirement: Plain-text tree
Rendering an evaluated tree SHALL return a string: an indented box-drawing tree with aligned columns for node, actual, baseline, contribution and scenario. Flags SHALL appear on their node's line, and a cut's segments SHALL appear as children of their node. Numbers SHALL use thousands separators, and contributions SHALL carry a sign. Missing values SHALL show as `—`. The rendering SHALL use only the standard library.

#### Scenario: Movements tree
- **WHEN** a movements tree evaluated against PP is rendered
- **THEN** the output equals the stored golden text, with `net_change` first and its five movements as `├─`/`└─` children

#### Scenario: Missing baseline
- **WHEN** a leaf has no provider
- **THEN** its line shows `—` for baseline and contribution, and the flag text

#### Scenario: Cut
- **WHEN** a tree cut by region is rendered
- **THEN** each node's segments appear as its children, named by attribute value
