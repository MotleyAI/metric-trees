"""Baseline providers: a leaf's reference value for a period, chosen by scenario."""

import datetime as dt
from typing import ClassVar

from pydantic import BaseModel

from metric_trees.tree import Scenario
from metric_trees.trees import Actuals


class BaselineProvider(BaseModel):
    """Returns a leaf's (or segment's) reference value; None only when the reference lies outside the data."""

    scenario: ClassVar[Scenario]

    def baseline(self, *, actuals: Actuals, metric: str, period: dt.date, segment: str | None = None) -> float | None:
        raise NotImplementedError


class PreviousPeriod(BaselineProvider):
    """The value one grain step back."""

    scenario: ClassVar[Scenario] = Scenario.PREVIOUS_PERIOD

    def baseline(self, *, actuals: Actuals, metric: str, period: dt.date, segment: str | None = None) -> float | None:
        return actuals.get(metric=metric, period=actuals.grain.shift(period, -1), segment=segment)


class PreviousYear(BaselineProvider):
    """The value of the same period a year earlier."""

    scenario: ClassVar[Scenario] = Scenario.PREVIOUS_YEAR

    def baseline(self, *, actuals: Actuals, metric: str, period: dt.date, segment: str | None = None) -> float | None:
        return actuals.get(metric=metric, period=period.replace(year=period.year - 1), segment=segment)
