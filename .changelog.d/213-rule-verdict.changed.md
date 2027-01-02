- **A shape with `sh:rule` now gets a verdict, on the triples as given** (#213). A rule adds triples and checks none, but it
  made the shape and everything that refers to it `not_evaluable`. For the Brick examples, 85% of the nodes had no verdict.
  The rules are still not applied. `rule` is no longer in `skipped_constraints` and `unevaluated_by_construct`, and the
  shapes are listed in the new key `shapes.graph.shapes_with_unapplied_rules`. **Numbers move** for such shapes: more
  nodes have a verdict, and `violation_rate` usually falls. A CI gate that failed on unevaluated nodes can now pass.
  - A shapes graph that asks for its rules with `sh:entailment sh:Rules` is refused, as before.
