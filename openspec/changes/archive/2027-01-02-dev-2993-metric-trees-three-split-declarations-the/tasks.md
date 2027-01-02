## 1. Probe

- [x] 1.1 Probe on a scratch facts store, through SLayer only, the query shapes planning did not run: `takings` related to `cohort_periods` by account, membership key and period with memberships without entry; the cohort filter `state = <anchor> AND (source IS NULL OR source = <source>)` with a unit stage keyed by account, membership key and period; a grouping field read at `cohort_periods.account_periods.<field>` and `line_periods.account_periods.<field>`; a count over `line_periods` for an account without lines giving 0. Planning already ran: a saved metric read in a unit stage on all four population datasets, line totals staying whole, a `by` attribute through the lines, a field on `account_periods` as a dimension, and SLayer refusing a `line_periods` field outside an aggregate. A shape SLayer cannot express is a stop: present it to the user, do not write raw SQL. Verified by the probe's output recorded in a handoff comment on DEV-2993.

## 2. Tests first

- [x] 2.1 Write failing tests for every scenario added or changed in the `state-machine` delta (anchor, `line_periods.<name>` names, the reserved name) in `tests/test_state_machine.py`; verified by the tests failing for the missing behaviour only.
- [x] 2.2 Write failing tests for the `ledger` delta (anchored cohort sizes and counts, entry period after re-entry, entry and transition in one period, no anchor entry, the anchored path step) in `tests/test_ledger.py`, with a builder for a machine with `expired`, `trial_expiry`, `late_conversion` and the optional routes `lead → expired` and `expired → trial` in `tests/builders.py`; verified as 2.1.
- [x] 2.3 Write failing tests for the `period-facts` delta (eligibility metrics, line tests on each population dataset, memberships of an anchor, memberships without entry, both in one period, the membership key on takings, grouping fields and their refusals) in `tests/test_facts.py`, with a helper that writes `meta` fields into a test store in `tests/stores.py`; verified as 2.1.
- [x] 2.4 Write failing tests for the `factor-split` delta (conditions on the account's lines, the anchored population, shared anchors, the cohort without entry and its age condition, the cohort table, grouping by a field alone and with an attribute, a line-unit item and an arrival by a field) in `tests/test_factors.py`; verified as 2.1.
- [x] 2.5 Write failing tests for the `metric-tree-generation` delta (cut by a field with facts, through a split, without facts, with other facts, an unknown cut, the `(none)` cohort node) in `tests/test_trees.py`; verified as 2.1.
- [x] 2.6 Align the existing tests that pin what this change replaces, and nothing else: the `eligible__<item>` field read in `tests/test_facts.py` (`eligibility`, `test_eligibility_field`, the no-condition and entrant tests) becomes the saved metric read in a unit stage, and any test reading `cohort_periods` or the takings' cohort relationship by state and entry period uses the membership key; verified by those tests failing only for the missing behaviour.
- [x] 2.7 Write failing tests for the line-value scenarios in `tests/test_state_machine.py` and `tests/test_facts.py`; verified as 2.1.
- [x] 2.8 Write a failing test for the scaffold scenario and the two mapping-entry scenarios in `tests/test_scaffold.py`; verified as 2.1.

## 3. Machine and ledger

- [x] 3.1 Add `Transition.anchor` with its load-time refusals, and read `line_periods.<name>` as one qualified name in `condition_names` and `_check_event`, with `line_periods` reserved and `value` allowed after `line_periods.`, in `models.py`; verified by the tests of 2.1.
- [x] 3.2 Make `cohort_states` the anchor states, record every entry into one, book an entry-cohort transition with its anchor's last entry or none, and make `CohortTransitionCount.entry_period` optional, in `ledger.py`; verified by the tests of 2.2 and the existing ledger tests.

## 4. Facts

- [x] 4.1 Save each declared condition as the metric `eligible__<item>` on its population dataset, with the `account_periods.line_periods.` path on `state_periods` and `cohort_periods`, drop the boolean fields, and check each condition by running its unit stage, in `facts.py`; verified by the "Datasets over the facts" tests of 2.3.
- [x] 4.2 Write `cohort_periods` per membership with the `cohort` key, `state` as the anchor and `source`, including memberships without entry, put `cohort` on the takings of entry-cohort transitions, and relate the two by account, `cohort` and period; verified by the "Period-start tables" and taking tests of 2.3.
- [x] 4.3 Read the grouping fields from the source store's `meta`, refuse clashing names and unreadable expressions, save them on `account_periods` and record them in `Facts.fields`; verified by the "Grouping fields" tests of 2.3.
- [x] 4.4 Copy `meta.metric_trees` from the mapped dataset, or from the mapping entry, refusing both, onto the scaffolded contract dataset in `source/scaffold.py`; verified by the test of 2.8.

## 5. Split

- [x] 5.1 Run each item with a condition as a query list with the `units` stage, per design.md "Unit stage", in `factors.py`; verified by the "Conditions on the account's lines" tests of 2.4 and the existing strata tests.
- [x] 5.2 Take an anchored transition's population from its anchor's memberships and its memberships without entry, and emit the cohort without entry as a population and incidence pair with no entry period, in `items.py` and `factors.py`; verified by the "Items" and "Incidence" tests of 2.4.
- [x] 5.3 Accept the facts' grouping fields in `by`, read through the path to `account_periods`, as account-level attributes in `_adds_up`; verified by the "Grouping and association" tests of 2.4.
- [x] 5.4 Add `Split.cohort_table` with `CohortRow` and `CohortIncidence`, exported from `metric_trees`; verified by the "Cohort table" tests of 2.4.

## 6. Trees

- [x] 6.1 Name the cohort without entry `(none)` under a cohort-basis item in `factor_tree.py`; verified by the "Cohort without entry" test of 2.5.
- [x] 6.2 Add `facts=` to `movements_tree` and `drivers_tree`, cut by a grouping field from the facts, and refuse a field cut without facts, with other facts and an unknown name, in `trees.py` and `factor_tree.py`; verified by the "Per-attribute cut" tests of 2.5.

## 7. Example, docs and skills

- [x] 7.1 Extend the SaaS example per design.md "Example": both machine files, `accounts.csv`, `lines.csv` and `truth.csv` for the new account, the `size` field in the `meta` of `mapping.json`'s `account_changes` entry, with the store scaffolded again, and `saas_tree.py` printing the cohort table of `trial` and one item by `size`; verified by `uv run python examples/saas_tree.py` running and showing a `line_added` cell per stratum, the `late_conversion` cohorts and the cells by `size`.
- [x] 7.2 Regenerate `tests/golden/saas_tree.txt` and `tests/golden/factors.txt` and update `tests/test_example.py` for the new declarations; verified by the example tests passing.
- [x] 7.3 Update `docs/factors.md` ("Items and shapes", "Declaring the split", "Grouping and association", "The facts", "Worked example") and every figure from the example's output in `docs/` and `README.md`, with `value` named among what a line test reads; verified by each quoted figure matching the regenerated output.
- [x] 7.4 Update `skills/declare-machine/SKILL.md` (line rules in "who can act when", `value` named among what a line test reads, the cohort anchor) and `skills/map-source/SKILL.md` (grouping fields in the store's `meta`, and that the scaffold carries them from the mapped dataset); verified by the skills' examples loading as machine JSON and as a store dataset.

## 8. Gates

- [x] 8.1 Run the lint, the formatter, the type check and the tests in this change's local scope; verified by all four passing.
