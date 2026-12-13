# Ontology population metrics

## Purpose

`ontolint-profile` describes how real RDF data populates an ontology.

It is not intended to produce a universal ontology-quality score. A graph can be sparse because the source is small, contain unknown terms because it integrates external vocabularies, or leave classes unused because they are abstract or future-facing. The profiler must report observations and conformance evidence separately from interpretation.

The central question is:

> What does this dataset actually contain, how does that compare with the declared model, and which conclusions are justified by the observation scope?

## Measurement principles

Every metric must declare:

- its population and unit of observation;
- its numerator and denominator;
- its ontology and dataset scope;
- whether it uses asserted data, inferred data, or both;
- whether the graph is complete, partial, or sampled;
- the source, time window, and pipeline version;
- what “unknown” means and how it differs from “invalid”;
- what action, if any, the metric is allowed to trigger.

Metrics without denominators are counts. Counts are useful, but they are not rates and should not be presented as quality judgments.

The profiler must not silently convert:

- absent into invalid;
- unknown into invalid;
- unused into defective;
- frequent into correct;
- declared into adopted;
- inferred into asserted;
- a sample into a complete graph.

## Observation context

The report should record enough context to make two profiles comparable:

- ontology identifier, version, and content digest;
- dataset identifier, version, and content digest;
- profiler version and profile schema version;
- observation timestamp and source time window;
- source system, tenant, and pipeline identifiers;
- named graph scope;
- sample size and sampling method;
- parser and serialization format;
- import closure used;
- reasoning regime;
- asserted/inferred/materialized status;
- excluded namespaces and predicates;
- whether blank nodes and provenance were retained;
- completeness and pagination indicators.

Without this context, a profile is an unqualified measurement and should not be used for regression comparison.

## Metric families

### 1. Scale and graph shape

These metrics describe the observed graph without judging it:

- total triples;
- asserted triples;
- inferred triples;
- unique subjects, predicates, and objects;
- URI objects, literals, and blank nodes;
- subjects without `rdf:type`;
- named graph count;
- connected components;
- self-loop count;
- in-degree and out-degree distributions;
- average, median, p95, and maximum degree;
- literal-to-resource ratio;
- blank-node ratio;
- duplicate or isomorphic subgraph counts where measurable.

Means alone are inadequate. A graph with an average out-degree of 4 may contain a small number of entities with millions of outgoing edges. Percentiles and tail counts are required.

### 2. Vocabulary adoption

For every eligible ontology term, report:

- assertion count;
- distinct subject count;
- distinct object count;
- usage rate;
- first and last observation;
- source and tenant distribution;
- time distribution;
- asserted versus inferred usage;
- whether the term is deprecated, abstract, annotation-only, imported, or optional.

Useful summaries include:

- declared class adoption;
- declared property adoption;
- weighted adoption by assertion volume;
- percentage of data using declared predicates;
- percentage of entities using declared classes;
- terms never observed;
- terms observed only in metadata;
- terms used outside their intended scope.

The eligible-term set must be explicit. A deprecated or abstract class must not inflate the “unused class” rate unless the caller asks for that view.

### 3. Class population

For each class:

- instance count;
- distinct instance count;
- direct versus inferred instance count;
- percentage of typed entities;
- leaf versus abstract usage;
- class depth;
- multi-typed entity count;
- disjoint-class co-occurrences;
- source and time distribution;
- generic-type usage.

Graph-level summaries:

- typed-entity rate;
- untyped-entity rate;
- average and percentile classes per entity;
- multi-typing rate;
- generic-type rate;
- class hierarchy coverage;
- disjointness violation rate.

An unused class is an observation, not automatically a defect.

### 4. Property population

For each property:

- assertion count;
- distinct subjects and objects;
- values per subject distribution;
- zero-, one-, and multi-value rates;
- p50, p95, p99, and maximum cardinality;
- object uniqueness;
- literal/resource split;
- datatype distribution;
- language-tag distribution;
- URI namespace distribution;
- empty-string rate;
- inverse and reciprocal usage;
- self-loop rate;
- subject/object type distribution;
- domain/range applicability;
- source and time distribution.

