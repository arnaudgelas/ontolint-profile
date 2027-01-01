- **A SHACL message can no longer quote an input profiled earlier in the same process.** In a program that profiles
  several inputs with SHACL shapes, `shapes.violations[].message` could describe a blank node with the values it had in
  an earlier input. This happened when both had a blank node with the same label, as JSON-LD files that name their blank
  nodes and TriX files can. Counts and verdicts were right, and the command line was not affected. If you serve several
  customers from one process, upgrade (GHSA-rvrg-3h9j-mr7x).
