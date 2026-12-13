"""Command-line interface for ontolint-profile."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from rdflib.exceptions import ParserError

from .population import ProfileOptions, profile_files


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ontolint-profile")
    subparsers = parser.add_subparsers(dest="command", required=True)
    population = subparsers.add_parser("population", help="profile how RDF data populates an ontology")
    population.add_argument("--ontology", required=True, type=Path)
    population.add_argument("--data", required=True, type=Path)
    population.add_argument("--format", choices=("json", "text"), default="json")
    population.add_argument("--no-terms", action="store_true", help="omit the per-term inventory, keep aggregates")
    population.add_argument(
        "--include-deprecated", action="store_true", help="count deprecated terms in the unused-term lists"
    )
    population.add_argument(
        "--reasoning",
        choices=("none", "rdfs"),
        default="none",
        help="'rdfs' adds subclass closure for domain/range and hierarchy; inferred data is reported separately",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command != "population":
        return 2
    options = ProfileOptions(
        include_deprecated=args.include_deprecated,
        include_terms=not args.no_terms,
        reasoning="asserted" if args.reasoning == "none" else "rdfs",
    )
    try:
        result = profile_files(args.ontology, args.data, format=args.format, options=options)
    except (OSError, ValueError, SyntaxError, ParserError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True) if isinstance(result, dict) else result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