Do not use a single average to characterize cardinality. Long tails are often the operational problem.

### 5. Domain, range, and semantic conformance

For each applicable assertion, distinguish:

- compatible;
- incompatible;
- unknown because the subject or object is untyped;
- not applicable because no constraint exists;
- unevaluable because imports or reasoning are incomplete.

Report:

- domain-compatible rate;
- range-compatible rate;
- violation count and rate;
- unknown-type rate;
- violations by source, tenant, and time;
- asserted-only versus inferred results.

The denominator must be the applicable assertion population, not all triples. “Unknown” must not be merged with “invalid”.

### 6. Datatype and literal quality

Useful metrics include:

- datatype conformance;
- datatype omission;
- invalid lexical forms;
- language-tag validity;
- language-tag coverage;
- datatype drift by source;
- numeric range violations;
- date/time timezone consistency;
- normalization collisions;
- empty or whitespace-only literals;
- literal length distributions.

These metrics concern observed data quality. They do not prove that the ontology selected the right datatype.

### 7. Cardinality and shape conformance

When SHACL or another constraint system is provided, report:

- shape coverage;
- target-node count;
- conforming-node count;
- violation count and rate;
- severity distribution;
- missing-property rate;
- invalid-value rate;
- excess-value rate;
- constraints with no target nodes;
- constraints that were skipped or unevaluable.

A shape with zero targets is not automatically conforming. It is unobserved.

### 8. Identity and linkage

Measure separately from ordinary vocabulary usage:

- duplicate identifiers;
- one identifier with conflicting values;
- duplicate entities by configured fingerprint;
- `owl:sameAs` count and reciprocal rate;
- external-link rate;
- broken external-link rate;
- orphan-node rate;
- dangling references;
- namespace migration;
- URI normalization collisions;
- blank-node reuse or explosion.

Identity errors can make a graph unusable even when all triples are syntactically valid.

### 9. Provenance and pipeline behavior

The graph alone cannot explain why data is absent. Pipeline instrumentation should expose:

- source records read;
- records accepted, rejected, and partially mapped;
- records producing zero triples;
- triples generated per source record;
- mapping coverage;
- rejection reasons;
- validation failures before and after insertion;
- duplicate suppression;
- insert, upsert, update, and delete counts;
- retries and failed batches;
- partial-batch behavior;
- ingestion latency and throughput;
- late-arriving data;
- mapping, pipeline, and schema versions.

These metrics should not be guessed from the final graph. They require manifests or pipeline telemetry.

### 10. Temporal and comparative metrics

For repeated profiles, calculate:

- growth in triples and entities;
- growth by class and property;
- term adoption velocity;
- terms becoming unused;
- new undeclared classes and predicates;
- schema and datatype drift;
- source drift;
- entity churn;
- update and deletion rates;
- freshness lag;
- stale-data rate;
- change points;
- profile differences across pipeline versions.

Comparisons must identify whether a change came from the ontology, the source, the mapper, the inference configuration, the sample, or the data itself.

### 11. Operational graph metrics

These are useful but should remain distinct from population profiling:

- hot predicates and classes;
- query frequency by pattern;
- query latency;
- failed query rate;
- traversal depth;
- high-fanout query cost;
- index usage;
- storage cost per triple and entity;
- update contention;
- cache behavior;
- materialization cost.

These require database-specific telemetry and should live in optional adapters, not in the snapshot profiler.

## Status model

Every evaluated term or assertion should be able to land in more than a binary pass/fail state:

- `observed_valid`;
- `observed_invalid`;
- `observed_unknown`;
- `not_observed`;
- `not_applicable`;
- `not_evaluable`;
- `excluded_by_scope`.

This is essential for partial datasets, missing imports, incomplete typing, and optional ontology terms.

