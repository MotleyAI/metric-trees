import re
import subprocess
import sys
from pathlib import Path

import pytest
from metric_trees.source.cli import main
from stores import SAAS, delete_dataset, empty_store

ROOT = Path(__file__).parent.parent
SKILL = ROOT / "skills" / "map-source" / "SKILL.md"
MACHINE, MAPPING = SAAS / "machine.json", SAAS / "mapping.json"


def scaffold(store: Path) -> int:
    return main(["scaffold", "--machine", str(MACHINE), "--mapping", str(MAPPING), "--store", str(store)])


def test_scaffold_then_check(tmp_path: Path):
    store = empty_store(tmp_path / "store")
    assert scaffold(store) == 0
    assert main(["check", "--machine", str(MACHINE), "--store", str(store)]) == 0


def test_check_with_the_data_check(fixture_store_env: Path, capsys: pytest.CaptureFixture[str]):
    assert main(["check", "--machine", str(MACHINE), "--store", str(SAAS / "store"), "--data"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_non_conforming_store(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    store = empty_store(tmp_path / "store")
    assert scaffold(store) == 0
    delete_dataset(store, "price")
    assert main(["check", "--machine", str(MACHINE), "--store", str(store)]) != 0
    assert "price" in capsys.readouterr().out


def test_console_script(tmp_path: Path):
    script = Path(sys.executable).parent / "metric-trees"
    store = empty_store(tmp_path / "store")
    _ = subprocess.run(
        [str(script), "scaffold", "--machine", str(MACHINE), "--mapping", str(MAPPING), "--store", str(store)],
        check=True,
    )
    result = subprocess.run([str(script), "check", "--machine", str(MACHINE), "--store", str(store)], check=False)
    assert result.returncode == 0


def test_skill_commands_exist():
    commands = set(re.findall(r"\bmetric-trees ([a-z][a-z-]*)", SKILL.read_text()))
    assert commands >= {"scaffold", "check"}
    for command in sorted(commands):
        with pytest.raises(SystemExit) as exit_info:
            _ = main([command, "--help"])
        assert exit_info.value.code == 0, command
