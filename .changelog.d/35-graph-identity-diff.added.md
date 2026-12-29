- **`diff` knows which named graph it compares** (#35): it warns when two per-graph profiles, or two live profiles,
  describe different named graphs, and reports the dataset as `unchanged` for the same graph of byte-identical
  input, read with the same format and base IRI. A per-graph profile now refers to that input's digest as `context.dataset.container_digest`. Profiles saved
  without the key are never reported `unchanged`; two that describe different named graphs now get the warning.
