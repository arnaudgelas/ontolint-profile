# SHACL support

What the `shapes` section of a population profile evaluates, and what happens to a verdict where it does not. The
rule is that a construct known not to be checked never reads as conforming: the shape is `not_evaluable`, its nodes are counted in
`shapes.graph.unevaluated_node_count` unless a finding shows that they fail, and
`shapes.graph.skipped_constraints` says why. The [metric catalog](metric-catalog.md#shacl-shapes) defines these keys.

## What is evaluated

| Construct | Evaluated | Otherwise |
| --- | --- | --- |
| SHACL Core constraints and property paths (SHACL 1.0, sections 2 to 4) | yes, except `sh:qualifiedValueShape` on a node shape and recursive shapes | `not_evaluable`, listed as `qualifiedValueShape` or `recursion` |
| `sh:targetClass`, `sh:targetNode`, `sh:targetSubjectsOf`, `sh:targetObjectsOf`, implicit class targets | yes. Being an instance of `rdfs:Class`, `sh:NodeShape`, `sh:PropertyShape` or `sh:ConstraintComponent` follows `rdfs:subClassOf` in the shapes graph over any number of steps | |
| `sh:sparql` constraints, custom components with `sh:ask` or `sh:select` validators | yes, under the conditions below | `not_evaluable`, listed as `sparql_function` or `sparql_choice`, and their results dropped |
| A query that contains `$shapesGraph` | no: SHACL 1.0 (section 5.3.2) leaves it to the processor | `not_evaluable`, listed as `sparql_shapes_graph`, and the results of that constraint on the shape dropped |
| `sh:target` | no | the shape is `not_evaluable`, listed as `target` and in `shapes_with_unknown_targets`; the nodes are unknown. Any node could be one of them, so a node that passes the shapes known to target it still counts as conforming |
| `sh:rule` | not applied | the shape is evaluated on the triples as given, and listed in `shapes_with_unapplied_rules`. A rule adds triples and checks none. The verdict after the rules can differ: apply them first and profile the result if it matters |
| `sh:expression`, `sh:values`, `sh:js` | no | `not_evaluable`, listed under that name; results found on the asserted values stay |
| Any other property of a shape in the namespace `http://www.w3.org/ns/shacl#`: a misspelling such as `sh:minCout`, or a constraint of a later SHACL version such as `sh:memberShape` | no | `not_evaluable`, listed as `unknown_parameter` with the name in `parameter` |
| `sh:entailment` | no | the whole validation fails: `shapes.error`, as SHACL 1.0 (section 1.5) requires of a processor that does not support the regime. `http://www.w3.org/ns/entailment/Simple` asks for nothing more than the triples as given and is accepted. `sh:Rules` is how a shapes graph says that its verdict needs the rules, and is refused like the others |
| `owl:imports`, `sh:shapesGraph`, `sh:suggestedShapesGraph` | no: only the given files are read | not listed |
| `sh:message`, `sh:severity`, `sh:name`, `sh:description`, `sh:order`, `sh:group`, `sh:defaultValue` | annotations | no verdict depends on them |
| JavaScript validators | no | the whole validation fails: `shapes.error` |
| An ill-formed constraint | as pyshacl reads it | often `shapes.error`, for example for two `sh:minCount`; but `sh:in 5` or `sh:nodeKind ex:Foo` fails every value, and `sh:flags` without `sh:pattern` is ignored. Validate the shapes graph with SHACL for SHACL to find these |

**This is a check on the SHACL namespace, not a spelling checker.** A property of a shape is known when SHACL 1.0 or its
Advanced Features define it, or when the shapes graph declares it as a parameter: the `sh:path` of a `sh:parameter` of a
`sh:ConstraintComponent`. A component that lives in another file has to be in the shapes graph given, because
`owl:imports` is not followed. An unknown property in the SHACL namespace withholds the verdict, so a term that a later
SHACL version adds does so until the profiler knows it. An unknown property in any other namespace is taken for an
annotation and is not reported: nothing tells it from a misspelled parameter of your own.

The value of `sh:parameter` describes a parameter of a component or function. It is not counted as a shape, and neither
are the anonymous shapes in it, unless it has a target or another shape refers to it.

A SHACL property in the wrong place is not reported either: `sh:select` directly on a shape, without `sh:sparql` around
it, means nothing in SHACL and is passed over.

## When two choices are the same

A custom component can leave more than one validator or value to choose from. The outcome does not depend on the choice, and is reported, only when:

- the validators of the selected role have exactly the same properties and values, `sh:message` aside. Two queries that are written differently are taken to differ, even if they would always agree: equivalence of queries is not decided here;
- the shape gives one RDF term to each parameter name. `1` and `1.0`, or `"a"` and `"a"@en`, are two terms.

Anything else is `sparql_choice`: no verdict, whatever pyshacl would have picked.
