## Context

See proposal.md for the motivation. Today `_Valuer.split` (`ledger.py`) splits an in-state step by Shapley over all
changed inputs; `StepLog` (`steps.py`) refuses a step whose key mixes are not all present; the reader
(`source/reader.py`, `source/queries.py`) builds event steps, with a dated-table change as a first-of-day step;
`translate_ledger` divides each entry by the rate on its date; `compare_ledger` compares a ledger with truth rows.

Principle set by the user while planning: data that a valid process can produce, sliced correctly, must never be
refused because of how we discretize. Refusals stay for ambiguous data (ties) and for a line whose own keys resolve
to nothing.

## Goals / Non-Goals

**Goals:**

- One attribution rule for every unordered step, with the customer's items valued at starting prices.
- A period read whose ledger has the same openings, closings and totals as the event read of the same source.
- No refusal of a read over a key mix or a starting price that does not exist.

**Non-Goals:**

- The split into factors, its declarations, tree and skill (DEV-2971); any model; the variance bridge.
- A command-line entry for the alignment check (approved scope cut: the issue asks for none).
- A source identity on the ledger (rejected Codex finding, see Decisions).

## Decisions

### Mechanics

- **Stages in `_Valuer.split`.** Inputs are classified once per machine: endogenous key attributes (1), endogenous
  input terms (2), the rest (3). `split` runs `_shapley` per non-empty stage with a value function that fixes earlier
  stages at after and later stages at before. There is no single-stage branch.
- **Rows for a coalition** come from `_lookups`: a table whose keys and date are all at before or all at after uses
  the step's own lookups; any other mix uses `combination_rows`, and an absent row resolves to the after step's
  lookups of that table. The fallback lives only there; `StepLog` keeps refusing repeated rows and rows that are not
  a before/after mix of a key-changing step.
- **Marks.** `StepLog.period_steps` and `Ledger.period_steps`, both `False` by default. `compute_ledger` copies it;
  `model_copy` in grouping and translation keeps it. `_path` uses paths when `transition_paths or period_steps`.
- **`AccountChange.states: list[str] = []`.** In a period log: the state of every account row of the period, in
  order, repeats kept, opening state excluded, last element equal to `state`. Empty in an event log (refused
  otherwise).
- **`Combination.starting: bool = False`.** In a period log a dated table's mix has up to two rows: the starting row
  and the ending row. Undated tables and event logs use only `False`.
- **The period reader.** Account changes are read with the existing query and collapsed in memory. The spine and the
  combinations are period-mode query lists in `Queries`, built over the same `lsp` / `asp` span stages, with step
  keys `(account, line, period end)` from the union of line rows, account rows and dated-table starts, as-of joins at
  the period's last day, and the starting rows as of the day before the period or the earliest start inside it. The
  period boundary is derived with SLayer's time granularity, not with dialect SQL. Nothing is carried through
  `StepLog` beyond what the ledger reads.
- **Path of a period step** in `_AccountSteps`: expand each differing consecutive pair of `[opening, *states]`,
  concatenate the state chain, erase loops, then either call the existing `_transition` booking with that path or
  fall through to `_in_state`.
- **`through`.** `StepLog` no longer raises; `compute_ledger` ends the periods at the later of the last step and
  `through`.
- **Translation.** `translate_ledger` picks the day per entry: `e.date` for an event ledger, `e.period − 1 day` for
  a period ledger, with `_Rates` offering the in-period first-rate fallback for that case only.
- **`align_ledgers`** lives in `compare.py` beside `compare_ledger` and reads only `roll_forwards`,
  `period_entries` and the ledgers' marks.

### Decisions log

1. **Unused key mixes: require all, or only those the stages use.** Taken: only needed; subsumed by 3 and 4, so no
   mix is required. (user)
2. **A chosen option with no starting row in a period read: refuse, or fall back.** Refusal rejected: it fails valid
   business data because of our discretization. (user)
