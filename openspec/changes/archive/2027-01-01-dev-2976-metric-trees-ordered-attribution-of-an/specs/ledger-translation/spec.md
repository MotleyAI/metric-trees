## MODIFIED Requirements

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
