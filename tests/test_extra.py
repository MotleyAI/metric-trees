import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_reader_imports():
    _ = subprocess.run([sys.executable, "-c", "import metric_trees.source"], check=True)


def test_slayer_is_a_dependency_not_an_extra():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert any(d.startswith("motley-slayer") for d in project["dependencies"])
    assert "slayer" not in project.get("optional-dependencies", {})
