#!/usr/bin/env python3
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    sys.stdout.write(
        "Runtime #117 blocks the external process:http demo. "
        "Use tests/e2e.py for the offline request and download fixture.\n"
    )


if __name__ == "__main__":
    main()
