"""Reading a source through a SLayer store: contract datasets, their scaffold and checks, and the reader."""

try:
    import slayer  # pyright: ignore[reportMissingTypeStubs]  # until DEV-2931 ships py.typed
except ImportError as e:
    raise ImportError("Reading a source needs the slayer extra: pip install 'metric-trees[slayer]'") from e
else:
    del slayer

from metric_trees.source.checks import check_store, data_check
from metric_trees.source.reader import read_steps
from metric_trees.source.rows import read_rows, read_snapshot
from metric_trees.source.run import Runner, open_store, read_dataset
from metric_trees.source.scaffold import DatasetMapping, SourceMapping, scaffold_datasets
from metric_trees.source.transforms import (
    ChangesToDays,
    ChangesToIntervals,
    IntervalsToChanges,
    changes_to_days,
    changes_to_intervals,
    intervals_to_changes,
)

__all__ = [
    "ChangesToDays",
    "ChangesToIntervals",
    "DatasetMapping",
    "IntervalsToChanges",
    "Runner",
    "SourceMapping",
    "changes_to_days",
    "changes_to_intervals",
    "check_store",
    "data_check",
    "intervals_to_changes",
    "open_store",
    "read_dataset",
    "read_rows",
    "read_snapshot",
    "read_steps",
    "scaffold_datasets",
]
