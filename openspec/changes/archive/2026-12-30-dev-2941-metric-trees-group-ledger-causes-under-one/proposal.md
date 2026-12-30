## Why

A ledger entry's cause is the name of one input: a transition, a line change, a term, a key attribute, a dated table
or the residual. A source often changes several inputs in one business action. A custom price sets a base price and a
seat price together, Shapley splits the step, and the ledger shows two causes where the business and any ground truth
see one. A reader of a tree has the same need from the other side: "pricing", not six term names. `compare_ledger`'s
`cause_map` renames truth causes only, so a truth cause that corresponds to several ledger causes cannot be compared.

## What Changes

- A cause grouping: a named, standalone mapping from ledger causes to group names, many to one, loadable from JSON.
  A group may declare a role.
- `group_causes` returns a ledger whose causes are replaced by their groups. Entries that share account, line, date,
  seq and group are summed; period entries and roll-forwards follow; counts and the input side pass through.
- A ledger carries its own cause list, and each cause its declared movement. Trees and movement rules read that list,
  so a grouped ledger is read exactly like any other.
- The comparator, the drivers tree, the movements tree and the display work on a grouped ledger without a grouping
  argument of their own. A truth cause maps to a group name through the existing `cause_map`.
- The SaaS example gains a grouping file and prints a grouped drivers tree.

## Capabilities

### New Capabilities

- `cause-grouping`: declaring a grouping, applying it to a ledger, the role and movement of a group, what the grouped
  ledger keeps and what it sums, and the refusals.

### Modified Capabilities

- `ledger`: the ledger carries its cause list.
- `metric-tree-generation`: the `term` movement rule and the drivers tree read the ledger's causes, so a group is
  labelled and placed as one cause.
- `ledger-comparison`: a grouped ledger compares by group name.

## Impact

- **Code:** new `grouping.py`; `models.py` (`Cause.movement`, `CauseKind.GROUP`); `ledger.py` (`Ledger.causes`,
  `Ledger.grouping`, the period-entry aggregation shared with grouping); `trees.py` and `movements.py` read
  `ledger.causes`; `__init__.py` exports. `compare.py` and `display.py` do not change.
- **Example and docs:** `examples/saas/grouping.json`, `examples/saas_tree.py`, `README.md`, `docs/design.md`.
- **Tests:** new `tests/test_grouping.py`; additions to the compare, trees, movements and display tests; the golden
  `tests/golden/saas_tree.txt` gains a block and a new golden pins a rendered grouped tree.
- **Other changes:** DEV-2930 renames `Ledger.log` to `Ledger.steps` and reworks `ledger.py`, `trees.py` and the test
  builders. The two changes do not depend on each other's behaviour; whichever lands second merges those files.
- **Downstream:** DEV-2937 groups two value terms set by one change row, and several transitions that its ground
  truth records as one cause.
