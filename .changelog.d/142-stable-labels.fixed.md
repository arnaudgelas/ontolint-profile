- **Two profiles of the same input no longer differ in the labels of blank nodes** (#142). Samples showed the random id
  the parser had given a node, and the numbers of anonymous shapes with the same content (`-2`, `-3`) could swap. A
  blank node in a sample is now written as `_:` and a hash of its surroundings, and shapes are numbered in a fixed order.
  Ids of anonymous shapes keep their hash; counts and verdicts do not change.
  - Code that looked up the id of a blank node from a sample in a graph it parsed itself can no longer do so.
  - Still different on each run: the key of a named graph whose name is a blank node, and the message of a SHACL result
    that quotes blank nodes linked in a cycle.
