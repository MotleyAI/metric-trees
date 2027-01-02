import json
import subprocess
import sys
from pathlib import Path
from typing import cast

ROOT = Path(__file__).parent.parent
SAAS = ROOT / "examples" / "saas"
DECLARATIONS = {"eligible", "unit", "options", "increase", "decrease", "anchor"}


def test_example_prints_the_golden_output():
    result = subprocess.run(
        [sys.executable, str(ROOT / "examples" / "saas_tree.py")],
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    )
    assert result.stdout == (Path(__file__).parent / "golden" / "saas_tree.txt").read_text()


def undeclared(value: object) -> object:
    """The machine JSON without its split declarations."""
    if isinstance(value, dict):
        return {k: undeclared(v) for k, v in cast(dict[str, object], value).items() if k not in DECLARATIONS}
    if isinstance(value, list):
        return [undeclared(v) for v in cast(list[object], value)]
    return value


def test_declared_machine_differs_only_by_its_declarations():
    plain = cast(object, json.loads((SAAS / "machine.json").read_text()))
    declared = cast(object, json.loads((SAAS / "machine_declared.json").read_text()))
    assert (undeclared(declared), declared != plain) == (plain, True)
