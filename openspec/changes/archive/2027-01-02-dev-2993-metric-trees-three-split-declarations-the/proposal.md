## Why

Planning the first customer's split check (DEV-2972) found three things a machine cannot declare for the factor
split (DEV-2971): a rule about an account's lines where the event is counted per account, a cohort that starts at
an earlier state than the transition's source, and a grouping by something the source does not record, such as the
size of the account. Without them N overstates who could act, a conversion curve is cut in two on different bases,
and the split cannot be read by account size.

## What Changes

- An account-unit `eligible` condition may aggregate over the account's lines at period start, written as a SLayer
  aggregate over `line_periods`, for example `count(line_periods.*) FILTER (WHERE line_periods.seats > 1) > 0`.
- **BREAKING** The facts' store holds each declared condition as a saved metric `eligible__<item>` on the item's
  population dataset, in place of a boolean field; an item without a condition has none. The split reads it in a
  stage with one row per population unit.
- A transition with the entry-cohort basis may name an `anchor` state. Its cohorts are the entries into the anchor,
  shared by every transition anchored there, and `periods_in_state` is the age since that entry.
- An account in such a transition's source state that never entered the anchor is counted in a cohort without an
  entry period; its takings fall in that cohort's cells.
- **BREAKING** `cohort_periods` is keyed by a membership key, which `takings` carries, in place of the state and
  entry period.
- `Split.cohort_table(anchor)` gives, per group, period and entry period, the cohort's size and each sharing
  transition's takers and incidence.
- Fields declared in the source store, under `meta.metric_trees.account_periods.fields` of `account_changes`, are
  copied onto `account_periods` in the facts' store. `split(by=...)` and a tree's `cut` accept them like attributes;
  a tree cut by one reads the facts, through its split or a new `facts=` argument.
- The scaffold copies `meta.metric_trees` from the dataset a mapping names onto the contract dataset it writes, so
  grouping fields are declared once, in the source's semantic model.
- `docs/factors.md`, the `declare-machine` and `map-source` skills and the SaaS example cover all three; the example
  declares one of each and prints them.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `state-machine`: a condition may aggregate over `line_periods` where the unit is the account; a transition with
  the entry-cohort basis may name an anchor.
- `ledger`: entry cohorts and a booked transition's entry period follow the anchor; an account that never entered
  it has no entry period.
- `period-facts`: conditions as saved metrics; cohort memberships per anchor, memberships without entry and the
  membership key; grouping fields copied from the source store.
- `factor-split`: conditions on the account's lines; the population and incidence of an anchored transition; the
  cohort table; grouping by a field of the facts.
- `metric-tree-generation`: a cut by a grouping field read from the facts; the cohort without entry under a
  cohort-basis item.
- `slayer-source`: the scaffold carries `meta.metric_trees`.

## Impact

- Code: `models.py` (anchor, name checking of `line_periods.<name>`), `ledger.py` (anchor entries), `items.py`,
  `facts.py` (saved metrics, cohort memberships, grouping fields, `Facts.fields`), `factors.py` (unit stage, cohorts
  without entry, grouping fields, `cohort_table`), `factor_tree.py`, `trees.py` (`facts=`, cut by a field), `source/scaffold.py` (`meta.metric_trees`).
- API: `Transition.anchor`, `Split.cohort_table`, `facts=` on `movements_tree` and `drivers_tree`, `Facts.fields`.
  Facts written before this change must be written again.
- Example: a state `expired`, two transitions, one fixture account, a line test and a `size` field; goldens and the
  figures in the docs are regenerated.
- Docs and skills: `docs/factors.md`, `skills/declare-machine/SKILL.md`, `skills/map-source/SKILL.md`, `README.md`
  where it shows the example's output.
