## Why

A ledger requires each step's state pair to be a declared transition. Period snapshots hide the states in between: a
workspace can go `lead → trial → active` within a month and its snapshots show only `lead → active`. Today such a read
is refused, and the only way round is to declare composite transitions the business does not have. The monthly-snapshot
comparison of the ledger with an event-level ground truth needs both the read and a comparison per period.

## What Changes

- A read option `transition_paths` (default off) on `read_steps`, carried on `StepLog` and passed by
  `metric-trees read --transition-paths`. Off, every read behaves as today.
- With it, a state pair that is not a declared transition is explained by the unique shortest path of declared
  transitions between its states. No path, or tied shortest paths, are refused, naming them.
- A path step books what a change log of the path would, wherever that is determined: the path is cut at its
  unvalued states, where the value is 0, and each stretch's change goes to its last transition. Every transition on the
  path is counted, cohort tallies run along it, and its states count for `valued_before`.
- **BREAKING**: a machine declaring two transitions on the same state pair is refused at construction. The second was
  never booked.
- The comparator gains a `period` mode, comparing per account, line, period and cause.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `state-machine`: one transition per state pair; the path of a state pair.
- `ledger`: state changes go to their transition or, with the option, to the transitions of their path; path steps'
  entries, counts and account periods.
- `slayer-source`: the `transition_paths` read option and its command-line flag.
- `ledger-comparison`: the `period` mode.

## Impact

- Code: `models.py` (pair check, path resolution), `steps.py` (`StepLog.transition_paths`), `ledger.py` (path
  booking, counts, `valued_before`), `compare.py` (`CompareMode.PERIOD`), `source/reader.py`, `source/cli.py`.
- Docs: `docs/design.md`.
- Change-log reads and the fixture's goldens are unchanged.
