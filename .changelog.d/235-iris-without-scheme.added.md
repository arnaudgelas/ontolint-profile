- **IRIs without a scheme are counted** (#235). N-Triples and N-Quads allow only absolute IRIs, but rdflib accepts one such as
  `<path/to:thing>`, and nothing reported it. `graph.iris_without_scheme` has their number and up to 20 of them,
  `provenance.graph_names_without_scheme` lists graph names, and the text report has a line. The file is still read.
