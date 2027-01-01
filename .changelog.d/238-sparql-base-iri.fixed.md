- **`--sparql` no longer resolves an IRI without a scheme against the current folder** (#238). Such an IRI became
  `file:///<current folder>/…`, so the profile depended on where the command was run and contained the path of that
  folder. It is now resolved against `http://base.invalid/`, as in a file. For a store, `graph.relative_iri_count` is now
  a number and `context.dataset.base_iri` is that placeholder; both were `null`.