## Metric output

The first useful output is not a score. It is a machine-readable profile with per-term counts and rates:

```json
{
  "term": "https://example.org/Person",
  "kind": "class",
  "declared": true,
  "assertion_count": 180342,
  "distinct_entity_count": 180342,
  "inferred_count": 0,
  "sources": ["crm", "registry"],
  "status": "observed_valid"
}
```

Large reports need top-k summaries, pagination, stable ordering, and an option to omit full term inventories while retaining aggregates.

## Implementation phases

### Phase 1: reliable snapshot description

- observation context;
- triple/entity/literal counts;
- per-class counts;
- per-property counts;
- declared, observed, and undeclared terms;
- cardinality distributions;
- stable JSON schema.

### Phase 2: semantic profiling

- asserted/inferred modes;
- domain/range evaluation;
- datatype analysis;
- class hierarchy analysis;
- unknown versus invalid states.

### Phase 3: shapes and provenance

- named graphs;
- SHACL profiling;
- source attribution;
- pipeline manifests;
- per-source comparison.

### Phase 4: temporal comparison

- profile diff;
- drift detection;
- growth and churn;
- regression reports.

### Phase 5: live adapters

Only after snapshot semantics are stable:

- SPARQL;
- GraphDB or RDF4J;
- Neo4j;
- other vendor-specific adapters.

Live adapters must declare pagination, consistency, inference, timeout, and sampling behavior. A live query is not automatically equivalent to a snapshot.

## Implementation status

All five phases are implemented. Phase 5 ships one generic SPARQL adapter; other stores plug in through a small protocol and are deliberately not bundled.

```
ontolint-profile population --ontology onto.ttl (--data data.ttl | --sparql ENDPOINT) \
    [--reasoning none|rdfs] [--format json|text] [--no-terms] [--include-deprecated] \
    [--shapes shapes.ttl] [--manifest manifest.json] [--source-map GRAPH=SOURCE ...]
ontolint-profile diff before.json after.json [--force]
ontolint-profile regression p1.json p2.json p3.json ...
```

Exit codes: `0` success, `2` usage or input error (reported on stderr as `error: ...`, never a traceback), `3` `diff` found the profiles not comparable. Optional report sections (`shapes`, `provenance`, `manifest`) are `null` when not requested, never an empty object.

Output schema version: `1`. Adding keys is compatible; removing or renaming a key, or changing its meaning, bumps the version.

### Phase 1 (done)

- `context`: ontology and dataset identifier, sha256 of the file bytes, format, profiler and schema version, observation time (injected, never read inside the profiler), reasoning mode, data status, unresolved `owl:imports` (listed, never fetched), sample (`null`), completeness.
- `graph`: triples, subjects, predicates, objects, typed and untyped entity counts and rates, object-kind split, literal-to-resource and blank-node ratios, self-loops, in and out degree distributions with a p99 hub threshold.
- `terms`: per class and per property inventory with counts, status, deprecation, cardinality tails, datatype and language distributions.

### Phase 2 (done)

- `semantic.mode`: `asserted` (default) or `rdfs`. `rdfs` adds `rdfs:subClassOf` closure only. `rdfs:subPropertyOf` closure is implemented in `reasoning.py` but is not applied to property counts or domain/range.
- `semantic.domain_range`: compatible, incompatible, unknown, not applicable and not evaluable counts for `domain` and `range`, with rates over the applicable assertions, per-property breakdowns, and up to 100 sample violations.
- `semantic.literals`: invalid lexical forms, unevaluable datatypes, language-tag shape and coverage, empty and whitespace-only strings, length distribution, per-property datatype drift.
- `semantic.hierarchy`: class depth, leaf classes, classes per entity, multi-typing, generic-type usage, hierarchy coverage, disjointness co-occurrence.
- Term records carry `inferred_count`. A class observed only through inference keeps `assertion_count: 0` and status `not_observed`: inferred is not adopted.

