- **Breaking: a shapes graph that asks for inferred triples with `sh:entailment` now fails validation** (#205). SHACL 1.0
  requires it of a processor that does not support the regime. The request was ignored, so results on the triples as
  given passed for results with inference. `shapes.error` names the regime, and what is read from the report is `null`.
  To validate the triples as given, remove `sh:entailment`; if you materialized the inferred triples yourself, that is
  correct as well.
