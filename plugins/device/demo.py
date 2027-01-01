"""Create a disposable device or restore its probe."""

import argparse
import sqlite3
from pathlib import Path

import simulator


def main() -> None:
    """Parse and run a device setup command."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("directory", type=Path)
    create.add_argument("scenario", choices=simulator.SCENARIOS)
    restore = commands.add_parser("restore-probe")
    restore.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "create":
            simulator.create(args.directory, args.scenario)
        else:
            simulator.restore_probe(args.directory)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