### Phase 3 (done)

- **Named graphs.** TriG, N-Quads and TriX inputs keep their graphs. The main profile covers the union, `context.named_graph_scope` becomes `named_graphs`, and a `provenance` section profiles each graph and each source separately. A graph with no `--source-map` entry is `unattributed`; a source is never guessed from a graph name.
- **Per-source comparison.** Every number is computed from that source's graphs alone, not from the pooled graph. A term absent from a source is listed under `missing_from`, never marked invalid.
- **SHACL.** `--shapes` profiles the data against the shapes with pyshacl (no inference, no imports followed, no advanced features). Targets are resolved by the profiler so that a shape with zero targets is reported `not_observed` rather than conforming, and shape coverage drops accordingly. Shapes using `sh:sparql`, `sh:target`, `sh:rule` or `sh:js` are `not_evaluable` and listed under `skipped_constraints`. A malformed shapes graph yields an `error` string and `not_evaluable` shapes, not a traceback. `sh:severity` on a node shape does not propagate to its property shapes.
- **Pipeline manifests.** `--manifest` takes telemetry from the pipeline, validates it strictly (negative counts and `accepted + rejected > read` are rejected), and reports acceptance, rejection, partial-mapping and zero-triple rates. Missing fields stay `null`, never `0`. These numbers come only from the manifest and are never inferred from the graph. When named graphs are present the manifest's `triples_generated` is reconciled with the observed triples per source. A difference is reported as `relation: delta_nonzero`; it is an observation, not a verdict.

### Phase 4 (done)

- `diff` refuses to compare profiles that are not comparable (different schema version, reasoning mode, data status, completeness, named-graph scope, import handling or sample) unless `--force` is given, and says why. Changed ontology or dataset digests are warnings and drive attribution.
- Attribution says which of ontology, dataset, mapper, inference configuration and sample changed, using only context fields. `unknown` means a digest or version is missing; a numeric change is never attributed further. The mapper is always `unknown` until profiles carry a `pipeline_version`.
- Growth, new and unused terms, newly undeclared terms, datatype and language drift, rate deltas, and term churn (added, removed, Jaccard) are reported. Entity churn, update and deletion rates, and freshness are reported as `not_evaluable`: a profile does not contain entity sets, so they cannot be derived and are not estimated.
- `regression` runs consecutive diffs over an ordered series and lists every non-comparable adjacent pair instead of skipping it. Change points use a median/MAD z-score over the preceding window, computed per comparable segment so a window never spans a gap. The detector is deliberately simple and can flag consecutive points after a level shift until the window absorbs it.

### Phase 5 (done)

- `--sparql ENDPOINT` fetches a SPARQL 1.1 endpoint into a local snapshot, which the same profiler then reads. GraphDB and RDF4J repositories are plain SPARQL endpoints; `rdf4j_repository_url` and `graphdb_repository_url` build their URLs. Neo4j and other non-SPARQL stores are intentionally not bundled and plug in by implementing `SnapshotAdapter.fetch()`.
- The fetch is declared in `context.snapshot`: pagination (method, page size, pages fetched), consistency (`none_guaranteed` for paged reads of a mutable store), inference as declared by the caller (`unknown` by default), timeout, sampling, completeness (`complete`, `partial`, `sampled` or `truncated`), named graph, start and end time. `context.completeness` and `context.sample` follow it, and a live source has no byte digest (`dataset.digest` is `null`).
- A failed page raises an error; a partial graph is returned only with `--sparql-allow-partial`, and is then labelled `partial`. Hitting `--sparql-max-pages` is `truncated`; `--sparql-limit` is `sampled`.
- Credentials: userinfo in the URL is sent as a Basic header and removed from everything that is declared or reported. A bearer or other `Authorization` value can be supplied through the `ONTOLINT_SPARQL_AUTHORIZATION` environment variable, which keeps it out of the process list. Headers never appear in the declaration or in error messages.
- Redirects are refused. urllib would replay the request headers, including credentials, to the redirect target, so the adapter fails with a message naming the target and asks for the final endpoint URL.
- `--sparql-graph` rejects characters that are not valid in an IRI rather than escaping them, so the value cannot alter the query.
- Blank-node labels are not stable across pages, so a fetch that contains blank nodes carries an explicit warning in the declaration.

