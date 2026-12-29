# Real-data example: six releases of the STW Thesaurus for Economics

ZBW publishes every release of the [STW Thesaurus for Economics](https://zbw.eu/stw/) as a file (CC BY 4.0). Six of
them, 9.08 to 9.18, give a real series to run `diff` and `regression` on.

Measured with commit `5a98c97bf209266762685e380eb76dfd03e94b9c` (a local merge of the pending 0.4.0 branches, not a
commit of `main`), Python 3.13.7, rdflib 7.6.0.

That commit is not in the repository. It merges, on `main` at `56d5b5f`, the commits `a5b5048` (#115), `91d72f3` (#116),
`777df07` (#125), `c942c11` (#124), `346522d` (#130) and `822d81d` (#128).

## Inputs

Not stored here. Fetched 2026-12-29 from `https://zbw.eu/stw/version/<v>/download/stw.ttl.zip`; each archive holds
one `stw.ttl`.

| Release | sha256 of the archive | sha256 of `stw.ttl` |
|---|---|---|
| 9.08 | `c0e8956967a93c57807fb325199788e34f08c09092328ef349b75bf54411109e` | `cb0af1e808efef085159b7fe76f6d278290d13509e01532b45cd92f9c443a764` |
| 9.10 | `74cf74cbe78b584ed6da373985317e52203f57f2af5fef41ae3eb03695a238cd` | `b920b3c6cdaeda16b01f846d2af9b4b0dc989327a38f7282021e15792ab7baa5` |
| 9.12 | `29d7816cc03c514936f859d65b9d95c3d3eafefb8c5050758f78353c8a0e7dde` | `4da7255fb0b00c835b5d680d15b8d1df9811f9bb70c21d9e660abd18a5a3426f` |
| 9.14 | `bb8a97d950d2163763e3e0c97b0692d7fd29f0a20a5f91b9ec72c8fbdffa44c9` | `a90d86ab2d014194dc01946993d8d98fdf2b144b1388022df97accdfb1bc0e77` |
| 9.16 | `3547696315fe9cd02f26bf185869d8ce1d9d336661fb92f2b48b732a281d4879` | `46f224d9f5940455432395436a440d3ea81cf8ec697428f05ce44165bda7964d` |
| 9.18 | `12e89133dc69145f04d1f23c26da4c3d4cca32bde6f5ee0f3f60f9200394add0` | `c918c4e9d5de50ee6209caa2e9205cf5baaf7baa3eeb4eb6c3739d430b4ec95c` |

The ontology is SKOS (<http://www.w3.org/2004/02/skos/core>, sha256
`e79633b8d0564816cee8a99f5c9acf9a0e6fc7257c7209acd684ecad53a89dd6`) merged with ZBW's extensions
(<http://zbw.eu/namespaces/zbw-extensions/>, sha256
`893facd1e6c1fd99b43e78664b58b8aebd4f260211626610d8169492e3066e49`).

## Run

`merge.py` writes the merged ontology with the same bytes every time (380 lines, sha256
`650564898894af598c49cf99da6e9e3003aac4f132810b0f1e5e1eb6c606984a`):

```python
import sys
from rdflib import Graph
from rdflib.compare import to_canonical_graph
from rdflib.plugins.serializers.nt import _nt_row

merged = Graph()
for spec in sys.argv[2:]:
    path, fmt, base = spec.split("=", 2)
    merged.parse(path, format=fmt, publicID=base)
with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as handle:
    handle.write("".join(sorted(_nt_row(t) for t in to_canonical_graph(merged))))
```

```bash
python merge.py skos-zbwext.nt core.rdf=xml=http://www.w3.org/2004/02/skos/core \
    zbwext.rdf=xml=http://zbw.eu/namespaces/zbw-extensions/
for v in 9.08 9.10 9.12 9.14 9.16 9.18; do
    ontolint-profile population --ontology skos-zbwext.nt --data $v/stw.ttl --dataset-version $v > $v.json
done
ontolint-profile diff 9.08.json 9.18.json
ontolint-profile regression 9.08.json 9.10.json 9.12.json 9.14.json 9.16.json 9.18.json
```

Each profile took 4.0 to 4.5 s and at most 253 MB (Apple M4 Pro, 24 GB).

## The series

| Release | Triples | Subjects | Typed subjects | Typed rate | Undeclared classes | Undeclared predicates |
|---|---|---|---|---|---|---|
| 9.08 | 111,943 | 7,884 | 7,485 | 0.9494 | 12 | 46 |
| 9.10 | 112,713 | 7,940 | 7,519 | 0.9470 | 12 | 46 |
| 9.12 | 113,276 | 7,989 | 7,548 | 0.9448 | 12 | 46 |
| 9.14 | 114,982 | 8,142 | 7,631 | 0.9372 | 12 | 46 |
| 9.16 | 116,333 | 8,245 | 7,694 | 0.9332 | 11 | 46 |
| 9.18 | 118,576 | 8,437 | 7,800 | 0.9245 | 11 | 46 |

Triples, subjects and typed subjects were recounted with rdflib and agree. So do two changes `diff` reports:

- **A typo that was fixed.** Seven resources in 9.08 are typed `owl:ObjectPropterty`. The class is gone by 9.16, and
  `diff` lists it under `became_unused` and `resolved_undeclared_classes` for 9.14 to 9.16.
- **A feature that appeared.** `skos:hiddenLabel`, `zbwext:altLabelNarrower` and `zbwext:altLabelRelated` are
  `became_used` for 9.12 to 9.14.

**The falling typed rate is not lost types.** All untyped subjects but one are blank nodes: 398 of 399 in 9.08, 636 of
637 in 9.18. Almost all of them (396 and 634) are editorial notes, the objects of `zbwext:useInsteadNote`. The profile
gives the counts; finding the cause took this query:

```python
import sys
from rdflib import RDF, BNode, Graph, URIRef

note = URIRef("http://zbw.eu/namespaces/zbw-extensions/useInsteadNote")
for path in sys.argv[1:]:
    graph = Graph().parse(path, format="turtle")
    untyped = {s for s in graph.subjects() if not any(graph.objects(s, RDF.type))}
    print(path, len(untyped), sum(isinstance(s, BNode) for s in untyped), len(untyped & set(graph.objects(None, note))))
```

## What `regression` flags, and how to read it

| Series | Flagged release | z |
|---|---|---|
| `triples` | 9.16 | 3.38 |
| `typed_entity_rate` | 9.14, 9.16 | -3.02, -3.74 |
| `undeclared_classes` | 9.16, 9.18 | `null`, -3.99 |

`triples` grows steadily and is flagged once: the detector compares with the median of earlier releases, so a series
with a trend trips it. `undeclared_classes` is flagged at 9.18, where it did not change, because the window still
mostly holds the old value. Both behaviours are documented, and both mean a flag is a prompt to look, not a finding.

## What it does not show

- `diff` compares aggregate counts, not entity sets: churn, deletions and freshness are `not_evaluable`.
- The ontology has no domain on most SKOS properties, so domain conformance rests on 14 triples in each release.
