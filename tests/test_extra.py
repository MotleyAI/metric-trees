import subprocess
import sys
import tomllib
from pathlib import Path
from typing import cast

ROOT = Path(__file__).parent.parent


def test_reader_imports():
    _ = subprocess.run([sys.executable, "-c", "import metric_trees.source"], check=True)


def test_slayer_is_a_dependency_not_an_extra():
    project = cast(dict[str, object], tomllib.loads((ROOT / "pyproject.toml").read_text())["project"])
    dependencies = cast(list[str], project["dependencies"])
    extras = cast(dict[str, object], project.get("optional-dependencies", {}))
    assert any(d.startswith("motley-slayer") for d in dependencies)
    assert "slayer" not in extras
