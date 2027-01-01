- **A validation no longer keeps its shapes graph in memory** (#201). With a custom component whose SPARQL validator has
  an IRI, pyshacl kept every shapes graph until the process ended. This matters to long-running programs that use the
  library.
