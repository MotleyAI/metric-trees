import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_example_prints_the_golden_output():
    result = subprocess.run(
        [sys.executable, str(ROOT / "examples" / "saas_tree.py")],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    assert result.stdout == (Path(__file__).parent / "golden" / "saas_tree.txt").read_text()
