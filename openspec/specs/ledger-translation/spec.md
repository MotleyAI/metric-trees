# ledger-translation Specification

## Purpose
Translates a ledger computed in each account's own currency into one reporting currency, reading the exchange rates
from the store when asked, and books the effect of rate changes as one revaluation per account, line and period.

## Requirements

### Requirement: Translation input
A ledger SHALL be translatable when its machine names a currency attribute. Translation SHALL take the ledger and
the store, and SHALL read from the store, as of the ledger's as-of date, in one query that joins each account's
currency code from the account changes to the visible rows of the `fx_rates` dataset for that code, returning per
account its code and that code's rows. It SHALL read nothing else.
Translating MUST be refused, with an error naming the reason, when:
- the machine names no currency attribute;
- the ledger is grouped or already translated;
- an account with entries has a null currency, or more than one currency over its changes (naming the account and
  the codes).

#### Scenario: Machine without a currency
- **WHEN** a ledger whose machine names no currency attribute is translated
- **THEN** translation fails saying the machine names no currency

#### Scenario: Grouped ledger
- **WHEN** a grouped ledger is translated
- **THEN** translation fails saying the ledger is grouped

#### Scenario: Translated twice
- **WHEN** a translated ledger is translated
- **THEN** translation fails saying the ledger is already translated

#### Scenario: Currency changes over an account's life
- **WHEN** an account's changes carry EUR and later USD
- **THEN** translation fails naming the account, EUR and USD

#### Scenario: Null currency
- **WHEN** an account with entries has a null currency
- **THEN** translation fails naming the account

#### Scenario: One query
- **WHEN** the fixture's ledger is translated
- **THEN** translation runs exactly one store query, and it returns each account with its currency and the visible rates of that currency

#### Scenario: Currency as of the ledger's date
- **WHEN** an EUR account has a change to USD dated May 1 and recorded on Jun 15, and the ledger was read with `as_of` Jun 1
- **THEN** translation uses EUR for the account throughout, and refuses no currency change

#### Scenario: Rates as of the ledger's date
- **WHEN** the USD rate has a row from May 1 recorded on Jun 15, and the ledger was read with `as_of` Jun 1
- **THEN** translation uses the rate in effect before May 1 for May

### Requirement: Rate in effect
The rate of a currency on a date SHALL be the `rate` of its visible row with the latest `valid_from` on or before that
date. A rate SHALL be read as units of the account's currency per unit of the reporting currency: an amount SHALL be
divided by it. Translation MUST be refused, naming the account, the currency and the date, when a non-zero amount
needs a rate on a date before the currency's first row, or when the rate in effect is zero or negative. An account
in the reporting currency SHALL need a row with rate 1.

#### Scenario: Rate on the day it starts
- **WHEN** the USD rate is 1.25 from Jan 1 and 1.0 from Mar 1
- **THEN** the rate on Feb 28 is 1.25 and the rate on Mar 1 is 1.0

#### Scenario: No rate yet
- **WHEN** an account has an entry on Jan 10 and its currency's first row starts on Feb 1
- **THEN** translation fails naming the account, the currency and Jan 10

#### Scenario: Currency with no rates
- **WHEN** an account in GBP has an entry on Mar 10 and `fx_rates` has no GBP row
- **THEN** translation fails naming the account, GBP and Mar 10

#### Scenario: Zero rate
- **WHEN** the rate in effect on a date an account needs is 0
- **THEN** translation fails naming the account, the currency and the date

#### Scenario: Negative rate
- **WHEN** the rate in effect on a date an account needs is −1.1
- **THEN** translation fails naming the account, the currency and the date

#### Scenario: Reporting-currency account
- **WHEN** an account's currency has one row with rate 1 from before its first change
- **THEN** its translated entries, period entries and roll-forwards equal the untranslated ones

### Requirement: Translated entries
Every entry of a ledger computed from an event read SHALL be translated at the rate on its own date. Every entry of a
ledger computed from a period read SHALL be translated at its period's opening rate: the rate on the day before the
period, which the period's opening is translated at, or, when the currency has no rate in effect that day, its first
rate starting inside the period. A translated entry SHALL keep its account, line, date, seq, period, cause and
movement. `residual` SHALL be translated like any other cause. Openings, closings and the entries of an event ledger
SHALL never use the first-rate fallback.

#### Scenario: Entry at its date's rate
- **WHEN** a USD line books `seats` +30 on Mar 10 and the USD rate on Mar 10 is 1.0
- **THEN** the translated ledger has `seats` +30 for that line on Mar 10

#### Scenario: Residual translated
- **WHEN** a USD line's booked value differs from its formula and books `residual` +5 on a date whose rate is 1.25
- **THEN** the translated ledger has `residual` +4 at that step

