- **Profiling in several threads no longer leaves the `rdflib` or `pyshacl` logger silenced.** When two profiles
  overlapped in one process, the logger could stay at the silenced level afterwards, hiding the host's own messages.
