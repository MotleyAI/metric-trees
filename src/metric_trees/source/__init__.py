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
from metric_trees.source.scaffold import DatasetMapping, SourceMapping, scaffold_datasets

__all__ = [
    "DatasetMapping",
    "SourceMapping",
    "check_store",
    "data_check",
    "read_rows",
    "read_snapshot",
    "read_steps",
    "scaffold_datasets",
]