### Semantic choices

- Unknown never merges into incompatible. A node with no `rdf:type` is absent from the type index, which means unknown, not empty.
- With several constraints on one property, any definite violation gives `incompatible`; otherwise any unevaluable constraint (for example a blank-node restriction) gives `not_evaluable`; otherwise an untyped node gives `unknown`; otherwise `compatible`.
- `rdfs:Resource` and `owl:Thing` accept any resource, including untyped ones.
- A literal against a class range is incompatible. A resource against a datatype range is incompatible.
- Datatype ranges match the exact datatype. There is no XSD subtype derivation, so an `xsd:integer` literal does not satisfy `xsd:decimal`. Some conforming data will be reported as incompatible until derivation is added.
- A plain literal is `xsd:string`. A language-tagged literal is `rdf:langString`.
- A literal with an unknown datatype is `unevaluable`, never invalid.
- `rdf:type` triples are excluded from property and literal statistics.
- Deprecated terms (`owl:deprecated true`) are excluded from the `unused_*` lists unless `--include-deprecated` is given. They are still listed in `terms` with `deprecated: true`.
- Rates whose denominator is zero are `null`, never `0`.

### Known limitations

- Disjointness co-occurrence is a lower bound under `asserted`, because inferred types are not visible.
- The language-tag check is a shape check, not registry validation. rdflib rejects malformed tags at parse time, so `language_tag_invalid_count` is rarely non-zero on parsed files.
- Zero-value rates for properties are not reported. They need a defined applicable population, which depends on domain evaluation per class.
- The whole graph is held in memory, including for live sources, which are paged into a local graph. Very large stores need `--sparql-limit` sampling; a streaming profiler is not implemented.
- Paged LIMIT/OFFSET reads of a store that is being written to can miss or repeat triples. The declaration says `none_guaranteed`; use a quiet store or a snapshot-isolated endpoint for a regression baseline.
- Operational metrics (section 11 of this document: query latency, index usage, storage cost) are not implemented. They need database-specific telemetry and belong in optional adapters, and a snapshot profile must not be read as operational behaviour.
- Identity and linkage (section 8) is not implemented beyond what falls out of the per-source comparison.
- Property `inferred_count` is always `0`.

### Acceptance criteria still open

The synthetic-test criterion is met for every Phase 1 and 2 metric. These are not yet met, so the schema should be treated as provisional:

- a real-data example for each metric (criterion 7);
- a stability assessment across repeated runs on different serializations of the same graph (criterion 8). Output is deterministic for a fixed input and clock, but digests change when bytes change even if the graphs are isomorphic;
- a written interpretation and non-interpretation for each metric (criterion 9).

## Explicit non-goals

The project must not initially:

- produce one universal ontology-quality score;
- treat unused terms as defects;
- treat frequent terms as correct;
- infer pipeline failures from graph absence alone;
- silently include imports or inferred triples;
- hide sampling and denominator choices;
- bundle every graph-database driver;
- turn exploratory observations into lint failures without evidence;
- claim that snapshot data represents operational query behavior.

## Acceptance criteria for a metric

A metric should not enter the stable schema until it has:

1. a precise definition;
2. an explicit numerator and denominator;
3. a documented observation scope;
4. asserted/inferred semantics;
5. behavior for missing, unknown, and incomplete data;
6. a synthetic test case;
7. a real-data example;
8. a stability assessment across repeated runs;
9. a documented interpretation and non-interpretation;
10. a clear reason someone would act on it.

If nobody can explain what decision the metric changes, it is probably dashboard decoration.

