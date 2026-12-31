- **An `xsd:boolean` with whitespace around it means what it says everywhere** (#89). `" true "` is a valid form, but
  rdflib reads it as false and calls it ill-typed. So a term with that value of `owl:deprecated` was reported as not
  deprecated, a shape with that value of `sh:deactivated` was still evaluated, and `sh:datatype xsd:boolean` was
  violated. The same now holds for `sh:closed`, `sh:uniqueLang` and the other flags of a shape. **Numbers move** for
  input with such literals. rdflib's warning about them no longer appears on stderr.
