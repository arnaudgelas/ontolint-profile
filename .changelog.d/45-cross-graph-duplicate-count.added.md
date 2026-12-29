- **Triples repeated between graphs are counted** (#45): each source under `provenance.sources` and each
  `manifest.reconciliation` row now has `cross_graph_duplicate_triple_count`, the further copies of a triple that
  the union of the source's graphs removed. Reconciliation still compares distinct triples; a statement repeated
  inside one graph is not seen.
