# SHACL reports before and after output schema 4

Each folder holds `data.ttl`, `shapes.ttl`, and the `shapes` section of the profile as written by release 0.3.0
(`schema-3.json`) and since output schema 4 (`schema-4.json`). Use them to test code that reads these reports; the
[migration guide](../../../docs/migrating-to-schema-4.md) explains the differences.

`schema-3.json` was made with `profile_shapes` of ontolint-profile 0.3.0 from PyPI, with pyshacl 0.40.2 and rdflib
7.6.0, and does not change. `tests/test_schema_migration.py` compares `schema-4.json` with what the profiler reports
now, new keys aside: a difference is a change of the contract, which needs a changelog entry and, where a key changes its meaning, a
new schema version.
