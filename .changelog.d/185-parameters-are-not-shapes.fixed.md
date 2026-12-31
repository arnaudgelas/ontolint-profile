- **The parameters that a constraint component or SHACL function declares are no longer counted as shapes** (#185).
  `sh:parameter` values and the anonymous shapes in them were in `shape_count`, `property_shape_count` and
  `shapes_without_targets`, and lowered `shape_coverage_rate`. **These numbers move** for shapes graphs with custom
  components. A value that has a target, or that another shape uses, stays a shape.
