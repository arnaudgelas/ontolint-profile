- **What a SHACL report leaves without a verdict is broken down by cause** (#207):
  `shapes.graph.unevaluated_by_construct` counts the unevaluated nodes per construct that withholds the verdict, also
  through the shapes that depend on it. `docs/shacl-coverage-loss.md` measures the loss on public shapes. It is none for
  the SHACL Core shapes measured, and 85% of the nodes for the Brick examples, all through `sh:rule`; `violation_rate` rises with the loss,
  because failing nodes keep their verdict. The key is additive.
