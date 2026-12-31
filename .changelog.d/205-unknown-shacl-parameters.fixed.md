- **A misspelled or unsupported SHACL parameter no longer reads as conforming (#205).** pyshacl silently passes over a
  property in the SHACL namespace that it does not know, such as `sh:minCout` or `sh:memberShape` of SHACL 1.2, and
  every node of the shape counted as conforming. Such a shape is now `not_evaluable`, like one with `sh:js`, and so is
  one with `sh:values`. **Numbers move for these shapes graphs:** their nodes go from `conforming_node_count` to
  `unevaluated_node_count`, unless a finding shows that they fail. `shapes.graph.skipped_constraints` lists the shape as
  `unknown_parameter` with the name in the new key `parameter`, or as `values`. It also lists `sh:entailment`, which is
  not applied. `docs/shacl-support.md` says which constructs are evaluated, and when two validators or values count
  as the same.
