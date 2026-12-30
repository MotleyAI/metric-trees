"""Baseline providers: a leaf's reference value for a period, chosen by scenario."""

import datetime as dt
from abc import ABCMeta, abstractmethod
from typing import ClassVar, override

from pydantic import BaseModel

from metric_trees.tree import Scenario
from metric_trees.trees import Actuals


class BaselineProvider(BaseModel, metaclass=ABCMeta):
    """Returns a leaf's (or segment's) reference value; None only when the reference lies outside the data."""

    scenario: ClassVar[Scenario]

    @abstractmethod
    def baseline(
        self, *, actuals: Actuals, metric: str, period: dt.date, segment: str | None = None
    ) -> float | None: ...


class PreviousPeriod(BaselineProvider):
    """The value one grain step back."""

    scenario: ClassVar[Scenario] = Scenario.PREVIOUS_PERIOD

    @override
    def baseline(self, *, actuals: Actuals, metric: str, period: dt.date, segment: str | None = None) -> float | None:
        return actuals.get(metric=metric, period=actuals.grain.shift(period, -1), segment=segment)


class PreviousYear(BaselineProvider):
    """The value of the same period a year earlier."""

    scenario: ClassVar[Scenario] = Scenario.PREVIOUS_YEAR

    @override
    def baseline(self, *, actuals: Actuals, metric: str, period: dt.date, segment: str | None = None) -> float | None:
        return actuals.get(metric=metric, period=period.replace(year=period.year - 1), segment=segment)
