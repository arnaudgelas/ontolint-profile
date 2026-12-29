- **No named graph is dropped from `provenance`** (#35): a TriX file whose graph names are spelled alike (an IRI and a
  blank node, or a graph called `default` next to the default graph) kept only one of them, not always the same one.
  **Some keys change** (TriX and library callers only): an IRI without `:` (a relative IRI), or one starting with `<` or `_:`, is now
  written `<iri>`, and a blank node label that contains `:`, starts with `<` or is `default` is written `_:label`, even
  when nothing collides. So update `--source-map default=...` that meant a graph *called* `default` to `<default>=...`;
  left as it is, that graph is reported as `unattributed`. Absolute IRIs and the default graph keep their keys.
