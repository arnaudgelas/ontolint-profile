- **A `--source-map` entry that names no graph of the data is reported** (#188). It was ignored, so a misspelled graph
  name left its graph `unattributed` without a word. The command now warns on stderr, with some of the graph names it
  found, and also when the input has no named graphs at all. The report lists such entries in the new key
  `provenance.unmatched_source_map_graphs`. The exit code stays 0, because one map may serve files that do not all have
  every graph.
