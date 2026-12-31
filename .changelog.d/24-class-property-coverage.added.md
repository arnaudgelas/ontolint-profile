- **Class by property coverage and predicates per entity** (#24):
  - `graph.predicates_per_entity` summarizes how many distinct predicates each subject uses, overall and per class.
  - `graph.class_property_coverage` says, for the largest classes and their most common properties, how many
    instances have each property, and whether an `rdfs:domain` or a `--shapes` shape declares it. A listed pair with no
    entry is 0 instances and not known to be declared. `zero_value_rate` is unchanged.
  - Both are capped by `--distribution-limit`; the coverage matrix also never lists more than 100 classes or 100
    properties, and says the limit it applied in `axis_limit`. Only the main profile has the matrix, not the
    profiles of named graphs in `provenance.graphs`. `diff` does not compare them.
  - Library callers: `profile_population` accepts a parsed `shapes` graph.
