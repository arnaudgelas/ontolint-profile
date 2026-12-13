# ontolint-profile

Profile how real RDF data populates an ontology.

This project is intentionally separate from `ontolint`. `ontolint` checks ontology artifacts and lint rules; `ontolint-profile` describes observed population data. It does not produce a single “ontology quality score”.

## Status

Early prototype. The first capability profiles local RDF snapshots only. Live graph-database connectors, inference-specific semantics, historical comparisons, and policy gates are deliberately out of scope until the population model is validated on real datasets.

## Usage

```bash
ontolint-profile population --ontology ontology.ttl --data graph.ttl
ontolint-profile population --ontology ontology.ttl --data graph.ttl --format json
```

The report is descriptive. It currently includes:

- triple, subject, predicate, and object counts;
- observed class and predicate usage;
- declared classes and properties that are unused;
- observed classes and predicates not declared by the ontology.

Counts are not conformance judgments. Imports, inference, named-graph boundaries, source provenance, and sampling strategy are not yet modeled and must be treated as limitations.

## Development

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[test]'
.venv/bin/pytest
```

The repository uses a standard Python package layout. Keep the core dependency set small; database-specific adapters should be separate packages.

