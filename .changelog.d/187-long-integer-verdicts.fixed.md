- **A valid integer of more than 4,300 digits is no longer called ill-typed** (#187), leading zeros included. Python
  refuses to convert it, and rdflib and pyshacl took that for an error in the data. **Numbers move** on data that holds
  such integers: `rdfs:range` violations, `invalid_lexical_form_count`, `ill_formed` in `declared_range_conformance` and
  SHACL results that were due to the length alone disappear.
