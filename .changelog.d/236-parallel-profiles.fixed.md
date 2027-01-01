- **Profiles that run in several threads no longer change each other's results** (#236). While one thread validated SHACL
  shapes, a file that another thread parsed could lose its exact spellings: `"07"` and `"7"` became one literal, without
  a warning. Validations and parses in one process now take turns. **Numbers move** for programs that profile in threads
  with SHACL shapes; the command line was not affected. A validation also leaves
  `rdflib.NORMALIZE_LITERALS`, the way rdflib reads booleans and the warning filters as it found them.
