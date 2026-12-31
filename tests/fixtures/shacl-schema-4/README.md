# SHACL reports before and after output schema 4

Each folder holds `data.ttl`, `shapes.ttl`, and the `shapes` section of the profile as written by release 0.3.0
(`schema-3.json`) and since output schema 4 (`schema-4.json`). Use them to test code that reads these reports; the
[migration guide](../../../docs/migrating-to-schema-4.md) explains the differences.

`schema-3.json` is what `profile_shapes` of release 0.3.0 wrote, and does not change. `SHA256SUMS` holds the digests of
these files and of the inputs. This writes the reports again with the wheel on
PyPI, checked against its digest, and compares them. Run it in bash or zsh from the root of the repository:

```bash
W="$(mktemp -d)"
uv venv "$W/v3"
uv pip install --python "$W/v3/bin/python" pyshacl==0.40.2 rdflib==7.6.0
echo "ontolint-profile==0.3.0 --hash=sha256:f8a389bd3989bda027df7c4e87876b3dd47f0bc8b8491e8e24ff163a59f45c3e" |
    uv pip install --python "$W/v3/bin/python" --no-deps --require-hashes -r -
"$W/v3/bin/python" tests/fixtures/shacl-schema-4/generate.py "$W/out"
for f in "$W"/out/*/schema-3.json; do diff "$f" "tests/fixtures/shacl-schema-4/${f#"$W/out/"}"; done
```

No difference was found on 2026-12-31. CI does not run this, because it needs PyPI.

`tests/test_schema_migration.py` compares `schema-4.json` with what the profiler reports now, new keys aside: a
difference is a change of the contract, which needs a changelog entry and, where a key changes its meaning, a new
schema version.
