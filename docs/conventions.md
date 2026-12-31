# Conventions: what we reuse and what is our own

Before fixing a representation for the state machine and the metric tree, we surveyed existing formats (December
2026). No format covers either one whole. This page records what was reviewed, what we took from where, and what
remains ours. The Pydantic models in `src/metric_trees` are the golden source; a YAML or JSON document is an
instance of them.

Most of the survey rests on secondary research. Checked against the source: the Activity Schema v2 spec, the
Fivetran `dbt_stripe` model docs, and package licences on PyPI. Everything else should be re-checked before it is
relied on, for example in a standards proposal.

## Summary

| Element | Taken from | Ours |
|---|---|---|
| Identity operators `sum`, `product`, `ratio`, `difference` | flyersworder `agentic-data-contracts` | |
| Influence edge `from`, `to`, `direction`, `confidence`, `evidence` | flyersworder `agentic-data-contracts` | `lag` |
| Document layout: `metrics[].decompositions`, `metric_impacts` | flyersworder `agentic-data-contracts` | |
| Split by a dimension's values | | `partitions`, with optional named `groups` |
| Role words `exogenous`, `endogenous` | Structural causal models, econometrics (Dynare `varexo` / `var`) | `controlled`, `unspecified` |
| Baseline codes `AC`, `PY`, `PL`, `BU`, `FC` | IBCS scenario notation | `PP` (previous period), `MD` (modelled) |
| Movements `new`, `expansion`, `contraction`, `churn`, `reactivation` | Growth accounting; billing-analytics vendors | |
| Opening + entries = closing | Accounting roll-forward (as in XBRL) | |
| Validity intervals `[valid_from, valid_to)` and `recorded_at` | Type 2 slowly changing dimensions; bitemporal tables | `seq` for same-day order, `as_of` reads |
| Splitting a change over several inputs | Shapley value | Applied per step, over the changed inputs only |
| States, transitions, value terms | | The whole machine schema |

## The state machine

### What was reviewed

| Candidate | What it is | Why it is not the storage format |
|---|---|---|
| Statechart formats: W3C SCXML, XState JSON, `python-statemachine` YAML, UML/XMI | Runtime state machines: events, guards, actions | Roles, valued states and the value formula would all sit in extension fields; `python-statemachine`'s schema rejects unknown keys |
| Workflow formats: BPMN/DMN, Amazon States Language, Serverless Workflow | Orchestration | Nothing we need |
| OASIS XMILE, Vensim, ASKEM stock-flow JSON, MIRA, SBML | Stocks and flows with rate expressions | Aggregate populations: no per-entity identity or history |
| Petri nets (PNML) | Places, transitions, tokens | Built for concurrency; value formulas need a dialect |
| Multi-state survival (R `mstate`, `msm`), Markov cohort models, actuarial multiple-state models | States, transition rates, a value per state | Code and notation conventions, not a file format |
| Event logs: IEEE XES, OCEL 2.0, Activity Schema v2 | Timestamped events per entity | Events, not entity × period × cause amounts; a possible input to the ledger |
| Fivetran `dbt_stripe` MRR report | Subscription item × month with a movement type | One movement type per row; cannot split a change over causes |
| Growth accounting, and the MRR movements of billing-analytics vendors | Names and identities | Naming only |
| Semantic layers: MetricFlow conversion metrics, Cube funnels, Ossie | Pairwise conversion | No state graph |

### What we reuse

**Movement names.** `Movement` uses the most common tokens:

| Ours | Growth accounting | Fivetran | ChartMogul |
|---|---|---|---|
| `new` | new | `new` | `new_biz` |
| `expansion` | expansion | `expansion` | `expansion` |
| `contraction` | contraction | `contraction` | `contraction` |
| `churn` | churned | `churned` | `churn` |
| `reactivation` | resurrected | `reactivation` | `reactivation` |

Losses are stored with their sign, so the five sum to closing minus opening value. Growth-accounting charts often
show churn and contraction as positive magnitudes.

A transition declares its movement, and the model checks it against the states: `new` and `reactivation` must enter
a valued state, `churn` must leave one. Telling `new` from `reactivation` needs "never a customer" and "churned" to
be distinct states, as the design requires. `expansion` and `contraction` are never transitions; they are value
changes inside a valued state. Vendors differ on edge rules (when a delinquent account counts as churned, how long
a gap makes a return a reactivation); here those are decided by how the states are defined.

**The roll-forward.** `RollForward` checks one entity-period: opening value plus its ledger entries equals closing
value, within a tolerance. Opening and closing are point-in-time values, entries are changes over the period.

**"Rate" means a proportion.** Throughout this repo a rate is flow ÷ stock in the source state at period start
(`rate_basis: period_stock`), or flow ÷ the cohort that entered the source state in one period (`entry_cohort`).
Actuaries and demographers call that a transition proportion or probability, and keep "rate" for events ÷ time at
risk, and "intensity" for the continuous-time limit. Ours is neither of the last two.

### What is ours

The machine itself (`StateMachine`, `State`, `Transition`, `Term`), roles on terms and transitions, and the
per-cause ledger (`LedgerEntry`, `PeriodEntry`). In particular:

- a required unvalued `initial` state, so an entity's first interval is a declared transition;
- `value`, an arithmetic expression over the terms (`+ − × ÷`, constants, `coalesce`), defaulting to their product;
- `lines`, with the line changes `added`, `stopped` and an optional same-day `migration`;
- attributes with a role and a level (account or line), and lookup `tables` keyed by attributes;
- the cause namespace: transitions, line changes, terms, key attributes, dated tables and `residual`;
- the three movement rules (`event`, `term`, `account_net`).

