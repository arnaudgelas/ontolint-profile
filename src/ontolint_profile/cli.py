"""Command-line interface for ontolint-profile.

Exit codes: 0 success, 2 usage or input error, 3 profiles are not comparable (``diff``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, NoReturn, cast
from urllib.parse import urlsplit

from rdflib.exceptions import ParserError

from ._version import __version__
from .adapters import AdapterError, SnapshotAdapter, SparqlAdapter
from .adapters.plugins import load_adapter
from .diff import diff_profiles, regression_report
from .identity import IdentityConfig
from .pipeline import profile_files_as_profile, profile_snapshot, text_report
from .population import ProfileOptions
from .stats import DEFAULT_DISTRIBUTION_LIMIT

EXIT_USAGE = 2
EXIT_NOT_COMPARABLE = 3
_AUTH_ENV = "ONTOLINT_SPARQL_AUTHORIZATION"
_SHOWN = 5  # names listed in a warning


class _Parser(argparse.ArgumentParser):
    """argparse quotes arguments in its errors, so a mistyped option would print an endpoint's password."""

    def error(self, message: str) -> NoReturn:
        # Cut at the first URL or '=', or at the first word holding '@': a password may hold spaces, so nothing after is
        # safe. The '=' is the one of an option for an adapter, as in ``password=...``.
        secret = re.search(r"://|=|\S*@", message)
        if secret:
            end = secret.end() if secret.group() in ("://", "=") else secret.start()
            message = f"{message[:end]}(not shown: it may hold a password)"
        super().error(message)


def _add_population_arguments(population: argparse.ArgumentParser) -> None:
    population.add_argument("--ontology", required=True, type=Path)
    population.add_argument("--data", type=Path, help="RDF file; TriG and N-Quads keep their named graphs")
    population.add_argument("--sparql", metavar="ENDPOINT", help="profile a live SPARQL 1.1 endpoint instead of --data")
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
    population.add_argument("--shapes", type=Path, help="SHACL shapes file to profile against the data")
    population.add_argument("--manifest", type=Path, help="pipeline manifest (JSON); never inferred from the graph")
    population.add_argument(
        "--source-map", action="append", default=[], metavar="GRAPH=SOURCE", help="attribute a named graph to a source"
    )
    _add_base_arguments(population)
    _add_observation_arguments(population)
    _add_scope_arguments(population)
    _add_output_arguments(population)
    _add_identity_arguments(population)
    adapter = population.add_argument_group("live stores through an adapter of another package")
    adapter.add_argument("--adapter", metavar="NAME", help="profile a live store through this installed adapter")
    adapter.add_argument(
        "--adapter-option",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="option for the adapter (repeatable). Other users of the machine can see it: keep passwords in the "
        "file of --adapter-config or where the adapter says",
    )
    adapter.add_argument(
        "--adapter-config",
        type=Path,
        metavar="FILE",
        help="options for the adapter as a JSON object; --adapter-option wins over it",
    )
    sparql = population.add_argument_group("live SPARQL options (with --sparql)")
    sparql.add_argument("--sparql-page-size", type=int, default=10_000)
    sparql.add_argument("--sparql-max-pages", type=int)
    sparql.add_argument("--sparql-limit", type=int, help="sample at most this many triples")
    sparql.add_argument("--sparql-graph", help="restrict to one named graph IRI")
    sparql.add_argument("--sparql-timeout", type=float, default=30.0)
    sparql.add_argument("--sparql-inference", choices=("unknown", "none", "store_inference_enabled"), default="unknown")
    sparql.add_argument("--sparql-allow-partial", action="store_true")


