"""Reading a source through a SLayer store: contract datasets, their scaffold and checks, and the reader."""

from metric_trees.source.checks import check_store, data_check
from metric_trees.source.reader import read_steps
from metric_trees.source.run import Runner, open_store, read_dataset
from metric_trees.source.scaffold import DatasetMapping, SourceMapping, scaffold_datasets, scaffold_levels
from metric_trees.source.transforms import (
    ChangesToDays,
    ChangesToIntervals,
    IntervalsToChanges,
    SnapshotsToChanges,
    Within,
    changes_to_days,
    changes_to_intervals,
    intervals_to_changes,
    snapshots_to_changes,
)

__all__ = [
    "ChangesToDays",
    "ChangesToIntervals",
    "DatasetMapping",
    "IntervalsToChanges",
    "Runner",
    "SnapshotsToChanges",
    "SourceMapping",
    "Within",
    "changes_to_days",
    "changes_to_intervals",
    "check_store",
    "data_check",
    "intervals_to_changes",
    "open_store",
    "read_dataset",
    "read_steps",
    "scaffold_datasets",
    "scaffold_levels",
    "snapshots_to_changes",
]
