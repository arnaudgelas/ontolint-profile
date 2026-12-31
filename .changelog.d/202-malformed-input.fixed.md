- **A file that cannot be parsed is a usage error that names the file** (#202). Malformed RDF/XML, and some malformed
  Turtle, TriG and JSON-LD, ended in a Python traceback and exit code 1, for `--ontology`, `--data` and `--shapes`. The
  command now prints one `error:` line with the file and the reason, and exits with 2. In the library such a failure is
  a `ValueError`; the parse errors that rdflib raises on purpose keep their type.
