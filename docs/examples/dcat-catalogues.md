# Real-data example: four open-data catalogues, named graphs and DCAT-AP shapes

Four national portals publish their DCAT catalogue as Turtle. This example puts each one in its own named graph,
attributes each graph to its portal with `--source-map`, and checks them against the SHACL shapes of DCAT-AP 3.0.0,
which were written by SEMIC and not by us.

The named graphs are ours: each portal publishes one plain Turtle document. A harvester would do the same, but
nothing here tests named graphs as a publisher wrote them (the [LOV dump](lov-dump.md) does).

Measured on `main` at
[`19af8ab`](https://github.com/arnaudgelas/ontolint-profile/commit/19af8ab317caedeb2a81801f9d1b3345938128ee), which is
not a release: 0.3.0 does not give the same output. Python 3.13.7, rdflib 7.6.0, pyshacl 0.40.2.

## Inputs

None of these files is stored here. All were fetched on 2026-12-29. The portals regenerate their catalogues, and
each URL returns only the first page of 100 datasets, so expect other digests and other numbers. The Swiss portal
also refused a later request (HTTP 403); check that what you fetched is Turtle.

| Name | URL | Licence | sha256 |
|---|---|---|---|
| `ch.ttl` | <https://ckan.opendata.swiss/catalog.ttl> | terms declared per dataset (`terms_by` and others) | `edbd0f7247248d20915399629122f38d9ff5bd2e95779b7caba054deb0d2cb04` |
| `ie.ttl` | <https://data.gov.ie/catalog.ttl> | CC BY 4.0, declared per distribution | `f4f63bdb3c6cb0e66e6ccc10be76e66fcdfd0fa89595526530f96144af870712` |
| `ca.ttl` | <https://open.canada.ca/data/catalog.ttl> | none declared in the file | `95b4db9a3f2040450f6fb1f741f605323a14027fe1a99e37cf883f38efc25bbd` |
| `nsw.ttl` | <https://data.nsw.gov.au/data/catalog.ttl> | none declared for the catalogue itself | `4e0a444cd3b11de4fe513f6cd65c684d3a937761a52a4da4624318cacf5f8b3f` |
| `dcat3.ttl` | <https://www.w3.org/ns/dcat3.ttl> | CC BY 4.0 | `d1624d3bbf364f6fc1d43b9a188bbb9e67639b1a7d46a5cb7ea3f5d47d02b62f` |
| `shapes.ttl` | <https://raw.githubusercontent.com/SEMICeu/DCAT-AP/master/releases/3.0.0/shacl/dcat-ap-SHACL.ttl> | CC BY 4.0 | `92f76609d78d257123e75bc6b7155df5cc0a63f14c29fbc12b0ac95c56af2059` |

The SPARQL inside a shapes graph is executed, so read downloaded shapes first. These hold only `sh:targetClass`,
`sh:property`, `sh:path`, `sh:class`, `sh:datatype`, `sh:nodeKind`, `sh:minCount`, `sh:maxCount`, `sh:closed` and
annotations: no `sh:sparql`, `sh:js`, `SERVICE` or `owl:imports`.

## Run

`combine.py` puts each file in a graph and writes the same bytes every time (`catalogs.nq`, 30,508 lines, sha256
`19659cfbdab83849744b5d764fee5527b61574db50e7cbc90fdcca18b08e4355`):

```python
import sys
from rdflib import BNode, Graph, URIRef
from rdflib.compare import to_canonical_graph
from rdflib.plugins.serializers.nquads import _nq_row

out, specs = sys.argv[1], sys.argv[2:]
lines = []
for number, spec in enumerate(specs):
    graph_iri, path, base = spec.split("=", 2)
    graph = Graph().parse(path, format="turtle", publicID=base)

    def relabel(term, number=number):
        return BNode(f"g{number}{term}") if isinstance(term, BNode) else term

    for triple in to_canonical_graph(graph):
        lines.append(_nq_row(tuple(relabel(t) for t in triple), URIRef(graph_iri)))
with open(out, "w", encoding="utf-8", newline="\n") as handle:
    handle.write("".join(sorted(lines)))
```

```bash
python combine.py catalogs.nq \
    https://example.org/g/ch=ch.ttl=https://ckan.opendata.swiss/catalog.ttl \
    https://example.org/g/ie=ie.ttl=https://data.gov.ie/catalog.ttl \
    https://example.org/g/ca=ca.ttl=https://open.canada.ca/data/catalog.ttl \
    https://example.org/g/nsw=nsw.ttl=https://data.nsw.gov.au/data/catalog.ttl
ontolint-profile population --ontology dcat3.ttl --data catalogs.nq --shapes shapes.ttl \
    --source-map https://example.org/g/ch=opendata.swiss --source-map https://example.org/g/ie=data.gov.ie \
    --source-map https://example.org/g/ca=open.canada.ca --source-map https://example.org/g/nsw=data.nsw.gov.au
```

The run took about 10 s with a peak of 330 MB (Apple M4 Pro, 24 GB, macOS).

## Per source

| Source | Triples | Subjects | Typed rate | Predicates | Undeclared predicates | Range violations |
|---|---|---|---|---|---|---|
| data.gov.ie | 8,412 | 1,592 | 1.0 | 34 | 24 | 100 of 2,159 |
| data.nsw.gov.au | 4,259 | 505 | 1.0 | 30 | 22 | 230 of 1,656 |
| open.canada.ca | 10,591 | 1,095 | 1.0 | 27 | 20 | 73 of 2,877 |
| opendata.swiss | 7,246 | 668 | 0.994 | 38 | 27 | 100 of 2,187 |

"Undeclared" means not declared in `dcat3.ttl`, which leaves most of Dublin Core, FOAF and vCard to its imports.
The profile does not follow imports, and says so: domain and range results for properties with no constraint of their
own are `not_evaluable_unresolved_imports`. `datatype_disagreement_by_source` lists six properties, for example
`dcat:byteSize` as `xsd:nonNegativeInteger` in New South Wales and `xsd:decimal` in Canada.

Triples, subjects and typed subjects per source were recounted with rdflib and agree, and the four graphs share no
triple (`cross_graph_duplicate_triple_count` 0).

## Shapes

| Metric | Value |
|---|---|
| Shapes (node and property) | 342 (42 and 300) |
| Shapes with targets | 226 (coverage 0.661) |
| Target nodes, violating nodes | 3,557, 1,963 (violation rate 0.552) |
| Violation results | 9,554 |

| `resultPath` and constraint | Results |
|---|---|
| `dct:language` `sh:class` | 1,658 |
| `dct:format` `sh:class` | 1,441 |
| `dcat:accessURL` `sh:class` | 1,439 |
| `dct:format` `sh:nodeKind` | 1,081 |
| `dct:language` `sh:nodeKind` | 1,008 |
| `dcat:mediaType` `sh:class` | 567 |

The first table comes from the profile. The second, and a check of the first that does not use the profiler, come
from this script (`python recount.py catalogs.nq shapes.ttl dcat3.ttl`). It reproduces 3,557 target nodes, 9,554
results and 1,963 focus nodes:

```python
import sys
from collections import Counter
from pyshacl import validate
from rdflib import RDF, RDFS, Dataset, Graph
from rdflib.namespace import SH

dataset = Dataset()
dataset.parse(sys.argv[1], format="nquads")
union = Graph()
for quad in dataset.quads():
    union.add(quad[:3])
shapes, ontology = Graph().parse(sys.argv[2]), Graph().parse(sys.argv[3])
both = union + ontology
targets = set()
for cls in set(shapes.objects(None, SH.targetClass)):
    for sub in set(both.transitive_subjects(RDFS.subClassOf, cls)):
        targets.update(union.subjects(RDF.type, sub))
for label, extra in (("without ontology", {}), ("with ontology", {"ont_graph": ontology})):
    report = validate(union, shacl_graph=shapes, inference="none", **extra)[1]
    results = list(report.objects(None, SH.result))
    print(label, len(results), len({report.value(r, SH.focusNode) for r in results}))
    found = Counter((report.value(r, SH.resultPath), report.value(r, SH.sourceConstraintComponent)) for r in results)
    print(found.most_common(6))
print("target nodes", len(targets))
```

**The ontology you pass changes the SHACL result.** Without it, pyshacl reports 9,546 results: `dcat:Catalog` is a
subclass of `dcat:Dataset` in DCAT, so with the ontology each catalogue is also checked as a dataset.

Most `sh:class` failures are links to resources that the catalogue page does not describe. That is what the shapes
ask of a complete DCAT-AP document; it does not show that a portal's data is wrong.

## Adding the vCard vocabulary

In asserted mode, all 276 `dcat:contactPoint` values violate their range `vcard:Kind`. They are typed
`vcard:Organization`, and the axiom that makes this a subclass of `vcard:Kind` is in the vCard vocabulary, which
`dcat3.ttl` does not import. Merging <https://www.w3.org/2006/vcard/ns> (fetched 2026-12-29, sha256
`2442baf3d07d660910a0e24dd96b1efe1ec22cb26d12cdfd415195da91b43a0c`) into the ontology changes:

| | DCAT only | DCAT and vCard |
|---|---|---|
| Range incompatible, asserted | 503 | 503 |
| Range incompatible, `rdfs` | 503 | 227 (276 resolved) |
| SHACL target nodes | 3,557 | 3,833 |
| SHACL violation results | 9,554 | 9,278 |

So an "incompatible" result can mean only that the ontology provided does not know the object's class. Read
`context.unresolved_imports` before acting on one, and note that unresolved imports do not turn such results into "not
evaluable" when the property's own range is declared
([#174](https://github.com/arnaudgelas/ontolint-profile/issues/174)).

The merge used here, `Graph().parse()` of both files followed by `serialize`, gives random blank node labels, so the
merged ontology's digest differs between runs; the counts do not.

## What it does not show

- One page of 100 datasets per portal. Nothing here describes a whole portal.
- No pipeline manifest: none of the portals publishes one, and inventing telemetry would prove nothing, so
  `--manifest` is still untested on real data ([#175](https://github.com/arnaudgelas/ontolint-profile/issues/175)).
