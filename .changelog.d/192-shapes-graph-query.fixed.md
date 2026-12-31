- **A query that uses `$shapesGraph` no longer fails the whole SHACL validation** (#192). pyshacl does not support the
  variable, and one such query left every shape without a verdict. Now only the shapes that use it are `not_evaluable`,
  listed in `skipped_constraints` as `sparql_shapes_graph`, a new value; everything else is evaluated. A query
  with the variable after a comma or an operator was run without a value for it, and could pass by mistake; that is
  `not_evaluable` as well.
