# Real-data example: a live SPARQL endpoint (RDF4J and Fuseki)

The same published files were profiled twice, from the file and through `--sparql` from a local store holding it. The
two should agree. They agree exactly only in a narrow case, and in one common case the live profile covers 5% of the
data while calling itself complete.

**Before trusting a live profile**, check it against the store. The first query counts the triples the adapter should
fetch, to compare with `graph.triples`. The second counts the triples of named graphs that are missing from the default
graph, which the profile will never see; anything but 0 needs `--sparql-graph`, one graph at a time.

```sparql
SELECT (COUNT(*) AS ?n) WHERE { SELECT DISTINCT ?s ?p ?o WHERE { ?s ?p ?o } }
SELECT (COUNT(*) AS ?n) WHERE { SELECT DISTINCT ?s ?p ?o WHERE { GRAPH ?g { ?s ?p ?o } FILTER NOT EXISTS { ?s ?p ?o } } }
```

A page size larger than the number of statements in the store (a triple in two graphs is two statements) also avoids
the truncation and the split blank nodes described below, if the store returns that much at once.

Measured on `main` at
[`19af8ab`](https://github.com/arnaudgelas/ontolint-profile/commit/19af8ab317caedeb2a81801f9d1b3345938128ee), which is
not a release: 0.3.0 does not give the same output. Python 3.13.7, rdflib 7.6.0.

The truncation ([#158](https://github.com/arnaudgelas/ontolint-profile/issues/158)) and the silent `complete` of
[#160](https://github.com/arnaudgelas/ontolint-profile/issues/160) and
[#161](https://github.com/arnaudgelas/ontolint-profile/issues/161) have been fixed since. Pages now count distinct
triples, and a read that left out named graphs or split blank nodes is no longer `complete`. The numbers and the
behavior below are those of the commit measured, not of the current code.

The defects shown here were open when this was written:
[#158](https://github.com/arnaudgelas/ontolint-profile/issues/158) (truncation),
[#160](https://github.com/arnaudgelas/ontolint-profile/issues/160) (named graphs),
[#161](https://github.com/arnaudgelas/ontolint-profile/issues/161) (blank nodes) and
[#163](https://github.com/arnaudgelas/ontolint-profile/issues/163) (line breaks). Check them before relying on this
page.

## Setup

Both stores ran in Docker on the same machine, bound to 127.0.0.1. No public endpoint was queried.

| Store | Image |
|---|---|
| RDF4J 6.1.0, native store, no inference | `eclipse/rdf4j-workbench@sha256:8cf9f02209ef24a94af9f8360045d0c66076cb9736e1277debc41311e0baa9a1` |
| Jena Fuseki 6.4.0, TDB2 | `secoresearch/fuseki@sha256:1b3c2cc9366399f10442f6d72bc278cc695cae0acbb870d7503f81c26ad54a01` |

```bash
docker run -d --name rdf4j -p 127.0.0.1:18080:8080 eclipse/rdf4j-workbench@sha256:8cf9f02209ef24a94af9f8360045d0c66076cb9736e1277debc41311e0baa9a1
R=http://127.0.0.1:18080/rdf4j-server/repositories   # wait until the server answers
mkrepo() { curl -sS -X PUT -H 'Content-Type: text/turtle' --data-binary @- $R/$1 <<TTL
@prefix config: <tag:rdf4j.org,2023:config/> .
[] a config:Repository ; config:rep.id "$1" ;
   config:rep.impl [ config:rep.type "openrdf:SailRepository" ;
     config:sail.impl [ config:sail.type "openrdf:NativeStore" ; config:native.tripleIndexes "spoc,posc,cosp" ] ] .
TTL
}
mkrepo stw; mkrepo cat; mkrepo ver
curl -X POST -H 'Content-Type: text/turtle' --data-binary @9.18/stw.ttl $R/stw/statements
curl -X POST -H 'Content-Type: application/n-quads' --data-binary @catalogs.nq $R/cat/statements
for v in 9.16 9.18; do
    curl -X POST -H 'Content-Type: text/turtle' --data-binary @$v/stw.ttl \
        "$R/ver/statements?context=%3Chttp%3A%2F%2Fexample.org%2Fg%2F$v%3E"
done

docker run -d --name fuseki -p 127.0.0.1:13030:3030 -e ADMIN_PASSWORD=local-only \
    secoresearch/fuseki@sha256:1b3c2cc9366399f10442f6d72bc278cc695cae0acbb870d7503f81c26ad54a01
F=http://127.0.0.1:13030
for d in stw cat ver; do curl -u admin:local-only --data "dbName=$d&dbType=tdb2" "$F/\$/datasets"; done
curl -u admin:local-only -X POST -H 'Content-Type: text/turtle' --data-binary @9.18/stw.ttl "$F/stw/data?default"
curl -u admin:local-only -X POST -H 'Content-Type: application/n-quads' --data-binary @catalogs.nq $F/cat/data
for v in 9.16 9.18; do
    curl -u admin:local-only -X POST -H 'Content-Type: text/turtle' --data-binary @$v/stw.ttl \
        "$F/ver/data?graph=http://example.org/g/$v"
done

ontolint-profile population --ontology skos-zbwext.nt --sparql $R/stw --sparql-page-size 10000 \
    --sparql-inference none > live.json
```

The inputs and digests are those of the [STW series](stw-series.md) (9.16, 9.18) and the
[catalogues](dcat-catalogues.md). Profiles were compared as JSON, leaving out `context`, with this script:

```python
import json
import sys


def walk(a, b, path):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            walk(a.get(key, "<absent>"), b.get(key, "<absent>"), f"{path}.{key}")
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for index, (x, y) in enumerate(zip(a, b)):
            walk(x, y, f"{path}[{index}]")
    elif a != b:
        print(path, str(a)[:90], "|", str(b)[:90])


first, second = (json.load(open(name, encoding="utf-8")) for name in sys.argv[1:3])
del first["context"], second["context"]
walk(first, second, "")
```

## One graph of distinct triples: STW 9.18

The store holds 118,576 triples, as the file does.

| `--sparql-page-size` | Pages | Time | Largest component | Untyped entities | Paths that differ from the file profile |
|---|---|---|---|---|---|
| (file) | | 4.0 s | 8,389 | 658 | |
| 1,000 | 119 | 15.4 s | 9,023 | 1,293 | 14 |
| 10,000 (default) | 12 | 5.9 s | 8,974 | 1,243 | 11 |
| 50,000 | 3 | 5.6 s | 8,805 | 1,074 | 11 |
| 200,000 | 1 | 5.5 s | 8,389 | 658 | 1 |

The one remaining difference is `relative_iri_count`, `null` for a live store by design. All the others come from
paging: **a blank node on two pages becomes two nodes.** The default order puts blank-node subjects first and the IRIs
that point at them later, so most editorial notes are cut off from their concepts. The profile does warn (`blank-node
structure may be split or duplicated`), and still says `completeness` `complete`. Fuseki behaves the same (largest
component 8,974 at the default, identical at one page).

For the catalogues in RDF4J the effect is larger. With 1,000 per page (31 pages), connected components go from 7 to
699 and incompatible ranges from 503 to 229, because the split `vcard:Organization` nodes turn into "unknown".

## The same triple in two graphs: the profile is cut short

A store that holds two releases of a thesaurus, one graph each, has 234,909 statements and 120,575 distinct triples.
RDF4J's default graph is the union of all graphs.

| `--sparql-page-size` | Triples profiled | `completeness` |
|---|---|---|
| 1,000 | 2,689 | `complete` |
| 10,000 (default) | 6,226 | `complete` |
| 50,000 | 26,421 | `complete` |
| 100,000 | 51,670 | `complete` |
| 500,000 | 120,575 | `complete` |

`LIMIT` counts query solutions, one per graph holding a triple, but a `CONSTRUCT` result is a set. A page therefore
comes back smaller than the page size, and the adapter takes that for the end of the data. No warning mentions it.
The smallest case: ten triples, each in two graphs, profiled with `--sparql-page-size 4`, give `graph.triples` 2 and
`completeness` `complete`.

```bash
for i in $(seq 10 19); do for g in a b; do
    echo "<http://example.org/s$i> <http://example.org/p> \"v$i\" <http://example.org/g/$g> ."
done; done > dup.nq
mkrepo dup
curl -X POST -H 'Content-Type: application/n-quads' --data-binary @dup.nq $R/dup/statements
echo '@prefix owl: <http://www.w3.org/2002/07/owl#> .' > empty.ttl
ontolint-profile population --ontology empty.ttl --sparql $R/dup --sparql-page-size 4
```

`--sparql-graph` for one release fetches its 118,576 triples in full.

## Named graphs

- **RDF4J** (union default graph): the catalogues' four graphs arrive as one. `named_graph_scope` says
  `single_graph`, and `provenance` is `null`.
- **Fuseki** (default graph separate): data loaded into named graphs is not seen. The catalogues and the two releases
  each give **0 triples, `completeness` `complete`, no warning**.
- `--sparql-graph` works on both. With one page, each of the four catalogue graphs gives the same numbers as a file
  holding that graph, apart from blank node labels in the violation samples, `relative_iri_count`, and the next
  point.

## Line breaks in literals, through RDF4J

Some literals of the catalogues hold a carriage return. RDF4J writes them raw inside `"""` strings in its Turtle
response, and rdflib, parsing bytes, turns CRLF into LF. Literal lengths and normalization samples then differ from
the file's. The same happens to a local Turtle file:

```bash
printf '<http://a/s> <http://a/p> """x\r\ny""" .\n' > cr.ttl   # literal_length max 3
printf '<http://a/s> <http://a/p> "x\\r\\ny" .\n' > cr.nt       # literal_length max 4
```

## What it does not show

- Nothing was written to a store during a fetch, so the consistency caveat of paging was not exercised.
- GraphDB was not tested (it needs a licence). Stores with inference switched on were not tested.