#### Scenario: Booked value under a rate change
- **WHEN** a USD line has a booked value of 100 throughout, and the USD rate moves from 1.25 to 1.0 during March
- **THEN** the local ledger books nothing for that line in March, and the translated ledger books only `fx_changes` +20 for it

#### Scenario: Period entry at the opening rate
- **WHEN** a USD line holds 100 through February at 1.25, the rate is 1.0 from Mar 10, and seats add +30 on Mar 20
- **THEN** the translated period ledger has `seats` +24 and `fx_changes` +26 on Mar 31, opening 80 and closing 130, where the translated event ledger has `seats` +30 and `fx_changes` +20

#### Scenario: Rate move reaches no customer item
- **WHEN** the fixture is read at period grain and translated
- **THEN** every entry other than `fx_changes` equals its local amount divided by the rate on the day before its period

#### Scenario: First rate starts inside the period
- **WHEN** a USD account purchases a line worth 100 on Jan 20, its currency's first rate row starts on Jan 10 at 1.25, and the ledger is read at period grain
- **THEN** the translated ledger has `purchase` +80 and no `fx_changes` in January

#### Scenario: Period before the first rate
- **WHEN** a USD account has an entry in January and its currency's first rate row starts on Feb 1, read at period grain
- **THEN** translation fails naming the account, the currency and the day before the period

#### Scenario: Zero-valued line
- **WHEN** a line of a period-read ledger has no value and no entries in a period before its currency's first rate
- **THEN** translation needs no rate for it and does not fail

### Requirement: Revaluation per period
For every account, line and period, the translated opening SHALL be the line's local value after every step dated
before the period start, divided by the rate on the day before the period start. The translated closing SHALL be its
local value after every step dated before the next period start, divided by the rate on the period's last day. A
line's local values SHALL be the running sum of its own entries. The difference of translated closing, translated
opening and the period's translated entries SHALL be booked as one entry to `fx_changes`, dated the period's last day,
with seq 0, and labelled expansion or contraction by sign. A difference within 1e-9 of zero SHALL book nothing.
However often the rate changes within a period, there SHALL be one such entry.

#### Scenario: Rate falls at the start of March
- **WHEN** a USD line holds 100 through February at 1.25, the rate is 1.0 from Mar 1, and seats add +30 on Mar 10
- **THEN** March has `seats` +30 and `fx_changes` +20 dated Mar 31, opening 80 and closing 130

#### Scenario: Several rate changes in one period
- **WHEN** a line holds 100 in a currency whose rate goes from 1.0 to 1.25 on Apr 5 and to 2.0 on Apr 20
- **THEN** April has one `fx_changes` entry of −50, dated Apr 30

#### Scenario: Line stopped mid-period
- **WHEN** a USD line worth 100 stops on Mar 10 at a rate of 1.0, after a closing of 100 at 1.25 in February
- **THEN** March has the translated stop −100 and `fx_changes` +20, and the line closes March at 0

#### Scenario: Migration, stop and re-add, unvalued state
- **WHEN** translated ledgers are computed for lines that migrate, stop and are added again, and belong to an account that is suspended and later reactivated, with booked values on those steps and rate changes between them
- **THEN** every line's translated opening equals its translated closing of the period before, and every account and period closes

#### Scenario: Line with no entries in a period
- **WHEN** a USD line has no entries in April and the rate moves from 1.0 to 1.25 in April
- **THEN** April has only `fx_changes` for that line, and its closing is the March closing times 1.0 ÷ 1.25

### Requirement: Translated ledger
The translated ledger SHALL have the ledger's causes with `fx_changes` added before `residual`, its period entries
and roll-forwards recomputed from the translated entries, the ledger's periods, counts and account periods
unchanged, and SHALL record that it is translated. Every account and period SHALL close. Grouping, movement rules,
trees, evaluation, display and comparison SHALL take a translated ledger like any other. `fx_changes` MAY be a member
of a group.

#### Scenario: Fixture closes in the reporting currency
- **WHEN** the fixture's ledger is translated
- **THEN** every account × period roll-forward closes, and the movements under each rule sum to closing minus opening

#### Scenario: Fixture amounts
- **WHEN** the fixture's ledger is translated
- **THEN** the USD account books `fx_changes` +20 dated 2026-03-31 and −26 dated 2026-05-31, and no other `fx_changes` entry is booked

#### Scenario: Translate then group
- **WHEN** the fixture's translated ledger is grouped with `fx_changes` and `seats` in one group, and with `fx_changes` and `cancel` in one group
- **THEN** each grouping applies, its roll-forwards close and its totals equal the translated ledger's, and under `term` the group with `cancel` is labelled by sign

#### Scenario: Cause order
- **WHEN** the fixture's ledger is translated
- **THEN** its causes are the local ledger's with `fx_changes` immediately before `residual`, exogenous, with no declared movement
