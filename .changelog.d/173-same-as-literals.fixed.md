- **`identity.same_as.count` no longer counts links to a literal** (#173). `owl:sameAs` relates individuals, so
  `ex:a owl:sameAs "http://example.org/b"` declares no equivalence, and it lowered `reciprocal_rate` because it cannot be
  stated the other way round. Such triples are counted in the new key `identity.same_as.literal_object_count`.
  **Numbers move** for data that has them: `count` and `reciprocal_rate`.
