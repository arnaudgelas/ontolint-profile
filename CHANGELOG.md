# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
[Semantic Versioning](https://semver.org/). While the version is below 1.0.0, a minor release may change the
output schema; the schema version is recorded in every profile as `context.schema_version`.

## [Unreleased]

### Added

- **Degree per class** (`graph.degree_by_class`, #23): out- and in-degree summaries for the nodes of each class, of the untyped nodes and of the other classes, so a hub type no longer hides in the graph-wide percentiles. The classes with the most nodes are listed, up to `--distribution-limit`; a smaller class beyond it, hubs included, is in `other`.
- **`--distribution-limit N`** (`ProfileOptions.distribution_limit`, default 10, #25) sets how many entries `terms.[].subject_types`, `object_types`, `object_namespaces`, `identity.links.external_authorities` and `manifest.summary.**.top_rejection_reasons` keep. **The rejection reasons were cut at 5 before, so by default up to 10 are now listed**, with new `top_rejection_reasons_other` and `top_rejection_reasons_truncated` keys. Each says whether it was cut (`truncated`, `object_namespaces_truncated`, `external_authorities_truncated`, `top_rejection_reasons_truncated`), and `context.distribution_limit` records the value. `diff` warns when two profiles used different limits; a 0.3.0 profile counts as 10. Keys are only added, so the schema stays `3`.

### Changed

- **Breaking for JSON consumers: a failed SHACL validation now reports `null`, not zero findings (#68).** When `shapes.error` is present, these were `0`, zero-filled, `{}`, `[]` or `false` and are now `null`:
  - `shapes.violations` and `shapes.violations_truncated`;
  - `violation_result_count`, `severity_distribution`, `missing_property_node_count`, `invalid_value_node_count` and `excess_value_node_count`, in `shapes.graph` and in each of `shapes.shapes.*`;
  - `shapes.graph.constraint_component_distribution`, `missing_property_count`, `invalid_value_count` and `excess_value_count`.

  Migration: code that adds, compares or iterates these values (`len(violations)`, `for v in violations`) must handle `null`, and `if not violations_truncated` no longer means the list is complete. Excluded shapes keep their zeros. `target_node_count` and the shape counts stay: they are targets the profiler discovered, not nodes that were validated, so do not divide by them after a failure. A profile written by 0.3.0 has the old values, so check `shapes.error` before reading it. The schema stays `3`: no key is added, removed or redefined, and `diff` does not read `shapes`. The text report prints `n/a results` and says that validation failed.

### Fixed

- **`graph.named_graph_count` excludes the default graph in TriG, N-Quads and TriX files (#66).** Its triples still contribute to the union and to provenance. When the default graph holds triples, this count is one lower than in a 0.3.0 profile of the same file. The schema version stays `3`. `diff` does not track this count or flag the correction. Rebuild historical baselines before comparing this field in a dashboard.

- **An `xsd:boolean` with surrounding XML whitespace (space, tab, line feed, carriage return) is no longer reported as invalid (#56).** `" true "^^xsd:boolean` is left out of `semantic.literals.invalid_lexical_form_count`, its rate and samples, and of `declared_range_conformance.ill_formed`, and it now satisfies a range of `xsd:boolean` in `semantic.domain_range`. This holds where the text is read as written (files, the command line, the bundled SPARQL adapter). A graph the caller parsed with rdflib's default normalization holds `"false"` for it, so it is still counted. Only the validity check changes: rdflib still gives a padded `true` the value false. The schema version is still `3` and `diff` does not see the difference, so on such data a fall in the invalid rate against a 0.3.0 baseline comes from this fix, not from the data.
- **`declared_range_conformance` no longer depends on how a string is spelled (#67).** `"x"` and `"x"^^xsd:string` are one RDF 1.1 term, but against a range other than `xsd:string` the first was counted `omitted` and the second `other_datatype`. Both are now `omitted`. **Numbers can move against a 0.3.0 profile of the same data, and `diff` does not report it, because it does not compare these counts.** Only literals that reach the profiler with an explicit `^^xsd:string` (written in a file, or returned that way by a SPARQL endpoint) are affected: `other_datatype` falls by their number and `omitted` rises by it, and `omission_rate` rises to match. `conforming`, `nonconforming` and `conformance_rate` do not change.
- **An excluded predicate is no longer reported as absent from the data** (`--exclude-predicate`, `--exclude-namespace`; issue #65). The record of an excluded property read `zero_value_rate` 1.0, `usage_rate` 0.0 and, when the IRI was also mentioned elsewhere, `observed_only_in_metadata: true`; a property whose inverse was excluded read `reciprocal_rate` 0.0. Now the excluded property has `usage_rate: null`, `zero_value_applicability: not_applicable` with `null` counts and rate, and `observed_only_in_metadata: false`. When a property or any of its inverses is excluded, `inverse` keeps `inverse_of` and reports `null` for its counts and rate. Profiles without exclusions are unchanged.

## [0.3.0] - 2026-12-26

### Added

- **Stronger metric catalog checks.** The catalog test now also requires that every row is emitted by some sample (conditional ones included), that a rate says what it divides and when it is `null`, that a decision names who takes it, that backticked keys and options exist, and that a key added under a `**` row cannot slip in unread. Behavioural tests tie the easily-mistaken sentences of the catalog to the output, including that no rate is `0` when nothing can be counted.
- **Subclass instances on every class record, whichever mode was requested** (`terms.[].inherited_entity_count`). The default profile (no profiler reasoning) of a graph with one `Person` and two `Employee`s (a subclass) used to show only `Person: 1`. Now it also shows 3 inherited instances, without having to re-run with `--reasoning rdfs`. The direct count (`distinct_entity_count`) and every summary built on it (`status`, `unused_classes`, `adoption`, `top_terms`, `usage_rate`) are unchanged.
- **Evidence that the input is already materialized** (`context.materialization_evidence`). For the entities that carry a type with a superclass, the share whose types already include every superclass; for the assertions whose predicate has a superproperty, the share also asserted under every superproperty. Near 1 on a real hierarchy suggests a forward-chained input, near 0 suggests asserted data; `null` when the ontology has no hierarchy the data touches. It is **evidence, not detection**: it never changes `input_inference` or `data_status`, and the catalog says what it does not mean. The text report prints it, and warns when `--input-inference none` is declared while at least 90% of 10 or more eligible entities (or assertions) are already closed.
- **`--exclude-namespace IRI` and `--exclude-predicate IRI`** (repeatable; `ProfileOptions.excluded_namespaces` and `excluded_predicates`) leave predicates out of the population statistics, for example `rdfs:` annotations or a provenance vocabulary that would otherwise dominate the property inventory. They are recorded in `context.excluded_namespaces` and `context.excluded_predicates` (the second always lists `rdf:type`, which can never be excluded), applied to the graph, terms, adoption, domain and range, literal and per-source statistics, and counted in `graph.excluded_triple_count`. A declared property that is excluded gets the status `excluded_by_scope` and `predicate_excluded: true`, and is neither unused nor eligible. `diff` refuses profiles whose exclusions differ. Shapes and identity are evaluated on the whole input, `context.materialization_evidence` is computed on the whole input, and a manifest is reconciled with each source's distinct triples, excluded ones included, so exclusions never change a reconciliation. A prefixed name such as `rdfs:label` is refused with an error: it would silently match nothing.
- `shapes.graph.excluded_shapes` and `shapes.shapes.*.deactivated` say which shapes `sh:deactivated` switches off. The text report prints the number of excluded shapes when there is one.
- `--input-inference none|materialized|unknown` (and `ProfileOptions.input_inference`) declares a file's inference status. It is refused with `--sparql`, where `--sparql-inference` already declares it. The text report states both values.
- `ProfileOptions.exact_lexical_forms`, `profile_named_graphs(exact_lexical_forms=...)`, `profile_literals(exact_lexical_forms=...)` and `evaluate_domain_range(exact_lexical_forms=...)` say whether a graph was parsed by this package with the text kept, so that lower-case `inf`/`nan` on `xsd:float` and `xsd:double` are judged as written (invalid) or as rdflib writes them (accepted). The default is false: a graph you parse yourself. `profile_files` and the bundled SPARQL adapter set it; an adapter of your own sets the class attribute `exact_lexical_forms = True` if it parses inside `exact_lexical_forms()`.
- `context.lexical_validation` records which reading produced the numbers (`exact` or `lenient`), and `diff` requires it to be equal. A profile made by an earlier schema-3 development build does not have it and is refused: re-profile the baseline.

### Changed

- **Output schema version is now `3`.** Profiles of schema `2` are not comparable with new ones, and `diff` refuses them; re-profile the baseline.
- **Keys that carried no information are removed (still schema `3`, which is unreleased).** Each one is recoverable from a key that stays; the catalog has the table. Migration:
  - `data_triples`, `data_subjects`, `data_predicates` and `data_objects`, and the same attributes of `PopulationProfile`, are removed: read `graph.triples`, `graph.subjects`, `graph.predicates` and `graph.objects` (`profile.graph["triples"]` on the object). They were exact copies, also under `--exclude-*`. The text report keeps its four lines, labelled "data triples", "data subjects", "data predicates" and "data objects"; the labels are not JSON paths, the numbers are `graph.*`.
  - `context.provenance_retained` is removed, also from `provenance.graphs.*.profile.context`: it was computed from `context.named_graph_scope` and nothing else. Read `context.named_graph_scope == "named_graphs"`, which gives the same `true` or `false` for every profile. Do not test `!= "single_graph"`: a per-graph profile has `single_named_graph`, for which the flag was `false`. A consumer that reads the old key leniently (`context.get("provenance_retained")`) gets no error, only a missing value that tests as false, so search for the name.
  - `graph.asserted_triples` is removed: it always equalled `graph.triples`, and its name claimed more than the profiler knows when the input is materialized. Use `graph.triples`.
  - `graph.untyped_entity_rate` is removed: use `graph.untyped_subjects / graph.subjects` or `1 - graph.typed_entity_rate`.
  - `semantic.literals.language_coverage_denominator` is removed everywhere it appeared (also per property and per source): use `string_like_count`.
  - `churn.terms.jaccard` is removed: it was `1 - churn_rate`. `manifest.reconciliation.*.status` is removed: it was `observed_valid` exactly when `relation` is `matches`, and `observed_unknown` otherwise.
  - `semantic.reasoning_sensitivity.*.unknown_asserted` and `unknown_rdfs` are replaced by one `unknown` per side: they were always equal, because the closure adds classes only to nodes that already have a type.
  - `context.imports_followed` (always `false`) and `context.blank_nodes_retained` (always `true`) are removed, as are the constant sentences `semantic.reasoning_sensitivity.basis` and `attribution.interpretation` (now in the catalog) and the never-implemented placeholder `graph.isomorphic_subgraphs`. `diff` no longer gates on `imports_followed`: it could never differ, and a profile that still carries it is compared normally. The text report no longer prints `imports followed`; `unresolved imports` stays.
  - A schema `3` profile written by an earlier unreleased build still carries the removed keys. `diff` ignores them (no comparability gate reads them any more), and `diff` of such a profile against a new one works; they are not read by anything, so re-profile to drop them. Release builds never emitted them under schema `3`.
  - Kept on purpose: `identity.links.broken_external_links` and the `churn.*` placeholders (the absence is a design decision, and saying so is information), and `context.excluded_namespaces`, which is no longer a constant.
- **A literal is tested against a datatype range by its value, not by the exact datatype name** (`semantic.domain_range`). Valid data used to be reported as range violations: a Turtle `3` is an `xsd:integer`, and against `rdfs:range xsd:decimal` it was `incompatible`, as were `xsd:int` against `xsd:integer` and `xsd:dateTimeStamp` against `xsd:dateTime`. A datatype derived from the range now satisfies it (XML Schema 1.1 built-in hierarchy), an integral value inside an integer type's bounds satisfies that type (`"3"^^xsd:integer` against `xsd:int`), and an ill-typed literal such as `"abc"^^xsd:integer` satisfies no datatype range except `rdfs:Literal`. `rdfs:Resource` as a range now accepts literals, as RDFS says. A range the ontology declares `a rdfs:Datatype` (`ex:celsius`) is now treated as a datatype: a literal of exactly that datatype satisfies it, where it used to be read as a class and reported as a violation, and a resource does not. Value-based tests outside the decimal family, and the facets of ontology-defined datatypes, are not evaluated.
- **`declared_range_conformance` counts now add up.** Each literal is exactly one of `conforming`, `ill_formed`, `omitted` and `other_datatype` (the last two keys are new). A derived datatype conforms (`xsd:int` for a declared `xsd:integer`), and a literal with the declared datatype but an invalid lexical form no longer does. `nonconforming` stays `literal_count - conforming`.
- Renamed `semantic.literals.datatype_drift` to `datatype_mixing` and `provenance.datatype_drift_by_source` to `datatype_disagreement_by_source`: both describe one snapshot, not a change over time.
- **Inferred data is no longer reported as asserted.** `context.data_status` said `asserted` for every run without `--reasoning rdfs`. That was wrong for a live store declared with `--sparql-inference store_inference_enabled`, whose answers include the store's inferences (the same report said so in `context.snapshot.inference`), and it was a guess for every file and for the adapter's default, `unknown`. The new `context.input_inference` records what the input holds, as declared: `none`, `materialized` or `unknown`. `data_status` is derived from it (`asserted`, `materialized` or `unknown`, plus `_and_inferred` under `--reasoning rdfs`). **An undeclared input is now `unknown`.** This changes the default of every profile: a file, a live store with the adapter's default declaration, and `profile_population()` called on an in-memory graph. A consumer that filters on `data_status == "asserted"` stops matching until the input is declared: pass `--input-inference none` (or `ProfileOptions(input_inference="none")`, or `ObservationContext(input_inference="none")`) to state that it holds asserted triples only, which gives the old `asserted`. The declaration is recorded, not verified. `diff` refuses profiles whose `input_inference` or `data_status` differs, so materialized and asserted data are never compared silently. An adapter whose `inference` is outside its contract is refused rather than read as `unknown`.
- **Shapes used through another shape are no longer reported as inactive.** A shape reached only through `sh:node`, `sh:not`, `sh:qualifiedValueShape`, `sh:and`, `sh:or` or `sh:xone` has no target of its own, so it was `not_observed`, listed in `shapes_without_targets`, and counted against `shape_coverage_rate`, although pyshacl evaluates it on every node its referencing shape reaches. Such shapes are now `nested: true` with status `not_applicable`, listed in the new `shapes.graph.nested_shapes`, and left out of `shape_count` and the coverage rate. Shapes are now found as SHACL defines them (section 2.1), so an untyped shape with only a direct constraint, such as `ex:Inner sh:class ex:Employee` used through `sh:node ex:Inner`, is reported too; it was missing from the profile. An untyped, unreferenced node with a constraint parameter is a shape with no target and is listed in `shapes_without_targets`.
- **Deactivated shapes no longer count as conforming** (still schema `3`). pyshacl skips a shape with `sh:deactivated true`, but the profiler reported it, and its property shapes, as `observed_valid`, and counted its targets as conforming nodes. Migration: such a shape, and every shape reached only through it, now has the status `excluded_by_scope` with `null` node counts and rates, is listed in `shapes.graph.excluded_shapes`, and is left out of `shape_count`, `node_shape_count`, `property_shape_count`, `shapes_with_targets`, `shape_coverage_rate`, `shapes_without_targets`, `nested_shapes`, `target_node_count` and `conforming_node_count`; its property shapes no longer inherit its targets. So `violation_rate` can rise, and it is `null` when nothing is left to check. A consumer that treats every status other than `observed_invalid` as a pass must now handle `excluded_by_scope`. A `sh:deactivated` value that is not an `xsd:boolean` but that pyshacl reads as true (the strings `"true"` and `"false"`, the integer `1`) makes the shape `not_evaluable`, listed in `skipped_constraints` with the construct `deactivated`.
- **Shape result and node counts are named apart.** `violation_count` (graph and per shape) is renamed `violation_result_count`. The graph now also has `violating_node_count`, so `violation_rate x target_node_count = violating_node_count` and `violating_node_count + conforming_node_count = target_node_count`. `violating_node_count` is `null` where `conforming_node_count` is (validation failed, or the shape is nested). `shape_count` splits into `node_shape_count` and `property_shape_count`, and each shape says its `kind`. The text report prints results and violating nodes separately.
- **Identity metrics say what they measure.** In `identity`, which is only present with `--identity`:
  - `links.resource_object_triples` is renamed `links.iri_object_triples`. It never counted blank-node objects, which have no authority to be local or external, and now says so. Its value is unchanged.
  - `orphans` is renamed `isolated_nodes`, with `isolated_count` and `isolated_rate`. A node is isolated when no non-type resource edge touches it in either direction, which includes a record described only by literals and types: a leaf record, not a defect, and not what "orphan" suggests. The counts are unchanged.
  - `fingerprint_duplicates.entities_without_fingerprint` is renamed `entities_with_incomplete_fingerprint`. It counts entities that carry some fingerprint property but not a usable value for each, and never counted entities with none of them.
  - **`functional_conflicts` uses the ontology's `owl:FunctionalProperty` only.** Configured identifier properties are no longer assumed functional: an entity with two identifiers (a former and a current code) was reported as a conflict, and the same property could be reported again as a duplicate. Without an ontology the check is now `not_evaluable`, whatever identifier properties are configured; with `--identifier-property` and no ontology it used to report conflicts on those properties. `property_count` is replaced by `declared_property_count` (declared by the ontology) and `observed_property_count` (also used in the data).
  - **`status` moves to the documented model.** `evaluated` is gone from `functional_conflicts`, `duplicate_identifiers` and `fingerprint_duplicates`: it is `observed_invalid` when the check found something and `observed_valid` when it found nothing, `not_applicable` for `functional_conflicts` when the ontology declares no functional property, and `not_evaluable` as before. New: `not_observed` when nothing in the data uses what the check is about (no declared functional property, no configured identifier or fingerprint property), where the same block used to look clean. A consumer that tested `status == "evaluated"` should test `status in ("observed_valid", "observed_invalid")`. `semantic.reasoning_sensitivity.status` and `drift.sources.status` keep `evaluated`.
- Results pyshacl nests under `sh:detail` (for `sh:node` and similar references) are no longer counted as separate findings; only the report's own `sh:result` values count. A shape whose declared target matches no data is never treated as nested, so a mistyped target still shows in `shapes_without_targets`.
- **Sibling metrics use consistent denominators and names** (schema 3, no further bump). Migration for each key:
  - `graph.typed_subjects` (and so `typed_entity_rate`, `untyped_subjects`, the class `usage_rate` and `provenance.sources.*.typed_subjects`) counts only subjects with an IRI class. A subject typed only by a blank node or a literal used to count as typed, so it disagreed with `semantic.hierarchy.graph.typed_entities`; the two are now the same set. Profiles without such subjects are unchanged.
  - `semantic.hierarchy.disjointness.co_occurrence_count` is now `co_occurrence_entity_count` (it counts entities, not pairs) and `violation_rate` is now `co_occurrence_rate` (a co-occurrence, a lower bound in asserted mode, not a validated inconsistency). `diff` reports `semantic.disjointness.co_occurrence_rate` accordingly.
  - `graph.out_degree_tail.entities_above_p99` is now `entities_above_hub_threshold`: it was never a fixed top 1 percent (it is `0` whenever the p99 threshold equals the maximum out-degree). Its meaning is unchanged.
  - `diff` `terms.adoption_velocity` is over the eligible set of `adoption.*` (declared, not deprecated, abstract or excluded), taken from the after profile and held fixed on both sides, instead of all declared terms. `declared_terms_after` is now `eligible_declared_after`.
  - `diff` `drift.sources.undeclared_class_delta.*` is a `{before, after, delta}` object like its siblings, not a plain integer, and `drift.domain_range.*` now reports `compatible_rate`.
  - `diff` tells a class from a property that share one IRI (punning). `terms.adoption_velocity`, `terms.new_terms`, `became_used`, `became_unused`, `resolved_undeclared` (see below), `churn.terms`, `growth.*`, `drift.languages` and the series `term_history` used to key terms by IRI alone, so one record hid the other: the velocity denominator and counts were wrong, and a change to a property was lost behind its class. Each kind is now compared on its own. `new_terms`, `became_used` and `became_unused` are IRI-level lists and name a punned IRI once, whichever role changed (role-qualified entries are tracked in issue #57); a `term_history` key for an IRI observed as both kinds in the series is `<iri> [class]` or `<iri> [property]` (other keys are unchanged).
  - `diff` `terms.resolved_undeclared` is replaced by `resolved_undeclared_classes` and `resolved_undeclared_predicates`, the mirror of `new_undeclared_classes` and `new_undeclared_predicates`. A single list of IRIs could not say whether the class role, the property role or both of a punned IRI had been declared. The union is the sorted union of the two lists.
  - `diff` `terms.adoption_velocity` is `{"status": "not_evaluable", "reason": ...}` when the after profile's declared term records lack the boolean `eligible` flag (an older or hand-built profile), instead of a null `value`. A term deprecated, made abstract or excluded after the baseline is outside both counts, so its before-side observation is not subtracted; see `became_unused` and `churn.terms` for those.
  - Documented as intended, unchanged: `graph.blank_node_object_ratio` stays over all triples (the three object kinds add up to `triples`, unlike the ratio `literal_to_resource_ratio`), `graph.predicates` keeps leaving out `rdf:type`, and `adoption_rate_by_volume` keeps measuring usage over all terms, not the eligible set.
- The text report line `... incompatible resolved by subclass reasoning: N (of M in asserted mode)` now ends `(of M without subclass reasoning)`, matching `--reasoning none`. No JSON key or value changes.

### Fixed

- **Per-graph and per-source profiles now use the run's options (#64).** `--abstract-term` and `--include-deprecated` apply to `provenance.graphs.*.profile` and to `provenance.sources.*.unused_class_count` and `unused_property_count`, and `--top-k` applies to `provenance.graphs.*.profile.top_terms`; all of them used the defaults before. `profile_named_graphs` accepts the same `options=ProfileOptions(...)` as `profile_population`.

- **Invalid lexical forms that rdflib rewrites while parsing are now counted.** `"1e3"^^xsd:decimal` (exponent notation is not in the `xsd:decimal` lexical space), `"1_000"^^xsd:integer`, non-ASCII digits and `"TRUE"^^xsd:boolean` reached the profiler as `"1000"`, `"12"`, `"true"` and were reported clean, so `invalid_lexical_form_count` and `declared_range_conformance.ill_formed` were lower bounds. Everything this package parses (`profile_files`: the ontology, the data in any format, named graphs and the shapes file; `profile_snapshot` with the bundled SPARQL adapter; the `population` command, with `--data` or `--sparql`) is now parsed with rdflib's literal normalization switched off, and judged on the text as written. `xsd:float` and `xsd:double` are checked against their XSD lexical space too: `"1_0"`, `"Inf"` and `"Infinity"` are invalid; `INF`, `-INF`, `NaN` and exponents are not, and neither is `"1e400"`. **On those parses the lower-case `inf`, `-inf` and `nan` are invalid too**: they are not XSD spellings, and a file or a store that says them said them.
  - **Which entry points promise exact lexical validation.** `profile_files`, `profile_files_as_profile`, `profile_snapshot` with `SparqlAdapter` (or an adapter that sets `exact_lexical_forms = True` because it parses the same way) and the CLI do. `profile_population()` and `profile_named_graphs()` do not, by default: they receive a graph that is already parsed, and nothing says how. A graph the caller parsed with plain rdflib has lost the original text (`"1e3"^^xsd:decimal` reads `"1000"`), and rdflib writes lower-case `inf` and `nan` itself for `INF`, `NaN` and an overflowing `"1e400"`, so those two spellings are accepted there rather than reporting rdflib's own output as invalid. A caller who parsed inside `ontolint_profile.xsd.exact_lexical_forms()` can ask for the exact reading with `ProfileOptions(exact_lexical_forms=True)` (`profile_population`) or `profile_named_graphs(..., exact_lexical_forms=True)`.
  - **Term identity changes.** `"01"^^xsd:integer` and `"1"^^xsd:integer` are now two literals, so two triples where there was one. A file that spells one value in several ways has more triples, and `graph.*` counts, deduplication and `normalization_collisions` follow. Baselines profiled with an earlier build of schema 3 (it was never released) are not comparable on those counts: re-profile them.
  - **Host-thread race.** The switch is `rdflib.NORMALIZE_LITERALS`, which is process-global. Parses done through this package are serialized by a lock and the previous value is always restored, but a thread of the host program that builds a literal while a parse is running gets an un-normalized literal. If you embed the library in a multi-threaded program, do not construct rdflib literals concurrently with a profile run, or serialize the two yourself.
- **Per-graph profiles no longer carry a made-up context.** `provenance.graphs.*.profile.context` was a default context (`observed_at` null, `single_graph`, `complete_input`, no tenant or versions) next to real data. It is now the dataset's context narrowed to the graph: same time, ontology, reasoning, completeness, tenant, source system and versions, with the graph id as `dataset.identifier`, no digest, and `named_graph_scope: single_named_graph`. `diff` therefore refuses to compare a per-graph profile with a whole-dataset one.
- The per-graph context also keeps the dataset's base IRI, so `provenance.graphs.*.profile.graph.relative_iri_count` is now counted for each graph instead of being `null`. Its `dataset.format` is the container's format (`trig`, `nquads`, `trix`) and its `dataset.version` the dataset's version: both describe where the graph came from, not the graph itself.
- A pipeline manifest is rejected when its partially mapped, accepted or rejected records exceed the records read, each checked on its own. Before, `partial_mapping_rate` could exceed 1, and `acceptance_rate` and `mapping_coverage_rate` could exceed 1 whenever `records_rejected` was omitted.
- **A property exclusion no longer hides the class of the same IRI.** With `--exclude-predicate` on an IRI that the ontology declares as both a class and a property, the unused class was dropped from `unused_classes`, although the class record stays eligible (an exclusion only applies to properties).
- **A manual run of the release workflow on a tag could publish to PyPI.** The `publish-pypi` and `github-release` jobs were conditioned on the ref being a tag, which is also true when the workflow is run by hand on a tag from the Actions tab, contradicting the documented "a manual run never publishes to PyPI". They now also require the `push` event. The release build no longer restores a dependency cache, and its concurrency group is per ref, so a rehearsal cannot displace a queued release.

### Documentation

- The README status section is current again (#62), and its links and logo are absolute so they work on PyPI.
- **The metric catalog was reviewed section by section against the code, and wrong rows were corrected** (no output change). Among them: a `--force` diff reports `comparable: true`; URI-normalization and namespace-migration checks read the data only, not the ontology; a node with only an `Info` or `Warning` SHACL result is not conforming; `is_leaf` and `direct_subclass_count` count undeclared subclasses; `--sparql-limit` is recorded as a sample even when it cut nothing; a live profile's default `observed_at` is taken after the fetch. Code defects are filed, not fixed here (issues #56, #64 to #69, #71 and #75), and the affected rows say so; #64 is fixed by this release.
- `docs/population-metrics.md` lists which entry points validate lexical forms exactly and which read a graph the caller parsed, and `docs/metric-catalog.md` says the same for `invalid_lexical_form_count`.
- **"Asserted" no longer means "present in the input"**, which may include materialized triples. Catalog scopes now say *input* (`Data, input`, `Term, input`, `Property, input`, `Class, input`) and *profiler-inferred*, definitions follow, and the catalog's new section "Words: input, asserted, inferred" records the decision. No key, value, CLI option or library name is renamed: `assertion_count` and its siblings, `incompatible_asserted`, the reasoning mode `asserted` and the `data_status` values stay, with the reasons given there.
- The provenance section applies the reasoning mode exactly as the main profile does: term presence and counts (`comparison`, per-source term counts) count the input in every mode, and only domain and range follow the mode. `only_in` with a single source is documented.
- `docs/releasing.md` gives the exact commands for the repository settings that protect a release (a required reviewer and a tag-only deployment policy on the `pypi` environment, a tag ruleset for `v*`, status checks on `main`), the state observed before they were applied, how to verify each, how to back out, and how to rehearse on TestPyPI. The settings themselves are applied by the owner.

## [0.2.0] - 2026-12-13

A large step in what the profiler measures, and the first release with a changed output schema. Running the tool on real data found two problems in 0.1.1's behaviour, both fixed here.

### Changed

- **Output schema version is now `2`.** One existing key changed meaning. When the ontology has unresolved `owl:imports`, an assertion whose predicate has no declared domain or range used to be `not_applicable`; it is now `not_evaluable_unresolved_imports`, because the constraint may live in an import that was not followed. Profiles of different schema versions are not comparable, and `diff` refuses them.

### Added

- **Identity and linkage** (`--identity`): `owl:sameAs` count and reciprocity, external-link rate against an explicit list of local authorities, orphan nodes, dangling local references, URI normalization collisions, namespace-migration candidates, blank-node reuse, functional-property conflicts, and duplicate identifiers and fingerprints (`--identifier-property`, `--fingerprint-property`). Broken external links are permanently `not_evaluable`: finding them would mean fetching URLs taken from untrusted data, and the profiler never does.
- **How much a violation rate depends on reasoning** (`semantic.reasoning_sensitivity`). Domain and range are evaluated with and without the `rdfs:subClassOf` closure whichever mode was requested, and the profile says how many incompatible results reasoning resolves. On FOAF plus a real FOAF card, asserted mode reported 43% of domain assertions as violations; all of them disappear once the hierarchy is applied.
- **Richer observation context:** versions, source system, tenant, pipeline version and time window (`--source-system`, `--tenant`, `--pipeline-version`, `--dataset-version`, `--time-window-start`, `--time-window-end`), each only as supplied. `diff` uses them for attribution and warnings.
- **Richer terms and graph:** usage rate, eligibility, abstract and annotation-only flags, the sources that observed each term, zero-value rates, object uniqueness, namespaces, self-loops, type distributions and inverse or reciprocal usage for properties; connected components, inferred triples and named-graph count. New `adoption` summaries (by term and by volume), `top_terms` and `terms_page` (`--top-k`, `--terms-offset`, `--terms-limit`, `--abstract-term`).
- **Literal and shape checks:** numeric range, timezone consistency, normalization collisions, conformance and omission against declared datatype ranges; missing-property, invalid-value and excess-value rates for shapes.
- **Per-source semantics:** domain/range and literal quality for each source from its own graphs, datatype use by source, and mapping coverage in manifests. `diff` reports source drift, `regression` a per-term history across a series.
- `--base-iri` and `--ontology-base-iri` for relative IRIs.

### Fixed

- **A profile depended on the directory the tool was run from, and leaked local paths.** rdflib resolves a relative Turtle IRI against the current directory as a `file://` URI when no base is given. Every input is now parsed against an explicit base (a fixed placeholder on the reserved `.invalid` host if none is supplied), and `graph.relative_iri_count` says how many IRIs were affected.
- **`diff` read a paged or omitted term inventory as removed terms.** Comparing against a profile made with `--terms-limit` or `--no-terms` reported terms as unused and a high churn rate while saying `comparable: true`. Term-level sections are now `not_evaluable` when either inventory is incomplete.
- Authorities in the identity metrics are normalized before they are compared, and credentials inside an IRI never reach a report.
- A manifest with more zero-triple records than accepted ones is rejected instead of giving a negative coverage rate.
- N3 input no longer leaks an rdflib `DeprecationWarning`.

### Documentation

- `docs/metric-catalog.md` documents every emitted key with its definition, interpretation, what it does not mean and the decision it informs, and a test fails when a key has no row. It also lists the keys for which no decision could honestly be named.
- `docs/examples/foaf-card.md` is a worked run on real data, and `docs/population-metrics.md` is brought up to date.

### Known issues

Open items found while documenting the metrics are tracked in the repository's issues: naming and denominator inconsistencies, identity and shape definitions that read as something else, and the metrics with no direct decision. Only one real dataset has been profiled, so the schema should still be treated as provisional.

## [0.1.1] - 2026-12-13

The first version published to PyPI. Version 0.1.0 was tagged on GitHub but never published, so install 0.1.1 or
later. The profiler itself is unchanged from 0.1.0; this release is about how it is built, verified and shipped.

### Added

- A tag-driven release pipeline: pushing `vX.Y.Z` verifies that the tag, the package version and this changelog agree,
  re-runs every check, builds the distributions once, publishes them to PyPI with trusted publishing (no stored
  token) behind a protected environment, and creates the GitHub release from the matching changelog section.
- A CI workflow running format, lint, pyright, mypy (including `--platform win32`) and the tests on Linux and macOS,
  plus a build and clean-install check of the distributions.
- `scripts/bump_version.py` to bump the version and draft the changelog section from conventional commits, and
  `scripts/release_check.py` as the release gate.

### Documentation

- `docs/releasing.md` describes the one-time PyPI and GitHub setup and the release procedure.

### Maintenance

- `twine` and `pyyaml` are now development dependencies, pinned by `uv.lock`.

## [0.1.0] - 2026-12-13

First release.

### Added

- **Snapshot profile** (`ontolint-profile population`): observation context with sha256 digests, graph shape with
  degree distributions, per-class and per-property inventories with cardinality tails, declared, observed, unused and
  undeclared terms, deprecated-term handling.
- **Semantic profiling**: domain and range conformance with separate compatible, incompatible, unknown,
  not-applicable and not-evaluable states; literal and datatype quality; class hierarchy, multi-typing and
  disjointness; opt-in RDFS subclass reasoning (`--reasoning rdfs`) with inferred counts kept apart from asserted ones.
- **Shapes and provenance**: SHACL profiling in which a shape with zero targets is `not_observed`, named-graph input
  with per-source profiles and comparison, validated pipeline manifests reconciled with observed triples.
- **Comparison** (`diff`, `regression`): comparability checks that refuse to compare unlike profiles unless
  `--force`, context-only attribution, term churn, change-point detection (exit code 3 when not comparable).
- **Live SPARQL adapter** (`--sparql`): paged fetch declaring pagination, consistency, inference, timeout, sampling
  and completeness; works with GraphDB and RDF4J repositories; a `SnapshotAdapter` protocol for other stores.
- `--version`, a typed package (`py.typed`), and a documented JSON output.

### Security

- The SPARQL adapter refuses every redirect, so credentials cannot be replayed to another host, and never writes
  credentials into the declaration, the report or error messages.

### Known limitations

- Identity and linkage metrics and operational graph metrics are not implemented.
- The whole graph is held in memory.
- Datatype ranges match the exact datatype; there is no XSD subtype derivation.
- Disjointness co-occurrence is a lower bound without reasoning.
- Entity churn, update and deletion rates and freshness are reported as `not_evaluable`.

[0.3.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.3.0
[0.2.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.2.0
[0.1.1]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.1.1
[0.1.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.1.0