3. **Valuing a missing mix: "an option starts at its first price", or average over the feasible orders.** Taken: the
   starting row of a dated mix is the row of the day before the period, else its earliest start inside the period; a
   mix with no row is valued at the line's ending row. Feasible orders value the lever on an option the customer no
   longer holds, need a further rule when no order is feasible, and depend on unrelated rows. (user)
4. **The event read: same fallback, or keep refusing a missing mix.** Taken: the same fallback, one rule for every
   unordered step; the refusal is removed in both reads. Known cost: an incomplete price list now shifts amounts
   between a step's causes instead of stopping the read. (user)
5. **`through` earlier than the last step: refuse by last source row, refuse by period, or ignore.** Taken: ignore
   it in both reads; `through` means "run the periods at least to here". A source with scheduled future changes can
   then be read with `through` set to today, and both reads accept the same call. Changes the existing scenario
   "Through before the last step". (user)
6. **Dated tables are always in the last stage, whatever their role.** A table is never the customer's choice or
   quantity; refusing a dated table declared endogenous would break machines that read today. (default)
7. **Opening rate missing for a period entry.** The currency's first rate starting inside the period, by the rule of
   3, rather than refusing a currency whose rates start mid-period. (default)
8. **Sparse period steps.** Only periods in which something changed get a step; the issue says a table-only period
   "still gets a step". (default)
9. **Undeclared pairs are expanded before loops are erased,** so the result is always loop-free. (default)
10. **The alignment check is a function of its own,** not a mode of `compare_ledger`: it takes two ledgers and
    refuses, where `compare_ledger` takes truth rows and reports. (default)
11. **No command-line entry for the alignment check.** Not in the issue. (default)
12. **Codex: a dated table is excluded from the inputs when its keys change.** Folded: in a period step a changed
    dated table is a last-stage input also when its keys change; scenario "Key, term and table together". (codex)
13. **Codex: the `states` invariant and the loop erasure were underspecified.** Folded into "Period step state
    path" with scenarios asserting entries, counts, cohort age and the carried states. (codex)
14. **Codex: the fallback was not stated at the query and validation boundary.** Folded: an absent mix row is valid
    in `StepLog` and resolved when the step is valued; scenarios in both reads. (codex)
15. **Codex: starting-row precedence per table type.** Folded: undated, the mix's row else the ending row; dated in
    an event step, the row as of the step's date else the ending row; dated in a period step, the row of the day
    before the period, else the earliest start inside it, else the ending row. (codex)
16. **Codex: "exact" against `tolerance`, and what is returned.** Folded: openings, closings and totals agree within
    the tolerance; only differences beyond it are returned. (codex)
17. **Codex: which amounts may use the first-rate fallback.** Folded: only entries of a period ledger with no rate
    in effect the day before the period; openings, closings and event ledgers keep the refusal. (codex)
18. **Codex: no test pins all three stages together.** Folded: scenarios "All three stages" and "Key, term and table
    together". (codex)
19. **Codex: migration legs must be regrouped by account and period.** rejected (codex): every step of a period read
    is dated the period's last day, so the existing same-date grouping already groups by period, and event reads
    must keep same-date migration. A scenario with a stop and a start on different days is added.
20. **Codex: nothing checks that the two ledgers come from one source.** rejected (codex): a ledger carries no store
    identity by design, and the refused comparison of openings and closings per account is the guard; the docs say
    the caller supplies two reads of one store.
21. **Codex: keep the exact-date `through` refusal in a period read.** Superseded by 5. rejected (codex)

## Risks / Trade-offs

- [An incomplete price list no longer stops a read] → the data check and the docs say that a missing mix is valued
  at the ending row; totals still close.
- [Ledger amounts of existing users move between causes] → stated as breaking in the proposal; totals, openings and
  closings are unchanged, and a machine with no endogenous input is unchanged.
- [SLayer's time granularity may not give the period's last day and the day before it inside a stage] → see task
  3.1: stop and ask rather than write dialect SQL.
- [A caller takes `through` for a cut-off] → the docs say it is not one.
