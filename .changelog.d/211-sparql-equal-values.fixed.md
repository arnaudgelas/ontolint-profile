- **`--sparql` keeps literals of equal value that are spelled differently, such as `7` and `07`** (#211). RDF4J merges
  them when the order of a page cannot tell them apart, and Fuseki sends them as bare Turtle numerals, which rdflib
  reads as one. Such a read was `partial`, whatever the page size. Pages are now also ordered by spelling, language and
  datatype, and N-Triples is asked for before Turtle. **Numbers move** for stores that hold such literals. If triples
  are still lost, the warning names this cause.
