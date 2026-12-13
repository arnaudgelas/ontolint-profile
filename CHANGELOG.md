# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project follows
[Semantic Versioning](https://semver.org/). While the version is below 1.0.0, a minor release may change the
output schema; the schema version is recorded in every profile as `context.schema_version`.

## [0.1.1] - 2026-12-13

The first version published to PyPI. Version 0.1.0 was tagged on GitHub but never published, so install 0.1.1 or
later. The profiler itself is unchanged from 0.1.0; this release is about how it is built, verified and shipped.

### Added

- A tag-driven release pipeline: pushing `vX.Y.Z` verifies that the tag, the package version and this changelog agree,
  re-runs every check, builds the distributions once, publishes them to PyPI with trusted publishing (no stored
  token) behind a protected environment, and creates the GitHub release from the matching changelog section.
- A CI workflow running format, lint, pyright, mypy (including `--platform win32`) and the tests on Linux and macOS,
  plus a build and clean-install check of the distributions.
- `scripts/bump_version.py` to bump the version and draft the changelog section from conventional commits, and
  `scripts/release_check.py` as the release gate.

### Documentation

- `docs/releasing.md` describes the one-time PyPI and GitHub setup and the release procedure.

### Maintenance

- `twine` and `pyyaml` are now development dependencies, pinned by `uv.lock`.

## [0.1.0] - 2026-12-13

First release.

### Added

- **Snapshot profile** (`ontolint-profile population`): observation context with sha256 digests, graph shape with
  degree distributions, per-class and per-property inventories with cardinality tails, declared, observed, unused and
  undeclared terms, deprecated-term handling.
- **Semantic profiling**: domain and range conformance with separate compatible, incompatible, unknown,
  not-applicable and not-evaluable states; literal and datatype quality; class hierarchy, multi-typing and
  disjointness; opt-in RDFS subclass reasoning (`--reasoning rdfs`) with inferred counts kept apart from asserted ones.
- **Shapes and provenance**: SHACL profiling in which a shape with zero targets is `not_observed`, named-graph input
  with per-source profiles and comparison, validated pipeline manifests reconciled with observed triples.
- **Comparison** (`diff`, `regression`): comparability checks that refuse to compare unlike profiles unless
  `--force`, context-only attribution, term churn, change-point detection (exit code 3 when not comparable).
- **Live SPARQL adapter** (`--sparql`): paged fetch declaring pagination, consistency, inference, timeout, sampling
  and completeness; works with GraphDB and RDF4J repositories; a `SnapshotAdapter` protocol for other stores.
- `--version`, a typed package (`py.typed`), and a documented JSON output.

### Security

- The SPARQL adapter refuses every redirect, so credentials cannot be replayed to another host, and never writes
  credentials into the declaration, the report or error messages.

### Known limitations

- Identity and linkage metrics and operational graph metrics are not implemented.
- The whole graph is held in memory.
- Datatype ranges match the exact datatype; there is no XSD subtype derivation.
- Disjointness co-occurrence is a lower bound without reasoning.
- Entity churn, update and deletion rates and freshness are reported as `not_evaluable`.

[0.1.1]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.1.1
[0.1.0]: https://github.com/arnaudgelas/ontolint-profile/releases/tag/v0.1.0
