## Context

The repo has Pydantic models only: `StateMachine` (value = product of terms), `LedgerEntry`, `RollForward` (`models.py`), and `MetricTree` with roles, scenarios and partitions (`tree.py`). There is no logic. See proposal.md (Why).

Constraints:
- The repo is public, so examples and fixtures are generic SaaS.
- Pydantic v2 models, never dataclasses; pydantic is the only runtime dependency.
- Every `src/` change gets tests.

The external simulator (rentman-mock-data, DEV-2906) hands over:
- level-carrying account and line intervals;
- dated price and FX tables, where FX rates can be backdated (`recorded_at`);
- a per-event ground truth that is sequentially attributed and gross, with FX at seq 0 on its date.

## Goals / Non-Goals

**Goals:**
- One code path from dated intervals to ledger to trees to evaluation to display, with snapshot input as a special case of event input.
- Every attribution exact and order-explicit: sequential where the order is known, Shapley within an unordered step.
- Causes derived from data (terms, lookup keys, dated tables), never from labels.

**Non-Goals:**
- **From the issue:** splitting nodes into stock × rate × value (design.md section 5); the hierarchical Bayesian baseline and the focusing procedure (sections 6–7); estimating influence edges; a YAML loader; storage in SLayer or Ossie.
- **Also excluded:**
  - plan (PL) and modelled (MD) providers;
  - attribution of inner formula nodes;
  - restatement diffs between two `as_of` runs;
  - an access-based (MRR) value measure;
  - the customer's booked-driver rules (they stay in rentman-mock-data).

## Module layout

| Module | Holds |
|---|---|
| `models.py` | Machine schema (initial, value, lines, attributes, tables, lookups, rate basis, grain), `LedgerEntry`, `PeriodEntry`, `RollForward` |
| `expression.py` | Parsing the value expression under a whitelist, and evaluating it |
| `events.py` | Interval and lookup row models, `EventLog` (as-of filter, then validation), snapshot conversion, the rows loader |
| `duckdb_loader.py` | The optional `duckdb` extra's reader (imports `duckdb` at module top; importing it without the extra raises a clear error) |
| `ledger.py` | Steps, attribution (sequential, Shapley), migration, residual, periods, roll-forwards, period entries, counts |
| `movements.py` | The `event`, `term` and `account_net` rules |
| `trees.py` | Movements and drivers tree generation, cuts, the actuals series |
| `baselines.py` | The `BaselineProvider` interface, `PreviousPeriod`, `PreviousYear` |
| `evaluate.py` | Leaf scenario resolution, roll-up, flags, refusals |
| `display.py` | The plain-text renderer |
| `compare.py` | Ground-truth rows, cause mapping, atomic and aggregate comparison |

## Risks / Trade-offs