```yaml
entity: account
grain: month
initial: lead
states:
  - {name: lead}
  - {name: trial}
  - {name: active, valued: true}
  - {name: churned}
transitions:
  - {name: trial_start, source: lead, target: trial}
  - {name: conversion, source: trial, target: active, movement: new}
  - {name: churn, source: active, target: churned, movement: churn}
  - {name: reactivation, source: churned, target: active, movement: reactivation}
value_terms:
  - {name: seats, role: endogenous}
  - {name: list_price, role: controlled}
value: seats * list_price
attributes: [payment_period, currency]
currency: currency  # the formula is in each account's currency; the rate comes in on translation
```

The generic SaaS fixture in `examples/saas/machine.json` shows lines, lookups and a full value expression.

## The metric tree

### What was reviewed

| Candidate | Identity edges | Influence edges | Gap |
|---|---|---|---|
| flyersworder `agentic-data-contracts` (MIT) | `decompositions`: `operator` + `operands` | `metric_impacts`: `from`, `to`, `direction`, `confidence`, `evidence` | No roles, no split by dimension, no baselines |
| Apache Ossie (formerly Open Semantic Interchange) | None: `relationships` are dataset joins | None | Discussion #40 asks for metric trees; no schema yet |
| GASP `relationships.json` | `component` edge type | `drives`, `reduces`, `predicts` | No operators, confidence or evidence |
| `breakdown` | `formula` + `parents` | `lags`, `expected_signs`, `priors` | Source-available licence, pre-1.0, no roles or evidence |
| Lightdash `drivers:` | Untyped | Untyped | One list of names for both kinds |
| OMG Structured Metrics Metamodel | `plus`, `minus`, `multiply`, `divide`; `sum`, `product` over many | A sign only | XMI; little use in analytics |
| dbt MetricFlow, Cube, Malloy, LookML | Implicit in the formula | None | A tree can be derived from them, not stored in them |
| XBRL calculation linkbase | Weighted sums | None | No products or ratios |
| Causal-graph formats: DAGitty, DoWhy GCM, Tetrad; influence diagrams | None, or state tables | Yes | No formulas, no dimensions |
| KPI-ML / ISO 22400, PPINOT, KPIOnto | Formula strings or RDF | None | Not built for attribution |
| IBCS | n/a | n/a | Scenario codes only, no machine-readable schema |

### What we reuse

**Layout and edge vocabulary** follow flyersworder, because it already separates exact identities from uncertain
influences the way the design does, and because its vocabulary is the one in play in the Ossie discussion:

- `metrics[].decompositions[]` with `operator` (`sum`, `product`, `ratio`, `difference`) and `operands`. `ratio`
  and `difference` take exactly two, in order.
- `metric_impacts[]` with `from`, `to`, `direction` (`positive`, `negative`), `confidence` (`hypothesized`,
  `correlated`, `verified`), `evidence`, `description`. In Python the endpoints are `source` and `target`, as on
  `Transition`; documents read and write `from` and `to`.

**Baseline codes** follow IBCS: `AC` actual, `PY` previous year, `PL` plan, `BU` budget, `FC` forecast.

**Role words.** `exogenous` and `endogenous` are the structural-causal-model and econometric terms.

### What is ours

- **`role` on every metric**, with `controlled` for company levers. Influence diagrams have a "decision" node for
  the same idea, but no format puts the three side by side.
- **`baseline`**: an optional scenario code per metric. When absent the role decides: exogenous → `PP`,
  controlled → `PL`, endogenous → `MD`, unspecified → `PP`. `PP` (previous period) and `MD` (modelled: the rate
  expected from these entities, section 6 of the design) are our additions to the IBCS codes.
- **`partitions`**: an identity split of an additive metric over a dimension's values, with optional named groups
  of values. The movements and per-segment trees need this, and no reviewed format has it.
- **`lag`** on an influence, in periods.

A metric may carry several decompositions. They are alternatives (by movement, by driver), and a tree used for
attribution picks one per node; `evaluate` takes trees with one sum decomposition per node. So `revenue = orders × aov` and `aov = revenue ÷ orders` may sit in one document;
only a metric appearing among its own operands is refused.

```yaml
metrics:
  - name: net_new_revenue
    decompositions:
      - {operator: sum, operands: [new, expansion, contraction, churn, reactivation]}
    partitions:
      - dimension: region
        groups:
          - {name: emea, values: [uk, de]}
      - {dimension: tier}
  - name: new
    decompositions:
      - {operator: product, operands: [conversions, entry_value]}
  - {name: conversions, role: endogenous}
  - {name: entry_value}
  - {name: list_price, role: controlled}
  - {name: fx_changes, role: exogenous, baseline: PY}
  - {name: churn, role: endogenous}
  - {name: expansion}
  - {name: contraction}
  - {name: reactivation}
metric_impacts:
  - from: list_price
    to: churn
    direction: positive
    confidence: correlated
    lag: 1
    evidence: Exposed versus unexposed accounts, before and after the increase
```

## Not yet represented

- Attribution method per tree node (plain differences, LMDI, Shapley, price-volume-mix) and how a product's cross
  term is shared out. The ledger uses Shapley within a step; generated trees use sums only.
- The comparison itself: which two scenarios and periods a bridge runs between.
- Effect sizes and intervals on influence edges.
- Splitting a transition node into stock × rate × average value.
