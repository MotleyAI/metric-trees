import importlib
import subprocess
import sys
from pathlib import Path

import pytest
from builders import JUN, saas_ledger, saas_steps

from metric_trees import PreviousPeriod, drivers_tree, evaluate, render

WITHOUT_SLAYER = "import sys; sys.modules['slayer'] = None; sys.modules['duckdb'] = None\n"
LEDGER_FROM_JSON = """
import datetime as dt
from pathlib import Path
from metric_trees import PreviousPeriod, StepLog, compute_ledger, drivers_tree, evaluate, render
steps = StepLog.model_validate_json(Path(sys.argv[1]).read_text())
drivers = drivers_tree(ledger=compute_ledger(steps), cut="tier")
june = dt.date(2026, 6, 1)
print(render(evaluate(tree=drivers.tree, actuals=drivers.actuals, period=june, providers=[PreviousPeriod()])))
"""


def test_base_install():
    _ = subprocess.run([sys.executable, "-c", WITHOUT_SLAYER + "import metric_trees"], check=True)


def test_ledger_trees_and_display_on_read_steps_without_slayer(tmp_path: Path):
    path = tmp_path / "steps.json"
    _ = path.write_text(saas_steps().model_dump_json())
    result = subprocess.run(
        [sys.executable, "-c", WITHOUT_SLAYER + LEDGER_FROM_JSON, str(path)], capture_output=True, text=True, check=True
    )
    drivers = drivers_tree(ledger=saas_ledger(), cut="tier")
    expected = render(evaluate(tree=drivers.tree, actuals=drivers.actuals, period=JUN, providers=[PreviousPeriod()]))
    assert result.stdout == expected + "\n"


def test_reader_without_the_extra(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "slayer", None)
    for name in [m for m in sys.modules if m == "metric_trees.source" or m.startswith("metric_trees.source.")]:
        monkeypatch.delitem(sys.modules, name)
    with pytest.raises(ImportError, match=r"metric-trees\[slayer\]"):
        _ = importlib.import_module("metric_trees.source")
