- **An `rdf:HTML` literal is never an invalid lexical form** (#162): RDF 1.1 allows any string. rdflib called those
  invalid that a strict HTML parser rejects, such as `a & b (<) c`. **Numbers move** for data with HTML:
  `invalid_lexical_form_count`, `ill_formed` in `declared_range_conformance`, `rdfs:range` violations, and results of
  `sh:datatype rdf:HTML`.
