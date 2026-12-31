## Context

`_AccountSteps._transition` books a state-change step to `machine.transition(source, target)` and refuses a pair it
does not find; the counts and cohort tallies are updated once, for that one transition. `_close` derives
`valued_before` from the recorded account changes only. `StepLog` carries read-level facts (`as_of`, `through`) to
`compute_ledger`. This change builds on DEV-2964, whose change folder is not yet archived: the deltas here add
requirements rather than modify ones DEV-2964 also modifies.

## Goals / Non-Goals

**Goals:**
- One booking rule for every state change: a declared pair is the path of length 1, so with the option on the path
  code books declared pairs too, and with it off only length-1 paths are accepted.
- Path steps count and book as a change log of the path's transitions on the step's date would, wherever the data
  determine it.

**Non-Goals:**
- Change-log reads change in nothing but the duplicate-pair refusal.
- The ledger computed in SQL.
- Choosing among tied shortest paths; dating inferred transitions inside the gap.

## Decisions

1. **Scope: the path rule only.** Moving the ledger into SQL was discussed and left out: it is not specific to
   snapshots and reopens the design's answer on where the ledger is computed. (user)
2. **The option is a read option** (`read_steps(..., transition_paths=...)`, `StepLog.transition_paths`,
   `metric-trees read --transition-paths`), over a machine field (it describes the source, not the business, and a
   machine serving both kinds of read would need two copies) and over detection from a `snapshots_to_changes` mapping
   (misses hand-written snapshot datasets and couples the contract check to scaffolding). Forgetting it gives today's
   refusal. (user)
3. **Counting: every transition on the path,** with cohort tallies along it in order. Over counting only the
   value-moving transition (a conversion counted with no trial cohort entry, so a cohort's conversions can exceed its
   size) and over counting observed pairs only plus separate pair counts (transition counts miss every in-period
   transition). (user)
4. **Which path: the unique shortest one; ties refused, naming the paths,** for now. Over accepting ties that agree on
   the value-moving transition (counts undefined), a generic `state_change` cause (a new reserved cause that hides a
   resolvable ambiguity) and refusing any pair with several paths (refuses the fixture's everyday `lead → churned`).
   The unique path is needed for the counts, not the amounts. (user)
5. **Several value-moving transitions: book what a change log of the path would, wherever determined,** cutting the
   path at its unvalued states, where the value is 0. Over "one value-moving transition or nothing", which refuses the
   fully determined `monthly → churned → annual`. (user)
6. **A run through an intermediate valued state books its whole change to its last transition,** taking the levels to
   change at the last move, as a change log does when a state change and a level change share a step. Over refusing
   (fails on a consistent reading) and the first transition. (user)
7. **Duplicate state pairs are refused at construction,** in scope: the second transition was never booked, and a
   duplicate would be a tie of length 1 under the option and first-wins without it. Over leaving first-wins in place.
   (user)
8. **The comparator gains a `period` mode** in this change, so a snapshot ledger can be checked against event-level
   truth at all; per-cause netting within a period is inherent to snapshots and shows as one-sided keys. Over leaving
   it to the consumer's issue. (user)
9. **The option is named `transition_paths`,** not `paths`, which reads like a file path next to `storage`. (default)
10. **Everything a path step infers takes the step's date and period.** (default)
11. **`valued_before` follows the path's states,** so `account_net` agrees with the entries' own labels. (default)
12. **A declared pair is its own length-1 path,** so it wins over any longer path. (default)
13. **`valued_before` from the expanded path:** `_close` must see the states a path step passed through, not only the
    recorded ones. (codex)
14. **Cohort tallies edge by edge:** the single tally update in `_transition` becomes a loop over the path's
    transitions, updating `entered` before each, tested with an entry-cohort conversion whose source is an
    intermediate state. (codex)
15. **`period` mode tests** cover several dates and seqs in one period and an unlined truth row against several lines.
    (codex)
16. rejected (codex): "the OpenSpec contract stays inconsistent". The deltas in this change are where the contract
    changes; the finding was made on the plan before they existed.

## Risks / Trade-offs

- [Shortest path is an assumption: `lead → churned` counts `purchase`, though most accounts may go through a trial] →
  documented; a tie is refused rather than guessed, and the rule is "for now".
- [Inferred counts look like observed ones] → they follow from declared transitions only, and are what a change log
  of that path would give.
- [Netting within a period makes per-cause comparison inexact for snapshots] → `period` mode reports it as one-sided
  keys; totals still agree.
- [Duplicate-pair refusal can break a machine that loads today] → its second transition was never booked; the error
  names both.

## Migration Plan

A machine with a duplicate state pair must drop or rename one of the two transitions. Nothing else changes for
existing reads.
