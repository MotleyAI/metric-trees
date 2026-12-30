## Context

See `proposal.md` for the motivation. Today a cause's name, role and kind come from `StateMachine.causes`, and three
readers reach for the machine directly: `drivers_tree` (nodes and roles), `_term_labels` in `movements.py` (kinds, and
`machine.transitions` for declared movements) and `_period_entries` in `ledger.py` (order). `compare_ledger` and
`display.py` read only entries and evaluated nodes. `LedgerEntry.movement` is a transition's declared movement or the
sign of the amount; a migration's legs are already relabelled by the sign of their sum.

## Goals / Non-Goals

**Goals:**

- A grouped ledger is a `Ledger` that every existing reader accepts with no grouping argument.
- One code path for causes: readers take them from the ledger, grouped or not.

**Non-Goals:**

- Changing how a step is attributed. Grouping sums the parts after attribution.
- Groups of groups, including regrouping a grouped ledger.
- A drill-down tree with a group's members as its children.
- Summed counts or rates per group.
- A comparator change.

## Approach

- **`models.py`:** `Cause` gains `movement: Movement | None = None`; `StateMachine.causes` sets it for transitions.
  `CauseKind` gains `GROUP`.
- **`ledger.py`:** `Ledger` gains `causes: list[Cause]` and `grouping: CauseGrouping | None = None`. `compute_ledger`
  sets `causes` from the machine. The period-entry aggregation becomes a function both `compute_ledger` and
  `group_causes` call, ordered by the ledger's cause order.
- **`grouping.py` (new):** `CauseGroup`, `CauseGrouping` with the declaration checks as model validators, and
  `group_causes(*, ledger, grouping) -> Ledger`, which checks the grouping against `ledger.causes`, builds the grouped
  cause list, sums the entries, re-aggregates period entries, and copies each roll-forward with its entries replaced.
  `log`, `periods`, `account_periods` and `counts` are passed through.
- **`trees.py`:** `drivers_tree` reads `ledger.causes`.
- **`movements.py`:** `_term_labels` uses `cause.movement or _sign(total)` for every cause of `ledger.causes`.
- **`CauseGrouping` lives where `Ledger` can import it** without a cycle: the models in `models.py` or `grouping.py`
  importing only `models.py`, with `group_causes` importing `ledger.py`. All imports stay at the top of the files.
- **Example:** `examples/saas/grouping.json` holds `pricing` = `discount`, `custom_seat_price`, `price_version`;
  `lost` = `cancel`, `suspend`; `regained` = `win_back`, `unsuspend`. `examples/saas_tree.py` prints a third block,
  the grouped drivers tree for June 2026 with default baselines.

## Decisions

1. **Where a grouping is declared.** Options: a standalone model passed at the point of use; named groupings in the
   machine file; both. Taken: standalone, because display wants several groupings of one ledger and a comparison wants
   one, and a grouping written for one ground truth does not belong in the machine. (user)
2. **Role of a group whose members differ in role.** Options: refuse; an optional declared role, refused when members
   differ and none is declared. Taken: the optional declared role. Role subtotals then equal the ungrouped tree's only
   where no group declares a role. (user)
3. **Movement of a summed entry.** Options: the parts' shared movement, else the sign of the sum, with a zero sum
   booking nothing; or movement as part of the summing key. Taken: shared, else sign. (user)
4. **Baselines.** Options: per group, the group being a leaf; per member, the group being a parent of its members.
   Taken: per group. (user)
5. **The `term` rule on a group.** Options: a group carries a movement only when all members are transitions
   declaring the same one, else the sign of the sum; or refuse a group in which a transition's declared movement is
   not shared by every member. Taken: the former. Under `term` a mixed group turns new and churn into expansion and
   contraction; exact movements come from the ungrouped ledger. (user)
6. **Counts.** Options: unchanged, keyed by the machine's transitions and line changes; or summed per group. Taken:
   unchanged, so every count keeps the stock or cohort it is a rate of. (user)
7. **Order against DEV-2930.** Planned against the current code. The only contact with the input side is passing
   `Ledger.log` through, which DEV-2930 renames to `Ledger.steps`. Whichever change lands second merges `ledger.py`,
   `trees.py`, `tests/builders.py` and the example script. (default)
8. **One cause list.** `Ledger.causes` and `Cause.movement` replace the reads of `ledger.machine.causes` and the
   transition lookup in the `term` rule, so grouped and ungrouped ledgers share one path. (default)
9. **Group name clashes.** A group name may not equal any cause of the ledger, its own members included, so a name
   never means two things across the grouped and the ungrouped ledger. (default)
10. **Regrouping is refused**, because groups of groups are out of scope. (default)
11. **`residual` can be a member**; it is a ledger cause like the others, with role unspecified. (default)
12. **Zero threshold of 1e-9** for a summed entry, the one sign labelling uses, so the float residue of a cancelling
    step does not show up as a ledger-only key in a comparison. The computed ledger drops exact zeros only. (default)
13. **The comparator does not change**, as the issue words it. (default)
14. **The example prints a grouped drivers tree**, so the file format has a checked-in sample. The existing golden
    `tests/golden/saas_tree.txt` gains that block; its first two blocks stay byte-identical. (user, in the approved
    spec)
15. **A one-member group is allowed; an empty one is refused.** (default)
16. **Spec coverage.** Codex reported that the plan left the specs untouched. The plan already listed the new
    capability and the three modified ones. rejected (codex)
17. **Transitions under `event`.** Codex reported that grouping `cancel` with `win_back` would relabel churn and
    reactivation under `event`. It cannot: entries are summed within one account, line, date and seq, and a step has
    at most one transition. rejected (codex) The test it asked for is added: such a group keeps churn and reactivation
    under `event`. (codex)
18. **Role and movement derivation tests.** Added: a group with `residual`; a shared role with none declared; mixed
    roles with a declared role; a group of transitions one of which declares no movement. (codex)
19. **Aggregation test.** Added: a hand-built case with several lines and several same-step entries of one group, one
    pair cancelling within 1e-9, checking entry order, period-entry order, the dropped entry, roll-forward closure
    and a cut that sums to the node. (codex)

## Risks / Trade-offs

- [A grouped ledger's counts use cause names that are not in its cause list] → stated in the `cause-grouping` spec;
  counts describe the machine's events.
- [Under `term`, a mixed group hides new and churn] → stated in the `Movement rules` requirement; `account_net`, the
  default, is unaffected.
- [`Ledger.causes` is a new required field, so code that builds a `Ledger` by hand must supply it] → only
  `compute_ledger` and `group_causes` build one in this repository.
- [Merge with DEV-2930 in `ledger.py`, `trees.py`, `tests/builders.py`, `examples/saas_tree.py`] → the grouping code
  touches the input side in one place, the pass-through of `Ledger.log`.
