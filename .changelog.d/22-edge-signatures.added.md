- **Edge type signatures** (#22): `graph.edge_signatures` counts assertions per (source class, predicate, target
  class), so the pairing that `subject_types` and `object_types` lose is visible. A target may also be a literal (with
  its datatype), an untyped blank node or untyped. The list is capped by `--distribution-limit`;
  `distinct_signature_count`, `other` and `truncated` say what is left out. `diff` does not compare it.
