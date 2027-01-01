- **Two profiles of the same input no longer differ in the labels of blank nodes** (#142). Samples showed the random id
  the parser had given a node, and the numbers of anonymous shapes with the same content (`-2`, `-3`) could swap. A
  blank node in a sample is now written as `_:` and a hash of its surroundings, and shapes are numbered by everything
  they are connected to. Ids of anonymous shapes keep their hash; counts and verdicts do not change.
  - Code that looked up the id of a blank node from a sample in a graph it parsed itself can no longer do so.
  - If a result has a `sh:message` in several languages, the one without a language is shown, else the first by tag.
    Before, any of them could be.
  - Still not fixed between runs: the key of a named graph whose name is a blank node, and the order of values in the
    messages that pyshacl writes itself (see "Known limitations" in `docs/population-metrics.md`).
