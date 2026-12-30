- **`--sparql` says what it did with named graphs (#160).** When named graphs hold triples that the default graph
  does not (Fuseki by default), `completeness` is now `partial` instead of `complete`, also when the default graph was
  left out on purpose; use `--sparql-graph` to read one graph. When the default graph holds them all (RDF4J,
  GraphDB), a warning says that graph names are not kept. `--format text` now prints the fetch warnings.
