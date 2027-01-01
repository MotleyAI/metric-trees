## ADDED Requirements

### Requirement: Ledger alignment
An alignment check SHALL take the ledger of an event read and the ledger of a period read of one source. It MUST
refuse, saying why, a pair that is not one event ledger and one period ledger, or whose machines, as-of dates,
periods, translation or grouping differ. It MUST refuse, naming the account, the period and both figures, any account
and period whose opening, closing or total change differ between the two by more than the tolerance. It SHALL return
the per-cause differences: per period and cause, the period ledger's amount minus the event ledger's, summed over
accounts and lines, in period and cause order, leaving out differences within the tolerance. That the two ledgers come
from one source is the caller's to ensure; the refused comparison of openings and closings is its guard.

#### Scenario: One change per period
- **WHEN** a store in which every line and account changes at most one input once per period is read both ways
- **THEN** the check returns no difference

#### Scenario: Fixture aligns
- **WHEN** the fixture is read both ways, and both ledgers are translated
- **THEN** the check refuses neither pair

#### Scenario: Merged changes
- **WHEN** a dated seat price goes from 10 to 12 on Mar 3 and a line's seats from 5 to 8 on Mar 20
- **THEN** the check returns `seats` −6 and the table +6 for March

#### Scenario: Netting within a period
- **WHEN** an account with a line worth 100 cancels on Mar 5 and is won back on Mar 20
- **THEN** the check returns `cancel` +100 and `win_back` −100 for March

#### Scenario: Different sources
- **WHEN** the period ledger comes from a store in which one account closes March at another value
- **THEN** the check is refused, naming that account, March and the two closings

#### Scenario: Two event ledgers
- **WHEN** both ledgers come from event reads
- **THEN** the check is refused, saying it needs one event and one period ledger

#### Scenario: One translated
- **WHEN** only one of the two ledgers is translated
- **THEN** the check is refused, saying so
