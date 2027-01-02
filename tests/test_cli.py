import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from builders import (
    JAN_5,
    JAN_20,
    TRANSFORM_KINDS,
    days_entry,
    mentions,
    saas_account,
    saas_line,
    saas_machine,
    small_saas_store,
    transformed_mapping,
    trial_to_churned_snapshots,
)
from stores import SAAS, Place, delete_dataset, edit_dataset, empty_store

from metric_trees.source import read_steps
from metric_trees.source.cli import main

ROOT = Path(__file__).parent.parent
SKILL = ROOT / "skills" / "map-source" / "SKILL.md"
MACHINE, MAPPING = SAAS / "machine.json", SAAS / "mapping.json"


def scaffold(store: Path) -> int:
    return main(["scaffold", "--machine", str(MACHINE), "--mapping", str(MAPPING), "--store", str(store)])


def test_scaffold_then_check(tmp_path: Path):
    store = empty_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    assert scaffold(store) == 0
    assert main(["check", "--machine", str(MACHINE), "--store", str(store)]) == 0


def test_check_with_the_data_check(capsys: pytest.CaptureFixture[str]):
    assert main(["check", "--machine", str(MACHINE), "--store", str(SAAS / "store"), "--data"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_non_conforming_store(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    store = empty_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    assert scaffold(store) == 0
    delete_dataset(store, "price")
    assert main(["check", "--machine", str(MACHINE), "--store", str(store)]) != 0
    assert "price" in capsys.readouterr().out


def test_levels_command(tmp_path: Path, saas_db: Path, capsys: pytest.CaptureFixture[str]):
    store = empty_store(tmp_path / "store", database=saas_db)
    assert scaffold(store) == 0
    machine = saas_machine()
    before = read_steps(storage=store, machine=machine)
    delete_dataset(store, "levels")
    _ = capsys.readouterr()
    assert main(["levels", "--machine", str(MACHINE), "--store", str(store)]) == 0
    printed = capsys.readouterr()
    assert re.search(r"\blevels\b", printed.out + printed.err)
    assert main(["check", "--machine", str(MACHINE), "--store", str(store)]) == 0
    assert read_steps(storage=store, machine=machine) == before


def test_levels_command_replaces_levels(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    store = empty_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    assert scaffold(store) == 0
    edit_dataset(store, "levels", lambda d: d.model_copy(update={"relationships": [], "range_keys": []}))
    check = ["check", "--machine", str(MACHINE), "--store", str(store)]
    assert main(check) != 0
    assert re.search(r"\blevels\b", capsys.readouterr().out)
    assert main(["levels", "--machine", str(MACHINE), "--store", str(store)]) == 0
    assert main(check) == 0


def test_levels_command_without_a_database(tmp_path: Path):
    store = empty_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    assert scaffold(store) == 0
    delete_dataset(store, "levels")
    assert main(["levels", "--machine", str(MACHINE), "--store", str(store)]) == 0
    assert main(["check", "--machine", str(MACHINE), "--store", str(store)]) == 0


def test_console_script(tmp_path: Path):
    script = Path(sys.executable).parent / "metric-trees"
    store = empty_store(tmp_path / "store", database=tmp_path / "absent.duckdb")
    _ = subprocess.run(
        [str(script), "scaffold", "--machine", str(MACHINE), "--mapping", str(MAPPING), "--store", str(store)],
        check=True,
    )
    result = subprocess.run([str(script), "check", "--machine", str(MACHINE), "--store", str(store)], check=False)
    assert result.returncode == 0


def test_skill_commands_exist():
    commands = {m.group(1) for m in re.finditer(r"\bmetric-trees ([a-z][a-z-]*)", SKILL.read_text())}
    assert commands >= {"scaffold", "check", "levels"}
    for command in sorted(commands):
        with pytest.raises(SystemExit) as exit_info:
            _ = main([command, "--help"])
        assert exit_info.value.code == 0, command


def test_scaffold_with_transforms(place: Place, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    mapping = tmp_path / "mapping.json"
    _ = mapping.write_text(json.dumps(transformed_mapping(transforms=[days_entry()], lines="line_days")))
    store = str(place.store)
    assert main(["scaffold", "--machine", str(MACHINE), "--mapping", str(mapping), "--store", store]) == 0
    printed = capsys.readouterr()
    for name in ("line_days", "account_changes", "line_changes", "price", "fx_rates"):
        assert name in printed.out + printed.err
    assert main(["check", "--machine", str(MACHINE), "--store", store]) == 0


def test_skill_names_every_transform():
    text = SKILL.read_text()
    assert set(re.findall(r"\b[a-z]+_to_[a-z]+\b", text)) == TRANSFORM_KINDS
    assert '"transforms"' in text


def test_read_summarises_the_ledger(capsys: pytest.CaptureFixture[str]):
    store = str(SAAS / "store")
    assert main(["read", "--machine", str(MACHINE), "--store", store]) == 0
    full = capsys.readouterr().out.splitlines()
    assert main(["read", "--machine", str(MACHINE), "--store", store, "--as-of", "2026-04-01"]) == 0
    early = capsys.readouterr().out.splitlines()
    assert full[0].startswith("7 accounts, ")
    assert full[1] == "periods 2026-01-01 to 2026-06-01"
    assert early[0] != full[0]


def test_read_through_a_date(capsys: pytest.CaptureFixture[str]):
    store = str(SAAS / "store")
    assert main(["read", "--machine", str(MACHINE), "--store", store, "--through", "2026-09-15"]) == 0
    assert capsys.readouterr().out.splitlines()[1] == "periods 2026-01-01 to 2026-09-01"


def test_read_with_transition_paths(place: Place):
    trial_to_churned_snapshots(place)
    command = ["read", "--machine", str(MACHINE), "--store", str(place.store)]
    assert main([*command, "--transition-paths"]) == 0
    script = Path(sys.executable).parent / "metric-trees"
    result = subprocess.run([str(script), *command], capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert re.search(mentions("a1", "2026-02-28", "trial", "churned"), result.stdout + result.stderr)


def test_read_at_period_grain(capsys: pytest.CaptureFixture[str]):
    command = ["read", "--machine", str(MACHINE), "--store", str(SAAS / "store")]
    assert main(command) == 0
    events = capsys.readouterr().out.splitlines()
    assert main([*command, "--period-steps"]) == 0
    periods = capsys.readouterr().out.splitlines()

    def counts(line: str) -> tuple[int, int]:
        found: list[str] = re.findall(r"(\d+) (?:accounts|steps)", line)
        accounts, steps = found
        return int(accounts), int(steps)

    assert counts(periods[0])[0] == counts(events[0])[0]
    assert counts(periods[0])[1] < counts(events[0])[1]
    assert periods[1] == events[1]


def test_read_period_steps_without_transition_paths():
    accounts = [saas_account(on=JAN_5, state="trial"), saas_account(on=JAN_20, state="active")]
    store = small_saas_store(accounts=accounts, lines=[saas_line(on=JAN_5)])
    assert main(["read", "--machine", str(MACHINE), "--store", str(store), "--period-steps"]) == 0


def test_read_period_steps_accepts_a_snapshot_pair(place: Place):
    trial_to_churned_snapshots(place)
    assert main(["read", "--machine", str(MACHINE), "--store", str(place.store), "--period-steps"]) == 0
