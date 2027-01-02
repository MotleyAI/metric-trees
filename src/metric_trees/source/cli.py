"""The `metric-trees` command: scaffold contract datasets, write `levels`, check a store, read its ledger."""

import argparse
import datetime as dt
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from metric_trees.ledger import compute_ledger
from metric_trees.models import StateMachine
from metric_trees.source.checks import check_store, data_check
from metric_trees.source.reader import read_steps
from metric_trees.source.scaffold import SourceMapping, scaffold_datasets, scaffold_levels


class _Arguments(BaseModel):
    command: str
    machine: Path
    store: Path
    mapping: Path | None = None
    data: bool = False
    as_of: dt.date | None = None
    through: dt.date | None = None
    transition_paths: bool = False
    period_steps: bool = False


def main(argv: Sequence[str] | None = None) -> int:
    args = _Arguments.model_validate(vars(_parser().parse_args(argv)))
    machine = StateMachine.model_validate(json.loads(args.machine.read_text()))
    if args.command == "scaffold":
        assert args.mapping is not None
        mapping = SourceMapping.model_validate_json(args.mapping.read_text())
        for name in scaffold_datasets(machine=machine, mapping=mapping, storage=args.store):
            print(f"wrote {name}", file=sys.stderr)
        return 0
    if args.command == "levels":
        print(scaffold_levels(machine=machine, storage=args.store))
        return 0
    if args.command == "check":
        problems = check_store(storage=args.store, machine=machine)
        if not problems and args.data:
            problems = data_check(storage=args.store, machine=machine)
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    steps = read_steps(
        storage=args.store,
        machine=machine,
        as_of=args.as_of,
        through=args.through,
        transition_paths=args.transition_paths,
        period_steps=args.period_steps,
    )
    ledger = compute_ledger(steps)
    print(f"{len(steps.account_changes)} accounts, {len(steps.steps)} steps, {len(ledger.entries)} entries")
    print(f"periods {ledger.periods[0]} to {ledger.periods[-1]}" if ledger.periods else "no periods")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="metric-trees", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    scaffold = _shared(commands.add_parser("scaffold", help="write contract datasets from a machine and a mapping"))
    _ = scaffold.add_argument("--mapping", required=True, help="the source mapping JSON file")
    _ = _shared(
        commands.add_parser("levels", help="write the levels dataset and its lookup relationships into a store")
    )
    check = _shared(commands.add_parser("check", help="check a store's contract datasets against a machine"))
    _ = check.add_argument("--data", action="store_true", help="also report tied rows and SLayer's dataset validation")
    read = _shared(commands.add_parser("read", help="read the store's steps and summarise their ledger"))
    _ = read.add_argument("--as-of", help="read the rows recorded on or before this date (YYYY-MM-DD)")
    _ = read.add_argument("--through", help="run the periods at least to the one holding this date (YYYY-MM-DD)")
    _ = read.add_argument(
        "--transition-paths",
        action="store_true",
        help="book an undeclared state change along its shortest path of declared transitions",
    )
    _ = read.add_argument(
        "--period-steps",
        action="store_true",
        help="read one step per account, line and period, holding the levels at the period's end",
    )
    return parser


def _shared(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """The subcommand with the machine and store arguments every subcommand takes."""
    _ = command.add_argument("--machine", required=True, help="the state machine JSON file")
    _ = command.add_argument("--store", required=True, help="the SLayer YAML store directory")
    return command
