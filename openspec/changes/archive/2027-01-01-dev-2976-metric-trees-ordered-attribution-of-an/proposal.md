## Why

The exact split of each customer-driven ledger item into factors (DEV-2971) chains population → incidence → choice →
quantity → price, with every price-type factor known at period start. The ledger as computed today cannot close against
such a product: Shapley has no order, so a lever leaks into a customer item; events inside a period are valued at
their own dates, not at period start; and a translated ledger uses rates that move inside the period. This change
removes all three in the accounting, so DEV-2971 can close every cell with no remainder.

## What Changes

- **BREAKING** An unordered step is attributed in three stages (the customer's choices, the customer's quantities,
  everything the customer does not decide), with Shapley only among inputs of one stage. Amounts of steps that change
  inputs of more than one stage move between causes; totals do not. Fixture account `a3` on 2026-04-10 goes from
  seats +17.50 / discount −20.00 to seats +20.00 / discount −22.50.
- **BREAKING** A key mix with no table row no longer refuses a read: it is valued at the line's ending row ("an option
  starts at its first price"). A repeated mix row is still refused.
- **BREAKING** A `through` date earlier than the last step is ignored instead of refused.
- A period-grain read, `read_steps(..., period_steps=True)` and `metric-trees read --period-steps`: one step per
  account and line per period in which something changed, dated the period's last day, with dated tables as inputs of
  the step and the state path inside the period kept. The step log and the ledger record that they were read this way.
- `translate_ledger` translates every entry of a period-read ledger at its period's opening rate.
- `align_ledgers` compares the event ledger and the period ledger of one source: openings, closings and total changes
  must agree per account and period; per-cause differences are reported.
- `docs/design.md` §4 and the README describe the ordered rule, the period read, its netting, the opening-rate
  translation and the alignment check.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `ledger`: ordered attribution replaces plain Shapley; missing key mixes fall back; period steps and their state
  path; `through` before the last step ignored; the ledger records a period read.
- `slayer-source`: the period read and `--period-steps`; an absent key mix is valid.
- `ledger-translation`: entries of a period-read ledger are translated at the period's opening rate.
- `ledger-comparison`: the alignment check of an event ledger and a period ledger.

## Impact

- Code: `src/metric_trees/ledger.py`, `steps.py`, `translate.py`, `compare.py`, `source/reader.py`,
  `source/queries.py`, `source/cli.py`, `__init__.py`.
- Fixture and tests: `examples/saas/truth.csv`, tests and goldens pinning the old `a3` amounts, the old two-term
  Shapley amounts, the missing-combination refusal and the `through` refusal.
- Docs: `docs/design.md`, `README.md`.
- Unblocks DEV-2971. No new dependency.