def _add_observation_arguments(population: argparse.ArgumentParser) -> None:
    group = population.add_argument_group("observation context (recorded as given, never invented)")
    group.add_argument("--source-system", help="the system the data came from")
    group.add_argument("--tenant", help="the tenant the data belongs to")
    group.add_argument("--pipeline-version", help="the pipeline or mapping version that produced the data")
    group.add_argument("--dataset-version", help="the dataset version")
    group.add_argument("--time-window-start", help="start of the period the data covers (ISO 8601 with UTC offset)")
    group.add_argument("--time-window-end", help="end of the period the data covers (ISO 8601 with UTC offset)")
    group.add_argument(
        "--input-inference",
        choices=("none", "materialized", "unknown"),
        help="whether --data holds only asserted triples ('none') or triples a reasoner materialized into it; "
        "the profiler cannot tell, so an undeclared input is 'unknown', never asserted "
        "(for --sparql use --sparql-inference, for --adapter an option of the adapter)",
    )


def _add_scope_arguments(population: argparse.ArgumentParser) -> None:
    group = population.add_argument_group("scope of the statistics")
    group.add_argument(
        "--exclude-namespace",
        action="append",
        default=[],
        metavar="IRI",
        help="leave every predicate starting with this IRI out of the statistics (repeatable); "
        "recorded in the context, and profiles with different exclusions are not comparable",
    )
    group.add_argument(
        "--exclude-predicate",
        action="append",
        default=[],
        metavar="IRI",
        help="leave this predicate out of the statistics (repeatable); rdf:type cannot be excluded",
    )


def _add_base_arguments(population: argparse.ArgumentParser) -> None:
    group = population.add_argument_group("relative IRIs")
    group.add_argument("--base-iri", help="resolve relative IRIs in --data against this absolute IRI")
    group.add_argument("--ontology-base-iri", help="resolve relative IRIs in --ontology against this absolute IRI")


def _add_output_arguments(population: argparse.ArgumentParser) -> None:
    group = population.add_argument_group("report size")
    group.add_argument("--top-k", type=int, default=10, help="size of the top_terms summaries")
    group.add_argument(
        "--distribution-limit",
        type=int,
        default=DEFAULT_DISTRIBUTION_LIMIT,
        help=(
            "entries kept in each capped list (types, namespaces, classes and properties of the graph sections, edge "
            "signatures, authorities, rejection reasons); the class by property coverage matrix keeps at most 100 "
            "classes and 100 properties"
        ),
    )
    group.add_argument(
        "--terms-offset", type=int, default=0, help="skip this many terms of the stable-ordered inventory"
    )
    group.add_argument("--terms-limit", type=int, help="return at most this many terms; aggregates are unaffected")
    group.add_argument(
        "--abstract-term",
        action="append",
        default=[],
        metavar="IRI",
        help="treat a term as abstract (not counted unused)",
    )