- **[Shapley cost is 2ⁿ evaluations per step]** → n is only the inputs changed in that step: usually 1 with sequenced events, a handful with snapshots.
- **[An unrelated same-day stop and add are labelled a migration]** → migration is opt-in per machine, and both legs keep their amounts.
- **[The `account_net` default follows the customer's monthly convention]** → it only relabels movements, never causes. The other rules are one argument away.
- **[`initial` is required, which breaks existing machine fixtures]** → `tests/test_models.py` fixtures are updated to declare it; no published users yet.
- **[Floating-point error in roll-forwards]** → the existing `RollForward.tolerance` applies, and tests use exact-in-binary fixture values where possible.

## Migration Plan

No deployed users. Existing machines add `initial` and keep their meaning otherwise: a default product value and string attributes.

## Decisions

1. **Value formula.** Options: one product (finer entity), sum of products, or an arithmetic expression. Taken: an expression parsed with Python's `ast` under a whitelist (+ − × ÷, unary minus, constants, terms, `coalesce`). It writes DEV-2906's formula directly, including `1 − discount`, division by the rate, the additive adjustment and overrides; the alternatives lose causes or double counts. (user)
2. **Attribution inside a step.** Sequential in (date, seq) order when known; an exact Shapley split over the changed inputs within an unordered step. Flat Shapley depends only on the function, not its spelling; a hierarchical split by formula node does not. (user)
3. **Ledger input.** Options: period snapshot only, events only, or the event log as source of truth. Taken: dated level-carrying intervals plus dated lookup tables, with snapshots, intervals and the ledger as views; a snapshot enters as unordered steps at period ends. This matches DEV-2906 per event and derives tier, price-list and FX causes. (user)
4. **Movement classification.** Options: gross per event only; net and per-term only; or three selectable rules. Taken: `event`, `term` and `account_net` (default), each summing to closing − opening. (user)
5. **Undeclared state pair between consecutive intervals.** Options: refuse, unique shortest path, or a synthetic cause. Taken: refuse with an error naming the account, date and pair; the machine is the contract. (user)
6. **Leaf scenario with no provider.** Options: missing and flagged, a silent PP fallback, or a labelled fallback. Taken: missing and flagged, with a per-run override (one scenario or a map per leaf). (user)
7. **Mixed baselines.** Options: own scenario plus a scenario gap, hybrid roll-up, or a two-stage bridge. Taken: baselines defined at the leaves and rolled up (parent = Σ children), because providers for every node at every level are unwieldy and leaves are heterogeneous by design. (user)
8. **Baseline set on a node with children.** Options: refuse, ignore, inherit, or fill gaps. Taken: refuse; baselines are prohibited on non-leaves for now. (user)
9. **Ground-truth check in a public repo.** Options: a comparator here run there, a sanitised sample here, or a generic simulator here. Taken: the comparator and generic tests here; the real-sample test in rentman-mock-data. (user)
10. **Rate convention.** Options: declared basis plus counts, period stock everywhere, or document only. Taken: `rate_basis` per transition (`period_stock` default, `entry_cohort`), with counts, stocks and cohort tables computed; no rate nodes. (user)
11. **Backdated rows.** Options: an optional `as_of` cutoff, accept but ignore, or don't model. Taken: an optional `recorded_at` on rows and an optional `as_of`; the default is latest knowledge. (user)
12. **Display.** Options: plain text, `rich`, or plain plus a `rich` extra. Taken: a plain-text tree in the standard library, with golden tests. (user)
13. **Initial state.** Options: a declared initial state, or a first interval in any state with a synthetic `entry` cause. Taken: a required unvalued `initial` state, so every first interval is a declared transition. (user)
14. **Loader.** Options: rows of mappings, a DuckDB extra, or Parquet via pyarrow. Taken: rows of mappings plus a `metric-trees[duckdb]` reader for a documented layout. (user)
15. **Entity grain.** Options: account with lines, line plus parent key, or line alone. Taken: the account is the entity with an optional `lines` block (per-line expression, line changes); no `lines` means one implicit line. (user)
16. **Migration.** Options: a declared same-day rule, never derive, or an explicit link. Taken: an opt-in `lines.migration`, meaning a stop and a start on one account at the same date. (user)
17. **Booked value differs from the formula.** Options: a residual cause, refuse, or ignore the booked value. Taken: a `residual` entry, so the roll-forward closes on booked figures. (user)
18. **Grain.** The existing `grain` field gets calendar `month`, `quarter` and `year`. PY means the same period a year earlier; other grains are refused. (default)
19. **Product-only machines.** An omitted `value` means the product of `value_terms`, so existing machines keep their meaning. (default)
20. **Lookup-driven causes.** A key-attribute change is booked to the attribute's name and role; a dated table's change under unchanged keys to the table's name and role. (default; follows from 3)
21. **A step with a state change and term changes.** The whole change goes to the transition, as design.md section 4 says. (default)
22. **Value date.** Intervals' `valid_from` is the value date; DEV-2906 maps its `value_date` to it, as its contract proposes. (default)
23. **Same-day order of dated-table steps** (FX) relative to entity steps: before them (seq 0). This matches DEV-2906's ground truth, can be reproduced from the interval and lookup tables, and needs no extra column. (default; confirmed by DEV-2906)
24. **Comparator basics.** Zero-amount truth rows are ignored; causes are mapped through `cause_map` (e.g. DEV-2906's `discount_started` and `discount_ended` → `discount_pct`). The comparison keys are set by entry 35. (default)
25. **Attributes stay compatible.** `attributes` become `Attribute` objects; plain strings are still accepted. (default)
26. **Default movement rule.** Options: `account_net` (the customer's and the vendors' monthly convention) or `term` (gross per cause). Taken: `account_net`. It only relabels movements; every cause keeps its own split amount, so the customer's one-driver-per-record attribution is not adopted. (user)
27. **Ledger grain.** Codex: the issue's one entry per entity × period × cause clashed with event-grain entries. Taken: event-grain `LedgerEntry`, plus a canonical `PeriodEntry` aggregation per account × line × period × cause that trees and roll-forwards consume. (codex)
28. **`as_of` before validation.** Codex: validating before filtering can reject a valid historical view. Taken: filter first, then validate. A dated lookup row applies until the next visible row's `valid_from`, and its stored `valid_to` is ignored. (codex)
29. **Period boundaries.** Codex: the convention was undefined. Taken: periods keyed by start date, half-open intervals and periods, opening and closing defined by steps before the boundaries, snapshot steps on the period's first day, plus boundary tests for month, quarter and year. (codex)
30. **Residual at state changes.** Codex: the residual double-counted at a state change. Options: the booked change to the transition, or the formula change to the transition plus a residual. Taken: the whole booked change goes to the transition, with residuals only in in-state steps, per design.md section 4. (user, codex)
31. **Zero versus missing baseline.** Codex: an absent cause or segment made its parent's baseline missing. Taken: actuals cover every generated leaf and segment over the data range, with 0 where nothing was booked; None only outside the data range. (codex)
32. **Cut edge cases.** Codex: null values and lines that start and stop inside one period were undefined. Taken: a reserved `(none)` segment, the first-value rule (covering such lines), and tests that segment totals equal the node. (codex)
33. **Same-date lookup rows.** Codex: same-date lookup changes were ambiguous. Taken: the latest visible `recorded_at` wins per table, keys and `valid_from`; identical duplicates are refused; all table changes on a date form one step before every entity step, split by Shapley if several. (codex)
34. **Migration movement.** Codex: labelling multi-leg migrations was ambiguous. Taken: each leg keeps its own amount; under `event` every leg shares the group's net-sign label; a test covers several legs of unequal value. (codex)
35. **Comparator modes.** Codex: summing over seq hid a wrong sequential split. Taken: `atomic` (the default, keyed with seq) and `aggregate` (summed over seq). (codex)
36. **One-cause role nodes.** A sum with one operand is allowed (an identity), so a role with one cause keeps its node; roles with no causes are left out. (user)
37. **Ordering.** Role nodes follow the Role enum (exogenous, controlled, endogenous, unspecified). Causes follow `StateMachine.causes`: transitions, line changes, non-lookup terms, key attributes and dated tables, each in declaration order, then `residual`. Cut segments sort by value with `(none)` last and display before child metrics. A parent shows a scenario only when all its leaves share it. (default)
