- **Adapters for stores that hold no RDF can declare what their mapping did** (#12). `SnapshotDeclaration` has a new optional
  field `projection`: the kind of store, how many nodes got an IRI made from an internal id, how many values of
  relationship properties were left out, and how many lists became several triples. It is reported as
  `context.snapshot.projection`, which is `null` for SPARQL. The documentation says how such an adapter fills every field
  of the declaration.
- `ontolint_profile.adapters.declared_endpoint()` removes the user name, password, query string and fragment of an endpoint
  URL of any scheme, such as `bolt://`.
