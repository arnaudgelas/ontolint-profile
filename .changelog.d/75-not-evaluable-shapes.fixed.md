- **Breaking: what was not checked no longer reads as conforming in SHACL profiles (#75).**
  - A node now counts as conforming only if every shape targeting it through a declared target (not a custom `sh:target`) was checked in full. Nodes of shapes using `sh:js` or `sh:rule`, or depending on one, were counted as conforming. Unless a finding shows that they fail, they now leave `shapes.graph.target_node_count` and the node counts and rates, and are counted in the new `shapes.graph.unevaluated_node_count`.
  - `sh:sparql` constraints were always run, but their shapes were reported `not_evaluable`. They are now reported like any other shape, with status and rates. They are no longer in `skipped_constraints`.
  - `sh:expression`, `sh:qualifiedValueShape` on a node shape, `sh:sparql` in a shapes graph that declares SHACL functions, recursive shapes and the shapes they hand nodes to (#86), which pyshacl does not evaluate fully, are now `not_evaluable`; so is a shape that depends on an unrun shape.
  - Under `sh:not`, `sh:xone` or `sh:qualifiedMaxCount` over an unrun constraint, all results of that component are removed, because some could be artefacts; this also removes any that were real.
  - For a `not_evaluable` shape, the per-shape `*_node_count` keys are `null`, and so are `violation_result_count` and `severity_distribution` when it has no results. Deactivated shapes keep their zeros.

  Migration: handle `null` in these keys, and read `unevaluated_node_count` beside the rates: a rate over few nodes, or `null`, can mean that little was checked.
