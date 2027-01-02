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
- inferred type facts (from the profiler's `rdfs` closure; total triples count the input, which may be materialized);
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
- input versus profiler-inferred usage;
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
- disjointness co-occurrence rate.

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

For the date, time, duration and binary datatypes, `xsd:language` and the XML name datatypes (`NMTOKEN`, `Name`, `NCName`, `ID`, `IDREF`, `ENTITY`) the profiler applies the lexical spaces of XSD 1.1 Part 2 itself, after removing surrounding XML whitespace (these datatypes collapse it); rdflib's own check is missing or wrong for them. `xsd:anyURI`, `normalizedString` and `token` have no lexical form that could be wrong, so their literals are counted as unevaluable, not as checked.

Invalid lexical forms are judged on the text the author wrote, which only holds where this package did the parsing. rdflib otherwise rewrites typed literals while parsing (`"1e3"^^xsd:decimal` becomes `"1000"`, `"TRUE"^^xsd:boolean` becomes `"true"`, `INF` and `NaN` become `inf` and `nan`), so an invalid original would be reported clean.

| Entry point | Lexical forms |
|---|---|
| `profile_files`, `profile_files_as_profile`, the `population` command (`--data`, `--ontology`, `--shapes`) | Exact: parsed with the text kept, [except in three cases](#what-the-parsers-still-change). Lower-case `inf`/`nan` on `xsd:float`/`xsd:double` are invalid. |
| `profile_snapshot` with the bundled SPARQL adapter (`--sparql`) | Exact, as above, for the text the store sends. Some stores rewrite or merge numbers of equal value (`7`, `07`); the read is then `partial`. |
| `profile_snapshot` with another adapter | Exact only if the adapter sets `exact_lexical_forms = True`; otherwise as below. |
| `profile_population`, `profile_named_graphs` on a graph you parsed | Not exact: the original text may be gone, so `inf`/`nan` (what rdflib writes for `INF`, `NaN`, `1e400`) are accepted. Pass `exact_lexical_forms=True` only for a graph parsed inside `ontolint_profile.xsd.exact_lexical_forms()`. |

The switch behind this, `rdflib.NORMALIZE_LITERALS`, is process-global: this package serializes its own parses and SHACL validations, so profiles that run in several threads do not change each other, but a file is not parsed while another thread validates shapes. A host thread building literals during a parse sees them un-normalized. A program that also calls pyshacl itself should not do so in another thread while a profile with shapes runs: pyshacl keeps its settings and caches for the whole process, and such a call does not wait for the profile. And because `"01"^^xsd:integer` and `"1"^^xsd:integer` are different literals, a file that spells one value several ways has more triples than it would have under rdflib's defaults.

#### What the parsers still change

In three cases rdflib changes the text of a literal before this package can see it, also in an exact parse. Nothing in
the profile shows it.

| In the file | What is read | Affects |
|---|---|---|
| Turtle, TriG: an unquoted number with a plus sign or leading zeros (`07`, `+7`, `01.5`), or without a digit before the point (`.5`) | The number without them (`7`, `7`, `1.5`, `0.5`). `07 , +7 , 7` is one triple, not three. | Triple and literal counts, lengths. Trailing zeros (`1.00`) and exponents (`1e3`) are kept. |
| Turtle, TriG: a line break written as CRLF or CR inside a `"""` or `'''` literal | LF | Literal lengths, and samples that hold the text. |
| Any format: an `xsd:token` that begins or ends with a no-break space (U+00A0), an ideographic space (U+3000) or another space that XML does not count as white space | The text without it, although it is part of the value. | Lengths, and the verdict against a range such as `xsd:NCName`, which allows no such character. |

Where the exact text matters, write the number in quotes with its datatype (`"07"^^xsd:integer`) and the line break as
`\r\n`, or use N-Triples or N-Quads, which have only these forms. For the `xsd:token` case, only another datatype
helps. Two serializations of the same data can therefore have slightly different profiles.

#### Long integers and input limits

`numeric_range` checks the value against the declared integer type's bounds. It accepts an optional sign and digits
after trimming surrounding whitespace. An exponent, an embedded space or a trailing letter excludes the literal
from the range check. The comparison uses the digits directly through `Decimal` and leaves Python's integer
conversion limit in place.

The same holds for every other judgement of an integer (`invalid_lexical_form_count`, `declared_range_conformance`,
`rdfs:range`): the digits and the type's bounds decide, not how many digits there are. A downstream application can
still refuse such a value.

SHACL results come from pyshacl, which gets a valid integer of more than 4,300 digits with its value, so it is not
reported for its length. Two limits remain. `sh:datatype` reads rdflib's flag, so an `xsd:long` outside its bounds
passes when it has at most 4,300 digits. An integer that long in the shapes graph has no value there: as a count or a
length it fails the validation, and as a bound it is not compared by value.

A Turtle or TriG file that writes such an integer without quotes (`ex:s ex:p 111…1 .`) is refused by rdflib's parser.
Written as `"111…1"^^xsd:integer` it is read.

A range violation sample retains the text supplied by the graph, including any leading zeros still present.

For untrusted RDF, set limits on input bytes, the number of literals and the length of each literal before
profiling. Reject inputs above those limits at ingestion. The profiler does not enforce a digit cap. Building
a `Decimal` takes time and memory proportional to the number of digits, and the sample count limit
does not bound the size of each sample.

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
- isolated-node rate (no link to another resource);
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
- term adoption velocity (the change in the share of eligible declared terms that are used);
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
- `excluded_by_scope`;
- `evaluated`.

This is essential for partial datasets, missing imports, incomplete typing, and optional ontology terms.

`evaluated` is not a verdict. It marks a block that reports a comparison, which ran and holds its numbers, and only two blocks use it: `semantic.reasoning_sensitivity` (domain and range with the input's types against the same with the `rdfs:subClassOf` closure) and `drift.sources` (the sources of two profiles). A term, assertion, shape or check never gets it: it carries one of the other values. When one of these two blocks did not run, it says `not_applicable` or `not_evaluable` with a `reason`.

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

All five phases are implemented, and so are the metric families the first pass left out (identity and linkage, adoption summaries, property population details). Phase 5 ships one generic SPARQL adapter; other stores plug in through a small protocol and are deliberately not bundled. Every emitted key is documented in [`metric-catalog.md`](metric-catalog.md) with its definition, interpretation, non-interpretation and the decision it informs; a test fails when a key has no row. Worked runs on real data are in [`examples/`](examples/).

```
ontolint-profile population --ontology onto.ttl (--data data.ttl | --sparql ENDPOINT | --adapter NAME) \
    [--reasoning none|rdfs] [--format json|text] [--no-terms] [--include-deprecated] \
    [--base-iri IRI] [--ontology-base-iri IRI] \
    [--shapes shapes.ttl] [--manifest manifest.json] [--source-map GRAPH=SOURCE ...] \
    [--source-system S] [--tenant T] [--pipeline-version V] [--dataset-version V] \
    [--time-window-start ISO] [--time-window-end ISO] \
    [--exclude-namespace IRI ...] [--exclude-predicate IRI ...] \
    [--top-k N] [--terms-offset N] [--terms-limit N] [--abstract-term IRI ...] \
    [--identity] [--identifier-property IRI ...] [--fingerprint-property IRI ...] [--local-authority AUTH ...]
ontolint-profile diff before.json after.json [--force]
ontolint-profile regression p1.json p2.json p3.json ...
```

Exit codes: `0` success, `2` usage or input error (reported on stderr as `error: ...`, never a traceback), `3` `diff` found the profiles not comparable. Optional report sections (`shapes`, `provenance`, `manifest`, `identity`) are `null` when not requested, never an empty object.

### Schema version

Output schema version: `4`. Version 4 collects the corrections made after 0.3.0; the changelog lists each. Adding keys is compatible; removing or renaming a key, or changing its meaning, bumps the version. Version 3 tests literals against datatype ranges by value (XSD derivation, integer bounds, ill-typed literals incompatible), splits `declared_range_conformance` into four disjoint outcomes, and removes the constants and duplicates that carried no information (see the changelog migration lines), and renames `datatype_drift` to `datatype_mixing` and `datatype_drift_by_source` to `datatype_disagreement_by_source`. It no longer counts deactivated SHACL shapes as evaluated (status `excluded_by_scope`). It also changed `context.data_status`: it now composes the declared `input_inference` with the reasoning mode, and an undeclared input is `unknown` instead of `asserted`. It also renames the shapes `violation_count` to `violation_result_count`, adds `violating_node_count`, and leaves nested shapes out of `shape_count`, the coverage rate and `shapes_without_targets`. It also makes sibling metrics consistent: `graph.typed_subjects` counts only subjects with an IRI class, `disjointness.co_occurrence_count` and `violation_rate` become `co_occurrence_entity_count` and `co_occurrence_rate`, `graph.out_degree_tail.entities_above_p99` becomes `entities_above_hub_threshold`, `diff` `adoption_velocity` uses the eligible set, `undeclared_class_delta` is a `{before, after, delta}` object and `drift.domain_range` reports `compatible_rate`. Version 2 changed one meaning: when the ontology has unresolved `owl:imports`, an assertion whose predicate has no declared domain or range used to be `not_applicable` and is now `not_evaluable_unresolved_imports`, because the constraint may live in an import that was not followed. Version 4 removes `semantic.mode` (from profiles and from `diff`), which repeated `context.reasoning`, and renames `diff`'s `drift.sources.undeclared_class_delta` and `domain_violation_rate_delta` to `undeclared_class_count` and `domain_violation_rate`; see the changelog for the other changes of version 4. `diff` refuses to compare profiles of different schema versions.

### What a profile contains

- `context`: ontology and dataset identifier, sha256 of the file bytes, format, version (the ontology's `owl:versionIRI` or `owl:versionInfo`; the dataset's as supplied), the base IRI used and whether it was supplied, profiler and schema version, observation time (injected, never read inside the profiler), source system, tenant, pipeline version and time window (each only as supplied, never invented), reasoning mode, the declared input inference (`--input-inference` for a file, the adapter's `inference` for a live store; `unknown` when undeclared, because the profiler cannot detect materialized inferences), data status (the input's status plus `_and_inferred` under `rdfs`; `asserted` only for an input declared free of inferences), lexical validation (`exact` or `lenient`, see the entry-point table under literals), unresolved `owl:imports` (listed, never fetched), sample, completeness, named-graph scope, and for a live source the full snapshot declaration.
- `graph`: triples, entities, object kinds, typed and untyped rates, degree distributions with a p99 hub threshold, self-loops, weakly connected components, the inferred type-fact count, named-graph count, and `relative_iri_count`. Isomorphic subgraph detection is reported as `not_evaluable`.
- `terms`: one record per class and property: counts, usage rate and its denominator, status, eligibility, deprecated, abstract and annotation-only flags, declared types, the sources that observed it (when named graphs are attributed), and for properties cardinality tails, zero-value rate against a single declared domain, object uniqueness, object namespaces, self-loops, subject and object type distributions, inverse and reciprocal usage, datatypes and languages.
- `adoption`, `top_terms`, `terms_page`: adoption by term and by volume over an explicit eligible set, never-observed terms, terms seen only in metadata; a top-k summary and paging of the inventory. These are computed from the full inventory, so they do not change when terms are paged or omitted.
- `semantic`: domain and range, literals, hierarchy and `reasoning_sensitivity` (below).
- `shapes`, `provenance`, `manifest`, `identity`: present only when requested.

### Phases 1 and 2

Snapshot description and semantic profiling, as in the phase list above. `context.reasoning` is `none` (the default, called `asserted` in the library) or `rdfs`; `rdfs` adds `rdfs:subClassOf` closure. `rdfs:subPropertyOf` closure is implemented in `reasoning.py` but is not applied to property counts or to domain and range. A class observed only through inference keeps `assertion_count: 0` and status `not_observed`: inferred is not adopted.

`semantic.reasoning_sensitivity` was added after running the tool on real data (FOAF and a FOAF card): in asserted mode a node typed `foaf:Person` using `foaf:mbox`, whose domain is `foaf:Agent`, is reported incompatible because the hierarchy is not applied, although it is not a violation. Domain and range are therefore evaluated under both regimes whichever mode was requested, and the profile reports how many incompatible results subclass reasoning resolves. It is `not_applicable` when the ontology declares no subclass axiom.

### Phase 3

- **Named graphs.** TriG, N-Quads and TriX inputs keep their graphs. The main profile covers the union, and a `provenance` section profiles each graph and each source separately. A graph with no `--source-map` entry is `unattributed`; a source is never guessed from a graph name. Every number is computed from that source's graphs alone, including domain and range, literal quality and datatype use; a term absent from a source is listed under `missing_from`, never marked invalid. Datatype drift is reported only where the dominant datatype differs between sources.
- **SHACL.** `--shapes` profiles the data with pyshacl (no inference, no imports, no advanced features). Shapes are found as SHACL 1.0 (section 2.1) defines them, including untyped nodes that only carry a constraint parameter or are used through another shape. A shape with zero targets is `not_observed`, never conforming, unless it is nested: a shape reached only through `sh:node`, `sh:not`, `sh:qualifiedValueShape`, `sh:and`, `sh:or` or `sh:xone` is evaluated as part of the referencing shape, is `not_applicable`, and is listed in `nested_shapes` instead of `shapes_without_targets`. A shape with `sh:deactivated true` (SHACL 1.0, section 2.1.5), and every shape reached only through it, is `excluded_by_scope`, listed in `excluded_shapes` and left out of the shape counts, coverage and graph-level node counts; a shape that uses it is evaluated with every node conforming to it. `violation_result_count` counts SHACL results; `violating_node_count` and `violation_rate` count target nodes. A result is attributed to the shapes above its source (through `sh:property`) only for the focus nodes they handed down, so a shared property shape does not fail a shape whose nodes pass, and a target whose value fails does not count as conforming. When pyshacl rejects the shapes graph, or returns no report graph, `shapes.error` says why and everything that would be read from the report is `null`, including `violations` and `violations_truncated`; an `excluded_by_scope` shape keeps its zeros. Shape and target node counts are discovered by the profiler and stay: they are not counts of validated nodes. `sh:sparql` constraints are evaluated, so the SPARQL in a shapes graph is executed on the data. A shape that was not checked in full is `not_evaluable`: `sh:js`, `sh:expression`, `sh:values`, `sh:qualifiedValueShape` on a node shape and any unknown property in the SHACL namespace (a misspelling, or a constraint of a later SHACL version) are not run ([SHACL support](shacl-support.md) lists what is), a `sh:sparql` constraint, or the validator a custom component uses on the shape, that calls a function rdflib cannot call (a declared SHACL function, an extension function, a cast such as `xsd:date`) is not trusted and its results, not those of the shape's other constraints, are dropped, a custom component with differing validators of the selected role, or several values for one parameter, leaves pyshacl a choice that changes from run to run, so its results on that shape are dropped, pyshacl backs out of recursive shapes after a few levels (so shapes a recursive shape hands nodes to through `sh:property` are not fully checked either), a `sh:deactivated` value that is not an `xsd:boolean` (for example the string `"false"`) can make pyshacl skip the shape, and a custom `sh:target` selects nodes nobody resolves (so the shapes it hands nodes to through `sh:property` are not fully checked either). A shape that depends on an unrun one is `not_evaluable` too, and where the dependency is negated, all results of that component of that shape are dropped, including any that would have held anyway. A shape with `sh:rule` is evaluated on the triples as given, because a rule adds triples and checks none; its rules are not applied, and it is listed in `shapes_with_unapplied_rules`. At graph level a targeted node conforms only if every shape targeting it through a declared target was checked in full (what a custom `sh:target` selects is unknown, so it cannot withhold a verdict), a node with a finding does not conform, and the others are counted in `unevaluated_node_count`. Missing-property, invalid-value and excess-value rates are over distinct target nodes. `sh:severity` on a node shape does not propagate to its property shapes.
- **Pipeline manifests.** `--manifest` takes telemetry from the pipeline and validates it strictly: negative counts, `accepted + rejected > read`, any of accepted, rejected or partially mapped records above the records read, and more zero-triple records than accepted ones are rejected. Partially mapped records are not required to be accepted ones: a pipeline may accept or reject them. Missing fields stay `null`, never `0`. Mapping coverage is the share of records read that were accepted and produced at least one triple. These numbers come only from the manifest and are never inferred from the graph. With named graphs, `triples_generated` is reconciled with the observed triples per source; a difference is reported as `delta_nonzero`, an observation and not a verdict. The observed side counts distinct triples of the union of the source's graphs. `cross_graph_duplicate_triple_count` says how many further copies the union dropped, so a shortfall can be compared with the overlap between graphs; it does not change the comparison, and it cannot see a statement repeated inside one graph.

### Phase 4

- `diff` refuses to compare profiles that are not comparable (schema version, reasoning mode, input inference, data status, lexical validation, completeness, named-graph scope, excluded namespaces and predicates or sample) unless `--force`. Changed digests, source system, tenant, pipeline version or time window are warnings and drive attribution, which names which of ontology, dataset, mapper, inference configuration, sample, source system and tenant changed, using only context fields. A numeric change is never attributed further. A different distribution limit is a warning only. So are two different named graphs. A named graph has no content digest of its own: `diff` reports the dataset of the same graph as `unchanged` when the containers it was read from are byte-identical and were read with the same format and base IRI, and claims nothing when they differ ([metric catalog](metric-catalog.md#identity-of-a-named-graph-across-runs)).
- Growth, term movement, datatype and language drift, rate deltas, term churn and source drift (added and removed sources, triple share, undeclared-class and domain-violation deltas) are reported. When either profile's term inventory was paged or omitted, every term-level section is `not_evaluable` instead of reading the missing terms as removed. Entity churn, update and deletion rates, freshness and stale-data rate are `not_evaluable`: a profile holds no entity sets or source timestamps.
- `regression` runs consecutive diffs over an ordered series, lists every non-comparable pair instead of skipping it, detects change points per comparable segment (median/MAD), and reports a per-term history: first and last sighting, gaps, terms that became unused or reappeared.

### Phase 5

- `--sparql ENDPOINT` fetches a SPARQL 1.1 endpoint into a local snapshot that the same profiler reads. GraphDB and RDF4J repositories are plain SPARQL endpoints. Neo4j and other non-SPARQL stores are intentionally not bundled and plug in by implementing `SnapshotAdapter.fetch()`.
- `--adapter NAME` does the same through an adapter that another installed package provides. `--adapter-option KEY=VALUE` (repeatable) and `--adapter-config FILE` (a JSON object) are handed to it; an option on the command line wins over the file, and its value is always text. Which options there are is up to the adapter, and so is the limit of a read. Other users of the machine can see a command line: keep passwords in the file, and make it readable only by you, or where the adapter says. The `--sparql-*` options are refused with `--adapter`. Only the chosen adapter is imported, and it runs with your rights, like any installed package.
- A package provides an adapter by registering a function in its `pyproject.toml`. The function takes the options as one mapping and returns the adapter:

  ```toml
  [project.entry-points."ontolint_profile.adapters"]
  opencypher = "my_package:make_adapter"
  ```

  For anything the user should read, such as a missing option or a store that does not answer, the function and `fetch()` raise `AdapterError`; its text is printed, so it must hold no secret. Of any other exception only the type is printed, because drivers quote URLs and passwords. To see the whole of it, call the function from Python. A declaration that breaks the contract is refused, for example one whose endpoint still has a user name, password, query string or fragment. What the adapter itself logs or prints is not checked.
- The fetch is declared in `context.snapshot`: pagination, consistency (`none_guaranteed` for paged reads of a mutable store), inference as declared by the caller (`unknown` by default), timeout, sampling, completeness (`complete`, `partial`, `sampled`, `truncated` or `unverified`), named graph, and start and end time. A live source has no byte digest.
- A failed page raises an error; the triples fetched before it are returned only with `--sparql-allow-partial` and are labelled `partial`. There is one exception: when the last page may have ended the data (the first page, or one shorter than an earlier page, holding less than was asked for), a failure of the next request keeps what was read, without the option, and the warnings say the end was not confirmed (`partial` if the count shows triples missing, else `unverified`).
- Known limit: a fetch does not end by itself if the store ignores `OFFSET`, returns blank nodes, does not answer the count, and either returns nothing for the request far past the data, or fails it while its pages are as long as asked for. Its pages cannot be told from new data. `--sparql-max-pages` or `--sparql-limit` bounds such a fetch.
- `--sparql-max-pages` bounds the pages of data. When the data may all have fitted in them, one more request for a single row is sent to see whether anything is left, and `pages_fetched` counts it.
- A live profile is `complete` only when the fetch can show it read the whole source. Otherwise `context.snapshot.warnings` says why (`--format text` prints them):

  | `completeness` | Meaning |
  |---|---|
  | `complete` | Paging reached an empty page, the number of triples read equals the store's own count of distinct triples (after the last page too), any blank nodes arrived in one page, and, without `--sparql-graph`, no triple of a named graph is missing from the default graph. |
  | `partial` | Part of the source is known to be unread: a page failed (`--sparql-allow-partial`), fewer triples arrived than the store counts, or named graphs hold triples that the default graph does not. |
  | `sampled` | `--sparql-limit` stopped the read. |
  | `truncated` | `--sparql-max-pages` stopped the read. |
  | `unverified` | Nothing shows either: the store did not answer a check, blank nodes arrived in several pages, more triples arrived than it counts, paging repeated itself, or the last empty page could not be fetched. |

  Besides the pages, the fetch sends a count of the distinct triples (twice when the data took several pages), one request far past the data if a page looks repeated, and, without `--sparql-graph` and unless the read was cut short, one or two checks for named graphs. Each is bounded by `--sparql-timeout`; on a large store raise it if a check times out.

  `complete` does not mean the read was a consistent snapshot. Writes between pages can make it miss or repeat triples. The second count shows a change in the number of triples, but as many deletions as insertions go unnoticed. See `consistency`.
- Pages are read with `SELECT DISTINCT` inside `CONSTRUCT`, so that `LIMIT` and `OFFSET` count triples. A page shorter than `--sparql-page-size` does not end the read, because stores cap results; only an empty page does.
- `--sparql` reads the default graph, or the one graph of `--sparql-graph`. Where the default graph is the union of the named graphs (RDF4J, GraphDB), they are profiled as one graph without their names (`named_graph_scope` is `single_graph`), and a warning says so. Where it is separate (Fuseki by default), their triples are not read and the profile is `partial`.
- The user name and password of the endpoint URL are percent-decoded and sent as a Basic header. Write `@`, `/`, `?`, `#` and `%` in them as `%40`, `%2F`, `%3F`, `%23` and `%25`. Where an unencoded one could have cut the password short (a literal `@` after the host, together with a port or credentials before it, for example), the URL is refused; write an `@` in the path or query string of such a URL as `%40`. A user name without a password that holds an unencoded `/` cannot be told from a path: encode it.
- The userinfo, query string and fragment of the endpoint URL are left out of the report, warnings and error messages, and errors do not quote header values, the response or a parser's excerpt of it; while a response is parsed, rdflib's log records and warnings about its terms are dropped, so a bad literal or IRI of the store is not logged either. **The path is kept**: it names the repository, and it is written to every report. Do not profile an endpoint whose path holds a token if the report is shared; send the token as a header where the store allows it. This covers what the endpoint configuration holds, not the data: the `--sparql-graph` IRI is reported as it is, and whatever parses as RDF is data: IRIs and sample literals of the store appear in the report, even if a server built them from the request.
- An `Authorization` value can come from `ONTOLINT_SPARQL_AUTHORIZATION`, which keeps it out of the process list; surrounding spaces and newlines are trimmed. Redirects are refused, because urllib would replay the request headers to the new target. The error shows where the redirect pointed: its scheme, host, port and **path**, without credentials, query string or fragment. The server chooses that path, and a token it puts there is printed. `--sparql-graph` rejects characters that are not valid in an IRI instead of escaping them. Blank node labels are not stable across responses: a fetch whose blank nodes arrived in several pages carries a warning and is never `complete`, because their structure may be split. A page size of at least the number of triples avoids this, if the store returns that much at once.

#### Adapters for other stores

An adapter for a store that does not hold RDF, such as a labeled property graph read with openCypher, makes the triples
itself. The profile then describes the store through a mapping, and the adapter has to say so. It fills the
`SnapshotDeclaration` as follows; every field is written to the report.

| Field | What to declare |
|---|---|
| `adapter` | A short fixed name, such as `opencypher`. |
| `endpoint` | `declared_endpoint(url)` from `ontolint_profile.adapters`, which removes the user name, password, query string and fragment of a URL of any scheme (`bolt://`, `neo4j+s://`) and refuses one with a literal `@` after the host, where the end of the password is unclear. If one address serves several databases, add the name of the one that was read as the path. |
| `pagination` | `method`, `page_size` and `pages_fetched`. The method is `limit_offset`, `keyset` (each page starts after the last key of the one before) or `stream` (one result read to its end, with `page_size` `None`). |
| `sampling` | `None`, or `method` and `limit`. `limit` as the method counts triples; a cap on nodes or relationships needs a name of its own, such as `node_limit`. `diff` only compares profiles with equal sampling. |
| `completeness` | `complete` only if the adapter can show that every node and relationship was read, for example by comparing with the store's own counts. Values that the mapping leaves out do not make a read `partial`: count them in `projection`. |
| `consistency` | `snapshot_isolated` only if everything was read in one transaction that guarantees it. Read committed, the default of several stores, does not. |
| `named_graph` | `None` if the store has no named graphs. |
| `triples_fetched` | The size of the graph, after the mapping. |
| `projection` | Required: a `Projection` with the kind of store and three counts. Leave a count `None` if it was not counted; 0 says that nothing was affected. |
| `warnings` | Everything else a reader has to know, without values from the data. |

What the mapping does to the numbers:

| In the store | In the graph | Read with care |
|---|---|---|
| A node without a stored IRI | An IRI made from its internal id (`synthetic_iri_count`) | The identity numbers, and comparisons of entities between two reads: internal ids can be reused. |
| A label, relationship type or property key without an IRI in the mapping | An IRI that the ontology does not declare | Undeclared classes and predicates, which then show gaps of the mapping. |
| A property of a relationship | Nothing, or a node for the relationship (`skipped_relationship_property_count`) | Completeness: the values are not in the profile. |
| A list | One triple per distinct item (`expanded_list_count`) | `values_per_subject`, and `sh:maxCount`. |

`diff` does not compare mappings, because it cannot tell a changed mapping from a changed store. Record the version of the
mapping with `pipeline_version`; `diff` then attributes the change.

### Identity and linkage

`--identity` adds `owl:sameAs` count and reciprocity, the external-link rate against an explicit list of local authorities (reported in `links.local_authorities`), isolated nodes (no link to another resource, in either direction; a record with only literals is isolated without being defective), dangling local references, URI normalization collisions, namespace-migration candidates, blank-node reuse and functional-property conflicts. Functional-property conflicts come from the ontology's `owl:FunctionalProperty` only (configured identifier properties are not assumed functional) and are `not_evaluable` without an ontology. Duplicate identifiers and fingerprint duplicates need `--identifier-property` and `--fingerprint-property` and are `not_evaluable` without them. These three checks use the status model above: `observed_valid` or `observed_invalid`, `not_applicable`, `not_observed` (nothing in the data uses the declared or configured properties, so a clean result would say nothing) or `not_evaluable`. Authorities are normalized before they are compared, and credentials in an IRI never reach the report. **Broken external links are `not_evaluable` and will stay so**: finding them means dereferencing URLs taken from untrusted data, and the profiler never opens a connection for that; a test asserts it.

### Relative IRIs

Every input is parsed against an explicit base. rdflib would otherwise resolve a relative Turtle IRI against the current directory as a `file://` URI (so the profile depended on where the tool was run, and local paths leaked into the report) and leave a relative RDF/XML reference as it is. With no `--base-iri`, a fixed placeholder on the reserved `.invalid` host is used, `graph.relative_iri_count` counts the affected IRIs, and the text report says what to do. The responses of a store (`--sparql`) are always read with that placeholder: a store should not hold IRIs without a scheme, but some do. The count is `null` once a base is supplied, because the IRIs were resolved before they could be counted. N-Triples and N-Quads have no base, and every IRI in them has to be absolute. rdflib refuses `<thing>` there, but takes `<path/to:thing>`, because it only looks for a colon. Such IRIs are kept as written, counted in `graph.iris_without_scheme`, and listed in `provenance.graph_names_without_scheme` where they name a graph. The file is not refused, because nothing is lost and large public dumps hold some. Only the data is looked at, not the ontology or the shapes.

### Semantic choices

- Class records carry two instance counts. `distinct_entity_count` is direct: entities the input types as the class (in a materialized input, including types a reasoner added). `inherited_entity_count` adds the instances of every subclass in the ontology's `rdfs:subClassOf` closure. Both are computed the same way in every reasoning mode. Every summary that decides use (`status`, `unused_classes`, `adoption`, `top_terms`, `usage_rate`) uses the direct count, so "unused" keeps meaning "never instantiated directly". `inferred_count` (zero unless `rdfs`) and `semantic.hierarchy.classes.*.instance_entity_count` follow the requested mode.
- Inferred data is never reported as asserted. A store that forward-chains, or a file exported with its inferences, looks like any other graph, so the input's status is a declaration. Undeclared, it is `unknown`, and `context.data_status` says `unknown` rather than `asserted`.

- Unknown never merges into incompatible. A node with no `rdf:type` is absent from the type index, which means unknown, not empty.
- With several constraints on one property, any definite violation gives `incompatible`; otherwise any unevaluable constraint (for example a blank-node restriction) gives `not_evaluable`; otherwise an untyped node gives `unknown`; otherwise `compatible`.
- `rdfs:Resource` and `owl:Thing` accept any resource, including untyped ones.
- A literal against a class range is incompatible, except a literal typed with that very IRI when nothing declares it a class (`owl:Class`, `rdfs:Class`): the IRI may be an undeclared datatype, so it is `not_evaluable`. A resource against a datatype range is incompatible. A range is a datatype when it is in the XSD namespace, is one of `rdf:langString`, `rdf:PlainLiteral`, `rdf:XMLLiteral`, `rdf:HTML`, `rdf:JSON`, `rdfs:Literal`, `owl:real` or `owl:rational`, or is a datatype of the ontology (declared `rdfs:Datatype` or `owl:DataRange`, or defined as below); anything else is read as a class.
- A datatype the ontology declares (`ex:celsius a rdfs:Datatype`, or `a owl:DataRange`) is satisfied by a literal carrying exactly that datatype, even where a facet would exclude it.
- **Interpreting datatype definitions is out of scope**: facets, unions, intersections, complements and enumerations are not evaluated. A datatype counts as defined when one of these is true of its name:
  - `owl:onDatatype` or `owl:datatypeComplementOf` is written on it (the declaration is then not needed);
  - it is declared and has `owl:oneOf`, `owl:unionOf` or `owl:intersectionOf` written on it;
  - it is `owl:equivalentClass` to something, and is declared or connected by a chain of `owl:equivalentClass` to a data range or a built-in datatype.
- For a named datatype some things are still decided. The `owl:onDatatype` of a restriction, a built-in datatype it is equivalent to and a built-in it is `rdfs:subClassOf` are each a condition on every value, and they are followed through other datatypes of the ontology. A base can be any XSD datatype but `anyAtomicType` and `anySimpleType`, or `owl:real`, `owl:rational`, `rdf:PlainLiteral`, `rdf:langString`. The list datatypes (`xsd:NMTOKENS`, `xsd:IDREFS`, `xsd:ENTITIES`) are not followed as bases; they count as disjoint only when they are the range. A literal of a known datatype outside such a base is `incompatible` (`"twenty"` against a restriction of `xsd:integer`); any other well-formed one is `not_evaluable` (`-5` against a minimum of 0). Unions, intersections, complements, enumerations, other bases and a node with several `owl:onDatatype` give no condition. A range written as a blank node is `not_evaluable`, whatever its base. `owl:sameAs` between datatypes is not read.
- **The chain limit:** a base is followed only from a datatype of the ontology. `rdfs:subClassOf` on an IRI that is not declared or defined as one is not read, so `ex:D rdfs:subClassOf ex:E` with `ex:E rdfs:subClassOf xsd:string` and no declaration of `ex:E` leaves `ex:D` with no base.
- A datatype is **unknown** when it is neither an XSD built-in nor one of the RDF and OWL datatypes above; a mistyped `xsd:Integer` is unknown, and so are every datatype of the ontology and `rdfs:Literal` written as the datatype of a literal (`"x"^^rdfs:Literal`). Its literal is `compatible` with its own datatype (by name; the text is not checked) and `rdfs:Literal`. It is `incompatible` with a class; with `rdf:langString`, unless the ontology defines the datatype, gives it a built-in supertype, or leads from it by `rdfs:subClassOf` or equivalence, also over undeclared IRIs, to a datatype of tagged strings (not through a restriction, union or enumeration, #195); and where a base of its datatype shares no value with the range or with a base of the range. Different XSD primitive datatypes are disjoint, `owl:real` and `owl:rational` count with `xsd:decimal`, list datatypes hold no atomic value, `rdf:PlainLiteral` holds strings and tagged strings, and `rdf:XMLLiteral`, `rdf:HTML`, `rdf:JSON`, `rdfs:Literal` and the abstract XSD types prove nothing. One disjoint base is enough, since every supertype must hold. Every other datatype range is `not_evaluable`: a subset of `xsd:string` is never `compatible` with `xsd:string`, because the text cannot be checked.
- The text of a literal whose datatype restricts or is equivalent to an XSD datatype must be in that datatype's lexical space, or it is `incompatible` (`"abc"` typed with a restriction of `xsd:integer`).
- **Policy, not proof:** a well-formed literal of another, known datatype is `incompatible` with a declared datatype of which nothing else is said (a plain `"POINT(1 2)"` against a declared `ex:wkt`), and with a mistyped XSD range. Nothing proves the value is outside; the verdict is kept because it is what shows a mapper that drops a datatype, or a typo in the ontology.
- `owl:real` and `owl:rational` hold every `xsd:decimal`-derived value, and no `float` or `double` (OWL 2); `rdf:PlainLiteral` holds plain, string-derived and language-tagged literals. A literal of a custom datatype against these three is judged as above. A literal typed `owl:rational` or `rdf:PlainLiteral` is compared by value with every range. Their lexical forms are checked, here and in the literal metrics: `owl:rational` is `numerator/denominator` with a positive, unsigned denominator and no whitespace; `rdf:PlainLiteral` is `text@tag` with the tag empty or shaped like a language code; `owl:real` has no lexical form, so a literal typed with it is ill-formed (OWL 2 section 4.1). One exception: rdflib writes `"3"` for a literal built in code from `fractions.Fraction(3, 1)`; in a caller-parsed graph that literal is accepted, while `"3"^^owl:rational` read from a document is ill-formed.
- In a caller-parsed graph, rdflib's normalization keeps a fraction of a second only to the microsecond. A duration whose only day or time part is a smaller fraction loses it (`P1YT0.0000001S` becomes `P1Y`, `-P60MT0.0000001S` becomes `-P5Y`, `-PT0.0000001S` becomes `P0D`) and is then accepted as an `xsd:yearMonthDuration`. Files and the bundled SPARQL adapter keep the text.
- A literal satisfies a datatype range when its value lies in the range's value space, as RDFS reads `rdfs:range`. A datatype derived from the range satisfies it (an `xsd:integer` literal satisfies `xsd:decimal`, an `xsd:dateTimeStamp` satisfies `xsd:dateTime`), and inside the decimal family an integral value within an integer type's bounds satisfies it (`"3"^^xsd:integer` satisfies `xsd:int`; `-3` does not satisfy `xsd:nonNegativeInteger`). An ill-typed literal satisfies no datatype range except `rdfs:Literal`. The string family is tested by value too: a literal's value is its text after its own datatype's whitespace processing, and it satisfies a string datatype when that value is in that datatype's value space (`"abc"` satisfies `xsd:token`; `" a "`, an `xsd:string`, does not). An `xsd:dateTime` with a time zone satisfies `xsd:dateTimeStamp`; a duration satisfies `xsd:yearMonthDuration` when it has no seconds and `xsd:dayTimeDuration` when it has no months. Primitive datatypes are disjoint: a string does not satisfy `xsd:anyURI`. `rdfs:Literal` and `rdfs:Resource` accept every literal; `owl:Thing` accepts none.
- `declared_range_conformance` asks a different question: whether the literal *carries* the declared datatype or one derived from it, with a valid lexical form. `"3"^^xsd:integer` against a declared `xsd:int` satisfies the range but is `other_datatype` there, because the mapper did not emit the declared type.
- A plain literal is `xsd:string`. A language-tagged literal is `rdf:langString`. `"x"` and `"x"^^xsd:string` are one term, as in RDF 1.1, although rdflib keeps them as two: every graph is given the plain form before it is profiled, and so are the queries of a shapes graph, so the two count once and match each other. A query that builds such a term itself, as `STRDT("x", xsd:string)` does, and then uses it in a triple pattern finds nothing.
- A literal with an unknown datatype, or one with nothing to check (`xsd:anyURI`, `normalizedString`, `token`), is unevaluable, never invalid. Well-formedness of numbers (integer types' bounds included, so `"9223372036854775808"^^xsd:long` is invalid), booleans, dates, times, durations, binary data, language codes and XML names is decided by the profiler's own checks.
- `rdf:type` triples are excluded from property and literal statistics.
- `--exclude-namespace IRI` and `--exclude-predicate IRI` (repeatable) leave predicates out of the statistics: every number of the population profile, and of the per-graph and per-source profiles, is computed on the data without those triples (the raw graph sizes and cross-graph repeats described below are not statistics of a profile), and `graph.excluded_triple_count` says how many were left out. A namespace is a plain string prefix of the predicate IRI (end it with `/` or `#`), and only the *predicate* is looked at, so a class or a subject in an excluded namespace is still counted. An entity described only by excluded predicates is not a subject. A declared property that is excluded is `excluded_by_scope`, not unused, and leaves the adoption denominators. Nothing is concluded from the triples it lost: its `usage_rate` and zero-value block are `null` (`not_applicable`), its `observed_only_in_metadata` is `false`, its `sources` are `null`, and where a property or one of its inverses is excluded, the `inverse` counts and rate are `null`. `rdf:type` cannot be excluded. Both lists are in the context, and `diff` refuses profiles whose exclusions differ. Shapes and identity are not scoped: a SHACL constraint or an `owl:sameAs` link is about the data, not about which vocabularies the statistics show. A manifest is reconciled with the distinct triples of each source (the union of its graphs), excluded ones included, so exclusions never change a reconciliation. `provenance.graphs.*.triples` and each source's `cross_graph_duplicate_triple_count` also count the excluded triples. `context.materialization_evidence` is computed on the whole input, like shapes and identity.
- Deprecated terms (`owl:deprecated true`) and terms passed with `--abstract-term` are excluded from the `unused_*` lists and from the eligible set; `--include-deprecated` puts deprecated ones back. `adoption_rate_by_volume` counts all usage of declared terms, deprecated and abstract-marked ones included, and is over all usage, undeclared terms included, because volume measures usage and eligibility governs only the unused lists and `adoption_rate_by_term`. A predicate left out by `--exclude-namespace` or `--exclude-predicate` is different: its triples are out of both numbers.
- Rates whose denominator is zero are `null`, never `0`.
- `graph.degree_by_class` gives out- and in-degree per class over every subject and every node an edge other than `rdf:type` points to; degrees count every triple, as the graph-wide ones do. A node with several classes is in each of their rows, `untyped` holds the nodes with no class, and `other` holds once each typed node in no listed row. A class with no node has no row.
- `graph.edge_signatures` is the joint distribution of (source class, predicate, target class) over every triple except `rdf:type`, which `subject_types` and `object_types` only give one end at a time. A source is a class or `untyped`; a target is a class, `literal` (with its datatype), `blank_node` (no IRI class) or `untyped`. The kind has its own key, so a class IRI can never be confused with one of these words. A multi-typed end counts once for each class. Classes follow the reasoning mode, so under `asserted` a subclass instance is not counted as its superclass. `diff` does not compare this section.
- `graph.predicates_per_entity` summarizes the number of distinct predicates (`rdf:type` left out) per subject, overall, per class, for untyped subjects and for typed subjects in no listed class. `graph.class_property_coverage` is, for the classes with the most instances and the properties most of them have, how many instances have each. The denominator is the class's distinct instances. `declared` says whether an `rdfs:domain` or a shape attaches the property to the class or a superclass. It is `null` when no declaration is found and the property has an anonymous domain, or has no domain here while imports are unresolved. `false` is about the ontology and shapes provided: with unresolved imports an import could still declare the pair. A listed pair with no entry is 0 instances and not known to be declared. The matrix takes its rows and columns from `--distribution-limit` but never more than 100 of each: its entries grow with their product, and declared pairs need no instance, so a limit raised for another list would otherwise multiply the report however small the data. For the same reason only the main profile has the matrix: each per-graph profile would repeat the declared pairs. Neither section is compared by `diff`.
- `zero_value_rate` and coverage are both kept. `zero_value_rate` exists only for a property with exactly one IRI domain, for every such property, about that domain, with no cap. Coverage covers every listed class and property, declared or not, within the cap. Where both exist they share the denominator, and the coverage `rate` is `1 - zero_value_rate`; a test holds them to that.
- Capped distributions (the classes of `degree_by_class` and of `predicates_per_entity`, the signatures of `edge_signatures`, `subject_types`, `object_types`, `object_namespaces`, identity's `external_authorities` and the manifest's `top_rejection_reasons`) keep `--distribution-limit` entries (default 10), count the rest in `other` and say `truncated`. The limit is in the context; for these it changes what is listed, never a total or a rate. `class_property_coverage` uses it, up to 100, for its rows and its columns but has no `other`: it says `class_count`, `property_count`, `classes_truncated` and `properties_truncated`, gives the limit it applied as `axis_limit`, and `property_count` depends on the limit, because columns are candidates of the listed classes only. The values of a listed pair do not depend on it. Samples of findings (identity samples, violations, co-occurrences) keep their own fixed caps.

### Supported versions

- `pyshacl>=0.40.2,<0.41` and `rdflib>=7.6.0,<7.7`, on Python 3.13 or newer. Installing the package enforces both.
- The bounds are narrow because the SHACL section reconstructs what pyshacl did not run, and for that relies on private
  behaviour of both libraries: how a query gets its prefixes and its path, which validator and which value are taken,
  where recursion stops, and which functions a query can call. Outside the range a shape could read as conforming
  without having been checked.
- CI runs all tests on the lowest and the highest versions of the range, and no release is published unless they pass.
  It also does so every Monday. That run is an early warning: it resolves what is on PyPI that day, so it says nothing
  about the environment of a release, which is the one in `uv.lock`.

### Blank nodes in a report

A parser gives a blank node a new id on every run, so an id would say nothing and would make two profiles of one file
differ. In samples a blank node is written as `_:` and a hash of what it is linked to, in both directions, for four
steps. The same input gives the same label. Nodes that look alike for four steps share a label, although they are
counted as the different nodes they are: several sample rows, or entries in one row, can show the same one. A label is
for reading one report. It changes when something near the node changes, and the profile of a named graph, which does
not see the links in the other graphs, can have another label for the same node.

An anonymous SHACL shape, or a path that is not an IRI, is labelled by its own content. Shapes with the same content are
numbered (`-2`, `-3`) in an order that depends on everything they are connected to, at any distance.

A SHACL result can have a message in several languages. The sample shows the one without a language, if there is one,
else the first by language tag.

### Known limitations

- Four things can still differ between runs on the same input. None of them changes a count or a verdict.
  - The key of a named graph whose name is a blank node.
  - The `message` of a SHACL result that pyshacl wrote itself. It lists the values of `sh:in`, `sh:hasValue`, `sh:class` and others in no fixed order, and it cuts the text of blank nodes that are linked in a cycle or nested more than about six levels deep. A message given by `sh:message` does not vary.
  - The `error` of a shapes graph with several faults: pyshacl names the one it meets first.
  - The numbers (`-2`, `-3`) of anonymous shapes with the same content that are part of a ring of blank nodes, in some cases.
- A violation of an anonymous SHACL shape with a very long list is slow: about 1 second for 1,000 values and 7 for 3,000, because pyshacl copies the shape into its report (#249). A shape with an IRI does not have this cost.
- Disjointness co-occurrence is a lower bound under `asserted`, because inferred types are not visible.
- With unresolved imports every domain and range result is provisional: it covers only the constraints in the ontology provided.
- The language-tag check is a shape check, and rdflib rejects malformed tags at parse time, so `language_tag_invalid_count` is rarely non-zero on parsed files.
- The whole graph is held in memory, including for live sources, which are paged into a local graph. Budget for 100,000 triples (the `typed` shape of `scripts/benchmark.py`, on a GitHub-hosted Ubuntu runner): under 10 CPU seconds, and under 12 with `--identity`. Three runs of that runner measured 6.0 to 8.2 seconds, and 6.8 to 9.4 with `--identity`, at about 250 MiB peak resident memory; with `--shapes`, for which there is no budget, 10.9 to 14.3 seconds at about 530 MiB, and more on other shapes. These times do not include starting Python and importing the profiler. Nothing enforces the budget: the Benchmark workflow annotates a run that exceeds it and still succeeds. Time grows roughly linearly, but nothing here is streaming, so very large stores need `--sparql-limit` sampling. A streaming profiler is not implemented.
- Paged LIMIT/OFFSET reads of a store that is being written to can miss or repeat triples. The declaration says `none_guaranteed`.
- Property `inferred_count` is always `0`: `rdfs:subPropertyOf` is not applied.
- Per-tenant and per-time distributions are not computed inside one profile. Profile each tenant or window separately (the context records both) and compare with `diff` and `regression`.
- Operational metrics (family 11: query latency, index usage, storage cost) are not implemented. They need database telemetry and belong in optional adapters; a snapshot profile must not be read as operational behaviour.
- Isomorphic or duplicate subgraph counts are not implemented.
- Constants and exact duplicates were removed in schema 3 (the catalog's "Removed in schema 3" table says where each one's information went). Two deliberate placeholders stay, `identity.links.broken_external_links` and the `churn.*` entries the profiles cannot support, and the catalog's "Metrics with no direct decision" section lists the remaining keys that are only numerators, denominators or bookkeeping, together with the smaller inconsistencies found while documenting every key.

### Acceptance criteria

Criteria 1 to 6 (definition, numerator and denominator, scope, asserted versus inferred, missing-data behaviour, synthetic test) hold for every metric.

- **7, real-data example:** met. [FOAF and a FOAF card](examples/foaf-card.md) found two bugs. Four
  [open-data catalogues](examples/dcat-catalogues.md) with DCAT-AP shapes, a [series of thesaurus releases](examples/stw-series.md),
  a [1.2 million quad dump](examples/lov-dump.md) and a [live endpoint](examples/live-endpoint.md) found further defects,
  the most serious being a live profile that is cut short while reporting itself complete. Pipeline manifests have still
  been exercised on synthetic data only.
- **8, stability:** `tests/test_stability.py` checks that a profile is identical across serializations, triple order and blank-node labels, and the real example repeats it on real data. Digests still differ for isomorphic graphs serialized differently, by design: they identify bytes.
- **9 and 10, interpretation and decision:** every emitted key has a row in [`metric-catalog.md`](metric-catalog.md), and `tests/test_metric_catalog.py` fails when a key has none or a row has an empty cell. The test cannot judge whether the text is good. The catalog lists the keys for which no decision could honestly be named, so they can be demoted or removed.

The schema is therefore still best treated as provisional: it has met these criteria on a few real datasets, and the runs on them found open defects.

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

