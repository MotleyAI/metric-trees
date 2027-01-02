---
name: declare-machine
description: Declare the state machine of metric-trees for a business, split declarations included. Interviews whoever knows the business for the facts no schema carries (who decides each term, who can act when, the unit of each event, the options of each choice, what the source records), writes the machine file, and lists every unanswered question as a declared assumption. Runs before map-source.
---

# Declare the machine

The machine file (`StateMachine` JSON) says what an account is, how it moves, what a line is worth and who sets each
input. The split into factors also needs facts about the business that no schema carries: who can take each event,
what is counted, and which options are ordered. This skill gets them from whoever knows the business and writes them
into the machine. `map-source` then maps a source to the machine's contract.

Work through the steps in order. Ask one question at a time and wait for the answer. Write every answer into the
machine file as soon as it is given. When a question has no answer, choose the default named with it and add the
question, the default and its consequence to the list of declared assumptions (step 5).

## 1. The skeleton

1. **The entity and the grain:** what one account is (a customer, a contract, a workspace), and the period length
   (`month`, `quarter` or `year`).
2. **States:** each state an account can be in, and which are valued (the value formula applies there). The initial
   state is unvalued: every account is in it before its first change.
3. **Transitions:** each declared move between two states, with its movement (`new`, `churn`, `reactivation`) where
   it has one, and `"rate_basis": "entry_cohort"` for a rate measured against the accounts that entered its source
   state in one period (trial conversion). Where an account passes through two states on its way in (a trial that
   expires into an `expired` state, from which it can still convert), ask which entry starts the cohort, and set
   `"anchor"` to that state on every transition counted on it, so that the conversion curve keeps one base.
4. **Lines and the value formula:** whether an account has several lines (products, subscriptions), the value
   expression per line, each term it reads, and the lookup tables that provide terms by key attributes (a price
   list by product and tier).
5. **Attributes:** the account and line attributes, and the account attribute holding each account's currency when
   accounts are billed in different currencies.

Check the file loads: `uv run python -c "import json, metric_trees; metric_trees.StateMachine.model_validate(json.load(open('machine.json')))"`.

## 2. Who decides what

**Who decides each term and transition:** the customer (`endogenous`), the company (`controlled`) or an outside
force (`exogenous`). Ask about every term, transition, line change, key attribute and lookup table, including terms
whose meaning is unclear from the source (a "factor", a "migration"): what sets it, and can the customer change it
without the company? Set `role` on each. Default: `unspecified`, which keeps it out of the split and gives it a
naive baseline.

Only endogenous elements become items of the split; every other cause is passed through with its exact amount.

## 3. The split declarations

Ask these for every endogenous transition, line change, key attribute and term.

1. **Who can act when.** For each customer event, which accounts or lines could take it in a period, judged at
   period start. Examples: can annual payers cancel, cut seats or downgrade before their renewal month? How long does
   a trial run, and how long after it expires can it still convert? How long after churning does a return count as a
   reactivation? How many seats must a line keep? Write each rule as `eligible`, a SLayer filter expression on the
   unit's state at period start:

   ```json
   {"name": "cancel", "source": "active", "target": "churned", "movement": "churn",
    "eligible": "payment_period <> 'annual' OR periods_in_state % 12 = 0"},
   {"name": "win_back", "source": "churned", "target": "active", "eligible": "periods_in_state <= 12"},
   {"name": "seats", "role": "endogenous", "decrease": {"eligible": "seats > 1"}}
   ```

   A condition may name the account attributes, `periods_in_state` (periods since the unit entered its state; the
   cohort age since the entry into its anchor for an entry-cohort basis) and `lines` (the account's lines at period
   start), and for a line-unit item also the line attributes and the non-lookup terms. An event counted per account
   that depends on the account's lines (a seat cut needs a line with more than one seat, a product add needs a product
   the account does not hold yet, a migration needs a line of the product migrated) is a line test, a SLayer aggregate
   over `line_periods`, naming a line attribute, a non-lookup term, `value` (the line's value at period start) or `*`:

   ```json
   {"name": "line_added", "eligible": "count_distinct(line_periods.product) < 3"},
   {"name": "migration",
    "eligible": "count(line_periods.*) FILTER (WHERE line_periods.product = 'legacy' AND line_periods.value > 0) > 0"}
   ```

   Ask for such a rule wherever the unit is the account: without it the population is the item's default (every
   account in a valued state, or for a term, an attribute or the stopped line change, every such account with a line),
   and the incidence is diluted by accounts that never could. An account that enters a transition's source state during
   the period is in its population too, judged at period start with `periods_in_state` 0 (for an entry-cohort basis,
   its cohort age, which is the age since its anchor entry when the transition names an anchor): ask whether such an
   account can take the event in the same period (can a new customer cancel in its first month?), and write the
   condition so it says so. A term's two directions are separate events, declared as
   `increase` and `decrease`. Default: no condition, everyone in the source state is eligible.
2. **The unit of each event:** whether the business decides it per account or per line. A source may draw one event
   per account and period and then pick a line (one cancellation request cutting several lines); that event is per
   account. Set `"unit": "account"` on the stopped line change, a key attribute or a term direction. A transition and
   the added and migration line changes are always per account. Default: `line`, or `account` for an account
   attribute.
3. **Choice terms:** for each endogenous key attribute (tier, product), its options, whether they are ordered, which
   options are available to whom and when (by product, currency, date), and whether a change ever skips an option.
   Declare ordered options in order: `{"name": "tier", "role": "endogenous", "options": ["basic", "pro"]}`; a value
   outside them is then refused. Write availability as the attribute's `eligible`. Default: unordered, every option
   available.

## 4. What the source records

These answers decide whether the split can be computed from the source at all; record them in the assumptions list
and tell `map-source` about them.

1. **History of each choice and quantity:** does the source hold each choice (tier, product) and quantity (seats)
   at the grain needed, or only its current value repeated on every row? A column of unknown meaning repeated daily
   is not a history. Default: assume a history, and say which columns it rests on.
2. **Price terms of each line:** are the list price, discount and other price factors of each line in the source, or
   only their types? Without them, the formula's prices are estimates. Default: the price list's values, with the
   discount as recorded.
3. **Changes and their causes:** are individual changes recorded with their causes, or only period snapshots with a
   list of logged drivers? Snapshots read at period grain net a change undone within the period. Default: snapshots,
   read with `period_steps=True`.

## 5. Output

- The machine file, loading without errors, with `role`, `eligible`, `unit`, `increase`, `decrease` and `options`
  where the answers set them.
- The declared assumptions, one per unanswered question: the question, the default taken and what it does to the
  split (for example: "Annual payers' cancellations: no rule given; every active account counts as able to cancel,
  so the churn rate of annual payers is diluted outside their renewal month").

Then run `map-source` with the machine file.
