<p align="center">
  <img src="https://raw.githubusercontent.com/arnaudgelas/ontolint-profile/main/logo.png" alt="ontolint-profile logo" width="200">
</p>

# ontolint-profile

Profile how real RDF data populates an ontology.

This project is intentionally separate from [`ontolint`](https://github.com/arnaudgelas/ontolint).
`ontolint` checks ontology artifacts and lint rules;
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

# Add identity and linkage metrics (duplicate identifiers are only checked for the properties you name)
ontolint-profile population --ontology ontology.ttl --data graph.ttl \
    --identity --identifier-property https://example.org/ns#code

# Profile a live SPARQL 1.1 endpoint (GraphDB and RDF4J repositories included)
ontolint-profile population --ontology ontology.ttl --sparql https://example.org/repositories/main --sparql-limit 100000

# Compare saved profiles
ontolint-profile population --ontology ontology.ttl --data graph.ttl > before.json
ontolint-profile diff before.json after.json
ontolint-profile regression p1.json p2.json p3.json
```

Other useful options: `--format text` for a short summary, `--sparql-inference` to declare whether a live store returns
inferred triples, `--no-terms` to omit the per-term inventory while
keeping aggregates, `--distribution-limit N` to keep more or fewer entries in the per-property, per-class, edge-signature,
authority and rejection-reason distributions (the class by property coverage matrix never lists more than 100 classes
or 100 properties, whatever `N`), `--include-deprecated` to count deprecated terms among the unused ones.
Use `--abstract-term IRI` repeatedly to exclude abstract terms from adoption. Use the same term selection
options for both profiles. A change to either option can alter the unused counts with no change to the data,
so `diff` refuses to compare different recorded policies, or a known policy with an older profile that
lacks the policy. Two older profiles without recorded policies remain comparable for backward compatibility,
not because their policies are known to match. `diff --force` deliberately overrides the gate and may report
eligibility-driven differences. Regenerate historical profiles with matching options for eligibility-sensitive comparisons.

An input file cannot make the profiler read another file or contact a host. A JSON-LD `@context` has to be written
inside the document: one named by URL or path ends the run with an error. A SHACL SPARQL constraint that uses
`SERVICE` is refused and the shapes section reports the error. The endpoint you pass to `--sparql` is contacted as
usual. Graphs you parse yourself and pass to the library were loaded by your code, so this does not cover their
loading.

Exit codes: `0` success, `2` usage or input error (printed as `error: ...` on stderr), `3` `diff` found the two
profiles not comparable.

## What the profile contains

- **`context`** - what was observed: ontology and dataset identifiers and sha256 digests, profiler and schema
  version, observation time, reasoning mode, whether the input already holds inferred triples (as declared),
  the `owl:imports` left unresolved (they are never followed), named-graph scope,
  sampling and completeness, and, for live sources, how the snapshot was fetched.
- **`graph`** - triples, entities, object kinds, typed and untyped rates, degree distributions with tails, overall and per
  class, who points at whom (source class, predicate, target class), and which properties the instances of each class
  have.
- **`terms`** - one record per class and property: counts, status, deprecation, cardinality tails, datatypes.
- **`semantic`** - domain and range conformance, literal and datatype quality, class hierarchy and disjointness.
- **`shapes`**, **`provenance`**, **`manifest`**, **`identity`** - `null` unless there is something to report them
  from: `--shapes`, a named-graph input, `--manifest` and `--identity`.

Every rate states its denominator and is `null` when that denominator is empty, never `0`. Terms and assertions land
in a status model that separates `observed_valid`, `observed_unknown`, `not_observed`, `not_applicable`,
`not_evaluable` and `excluded_by_scope`; unknown is never reported as invalid, unused is never reported as defective,
and inferred is never reported as asserted. The full definitions, semantic choices and limitations are in
[`docs/population-metrics.md`](https://github.com/arnaudgelas/ontolint-profile/blob/main/docs/population-metrics.md); every output key is described in
[`docs/metric-catalog.md`](https://github.com/arnaudgelas/ontolint-profile/blob/main/docs/metric-catalog.md).
[SHACL support](https://github.com/arnaudgelas/ontolint-profile/blob/main/docs/shacl-support.md) says which constructs of a shapes graph are evaluated. A node whose shapes
could not be checked in full is counted apart, not as conforming, and
[SHACL coverage loss](https://github.com/arnaudgelas/ontolint-profile/blob/main/docs/shacl-coverage-loss.md) says what that does to the rates.

## Status

The current output schema is `4`, written since version 0.4.0. The package is in an early stage: below 1.0.0, a minor release may
change the schema.

**Upgrading from 0.3.0 or earlier:** `diff` refuses to compare profiles of another schema with new ones, so re-profile
your baseline. Keys were renamed and removed, and some numbers changed meaning: a SHACL node that was not checked no
longer counts as conforming, a failed SHACL validation reports `null` instead of zero findings, and more datatypes are
checked by value and spelling. For SHACL reports see
[Migrating to output schema 4](https://github.com/arnaudgelas/ontolint-profile/blob/main/docs/migrating-to-schema-4.md); the
[changelog](https://github.com/arnaudgelas/ontolint-profile/blob/main/CHANGELOG.md) says how to migrate for each breaking change.

Treat the schema as provisional: the metrics have been checked against only a few real datasets, and those runs
[found defects](https://github.com/arnaudgelas/ontolint-profile/tree/main/docs/examples). Known gaps:

- the whole graph is held in memory, including for live sources;
- paged reads of a live store that is being written to carry no consistency guarantee (the report says so);
- a live profile whose blank nodes span several pages, or whose checks the store does not answer, is
  `unverified`, not `complete`;
- operational metrics (query latency, index usage, storage cost), isomorphic-subgraph counts and broken external
  links are not measured;
- `rdfs:subPropertyOf` is not applied to property counts or to domain and range;
- datatype definitions in the ontology (`owl:withRestrictions` facets and the like) are not interpreted: a literal
  of another datatype against such a range is `not_evaluable`, unless it falls outside a built-in datatype that a named definition is restricted from, equivalent to or a subclass of;
  a literal of an unknown (custom) datatype is likewise `not_evaluable` against another datatype range, unless the ontology puts it in a built-in that shares no value with that range.

See the [limitations](https://github.com/arnaudgelas/ontolint-profile/blob/main/docs/population-metrics.md#known-limitations) and the
[open bugs](https://github.com/arnaudgelas/ontolint-profile/issues?q=is%3Aissue+is%3Aopen+label%3Abug), some of
which affect reported numbers.

Neo4j and other non-SPARQL stores are intentionally not bundled. They plug in by implementing the
`SnapshotAdapter` protocol in `ontolint_profile.adapters`. An installed package that registers such an adapter can be used
with `--adapter NAME`; see
[Phase 5](https://github.com/arnaudgelas/ontolint-profile/blob/main/docs/population-metrics.md#phase-5).

## Security

Only profile input you trust. [`SECURITY.md`](https://github.com/arnaudgelas/ontolint-profile/blob/main/SECURITY.md)
says how to use the profiler safely and how to report a vulnerability privately.

## Contributing

See [`CONTRIBUTING.md`](https://github.com/arnaudgelas/ontolint-profile/blob/main/CONTRIBUTING.md) for how to set up,
check and submit a change.

## License

Apache-2.0. See [`LICENSE`](https://github.com/arnaudgelas/ontolint-profile/blob/main/LICENSE) and [`NOTICE`](https://github.com/arnaudgelas/ontolint-profile/blob/main/NOTICE).
