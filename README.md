<p align="center">
  <img src="logo.png" alt="ontolint-profile logo" width="200">
</p>

# ontolint-profile

Profile how real RDF data populates an ontology.

This project is intentionally separate from `ontolint`. `ontolint` checks ontology artifacts and lint rules;
`ontolint-profile` describes observed population data and compares it with the declared model. It does **not**
produce a single "ontology quality score": a graph can be sparse because its source is small, contain unknown terms
because it integrates external vocabularies, or leave classes unused because they are abstract. The profile reports
observations and evidence separately from interpretation.

## Install

Requires Python 3.13 or newer.

```bash
pip install ontolint-profile
ontolint-profile --version
```

## Usage

```bash
# Profile a local snapshot (Turtle, RDF/XML, N-Triples, ...; TriG and N-Quads keep their named graphs)
ontolint-profile population --ontology ontology.ttl --data graph.ttl

# Add RDFS subclass reasoning (what the profiler infers is reported separately from what the input holds)
ontolint-profile population --ontology ontology.ttl --data graph.ttl --reasoning rdfs

# Declare that the file holds asserted triples only (undeclared, its status is reported as unknown)
ontolint-profile population --ontology ontology.ttl --data graph.ttl --input-inference none

# Profile against SHACL shapes and a pipeline manifest, with sources attributed to named graphs
ontolint-profile population --ontology ontology.ttl --data graph.trig \
    --shapes shapes.ttl --manifest manifest.json --source-map https://example.org/g/crm=crm

# Profile a live SPARQL 1.1 endpoint (GraphDB and RDF4J repositories included)
ontolint-profile population --ontology ontology.ttl --sparql https://example.org/repositories/main --sparql-limit 100000

# Compare saved profiles
ontolint-profile population --ontology ontology.ttl --data graph.ttl > before.json
ontolint-profile diff before.json after.json
ontolint-profile regression p1.json p2.json p3.json
```

Other useful options: `--format text` for a short summary, `--no-terms` to omit the per-term inventory while
keeping aggregates, `--include-deprecated` to count deprecated terms among the unused ones.

Exit codes: `0` success, `2` usage or input error (printed as `error: ...` on stderr), `3` `diff` found the two
profiles not comparable.

## What the profile contains

- **`context`** - what was observed: ontology and dataset identifiers and sha256 digests, profiler and schema
  version, observation time, reasoning mode, whether the input already holds inferred triples (as declared),
  the `owl:imports` left unresolved (they are never followed), named-graph scope,
  sampling and completeness, and, for live sources, how the snapshot was fetched.
- **`graph`** - triples, entities, object kinds, typed and untyped rates, degree distributions with tails.
- **`terms`** - one record per class and property: counts, status, deprecation, cardinality tails, datatypes.
- **`semantic`** - domain and range conformance, literal and datatype quality, class hierarchy and disjointness.
- **`shapes`**, **`provenance`**, **`manifest`** - present only when requested, otherwise `null`.

Every rate states its denominator and is `null` when that denominator is empty, never `0`. Terms and assertions land
in a status model that separates `observed_valid`, `observed_unknown`, `not_observed`, `not_applicable`,
`not_evaluable` and `excluded_by_scope`; unknown is never reported as invalid, unused is never reported as defective,
and inferred is never reported as asserted. The full definitions, semantic choices and limitations are in
[`docs/population-metrics.md`](docs/population-metrics.md).

## Status

Version 0.1.0 is an early release. The output schema (version `1`) should be treated as provisional until each
metric has a real-data example and a stability assessment, as the metrics document requires. Known gaps:

- identity and linkage metrics, and operational query metrics, are not implemented;
- the whole graph is held in memory;
- paged reads of a live store that is being written to carry no consistency guarantee (the report says so);
- a literal's value is tested against a datatype range through XSD derivation and, for numbers, the value space;
  other value-based tests (for example a plain string against `xsd:token`) are not made.

Neo4j and other non-SPARQL stores are intentionally not bundled. They plug in by implementing the
`SnapshotAdapter` protocol in `ontolint_profile.adapters`.

## Development

```bash
uv sync
uv run ruff format --check && uv run ruff check && uv run pyright && uv run mypy \
    && uv run mypy --platform win32 && uv run pytest -n auto -W error
```

Keep the core dependency set small; database-specific adapters should be separate packages.

## License

Apache-2.0. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
