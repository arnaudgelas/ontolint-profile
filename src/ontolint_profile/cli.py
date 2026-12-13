"""Command-line interface for ontolint-profile."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .population import profile_files


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ontolint-profile")
    subparsers = parser.add_subparsers(dest="command", required=True)
    population = subparsers.add_parser("population", help="profile how RDF data populates an ontology")
    population.add_argument("--ontology", required=True, type=Path)
    population.add_argument("--data", required=True, type=Path)
    population.add_argument("--format", choices=("json", "text"), default="json")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "population":
        result = profile_files(args.ontology, args.data, format=args.format)
        if isinstance(result, dict):
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            print(result)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

