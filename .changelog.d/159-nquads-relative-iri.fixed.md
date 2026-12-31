- **An IRI without a scheme in N-Quads no longer swallows what follows it** (#159). The line
  `<http://e.test/s> <http://e.test/p> <www.example.org> <http://e.test/g> .` gave the object
  `www.example.org> <http://e.test/g` and lost the graph. This is now an error with exit code 2 that names the file, the
  line and the IRI, as it already was in a line without a graph name. **A file that was accepted can be refused:**
  N-Quads and N-Triples allow absolute IRIs only, so correct the IRI or remove the line. TriG and Turtle still resolve
  it.
