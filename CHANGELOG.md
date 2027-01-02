# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
[Semantic Versioning](https://semver.org/). While the version is below 1.0.0, a minor release may change the
output schema; the schema version is recorded in every profile as `context.schema_version`.

## [Unreleased]

Pending entries are in [`.changelog.d/`](.changelog.d/). Do not add them here.

## [0.4.3] - 2027-01-02

### Fixed

- **Two profiles of the same input no longer differ in the labels of blank nodes** (#142). Samples showed the random id
  the parser had given a node, and the numbers of anonymous shapes with the same content (`-2`, `-3`) could swap. A
  blank node in a sample is now written as `_:` and a hash of its surroundings, and shapes are numbered by everything
  they are connected to. Ids of anonymous shapes keep their hash; counts and verdicts do not change.
  - Code that looked up the id of a blank node from a sample in a graph it parsed itself can no longer do so.
  - If a result has a `sh:message` in several languages, the one without a language is shown, else the first by tag.
    Before, any of them could be.
  - Still not fixed between runs: the key of a named graph whose name is a blank node, and the order of values in the
    messages that pyshacl writes itself (see "Known limitations" in `docs/population-metrics.md`).
- **`timezone_consistency` counts valid literals only** (#149). A literal that `invalid_lexical_form_count` reports, such
  as `"2020-02-30T00:00:00Z"^^xsd:dateTime` or an `xsd:dateTimeStamp` without a time zone, also counted here and could
  turn `consistent` to `false`. **Numbers move** for data with such literals: `evaluated_count`, `with_timezone`,
  `without_timezone`, `timezone_rate` and `consistent`.
- **A shape with only a custom `sh:target` is no longer listed in `shapes_without_targets`** (#178). It does have a
  target, which the profiler does not resolve. It is now in the new list `shapes.graph.shapes_with_unknown_targets`.
  `shape_coverage_rate` is unchanged, and is a lower bound when that list is not empty. The documentation now says that
  a node such a shape may select still counts as conforming if it passes the other shapes (#194).
- **A validation no longer keeps its shapes graph in memory** (#201). With a custom component whose SPARQL validator has
  an IRI, pyshacl kept every shapes graph until the process ended. This matters to long-running programs that use the
  library.
- **Profiles that run in several threads no longer change each other's results** (#236). While one thread validated SHACL
  shapes, a file that another thread parsed could lose its exact spellings: `"07"` and `"7"` became one literal, without
  a warning. Validations and parses in one process now take turns. **Numbers move** for programs that profile in threads
  with SHACL shapes; the command line was not affected. A validation also leaves
  `rdflib.NORMALIZE_LITERALS`, the way rdflib reads booleans and the warning filters as it found them.
- **`--sparql` no longer resolves an IRI without a scheme against the current folder** (#238). Such an IRI became
  `file:///<current folder>/…`, so the profile depended on where the command was run and contained the path of that
  folder. It is now resolved against `http://base.invalid/`, as in a file. For a store, `graph.relative_iri_count` is now
  a number and `context.dataset.base_iri` is that placeholder; both were `null`.
- **An anonymous shape can hold a list of any length** (#248). About 480 values or more in `sh:in`, `sh:or`,
  `sh:languageIn` or a path ended with `RecursionError` and no report. The ids of anonymous shapes do not change.

### Security

- **A SHACL message can no longer quote an input profiled earlier in the same process.** In a program that profiles
  several inputs with SHACL shapes, `shapes.violations[].message` could describe a blank node with the values it had in
  an earlier input. This happened when both had a blank node with the same label, as JSON-LD files that name their blank
  nodes and TriX files can. Counts and verdicts were right, and the command line was not affected. If you serve several
  customers from one process, upgrade (GHSA-rvrg-3h9j-mr7x).

### Documentation

- **The documentation says where rdflib changes the text of a literal before it is profiled** (#163, #176, #237), also in
  a file read with exact lexical forms: unquoted numbers such as `07` and `+7` in Turtle, line breaks written as CRLF,
  and no-break spaces around an `xsd:token`. It also says how to write such data so that the text is kept.

## [0.4.2] - 2027-01-01

### Fixed

- **An `xsd:boolean` with whitespace around it means what it says everywhere** (#89). `" true "` is a valid form, but
  rdflib reads it as false and calls it ill-typed. So a term with that value of `owl:deprecated` was reported as not
  deprecated, a shape with that value of `sh:deactivated` was still evaluated, and `sh:datatype xsd:boolean` was
  violated. The same now holds for `sh:closed`, `sh:uniqueLang` and the other flags of a shape. **Numbers move** for
  input with such literals. rdflib's warning about them no longer appears on stderr.
- **`regression` no longer takes an excluded property for one that is gone** (#94). A profile made with
  `--exclude-predicate` or `--exclude-namespace` says nothing about the properties it left out. They were listed in
  `terms_became_unused`, or in `gaps` and `terms_reappeared`, as if the data had lost them. Those lists now use only the
  profiles that looked for the property, and `term_history` names the others in the new key `excluded_in`.
- **An IRI without a scheme in N-Quads no longer swallows what follows it** (#159). The line
  `<http://e.test/s> <http://e.test/p> <www.example.org> <http://e.test/g> .` gave the object
  `www.example.org> <http://e.test/g` and lost the graph. This is now an error with exit code 2 that names the file, the
  line and the IRI, as it already was in a line without a graph name. **A file that was accepted can be refused:**
  N-Quads and N-Triples allow absolute IRIs only, so correct the IRI or remove the line. TriG and Turtle still resolve
  it.
- **An `rdf:HTML` literal is never an invalid lexical form** (#162): RDF 1.1 allows any string. rdflib called those
  invalid that a strict HTML parser rejects, such as `a & b (<) c`. **Numbers move** for data with HTML:
  `invalid_lexical_form_count`, `ill_formed` in `declared_range_conformance`, `rdfs:range` violations, and results of
  `sh:datatype rdf:HTML`.
- **A shape or custom component typed through a subclass is recognized, however many `rdfs:subClassOf` steps lie
  between** (#184, #219). This covers implicit class targets (`rdfs:Class`, `owl:Class`), `sh:NodeShape`,
  `sh:PropertyShape` and `sh:ConstraintComponent`, read in the shapes graph. A component two steps down was ignored, so
  data passed that should fail; a class one step down read `not_observed` although it had violations. **Numbers move**
  for such shapes graphs: more targets, and violations that were missed.
- **The parameters that a constraint component or SHACL function declares are no longer counted as shapes** (#185).
  `sh:parameter` values and the anonymous shapes in them were in `shape_count`, `property_shape_count` and
  `shapes_without_targets`, and lowered `shape_coverage_rate`. **These numbers move** for shapes graphs with custom
  components. A value that has a target, or that another shape uses, stays a shape.
- **A `--source-map` entry that names no graph of the data is reported** (#188). It was ignored, so a misspelled graph
  name left its graph `unattributed` without a word. The command now warns on stderr, with some of the graph names it
  found, and also when the input has no named graphs at all. The report lists such entries in the new key
  `provenance.unmatched_source_map_graphs`. The exit code stays 0, because one map may serve files that do not all have
  every graph.
- **A query that uses `$shapesGraph` no longer fails the whole SHACL validation** (#192). pyshacl does not support the
  variable, and one such query left every shape without a verdict. Now only the shapes that use it are `not_evaluable`,
  listed in `skipped_constraints` as `sparql_shapes_graph`, a new value; everything else is evaluated. A query
  with the variable after a comma or an operator was run without a value for it, and could pass by mistake; that is
  `not_evaluable` as well.
- **`--sparql` keeps literals of equal value that are spelled differently, such as `7` and `07`** (#211). RDF4J merges
  them when the order of a page cannot tell them apart, and Fuseki sends them as bare Turtle numerals, which rdflib
  reads as one. Such a read was `partial`, whatever the page size. Pages are now also ordered by spelling, language and
  datatype, and N-Triples is asked for before Turtle. **Numbers move** for stores that hold such literals. If triples
  are still lost, the warning names this cause.

## [0.4.1] - 2026-12-31

### Added

- **What a SHACL report leaves without a verdict is broken down by cause** (#207):
  `shapes.graph.unevaluated_by_construct` counts the unevaluated nodes per construct that withholds the verdict, also
  through the shapes that depend on it. `docs/shacl-coverage-loss.md` measures the loss on public shapes. It is none for
  the SHACL Core shapes measured, and 85% of the nodes for the Brick examples, all through `sh:rule`; `violation_rate`
  rises with the loss, because failing nodes keep their verdict. The key is additive.

### Fixed

- **Breaking: a shapes graph that asks for inferred triples with `sh:entailment` now fails validation** (#205). SHACL 1.0
  requires it of a processor that does not support the regime. The request was ignored, so results on the triples as
  given passed for results with inference. `shapes.error` names the regime, and what is read from the report is `null`.
  To validate the triples as given, remove `sh:entailment`; if you materialized the inferred triples yourself, that is
  correct as well.
- **A valid integer of more than 4,300 digits is no longer called ill-typed** (#187), leading zeros included. Python
  refuses to convert it, and rdflib and pyshacl took that for an error in the data. **Numbers move** on data that holds
  such integers: `rdfs:range` violations, `invalid_lexical_form_count`, `ill_formed` in `declared_range_conformance` and
  SHACL results that were due to the length alone disappear.
- **A file that cannot be parsed is a usage error that names the file** (#202). Malformed RDF/XML, and some malformed
  Turtle, TriG and JSON-LD, ended in a Python traceback and exit code 1, for `--ontology`, `--data` and `--shapes`. The
  command now prints one `error:` line with the file and the reason, and exits with 2. In the library such a failure is
  a `ValueError`; the parse errors that rdflib raises on purpose keep their type.
- **A custom SHACL constraint component is now right about the values `0`, `false` and `""` (#203).** pyshacl ran the
  validator without a `$value` for them, and dropped a failure that a `sh:select` validator reports for such a focus
  node. The value could pass when it should fail, or be reported as a violation it is not. SHACL counts can change for
  shapes graphs with custom components.
- **A misspelled or unsupported SHACL parameter no longer reads as conforming (#205).** pyshacl silently passes over a
  property in the SHACL namespace that it does not know, such as `sh:minCout` or `sh:memberShape` of SHACL 1.2, and
  every node of the shape counted as conforming. Such a shape is now `not_evaluable`, like one with `sh:js`, and so is
  one with `sh:values`. **Numbers move for these shapes graphs:** their nodes go from `conforming_node_count` to
  `unevaluated_node_count`, unless a finding shows that they fail. `shapes.graph.skipped_constraints` lists the shape as
  `unknown_parameter` with the name in the new key `parameter`, or as `values`. `docs/shacl-support.md` says which
  constructs are evaluated, and when two validators or values count as the same.

### Documentation

- **A migration guide for SHACL reports of output schema 4** (#206), `docs/migrating-to-schema-4.md`: what the counts and
  rates mean, the same inputs as reported by 0.3.0 and since 0.4.0, and what to change in dashboards and alerts. No
  output changes.

## [0.4.0] - 2026-12-31

### Added

- **Edge type signatures** (#22): `graph.edge_signatures` counts assertions per (source class, predicate, target
  class), so the pairing that `subject_types` and `object_types` lose is visible. A target may also be a literal (with
  its datatype), an untyped blank node or untyped. The list is capped by `--distribution-limit`;
  `distinct_signature_count`, `other` and `truncated` say what is left out. `diff` does not compare it.
- **Degree per class** (`graph.degree_by_class`, #23): out- and in-degree summaries for the nodes of each class, of the untyped nodes and of the other classes, so a hub type no longer hides in the graph-wide percentiles. The classes with the most nodes are listed, up to `--distribution-limit`; a smaller class beyond it, hubs included, is in `other`.
- **Class by property coverage and predicates per entity** (#24):
  - `graph.predicates_per_entity` summarizes how many distinct predicates each subject uses, overall and per class.
  - `graph.class_property_coverage` says, for the largest classes and their most common properties, how many
    instances have each property, and whether an `rdfs:domain` or a `--shapes` shape declares it. A listed pair with no
    entry is 0 instances and not known to be declared. `zero_value_rate` is unchanged.
  - Both are capped by `--distribution-limit`; the coverage matrix also never lists more than 100 classes or 100
    properties, and says the limit it applied in `axis_limit`. Only the main profile has the matrix, not the
    profiles of named graphs in `provenance.graphs`. `diff` does not compare them.
  - Library callers: `profile_population` accepts a parsed `shapes` graph.
- **`--distribution-limit N`** (`ProfileOptions.distribution_limit`, default 10, #25) sets how many entries `terms.[].subject_types`, `object_types`, `object_namespaces`, `identity.links.external_authorities` and `manifest.summary.**.top_rejection_reasons` keep. **The rejection reasons were cut at 5 before, so by default up to 10 are now listed**, with new `top_rejection_reasons_other` and `top_rejection_reasons_truncated` keys. Each says whether it was cut (`truncated`, `object_namespaces_truncated`, `external_authorities_truncated`, `top_rejection_reasons_truncated`), and `context.distribution_limit` records the value. `diff` warns when two profiles used different limits; a 0.3.0 profile counts as 10. Keys are only added.
- **`diff` knows which named graph it compares** (#35): it warns when two per-graph profiles, or two live profiles,
  describe different named graphs, and reports the dataset as `unchanged` for the same graph of byte-identical
  input, read with the same format and base IRI. A per-graph profile now refers to that input's digest as `context.dataset.container_digest`. Profiles saved
  without the key are never reported `unchanged`; two that describe different named graphs now get the warning.
- **Triples repeated between graphs are counted** (#45): each source under `provenance.sources` and each
  `manifest.reconciliation` row now has `cross_graph_duplicate_triple_count`, the further copies of a triple that
  the union of the source's graphs removed. Reconciliation still compares distinct triples; a statement repeated
  inside one graph is not seen.
- **Term eligibility in comparisons** (#76). Profiles record `--abstract-term` and `--include-deprecated` under `context.term_selection`. Different known policies or a policy missing from exactly one profile block ordinary comparisons. Two older profiles retain the previous behaviour with both policies unknown, not verified equal. Use `--force` to override, with a risk of eligibility-driven differences; regenerate historical profiles for eligibility-sensitive comparisons. The field is additive.
- **Declared datatype conformance drift** (#93): `diff` now reports before, after and delta for `drift.literals.declared_range_conformance.conformance_rate` and `drift.literals.declared_range_conformance.omission_rate`. These compare graph-wide rates over literals of properties with exactly one declared XSD datatype, not per-property rates. Missing rates (including a missing block in an older profile) remain `null`, as does the delta when either side is unavailable. Existing invalid-lexical-form drift is unchanged, and no profile key is added or changed. Changes in profiler semantics may also affect the rates; the diff cannot attribute a change to semantics rather than data.

### Changed

- **Breaking: datatype ranges are tested by value beyond the decimal family (#38).** `semantic.domain_range` `compatible`, `incompatible`, `not_evaluable`, their rates and the violation samples change. Re-profile the baseline before comparing.
  - `"abc"` now satisfies a range of `xsd:token`, `normalizedString`, `language`, `NMTOKEN`, `Name`, `NCName`, `ID`, `IDREF` or `ENTITY` when the value fits that type; an `xsd:dateTime` with a time zone satisfies `xsd:dateTimeStamp`; `"P1Y"^^xsd:duration` satisfies `xsd:yearMonthDuration`.
  - `owl:real`, `owl:rational` and `rdf:PlainLiteral` ranges are read as datatypes. Every literal used to be incompatible with them.
  - Well-formed `owl:rational` and `rdf:PlainLiteral` literals are compared by value with XSD ranges: `"3/1"^^owl:rational` now satisfies `xsd:integer` and `"abc@"^^rdf:PlainLiteral` satisfies `xsd:string`.
  - A datatype defined only with `owl:datatypeComplementOf` is now read as a datatype.
  - An IRI or blank node is now `incompatible`, not `unknown` or `compatible` by its types, against those three and against a named datatype that the ontology types `owl:DataRange`, or defines with `owl:onDatatype`, `owl:datatypeComplementOf` or an equivalence, without declaring it `a rdfs:Datatype`.
  - A datatype the ontology defines (`owl:onDatatype` with facets, `owl:equivalentClass`, `owl:oneOf` and the like) is still not interpreted. A literal of another datatype is now `not_evaluable` instead of `incompatible`, unless it falls outside a built-in datatype that the definition is restricted from or equivalent to, which stays `incompatible`. A literal typed with such a datatype is `not_evaluable` against other datatype ranges, not `incompatible`.
  - `owl:rational`, `owl:real` and `rdf:PlainLiteral` literals are now checked, so literal-quality counts change too: they move from `unevaluable_datatype_count` to `evaluable_literal_count`, and ill-formed ones (`"1/0"^^owl:rational`, `"abc"^^rdf:PlainLiteral`, any `owl:real` literal) count in `invalid_lexical_form_count`.
- **Breaking: date, time, duration and binary literals are checked against their XSD 1.1 lexical spaces (#46).** This changes what `semantic.literals.invalid_lexical_form_count`, its rate and samples, `evaluable_literal_count`, `unevaluable_datatype_count`, `declared_range_conformance` and the range side of `semantic.domain_range` mean for `xsd:date`, `time`, `dateTime`, `dateTimeStamp`, `gYear`, `gYearMonth`, `gMonth`, `gDay`, `gMonthDay`, `duration`, `yearMonthDuration`, `dayTimeDuration`, `hexBinary` and `base64Binary`. Re-profile the baseline before comparing.
  - Newly invalid, for example: `"2020-01-01 00:00:00"` or `"12:00"` (no seconds), `"2020-13"^^xsd:gYearMonth`, `"PT"^^xsd:duration`, `"P1Y"^^xsd:dayTimeDuration`, a `dateTimeStamp` without a time zone.
  - No longer invalid: `24:00:00`, negative years, years of more than four digits, year `0000`, and values with surrounding XML whitespace (#88).
  - `gYear`, `gYearMonth`, `gMonth`, `gDay`, `gMonthDay` and `dateTimeStamp` literals move from `unevaluable_datatype_count` to `evaluable_literal_count`.
- **Breaking: two `diff` keys are renamed** (#47): `drift.sources.undeclared_class_delta` is now `drift.sources.undeclared_class_count`, and `drift.sources.domain_violation_rate_delta` is now `drift.sources.domain_violation_rate`. Each still holds `{before, after, delta}` per common source; read `.delta` for the difference. Update the key names in code that reads `diff` or `regression` output.
- **Breaking: the output schema version is now `4`.** Keys or their meaning changed since 0.3.0 (see the other entries). `diff` refuses to compare a schema `3` profile with a new one, so re-profile the baseline.
- **Breaking for JSON consumers: a failed SHACL validation now reports `null`, not zero findings (#68).** When `shapes.error` is present, these were `0`, zero-filled, `{}`, `[]` or `false` and are now `null`:
  - `shapes.violations` and `shapes.violations_truncated`;
  - `violation_result_count`, `severity_distribution`, `missing_property_node_count`, `invalid_value_node_count` and `excess_value_node_count`, in `shapes.graph` and in each of `shapes.shapes.*`;
  - `shapes.graph.constraint_component_distribution`, `missing_property_count`, `invalid_value_count` and `excess_value_count`.

  Migration: code that adds, compares or iterates these values (`len(violations)`, `for v in violations`) must handle `null`, and `if not violations_truncated` no longer means the list is complete. Excluded shapes keep their zeros. `target_node_count` and the shape counts stay: they are targets the profiler discovered, not nodes that were validated, so do not divide by them after a failure. A profile written by 0.3.0 has the old values, so check `shapes.error` before reading it. No key is added or removed, and `diff` does not read `shapes`. The text report prints `n/a results` and says that validation failed.
- **Breaking: `xsd:language` and XML name literals are now checked, and `anyURI`, `normalizedString` and `token` literals are no longer counted as evaluated (#69).** Re-profile the baseline before comparing.
  - `"!!"^^xsd:language`, or `"a b"` typed `xsd:NCName`, now counts in `semantic.literals.invalid_lexical_form_count`, its rate and samples, and `declared_range_conformance.ill_formed`, and satisfies no datatype range other than `rdfs:Literal`. `NMTOKEN`, `Name`, `NCName`, `ID`, `IDREF` and `ENTITY` literals move from `unevaluable_datatype_count` to `evaluable_literal_count`.
  - `xsd:anyURI`, `normalizedString` and `token` literals move from `evaluable_literal_count` to `unevaluable_datatype_count`, because every string is acceptable there. `invalid_lexical_form_rate` rises where such literals diluted it.
- **Term selection in comparisons** (#119). When `diff` refuses a comparison because the options differ,
  the reasons now name each changed field. For `--abstract-term`, they give the numbers of terms added
  and removed without listing the IRIs.
- **Breaking: a literal of an unknown datatype is no longer called a violation where nothing is known about its value (#150).** `semantic.domain_range` (graph, `by_property`, per source and `reasoning_sensitivity`) `compatible`, `incompatible`, `not_evaluable`, their rates and the violation samples change, and so do the drift rates computed from them. Re-profile the baseline before comparing.
  - A datatype is unknown when it is neither an XSD built-in nor an RDF or OWL datatype; a mistyped `xsd:Integer` is unknown too, as is `rdfs:Literal` written as the datatype of a literal (`"x"^^rdfs:Literal`). Its literals move from `incompatible` to `not_evaluable` against a datatype range other than their own, `rdfs:Literal` or `rdf:langString`, unless the ontology puts the datatype in a built-in whose value space the range does not share (a subset of `xsd:string` against `xsd:integer`), which stays `incompatible`. A datatype put in a built-in that holds tagged strings (a subset of `rdf:langString`), or leading to one through `rdfs:subClassOf` or equivalence, also over undeclared IRIs, is `not_evaluable` against `rdf:langString` too; a way there through a restriction, union or enumeration is not followed (#195). `violation_rate` falls; `applicable` is unchanged. Against a class range they stay `incompatible`. Mistyped datatypes still show in `semantic.literals.datatype_distribution` and `declared_range_conformance.other_datatype`, which do not change.
  - A datatype range declared `rdfs:subClassOf` a built-in (also through other datatypes) now counts a literal inside that built-in as `not_evaluable` instead of `incompatible`: a plain `"abc"` against a subclass of `xsd:string`.
  - `"abc"^^e:D`, where `e:D` restricts or is equivalent to `xsd:integer`, is `incompatible` with `e:D` (was `compatible`) and with other datatype ranges (was `not_evaluable`), for any XSD base whose lexical space excludes the text.
  - A literal typed with the range's own IRI, where the ontology declares that IRI neither a datatype nor a class (`"POINT(1 2)"^^ex:wkt` with `rdfs:range ex:wkt`), is `not_evaluable` instead of `incompatible`. Declare the IRI `a owl:Class` to keep the violation, or `a rdfs:Datatype` to have the literal count as `compatible`.
  - Violations can also appear. Verdicts move from `not_evaluable` to `incompatible` where a datatype's base now proves the value outside: a restriction of `xsd:integer` against `xsd:string`, text outside the base's lexical space, or a literal outside the built-in supertype of an enumeration or union.

### Removed

- **Breaking: `semantic.mode` is removed** (#61): it repeated `context.reasoning` under another spelling. Read `context.reasoning` instead, where the mode formerly written `asserted` is `none` (`rdfs` is unchanged). `diff` no longer emits `semantic.mode.before` and `.after`; a forced diff across reasoning modes names both values in `reasons`.

### Fixed

- **Profiling in several threads no longer leaves the `rdflib` or `pyshacl` logger silenced.** When two profiles
  overlapped in one process, the logger could stay at the silenced level afterwards, hiding the host's own messages.
- **No named graph is dropped from `provenance`** (#35): a TriX file whose graph names are spelled alike (an IRI and a
  blank node, or a graph called `default` next to the default graph) kept only one of them, not always the same one.
  **Some keys change** (mostly in TriX and for library callers, but also unusual N-Quads and TriG names such as
  `<_:x>` or, in N-Quads, `<<a:b>`): an IRI without `:` (a relative IRI), or one starting with `<` or `_:`, is now
  written `<iri>`, and a blank node label that contains `:`, starts with `<` or is `default` is written `_:label`, even
  when nothing collides. So update `--source-map default=...` that meant a graph *called* `default` to `<default>=...`;
  likewise `g=crm` for a graph named by the relative IRI `g` becomes `<g>=crm`. Left as it is, such a graph is
  reported as `unattributed`, with no message. Absolute IRIs and the default graph keep their keys.
- **`xsd:long` and `xsd:unsignedLong` values outside their bounds are invalid** (#38): `"9223372036854775808"^^xsd:long` was accepted. It is now `incompatible` with every datatype range except `rdfs:Literal` and `rdfs:Resource`, and counts in `semantic.literals.invalid_lexical_form_count` and `declared_range_conformance.ill_formed`. `numeric_range` already reported it. The same now holds for an out-of-bounds value of another integer type that code built from a Python value (`Literal(5000, datatype=XSD.byte)`), which rdflib does not flag.
- **An `xsd:boolean` with surrounding XML whitespace (space, tab, line feed, carriage return) is no longer reported as invalid (#56).** `" true "^^xsd:boolean` is left out of `semantic.literals.invalid_lexical_form_count`, its rate and samples, and of `declared_range_conformance.ill_formed`, and it now satisfies a range of `xsd:boolean` in `semantic.domain_range`. This holds where the text is read as written (files, the command line, the bundled SPARQL adapter). A graph the caller parsed with rdflib's default normalization holds `"false"` for it, so it is still counted. Only the validity check changes: rdflib still gives a padded `true` the value false. `diff` does not flag this change itself, so in a forced comparison with a 0.3.0 baseline a fall in the invalid rate on such data comes from this fix, not from the data.
- **An excluded predicate is no longer reported as absent from the data** (`--exclude-predicate`, `--exclude-namespace`; issue #65). The record of an excluded property read `zero_value_rate` 1.0, `usage_rate` 0.0, with named graphs `sources: []`, and, when the IRI was also mentioned elsewhere, `observed_only_in_metadata: true`; a property whose inverse was excluded read `reciprocal_rate` 0.0. Now the excluded property has `usage_rate: null`, `zero_value_applicability: not_applicable` with `null` counts and rate, `observed_only_in_metadata: false`, and `null` `sources` and `source_assertion_counts`. When a property or any of its inverses is excluded, `inverse` keeps `inverse_of` and reports `null` for its counts and rate. Profiles without exclusions are unchanged.
- **`graph.named_graph_count` excludes the default graph in TriG, N-Quads and TriX files (#66).** Its triples still contribute to the union and to provenance. When the default graph holds triples, this count is one lower than in a 0.3.0 profile of the same file. `diff` does not track this count or flag the correction. Rebuild historical baselines before comparing this field in a dashboard.
- **`declared_range_conformance` no longer depends on how a string is spelled (#67).** `"x"` and `"x"^^xsd:string` are one RDF 1.1 term, but against a range other than `xsd:string` the first was counted `omitted` and the second `other_datatype`. Both are now `omitted`. **Numbers can move against a 0.3.0 profile of the same data, and a forced `diff` does not show it, because `diff` does not compare these counts.** Only literals that reach the profiler with an explicit `^^xsd:string` (written in a file, or returned that way by a SPARQL endpoint) are affected: `other_datatype` falls by their number and `omitted` rises by it, and `omission_rate` rises to match. `conforming`, `nonconforming` and `conformance_rate` do not change.
- **Breaking: SHACL results now count only for the shapes whose nodes caused them (#71).**
  - A node shape sharing a `sh:property` shape with another one was `observed_invalid` when only the other shape's nodes failed.
  - A target whose value failed a property shape nested under another property shape counted as conforming: `violating_node_count` was 0 and `violation_rate` 0.0 although a result existed. It now counts as violating, per shape and in `shapes.graph`.
  - A property shape nested under another property shape reported its grandparent's targets in `target_node_count`. It now counts its real focus nodes, the values of the parent's path. With no values it is `not_observed`, which lowers `shapes_with_targets` and `shape_coverage_rate`. `PYSHACL_USE_FULL_MIXIN` no longer changes how the ontology is mixed in.

  Migration: compare SHACL numbers only between profiles of schema 4. Expect lower `violation_result_count` on shapes that share property shapes, and a higher `violating_node_count` and `violation_rate` for shapes with nested paths.
- **Breaking: what was not checked no longer reads as conforming in SHACL profiles (#75, #86, #177, #191).** No key is removed; counts, rates and statuses move for shapes graphs that use what pyshacl does not fully run.
  - A node now counts as conforming only if every shape targeting it through a declared target (not a custom `sh:target`) was checked in full. Nodes of shapes using `sh:js` or `sh:rule`, or depending on one, were counted as conforming. Unless a finding shows that they fail, they now leave `shapes.graph.target_node_count` and the node counts and rates, and are counted in the new `shapes.graph.unevaluated_node_count`. For one node under one `sh:js` shape, target/conforming/violating/`violation_rate` go from 1/1/0/0.0 to 0/0/0/`null`, with 1 unevaluated.
  - `sh:sparql` constraints were always run, but their shapes were reported `not_evaluable`. They are now reported like any other shape, with status and rates. They are no longer in `skipped_constraints`.
  - These are now `not_evaluable`: `sh:expression`; `sh:qualifiedValueShape` on a node shape; recursive shapes and the shapes they hand nodes to; the shapes handed nodes by a shape with a custom `sh:target`; and a shape that depends on an unrun one.
  - A `sh:sparql` constraint or custom constraint component whose query calls a function rdflib cannot call (a declared SHACL function, an extension function, a cast such as `xsd:date`) read as conforming, or as a violation the missing function made up. Its shape is now `not_evaluable`, and the results of that constraint are dropped; other constraints keep theirs.
  - Under `sh:not`, `sh:xone` or `sh:qualifiedMaxCount` over an unrun constraint, all results of that component of that shape are removed, because some could be artefacts; this also removes any that were real, so `violation_result_count` can fall. The same holds for `sh:node` and the other references to a shape that has such a query.
  - A custom constraint component that leaves pyshacl a choice on a shape (validators of the selected role that differ in more than their messages, or several values for one parameter) gave verdicts that changed from run to run, or checked one value and took the others to hold (#191). The shape is now `not_evaluable`, listed with `sparql_choice`, and the results of that component on it are dropped.
  - The text report adds "N nodes not evaluated" and "shapes not fully checked: N", the latter also saying how many shapes have a custom `sh:target`, whose nodes are in no count.
  - For a `not_evaluable` shape, the per-shape `*_node_count` keys are `null`, and so are `violation_result_count` and `severity_distribution` when it has no results. Deactivated shapes keep their zeros.
  - A `sh:qualifiedValueShapesDisjoint` value other than the boolean `true` (for example the string `"false"`) no longer makes sibling value shapes count as used, matching what pyshacl validates.

  What holds in `shapes.graph` after a successful validation: `conforming_node_count` + `violating_node_count` = `target_node_count`, and `target_node_count` + `unevaluated_node_count` is every node targeted by a declared target of a shape that was not deactivated. After a failed one, `target_node_count` is all of them and `unevaluated_node_count` is `null`.

  Migration: handle `null` in these keys. A node or shape without a verdict is not a conforming one: do not compute `target_node_count - violating_node_count` to get passes where either is `null`, and do not read a fall in violations, or a rise in `violation_rate`, between a report made before this change and one made after it as a change in the data (`diff` and `regression` do not compare `shapes`, so compare them yourself only after re-profiling both sides). Read `unevaluated_node_count` and `unevaluable_shapes` beside the rates: a rate over few nodes, or `null`, can mean that little was checked.
  For example, with a `sh:js` shape and a fully checked shape targeting one node each, `shapes.graph` goes from
  `{"target_node_count": 2, "violating_node_count": 0, "violation_rate": 0.0}` to
  `{"target_node_count": 1, "unevaluated_node_count": 1, "violating_node_count": 0, "violation_rate": 0.0}`: compute the rate as before, over nodes with a verdict, and alert when `unevaluated_node_count` is above 0 or `violation_rate` is `null`.
  - `rdflib` is now required below 7.7 (`pyshacl` was already below 0.41), because the profiler relies on private behaviour of both.
- **Valid date, time, duration and hex literals with surrounding XML whitespace no longer count as malformed (#88).** This covers `xsd:date`, `xsd:time`, `xsd:dateTime`, `xsd:duration`, `xsd:dayTimeDuration`, `xsd:yearMonthDuration` and `xsd:hexBinary`. Surrounding XML whitespace (space, tab, line feed, carriage return) is removed before the text is judged; the source spelling is kept. This can reduce `semantic.literals.invalid_lexical_form_count`, its rate and samples, including per property and source, move entries from `declared_range_conformance.ill_formed` to `conforming` (reducing `nonconforming` and raising `conformance_rate`), and move range results in `semantic.domain_range` from incompatible to compatible, including rates and violation samples. Both lexical modes benefit when the spelling is retained, but the profiler cannot reconstruct original text already normalized by a caller and does not change rdflib's stored value. No key or metric definition changes; re-profile older baselines before attributing a rate change to the data.
- **The source distribution now holds what its tests read** (#106): `scripts/`, `.github/` and `.changelog.d/`. Running the
  tests from an unpacked sdist no longer fails at collection. The wheel is unchanged.
- **Long integer literals** (#141) no longer stop profiling when their digit count exceeds Python's string-to-integer limit. Numeric range checks still use the declared datatype's bounds.
- **`--sparql` no longer cuts a read short and calls it complete (#158).** A triple held by several graphs, or a
  store that caps results below the page size, ended the read early.
  - Pages are read with `SELECT DISTINCT`, the read goes on until an empty page, and what was read is compared with
    the store's count of distinct triples. This costs more queries, and `pagination.pages_fetched` counts the empty
    page, so it is one higher than before in most runs.
  - `completeness` has a new value, `unverified`, for a read that nothing shows to be whole, for example when the
    store does not answer the count. `diff` refuses to compare it with a `complete` profile.
  - A read that now reaches all the data gives larger numbers than before.
  - A request that fails right after a page that may have been the last (short) keeps the triples read and warns, instead of raising.
  - `--sparql-max-pages` may be followed by one request for a single row, to see whether anything is left.
- **`--sparql` says what it did with named graphs (#160).** When named graphs hold triples that the default graph
  does not (Fuseki by default), `completeness` is now `partial` instead of `complete`, also when the default graph was
  left out on purpose; use `--sparql-graph` to read one graph. When the default graph holds them all (RDF4J,
  GraphDB), a warning says that graph names are not kept. `--format text` now prints the fetch warnings.
- **A `--sparql` read with blank nodes on several pages is no longer `complete` (#161).** Their labels differ
  between responses, so their structure may be split and counts such as components or untyped entities wrong. Such a
  read is `unverified`; a `--sparql-page-size` of at least the number of triples avoids it, if the store returns that
  much at once. A read with all its blank nodes in one page no longer carries the blank-node warning.
- **The user name and password in a `--sparql` URL are percent-decoded before they are sent (#170).** `p%40ss` is
  now sent as `p@ss`. **This can break a setup that works today:** a password that holds a literal `%` followed by
  two hexadecimal digits, or one the store was given in its encoded form, is now sent differently. Write each literal
  `%` as `%25`.

### Security

- **Breaking: a JSON-LD document can no longer load its `@context` from elsewhere.** Parsing an ontology, data or
  shapes file fetched any URL the document named, `http:` or `file:`, so a file from someone else could make the
  profiler contact a host or read a local file. Such a reference now ends the run with an error. To migrate, write the
  context inside the document, for example by expanding it with a JSON-LD processor before profiling.
- **A shapes file can no longer send data to another host through SPARQL `SERVICE`.** pyshacl refuses `SERVICE` by
  matching the query text, which an escaped spelling such as `SERVIC\u0045` passed; rdflib then posted data values to
  the endpoint the shapes file named. Some other spellings sent nothing but reported no violations. Every `SERVICE`
  clause is now refused where it would run, and the shapes section reports `shacl_validation_failed`.
- **Error messages no longer repeat endpoint secrets.** With `--sparql` or `SparqlAdapter`, a password holding an
  unencoded `/`, `?` or `#`, a header value ending in a newline, a query string with a space, a refused redirect, a
  response that is not RDF and echoes the request, and a mistyped option could put a password, token or API key, or part of one, on
  stderr, in an exception or in `context.snapshot.warnings`; a password starting with digits could also be written to
  the report as part of `context.snapshot.endpoint`. Check saved reports and logs of such runs, and change any secret
  found in them.
  - **Breaking for some URLs:** a literal `@` after the host name is now refused when the URL also has a port or
    credentials before it, or no path, unless the host is `localhost` or an IP address. For example
    `http://host:8080/a@b` and `http://host:8080/sparql?email=a@b.com` are refused: write `a%40b` and
    `?email=a%40b.com`.
  - While a response is parsed, rdflib no longer logs or warns about its terms, which quoted the response. This also
    silences those messages for data that is only malformed.
  - A redirect error still shows the path of the target.
  - When a proxy refuses an `https` connection, only its status code is shown: its text can echo the proxy password.
  - `AdapterError` raised for a failed page no longer carries the underlying exception as `__cause__` or
    `__context__`, which quoted the request. Its message names the exception type, and the HTTP status.
  - Errors about an unreadable response give its content type and, for Turtle, the line, not the parser's excerpt.
  - Surrounding spaces, tabs and newlines of header values, `ONTOLINT_SPARQL_AUTHORIZATION` included, are trimmed.

### Documentation

- **A security policy** (`SECURITY.md`): how to report a vulnerability privately, which versions receive fixes,
  and how to use the profiler safely. Only profile input you trust.
- **More real-data examples** (#8): DCAT catalogues checked against DCAT-AP shapes, six releases of a thesaurus, a
  1.2 million quad dump, and live RDF4J and Fuseki endpoints, in `docs/examples/`. They document open problems; before
  relying on a `--sparql` profile, read `docs/examples/live-endpoint.md`.
- **A benchmark and a performance budget** (#20): `scripts/benchmark.py` measures CPU time and peak memory on
  synthetic graphs of several shapes, a CI job reports it without gating, and the limitations section of the metrics
  documentation states the budget.
- **The status model documents `evaluated`** (#50): `semantic.reasoning_sensitivity.status` and `drift.sources.status` use it to say that a comparison ran and holds numbers. It is not a verdict about any term, assertion or check. No output changes.
- **Safe use** (#190). `SECURITY.md` explains how to limit resource use, isolate local and SPARQL runs and
  supply the full `Authorization` header value.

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

[0.4.3]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.4.3
[0.4.2]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.4.2
[0.4.1]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.4.1
[0.4.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.4.0
[0.3.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.3.0
[0.2.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.2.0
[0.1.1]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.1.1
[0.1.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.1.0
