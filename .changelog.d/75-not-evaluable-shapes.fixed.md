- **Breaking: what was not checked no longer reads as conforming in SHACL profiles (#75).**
  - Nodes targeted only by shapes that are not checked in full (`sh:js`, `sh:rule`, a shape that depends on one) were counted as conforming. They now leave `shapes.graph.target_node_count` and the node counts and rates, and are counted in the new `shapes.graph.unevaluated_node_count`.
  - `sh:sparql` constraints were always run, but their shapes were reported `not_evaluable`. They are now reported like any other shape, with status and rates. They are no longer in `skipped_constraints`.
  - `sh:expression` and recursive shapes, which pyshacl does not evaluate fully, are now `not_evaluable`; so is a shape that depends on an unrun shape, and `sh:not` over one no longer produces a failure.
  - For a `not_evaluable` shape, the per-shape `*_node_count` keys are `null`, and so are `violation_result_count` and `severity_distribution` when it has no results. Deactivated shapes keep their zeros.

  Migration: handle `null` in these keys, and read `unevaluated_node_count` beside the rates: a rate over few nodes, or `null`, can mean that little was checked.
