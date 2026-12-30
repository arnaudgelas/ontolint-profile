- **Breaking: a JSON-LD document can no longer load its `@context` from elsewhere.** Parsing an ontology, data or
  shapes file fetched any URL the document named, `http:` or `file:`, so a file from someone else could make the
  profiler contact a host or read a local file. Such a reference now ends the run with an error. To migrate, write the
  context inside the document, for example by expanding it with a JSON-LD processor before profiling.
