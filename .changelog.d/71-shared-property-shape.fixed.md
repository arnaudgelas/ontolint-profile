- **Breaking: SHACL results now count only for the shapes whose nodes caused them (#71).**
  - A node shape sharing a `sh:property` shape with another one was `observed_invalid` when only the other shape's nodes failed.
  - A target whose value failed a property shape nested under another property shape counted as conforming: `violating_node_count` was 0 and `violation_rate` 0.0 although a result existed. It now counts as violating, per shape and in `shapes.graph`.
  - A property shape nested under another property shape reported its grandparent's targets in `target_node_count`. It now counts its real focus nodes, the values of the parent's path. With no values it is `not_observed`, which lowers `shapes_with_targets` and `shape_coverage_rate`. `PYSHACL_USE_FULL_MIXIN` no longer changes how the ontology is mixed in.

  Migration: compare SHACL numbers only between profiles of schema 4. Expect lower `violation_result_count` on shapes that share property shapes, and a higher `violating_node_count` and `violation_rate` for shapes with nested paths.
