- **No named graph is dropped from `provenance`** (#35): a TriX file whose graph names are spelled alike (an IRI and a
  blank node, or a graph called `default` next to the default graph) kept only one of them, not always the same one.
  **Some keys change** (mostly in TriX and for library callers, but also unusual N-Quads and TriG names such as
  `<_:x>` or, in N-Quads, `<<a:b>`): an IRI without `:` (a relative IRI), or one starting with `<` or `_:`, is now
  written `<iri>`, and a blank node label that contains `:`, starts with `<` or is `default` is written `_:label`, even
  when nothing collides. So update `--source-map default=...` that meant a graph *called* `default` to `<default>=...`;
  likewise `g=crm` for a graph named by the relative IRI `g` becomes `<g>=crm`. Left as it is, such a graph is
  reported as `unattributed`, with no message. Absolute IRIs and the default graph keep their keys.