def _add_identity_arguments(population: argparse.ArgumentParser) -> None:
    group = population.add_argument_group("identity and linkage (never dereferences any URL)")
    group.add_argument("--identity", action="store_true", help="add the identity section")
    group.add_argument("--identifier-property", action="append", default=[], metavar="IRI")
    group.add_argument("--fingerprint-property", action="append", default=[], metavar="IRI")
    group.add_argument("--local-authority", action="append", default=[], metavar="AUTHORITY")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="ontolint-profile")
    parser.add_argument("--version", action="version", version=f"ontolint-profile {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    population = subparsers.add_parser("population", help="profile how RDF data populates an ontology")
    _add_population_arguments(population)
    diff = subparsers.add_parser("diff", help="compare two saved profiles (JSON)")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    diff.add_argument("--force", action="store_true", help="compare even when the profiles are not comparable")
    regression = subparsers.add_parser("regression", help="report on an ordered series of saved profiles")
    regression.add_argument("profiles", nargs="+", type=Path)
    return parser


def _source_map(pairs: Sequence[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for pair in pairs:
        graph, separator, source = pair.rpartition("=")
        if not separator or not graph or not source:
            raise ValueError(f"--source-map expects GRAPH=SOURCE, got {pair!r}")
        mapping[graph] = source
    return mapping


def _sparql_adapter(args: argparse.Namespace) -> SparqlAdapter:
    authorization = os.environ.get(_AUTH_ENV, "").strip(" \t\r\n")
    return SparqlAdapter(
        endpoint=args.sparql,
        page_size=args.sparql_page_size,
        max_pages=args.sparql_max_pages,
        timeout_s=args.sparql_timeout,
        named_graph=args.sparql_graph,
        limit=args.sparql_limit,
        inference=args.sparql_inference,
        headers={"Authorization": authorization} if authorization else None,
        allow_partial=args.sparql_allow_partial,
    )


def _adapter_options(args: argparse.Namespace) -> dict[str, Any]:
    """The options of ``--adapter-config`` and ``--adapter-option``. An error quotes no value: one may be a password."""
    options: dict[str, Any] = {}
    if args.adapter_config is not None:
        try:
            loaded = json.loads(args.adapter_config.read_text(encoding="utf-8"))
        except (ValueError, RecursionError) as error:  # nested too deeply
            where = f" (line {error.lineno})" if isinstance(error, json.JSONDecodeError) else ""
            raise ValueError(f"{args.adapter_config}: not valid JSON in UTF-8{where}") from None
        if not isinstance(loaded, dict):
            raise ValueError(f"{args.adapter_config}: expected a JSON object")
        options.update(cast("dict[str, Any]", loaded))
    given: set[str] = set()
    for pair in args.adapter_option:
        key, separator, value = pair.partition("=")
        if not separator or not key:
            raise ValueError("--adapter-option expects KEY=VALUE (the text given is not shown: it may hold a password)")
        if key in given:
            raise ValueError(f"--adapter-option {key} is given twice; write a list in the file of --adapter-config")
        given.add(key)
        options[key] = value
    return options


def _refuse_sparql_options(args: argparse.Namespace) -> None:
    """With ``--adapter`` they would have no effect, and the store would be read without the limit asked for."""
    defaults = vars(_parser().parse_args(["population", "--ontology", "any"]))
    for name, value in vars(args).items():
        if name.startswith("sparql_") and value != defaults[name]:
            raise ValueError(f"--{name.replace('_', '-')} applies to --sparql; an adapter has its own options")


def _live_adapter(args: argparse.Namespace) -> SnapshotAdapter:
    return _sparql_adapter(args) if args.adapter is None else load_adapter(args.adapter, _adapter_options(args))


def _timestamp(text: str | None, flag: str) -> datetime | None:
    if text is None:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError as error:
        raise ValueError(f"{flag} is not an ISO 8601 timestamp: {text!r}") from error


def _base_iri(text: str | None, flag: str) -> str | None:
    if text is None:
        return None
    parts = urlsplit(text)
    if not (parts.scheme and parts.netloc):
        raise ValueError(f"{flag} must be an absolute IRI with an authority, such as https://example.org/dir/")
    return text


def _identity_config(args: argparse.Namespace) -> IdentityConfig | None:
    if not (args.identity or args.identifier_property or args.fingerprint_property or args.local_authority):
        return None
    return IdentityConfig(
        identifier_properties=frozenset(args.identifier_property),
        fingerprint_properties=frozenset(args.fingerprint_property),
        local_authorities=frozenset(args.local_authority),
    )


def _options(args: argparse.Namespace) -> ProfileOptions:
    window = (
        _timestamp(args.time_window_start, "--time-window-start"),
        _timestamp(args.time_window_end, "--time-window-end"),
    )
    return ProfileOptions(
        include_deprecated=args.include_deprecated,
        include_terms=not args.no_terms,
        reasoning="asserted" if args.reasoning == "none" else "rdfs",
        shapes_path=args.shapes,
        manifest_path=args.manifest,
        source_map=_source_map(args.source_map) or None,
        abstract_terms=frozenset(args.abstract_term),
        data_base_iri=_base_iri(args.base_iri, "--base-iri"),
        ontology_base_iri=_base_iri(args.ontology_base_iri, "--ontology-base-iri"),
        top_k=args.top_k,
        distribution_limit=args.distribution_limit,
        terms_offset=args.terms_offset,
        terms_limit=args.terms_limit,
        identity=_identity_config(args),
        source_system=args.source_system,
        tenant=args.tenant,
        pipeline_version=args.pipeline_version,
        dataset_version=args.dataset_version,
        time_window=window if any(window) else None,
        input_inference=args.input_inference,
        excluded_namespaces=frozenset(args.exclude_namespace),
        excluded_predicates=frozenset(args.exclude_predicate),
    )


def _some(names: Sequence[str]) -> str:
    more = f" and {len(names) - _SHOWN} more" if len(names) > _SHOWN else ""
    return ", ".join(names[:_SHOWN]) + more


def _source_map_warning(source_map: Mapping[str, str] | None, provenance: Mapping[str, Any] | None) -> str | None:
    """What is wrong with ``--source-map``: an entry that names no graph leaves the graph it was meant for alone."""
    if not source_map:
        return None
    if provenance is None:
        return "--source-map has no effect: this input has no named graphs (TriG, N-Quads and TriX files can have them)"
    unmatched: list[str] = provenance["unmatched_source_map_graphs"]
    if not unmatched:
        return None
    graphs = sorted(provenance["graphs"])
    return f"--source-map names no graph of the data: {_some(unmatched)}. The {len(graphs)} graphs are: {_some(graphs)}"


def _run_population(args: argparse.Namespace) -> str:
    if sum(source is not None for source in (args.data, args.sparql, args.adapter)) != 1:
        raise ValueError("exactly one of --data, --sparql or --adapter is required")
    if args.adapter is None and (args.adapter_option or args.adapter_config is not None):
        raise ValueError("--adapter-option and --adapter-config need --adapter")
    if args.adapter is not None:
        _refuse_sparql_options(args)
    if args.data is None and args.input_inference is not None:
        how = "--sparql-inference" if args.adapter is None else "an option of its adapter"
        raise ValueError(f"--input-inference applies to --data; declare a live store's inference with {how}")
    options = _options(args)
    if args.data is not None:
        profile = profile_files_as_profile(args.ontology, args.data, options=options)
    else:
        profile = profile_snapshot(args.ontology, _live_adapter(args), options=options)
    if warning := _source_map_warning(options.source_map, profile.provenance):
        print(f"warning: {warning}", file=sys.stderr)
    return json.dumps(profile.as_dict(), indent=2, sort_keys=True) if args.format == "json" else text_report(profile)


def _load_profile(path: Path) -> dict[str, Any]:
    loaded = json.loads(path.read_text())
    if not isinstance(loaded, dict):
        raise ValueError(f"{path}: expected a JSON object (a profile)")
    return cast("dict[str, Any]", loaded)


def _run_diff(args: argparse.Namespace) -> tuple[str, int]:
    result = diff_profiles(_load_profile(args.before), _load_profile(args.after), force=args.force)
    code = 0 if result["comparable"] else EXIT_NOT_COMPARABLE
    return json.dumps(result, indent=2, sort_keys=True), code


def _run_regression(args: argparse.Namespace) -> tuple[str, int]:
    report = regression_report([_load_profile(path) for path in args.profiles])
    return json.dumps(report, indent=2, sort_keys=True), 0


def _message(error: Exception) -> str:
    """The error text, or for a file that cannot be parsed one line that starts with its name (its note)."""
    notes: list[str] = getattr(error, "__notes__", [])
    return ": ".join((*notes, " ".join(str(error).split()))) if notes else str(error)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "population":
            output, code = _run_population(args), 0
        elif args.command == "diff":
            output, code = _run_diff(args)
        elif args.command == "regression":
            output, code = _run_regression(args)
        else:
            return EXIT_USAGE
    except (OSError, ValueError, SyntaxError, ParserError, AdapterError) as error:
        print(f"error: {_message(error)}", file=sys.stderr)
        return EXIT_USAGE
    print(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
