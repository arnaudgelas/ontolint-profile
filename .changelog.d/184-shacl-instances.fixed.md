- **A shape or custom component typed through a subclass is recognized, however many `rdfs:subClassOf` steps lie
  between** (#184, #219). This covers implicit class targets (`rdfs:Class`, `owl:Class`), `sh:NodeShape`,
  `sh:PropertyShape` and `sh:ConstraintComponent`, read in the shapes graph. A component two steps down was ignored, so
  data passed that should fail; a class one step down read `not_observed` although it had violations. **Numbers move**
  for such shapes graphs: more targets, and violations that were missed.
