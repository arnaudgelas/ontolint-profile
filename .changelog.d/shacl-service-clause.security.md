- **A shapes file can no longer send data to another host through SPARQL `SERVICE`.** pyshacl refuses `SERVICE` by
  matching the query text, which an escaped spelling such as `SERVIC\u0045` passed; rdflib then posted data values to
  the endpoint the shapes file named. Some other spellings sent nothing but reported no violations. Every `SERVICE`
  clause is now refused where it would run, and the shapes section reports `shacl_validation_failed`.
