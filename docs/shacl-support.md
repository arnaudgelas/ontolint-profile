# SHACL support

What the `shapes` section of a population profile evaluates, and what happens to a verdict where it does not. The
rule is that nothing unchecked reads as conforming: the shape is `not_evaluable`, its nodes are counted in
`shapes.graph.unevaluated_node_count` unless a finding shows that they fail, and
`shapes.graph.skipped_constraints` says why. The [metric catalog](metric-catalog.md#shacl-shapes) defines these keys.

## What is evaluated

| Construct | Evaluated | Otherwise |
| --- | --- | --- |
| SHACL Core constraints and property paths (SHACL 1.0, sections 2 to 4) | yes, except `sh:qualifiedValueShape` on a node shape and recursive shapes | `not_evaluable`, listed as `qualifiedValueShape` or `recursion` |
| `sh:targetClass`, `sh:targetNode`, `sh:targetSubjectsOf`, `sh:targetObjectsOf`, implicit class targets | yes | |
| `sh:sparql` constraints, custom components with `sh:ask` or `sh:select` validators | yes, under the conditions below | `not_evaluable`, listed as `sparql_function` or `sparql_choice`, and their results dropped |
| `sh:target` | no | the shape is `not_evaluable`, listed as `target`; the nodes are unknown |
| `sh:rule`, `sh:expression`, `sh:values`, `sh:js` | no | `not_evaluable`, listed under that name; results found on the asserted values stay |
| Any other property of a shape in the namespace `http://www.w3.org/ns/shacl#`: a misspelling such as `sh:minCout`, or a constraint of a later SHACL version such as `sh:memberShape` | no | `not_evaluable`, listed as `unknown_parameter` with the name in `parameter` |
| `sh:entailment` | no: the asserted triples are validated | listed as `entailment`; no verdict changes |
| `owl:imports`, `sh:shapesGraph`, `sh:suggestedShapesGraph` | no: only the given files are read | not listed |
| `sh:message`, `sh:severity`, `sh:name`, `sh:description`, `sh:order`, `sh:group`, `sh:defaultValue` | annotations | no verdict depends on them |
| JavaScript validators, `$shapesGraph` in a query, an ill-formed constraint | no | the whole validation fails: `shapes.error` |

A property outside the SHACL namespace that no component in the shapes graph declares as a parameter is an annotation and is not reported: nothing tells it from a misspelled one.

## When two choices are the same

A custom component can leave more than one validator or value to choose from. The outcome does not depend on the choice, and is reported, only when:

- the validators of the selected role have exactly the same properties and values, `sh:message` aside. Two queries that are written differently are taken to differ, even if they would always agree: equivalence of queries is not decided here;
- the shape gives one RDF term to each parameter name. `1` and `1.0`, or `"a"` and `"a"@en`, are two terms.

Anything else is `sparql_choice`: no verdict, whatever pyshacl would have picked.
