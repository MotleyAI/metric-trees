## Context

See proposal.md for why. Today `read_steps` resolves every lookup, the FX rate included, onto every line step, adds a
first-of-day step per rate change, reads every attribute and the period-start states, and returns a `StepLog` that
the ledger keeps. Trees cut by an attribute look it up in that carried log. `read_rows` and `read_snapshot` build a
temporary DuckDB file and store to reach the same reader. SLayer is an optional extra. Dataset names default to the
contract's and can be overridden per call.

The shape this change moves to, stage by stage (diagram: https://claude.ai/artifact/9MQNsrRXe3myYXyRudkKUP):

1. `read_steps(storage=, machine=, as_of=, through=)` → `StepLog`: the change log with lookups joined in SLayer.
2. `compute_ledger(steps)` → `Ledger` in each account's currency, holding results, the machine and `as_of`.
3. `translate_ledger(ledger=, storage=)` → `Ledger` in the reporting currency. Optional. One SLayer query joins each
   account's currency to its rates; the entries are matched to those rates in memory.
4. `group_causes(ledger=, grouping=)` unchanged; queries nothing.
5. `movements_tree` / `drivers_tree(ledger=, cut=, storage=)`: a cut queries its one attribute.

The rule behind every stage: a stage that needs source data queries the store itself, as of the ledger's date, and
nothing carries source rows for a later stage.

## Goals / Non-Goals

**Goals:**
- Formula, booked value, attribution and residual in the account's own currency; the rate only in translation.
- Each stage reads what it needs through SLayer when it needs it; the ledger carries results only.
- One way to read a source: a store over a database. No temporary store, no optional extra, no name overrides.

**Non-Goals:**
- More than one reporting currency in one translation, or triangulation through a third currency.
- A currency that changes during an account's life; a currency per line.
- Rates multiplied instead of divided (one direction, documented).
- Revaluation entries per rate-change date (approved scope change: one per period).
- Display labels for causes (`fx_changes` is shown as is).
- A `translate` CLI command.

## Decisions

Every decision taken while planning, with who took it.

1. **Currency is an account attribute named by the machine** (user). Options: an attribute name on the machine; a
   literal code per machine definition (one machine per currency, then a merge of ledgers); a currency per line.
   Taken: the machine names an account-level attribute; one code per account, shared by its lines. Validated at
   construction (declared, account level).
2. **Rates are one fixed-shape dataset that no machine declares** (user). The rate table leaves `machine.tables`; the
   contract gains `fx_rates` whenever the machine names a currency.
3. **Translation queries the store itself** (user). Options: rate rows read with the steps and carried on the
   `StepLog`; rates resolved onto each step in the spine; translation querying the store. Taken: translation queries
   the store as of `ledger.as_of`. `read_steps`, `StepLog` and `compute_ledger` know nothing of rates.
4. **Revaluation per period, not per rate-change date** (user; changes the issue). Per account, line and period:
   `fx_changes = closing ÷ rate(period's last day) − opening ÷ rate(day before the period) − Σ entries ÷ rate(their
   date)`, dated the period's last day with seq 0. Totals equal the per-date version exactly; per-date entries would
   cost one step per line per rate change. Step-level ground truth for revaluation is compared per period.
5. **Rows and snapshot inputs removed with the temporary store** (user). CSV rows are loaded into DuckDB as a
   separate step; then it is just another database.
6. **Fixed contract dataset names, no `Source` object** (user). A second machine over the same database uses its own
   directory of YAML files. The `accounts=`, `lines=`, `tables=` arguments go.
7. **Transform templates stay; `snapshots_to_changes` added** (user). The templates only splice names and column
   lists into fixed queries; they enforce the as-of and tie rules once for every source.
8. **SLayer is a required dependency** (user). The extra, the import guard in `metric_trees.source` and the
   base-install tests go.
9. **The ledger carries results, the machine and `as_of`, not the step log** (user). A cut queries the store for
   its one attribute; `Ledger` gains `machine`, `as_of` and `translated` and loses `steps`.
10. **The revaluation cause is a fixed, reserved `fx_changes`, role exogenous** (user). It gets its own `CauseKind`,
    so grouping and the `term` rule label it by sign. Named in snake_case like every other cause; a prettier label
    can come with display labels later.
11. **An optional `through` on the read** (user). Without the rate as a step, a trailing period in which only rates
    move would be lost. `through` extends the periods to the one containing it; default is the last change; a
    `through` before the last step is refused.
12. **`fx_rates` holds `currency`, `valid_from`, `rate`, optional `recorded_at`; the rate in effect is picked in
    memory** (user; changes the issue, which kept a derived end). Period ends are not in the store, so an as-of join
    in SQL would need a generated calendar; a sorted list per currency and "last row on or before" is enough. The
    dataset needs no `valid_to` and no range key.
13. **The reporting currency is not named** (user). An account in the reporting currency needs a rate row of 1; a
    missing rate is refused. A name could disagree with the data and nothing could detect it.
14. **Snapshot rows are dated as given; a line stops at its account's next snapshot** (user). The transform stays a
    plain query with no grain or date arithmetic. Today's refusal of a snapshot dated off a period start is dropped;
    when an account's own snapshots skip a period, a missing line stops at the account's next row.
15. **`through` picks the last period; periods are whole** (codex). A change or a rate move after `through` inside
    that period is still in it, and the closing uses the rate on the period's last day. Rates are filtered on
    `recorded_at` only, so future-dated rates count like scheduled changes.
16. **The CLI keeps the `StepLog` it read for its summary** (codex), since the ledger no longer carries it; `read`
    gains `--through`.
17. **`snapshots_to_changes` entry shape** (codex): `name`, `dataset`, `keys`, `levels`, `date`, optional
    `recorded_at`, optional `within` = {`dataset`, `keys`, `date`, optional `recorded_at`}. `within.keys` pair in
    order with the first of `keys`. Account snapshots use no `within` and get no `stopped` field; line snapshots use
    the account snapshots as `within`. Validation and chaining as for the other transforms; the `within` dataset
    must be in the store or an earlier transform.
18. **Snapshot edge cases are specified** (codex): mid-period dates kept, gaps stop at the parent's next row, ties
    pass through to the reader, with `recorded_at` only the latest-recorded rows per keys and date are kept (as
    intervals → change log does), nothing stops after the parent's last snapshot, a parent row recorded after
    `as_of` gives no stop.
19. **Every spec the plan contradicts gets a delta** (codex): `slayer-source`, `event-log`, `state-machine`,
    `ledger`, `metric-tree-generation`, `source-transforms`, `cause-grouping`, `ledger-comparison`.
20. **Export surfaces updated** (codex): `read_rows`, `read_snapshot`, `AccountSnapshot`, `LineSnapshot`,
    `PeriodState` leave `metric_trees/__init__.py` and `source/__init__.py`; `translate_ledger` and
    `SnapshotsToChanges` / `snapshots_to_changes` join them.
21. **Per-line rebuild from entries is tested on every line event** (codex). Each step's shares plus its residual sum
    to that line's change, so a line's running entry sum is its local value. Tests cover migration, stop and re-add,
    valued to unvalued and back, booked values on those steps, and a line with no entries in a period.
22. **`fx_changes` is tested through every consumer** (codex): drivers tree, the three movement rules, and
    `group_causes` with a transition and a non-transition co-member.
23. **Rates dataset named `fx_rates`, not `rates`** (default). `docs/conventions.md` reserves "rate" for a proportion.
24. **`check_store` requires `fx_rates` when the machine names a currency; ties and nulls reported like a lookup
    table's; a machine table named `fx_rates` is refused** (default).
25. **Period-start states derived in memory** from the account changes; the day-ends query, `PeriodState` and
    `StepLog.states` go (default, from "iterate in memory").
26. **Translation refusals** (default): no currency on the machine; a grouped or translated ledger; an account with
    entries whose currency is null or changes; a non-zero amount needing a rate before the currency's first row; a
    rate ≤ 0. Each names the account, code and date. A rate is needed only where the amount is non-zero, so an
    account's zero opening in its first period needs none.
27. **Order of causes** (default): `fx_changes` goes immediately before `residual`.
28. **Tests build stores through a test-only helper** (default) that loads rows into DuckDB and scaffolds a store,
    replacing the rows input inside `tests/`.
29. **`fx_changes` sums within 1e-9 of zero book nothing** (default), as grouping does.
30. **Each account's rates come from one SLayer query; the ledger stays in Python** (user). Options: (A) one query
    joining the account changes' currency to `fx_rates`, entries matched to the rates in memory; (B) the ledger as a
    dataset in the store, so translation and cuts are SLayer queries over it; (C) the whole ledger computed in SLayer,
    Shapley included (by enumeration over every input, or analytically through the multilinear extension). Taken: A.
    The join of two source datasets belongs in SLayer, but the entries exist only in memory, and SLayer queries
    nothing held in memory. B would either write to the source database or recompute the ledger for every query
    built on it; B and C move stateful logic (migration, cohorts, the period calendar) into generated SQL and lose
    the errors that name an account, line and date. Analytical Shapley does not help: the mixed-key lookup rows it
    needs are the expensive part either way. Worth revisiting only if a step log is too large to read into memory.
31. **The rates query's shape** (default; corrected by codex). Two stages of one query, both sides as of
    `ledger.as_of`: distinct (account, currency) from `account_changes`, then left-joined to `fx_rates` on the
    currency with no distinct, giving account, currency, `valid_from`, `rate` and `recorded_at` when the dataset has
    it. The left join returns an account with a null currency, or whose currency has no rate row, so translation
    refuses it by name; a currency that changes shows as two codes for one account; a rate tie shows as two rows with
    the same account, currency and `valid_from`, refused naming them. Built in `source/queries.py` and run through
    the reader's runner.
32. **Currency read as of the ledger's date, a negative rate, and how "One query" is observed are specified**
    (codex). A currency change recorded after `as_of` is not seen; a negative rate is refused like a zero one; the
    test wraps the reader's `Runner.run`, asserts one call, and checks the rows it returned for the fixture.

## Risks / Trade-offs

- [The ledger can no longer be cut or translated without the store it came from] → by design; a ledger is a result.
  The as-of date it carries makes a later query see what the read saw.
- [Store and translation queries could see different rows if the store changes between them] → both read as of the
  ledger's date; only rows recorded without `recorded_at` after the read could differ, as for any two reads today.
- [Floating error in the running per-line sum] → the revaluation absorbs it into `fx_changes`, and roll-forwards
  are checked with the existing tolerance.
- [The goldens may move] → `fx` becomes `fx_changes` and the `currency` leaf disappears; any change of an amount is
  a defect, and the golden diff is reviewed before it is accepted.
- [Large test migration from the rows input] → the test helper keeps the builders' signatures where it can, so most
  tests change only their imports.

## Migration Plan

Breaking for callers: install without `[slayer]`; drop the name overrides and use the contract names; load rows into
a database instead of `read_rows`; map snapshots through `snapshots_to_changes`; pass `storage=` to cut trees; move a
rate out of the formula, name the currency attribute, and call `translate_ledger`. No data migration: a machine that
keeps a rate lookup still works unchanged.
