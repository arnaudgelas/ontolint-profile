- **A shape with only a custom `sh:target` is no longer listed in `shapes_without_targets`** (#178). It does have a
  target, which the profiler does not resolve. It is now in the new list `shapes.graph.shapes_with_unknown_targets`.
  `shape_coverage_rate` is unchanged, and is a lower bound when that list is not empty. The documentation now says that
  a node such a shape may select still counts as conforming if it passes the other shapes (#194).
