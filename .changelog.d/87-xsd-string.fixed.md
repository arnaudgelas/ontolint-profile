- **`"x"` and `"x"^^xsd:string` are now one term everywhere** (#87), as in RDF 1.1. rdflib keeps them as two, so data that
  mixed the spellings had too many triples and distinct values, false conflicts of functional properties, missed
  duplicate identifiers, and SHACL violations of `sh:in`, `sh:hasValue` and `sh:maxCount` that were none. **Numbers
  move** for data, ontologies or shapes that write `^^xsd:string`; a file that only uses one spelling keeps its counts.
  - This also holds for graphs you pass in, which are not changed, and for SPARQL constraints that spell the datatype
    out.
  - The ids of anonymous shapes do not change.
