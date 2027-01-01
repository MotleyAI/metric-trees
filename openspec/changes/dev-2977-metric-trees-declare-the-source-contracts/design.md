## Context

`src/metric_trees/source/queries.py` builds the reader's SLayer query lists. Today every join is a joined population
with an `on` string:

| Join | Where | Shape |
| -- | -- | -- |
| step key → line / account row in effect (`_in_effect`) | `entity` stage, event spine, period levels | to-one |
| step → lookup table row (`_band`, `_band_at_end`) | event spine, period levels | to-one |
| account row × the account's lines | `account_keys` | fans |
| span × table rows starting inside it | `table_steps_i` | fans |
| step × table rows at either key (`_band`, `_band_at_end`, `_band_at_start`) | key mixes | fans |
| currency code × its rates | `currency_rates` | fans |

The symptom (DEV-2976's keyless dated table at period grain) is one instance of a structural cause: the in-effect
test is restated per join and per grain, so the copies must agree by hand.

Probes on SLayer 2.7.0 and on `main` (f9d54794a), with a throwaway DuckDB store, established:

- A query-scoped relationship (`extensions: [{"dataset": <stage>, "relationships": [...]}]`) declared on a stage can
  read the stage's own fields in its condition: a bare name reads the source stage, `<relationship name>.field` the
  target. So the instant can be a stage field.
- A dimension read across a hop SLayer cannot prove to-one is refused under `distinct_dimension_values: false`.
  Declaring `cardinality: many_to_one` makes a condition-only or stage-to-stage hop readable. `trusted: true` skips
  de-duplication, i.e. it is a plain join.
- A fanning hop (either-key mix, with any declared cardinality) is refused under `distinct_dimension_values: false`.
- Testing the period's last day against `valid_from` / `valid_to` returns the rows of today's `date_trunc` band, for
  date-typed fields.
- A relationship must not be named like its target stage (the condition's qualifier then fails to bind). An edge with
  no key pair and no condition is refused, so a keyless undated table's edge needs a constant condition.
- A stored relationship takes its key pairs from one dataset, and a lookup table's keys may mix account-level and
  line-level attributes, so neither contract change log can carry the stored edge. A stored dataset holding both
  levels must be query-backed, and a hop onto a query-backed dataset is not recognised as an interval hop
  (DEV-2831); nor can a range key be bounded by `(date, seq)` (DEV-2978).
- A query-backed dataset saved through `SlayerClient.create_dataset` is stored with generated, typed fields; saved
  through `YAMLStorage.save_dataset` it is stored with none (DEV-2980). A dry-run query serves `column_types` for
  either, with no database behind the datasource.

A throwaway spike of the relationship restructure passed the full suite on 2.7.0 (730 passed, 1 xfailed), as did a
spike of the scaffold saving through the client.

## Goals / Non-Goals

**Goals:**

- One definition of each to-one join, used at event and period grain and for every table shape.
- One spelling of the in-effect test.
- Contract datasets held to the contract's field types.

**Non-Goals:**

- Storing the relationships in the semantic model (DEV-2979).
- Any change to what a conforming store reads: the step log, combinations, ledgers and goldens stay identical.
- Turning the fanning joins into relationships.
- Changing `check_store`'s other checks, the contract's fields, or `examples/saas/store` beyond what the scaffold now
  writes for it (expected: nothing, its datasets are SQL-backed).

## Decisions

1. **Base on DEV-2976** `(user)`. The issue names the period-grain joins, which existed only there. Its branch was
   merged in; PR #8 has since landed and `origin/main` is merged.

2. **Query-scoped relationships now, stored ones in DEV-2979** `(user)`: the user delegated the choice between
   query-scoped edges and a stored step-levels dataset. Query-scoped was taken because the stored step-levels dataset
   would change the store contract now and again when DEV-2979 replaces it with a levels-as-intervals dataset;
   query-scoped leaves stores untouched, so the contract changes once. Rejected: stored edges on the contract change
   logs (cannot express mixed-level keys, so the join would be defined twice).

3. **One instant per step** `(default)`. Step rows carry `instant`: the step date at event grain, the period's last
   day at period grain, computed once where `period_keys` buckets dates. A period row's `date` stays the period
   start. Alternative: keep the `date_trunc` condition with a declared cardinality, i.e. two spellings of one test.

4. **In-effect edges** `(default)`. One builder for step keys → `lsp` / `asp`: key pairs on `account` (and `line`);
   at event grain the `(date, seq)` test against the row's and its successor's key, at period grain
   `instant >= date and (next_date is null or instant < next_date)`; inner for lines, left for accounts. Used by the
   `entity` stage and both levels stages.

5. **Levels stage, then lookups** `(default)`. A lookup edge's key pairs must come from one stage, so a levels stage
   (`step_levels`, `period_levels`) first materialises the step key, `instant`, state, stop flag, terms, booked value
   and every attribute of both levels through the in-effect edges, over a plain population. At period grain it also
   computes `prev_stopped`. The next stage reads each lookup table through its edge and, at period grain, applies the
   `prev_stopped` filter; the `LAG` is therefore always computed before the filter.

6. **Lookup edges** `(default)`. One builder per table: key pairs on the table's keys; for a dated table
   `instant >= valid_from and (valid_to is null or instant < valid_to)`; for a keyless undated table a constant
   condition. The same definition at both grains.

7. **Every edge is `many_to_one`, `trusted`** `(default)`. The span stages and undated tables carry no key SLayer can
   prove, and the reader refuses tied rows before reading. `trusted` keeps today's plain-join behaviour: an overlap
   still fans out into a repeated step and is refused.

8. **Fanning joins stay joined populations** `(default)`: `account_keys`, `table_steps_i`, the key mixes (event,
   period end, period start) and `currency_rates`. SLayer refuses a dimension across a fanning hop when it lists one
   row per population row. This answers the issue's either-key question: the mix fits a relationship only with
   distinct rows and a null filter standing in for the inner join, and the period-start variant ranks fanned rows,
   which that form cannot express. Their conditions are built from the shared band function and `_all`;
   `_band_at_start` is restated on plain dates: in effect the day before the period, or starting from the period
   start up to `instant`.

9. **Explicit aliases** `(codex)`. Every field read through a relationship keeps an explicit alias, so the reader
   sees today's column names.

10. **Dates are dates** `(user)`. The period-end equivalence holds for date-typed fields and not for timestamps.
    Option taken: keep the single in-effect test. Rejected: testing against the next period's start at period grain,
    which is exact for timestamps but restores one spelling per grain.

11. **Conformance type check** `(user)`. The contract datasets are adapters for the reader's logic and are held to
    its types. `check_store` refuses a contract field served with another type: date fields a date, `seq` an
    integer, `stopped` a boolean, numeric fields any numeric type (decimals are read today), the rest strings.

12. **Types are read from a dry run** `(default)`. One dry-run query per contract dataset over its contract fields,
    comparing `column_types`. It covers a definition with and without declared fields in one path, reads no rows and
    needs no database. Alternative discussed with the user: stored types where present, a dry run otherwise; two
    paths for the same answer. The dry run takes its dialect from the datasource's entry in the store, so a dataset
    whose datasource the store lacks is reported as a problem and its types are not checked `(user)`.

13. **The scaffold saves a query-backed dataset through `SlayerClient.create_dataset`** `(user)`, so it is stored
    with its generated fields and types. A relation-backed dataset declares its typed fields itself and keeps the
    storage-layer save: on SLayer `main` the client save trial-executes a SQL source and refuses it when the database
    is absent.

14. **`motley-slayer` from git `main`** `(user)`, via `tool.uv.sources`; `uv.lock` records the commit.

15. **Remove the DEV-2944 xfail marker and workaround** `(user)`: on `main` the strict xfail
    `tests/test_scaffold.py::test_slayer_validation_of_the_fixture_store` passes.

16. **Profile the read and scaffold paths during implementation** `(user)`, before and after: the client save does a
    dry run per dataset, and the spiked suite took 76 s against 44 s (unmeasured noise included).

17. **More test cases** `(codex)`: several change rows on one date at period grain for lines and accounts; all three
    grains; a February and leap-year boundary; `valid_to` exactly on a period start; a stop followed by a
    reactivation; a stopped row whose lookup is unresolved; a keyless undated table with two rows (refused by the
    tie check); a test pinning each query's column names.

18. **`trusted` hides overlapping lookup rows** `rejected (codex)`. It is the reverse: `trusted` skips
    de-duplication, so an overlap still produces the repeated step the reader refuses; an untrusted edge would
    de-duplicate and hide it. `test_repeated_step_from_joins` (a dated table with every end NULL) passed in the spike
    with trusted edges.

19. **Timestamp exactness of the period test** `(codex)`, resolved by decisions 10 and 11: a timestamp-typed date
    field is refused by conformance instead of being read either way.

Issues filed on the user's instruction while planning: DEV-2978 (SLayer: a range key bounded by an ordered pair),
DEV-2979 (metric-trees: the stored form, blocked by DEV-2978 and DEV-2831), DEV-2980 (SLayer: storage-layer save
stores no fields for a query-backed dataset).

## Risks / Trade-offs

- [A store that is read today is refused for a field type] → intended (decision 11); the refusal names the dataset,
  field, expected and served type.
- [`motley-slayer` follows a moving branch] → `uv.lock` pins the commit; a later `main` can change behaviour only
  when the lock is updated.
- [The period's last day needs date arithmetic inside a stage] → probed on DuckDB as
  `date_trunc(grain, d) + INTERVAL n MONTH - INTERVAL 1 DAY` cast to a date; task 2.1 checks it is portable SLayer
  syntax before it is used.
- [Saving through the client is slower, or validates more than the storage layer did] → the spike passed the suite;
  profiling (decision 16) measures the cost.
- [The structure tests pin query internals] → they assert only what the issue asks for: which joins are
  relationships, that a table's edge is one definition across grains, and which joins remain explicit.

## Migration Plan

None for scaffolded stores. A hand-written store serving a contract field with the wrong type must cast it in its
dataset.

## Open Questions

None.
