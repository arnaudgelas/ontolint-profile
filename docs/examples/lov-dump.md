# Real-data example: the Linked Open Vocabularies dump, 1.2 million quads

[Linked Open Vocabularies](https://lov.linkeddata.es/) publishes all its vocabularies as one N-Quads file, one named
graph per vocabulary. It is the largest input tried so far, it has named graphs as its publisher wrote them, and the
first run did not get past parsing.

Measured with commit `5a98c97bf209266762685e380eb76dfd03e94b9c` (a local merge of the pending 0.4.0 branches, not a
commit of `main`), Python 3.13.7, rdflib 7.6.0, on an Apple M4 Pro with 24 GB, macOS.

That commit is not in the repository. It merges, on `main` at `56d5b5f`, the commits `a5b5048` (#115), `91d72f3` (#116),
`777df07` (#125), `c942c11` (#124), `346522d` (#130) and `822d81d` (#128).

## Inputs

Not stored here. Fetched 2026-12-29. LOV rewrites the dump, so expect another digest.

| File | URL | Licence | sha256 |
|---|---|---|---|
| `lov.nq.gz` (20,158,121 bytes) | <https://lov.linkeddata.es/lov.nq.gz> | CC BY 4.0 | `4e23eadef63cada660df927ac1aa531d36905593d78dfcc1e6db9cb99a6595f0` |
| `owl.ttl` | <https://www.w3.org/2002/07/owl> (`Accept: text/turtle`) | W3C | `718fa1db7840d3315bfce94398543f91437ef6fe933054fd93f5471d19262fc5` |
| `rdfs.ttl` | <https://www.w3.org/2000/01/rdf-schema> (`Accept: text/turtle`) | W3C | `ecee3a011b7c13ea2a7e40b0a208bfe6be53d69fdd53ee035e09e9f9e5108ad6` |

## The dump does not load as published

```bash
gunzip -k lov.nq.gz          # 232,480,955 bytes, 1,221,417 lines
cat owl.ttl rdfs.ttl > owl-rdfs.ttl
ontolint-profile population --ontology owl-rdfs.ttl --data lov.nq
# error: Invalid line (Predicate must be uriref):
# '<> <http://xmlns.com/foaf/0.1/name> "Ilaria Baroni" <http://lov_server:3333/dataset/lov> .'
```

The dump holds IRIs that are empty or have no scheme, which N-Quads does not allow. rdflib rejects 78 lines, counted by parsing each line alone:

```python
import sys
from rdflib import Dataset

bad = 0
with open(sys.argv[1], "rb") as lines:
    for line in lines:
        try:
            Dataset().parse(data=line, format="nquads")
        except Exception:
            bad += 1
print(bad)
```

It *accepts* others and misreads them: in `<s> <p> <www.example.org> <graph> .` it takes
`www.example.org> <graph` as the object, and the triple leaves its graph. See
[what went wrong](#what-went-wrong). These two filters drop both kinds, 112 lines in all (94 by the subject, 18 by
the object; `grep -c '^<[^>:]*> ' lov.nq` gives the first):

```bash
grep -vE '^<[^>:]*> |^(<[^>]*>|_:[^ ]+) <[^>]*> <[^>:]*> <[^>]*> \.$' lov.nq > lov-clean.nq
# 1,221,305 lines, sha256 15be52225494d768faadd58f2cfacebe0eb4a99555c84968d238cc85e65fc631
ontolint-profile population --ontology owl-rdfs.ttl --data lov-clean.nq
```

## Time and memory

| Run | Wall time | Peak resident memory | JSON output |
|---|---|---|---|
| default | 206 s | 5.5 GB | 135 MB |
| `--no-terms` | 199 s | 5.4 GB | 128 MB |
| `--reasoning rdfs` | 204 s | 5.5 GB | 124 MB |
| `--identity` | 208 s | 5.2 GB | 135 MB |

Timed with `/usr/bin/time -l`, one run each, with other work on the machine. That is 4.5 to 4.6 kB of resident memory
per input triple: a 5 million triple dataset would not fit in 24 GB at this rate (an extrapolation, not a
measurement). 89% of the default output (measured as compact JSON) is `provenance.graphs`, one profile for each of the
898 graphs. `--no-terms` does not shrink it and no option leaves it out.

## What the profile says

| Metric | Value |
|---|---|
| Triples (union of the graphs), named graphs | 1,194,841, 898 |
| Subjects, typed | 242,278, 190,366 (0.786) |
| Literals, invalid lexical forms | 408,189, 57 |
| Domain: incompatible, asserted and `rdfs` | 155,892 and 3,445 of 539,299 applicable (97.8% resolved) |
| Range: incompatible, asserted and `rdfs` | 196,033 and 2,558 (98.7% resolved) |
| `owl:sameAs` (with `--identity`) | 2,094 |

No `--source-map` was given, so all 898 graphs are `unattributed`, and the union drops 26,463 copies of triples that
appear in more than one graph.

The domain and range rows repeat the lesson of the [FOAF example](foaf-card.md) at scale. The asserted-mode
violation rate (29% for domains) is almost entirely the missing hierarchy: an `owl:ObjectProperty` is an
`rdf:Property` only once `rdfs:subClassOf` is applied.

Triples, subjects, typed subjects and literal-object triples were recounted by splitting the lines into terms,
without rdflib, and agree. `owl:sameAs` was recounted with rdflib.

## What went wrong

1. **A schemeless object IRI is silently misread, and its graph is lost.** One line is enough:

   ```bash
   echo '<http://example.org/s> <http://example.org/p> <www.example.org> <http://example.org/g> .' > rel.nq
   echo '@prefix owl: <http://www.w3.org/2002/07/owl#> .' > empty.ttl
   ontolint-profile population --ontology empty.ttl --data rel.nq
   ```

   The run succeeds, with a warning from rdflib on stderr. The profile has `named_graph_scope` `named_graphs` with
   `named_graph_count` 0, the only graph in `provenance.graphs` is `default`, and `relative_iri_count` is 0.
2. **Some well-formed `rdf:HTML` literals are counted as invalid.** RDF 1.1 allows any string as `rdf:HTML`, but
   `"a & b (<) c"^^rdf:HTML` is reported in `invalid_lexical_form_samples`. rdflib judges it with a strict HTML
   parser. Some of the 57 invalid forms above are of this kind (in QUDT); others are real, such as
   `"2015-3-1"^^xsd:date`.
3. The error for a bad line gives no line number.

## What it does not show

- The ontology is OWL and RDFS only, so the 2,000-odd undeclared predicates are expected.
- The filtered file is not the published one. No number here describes the 112 dropped lines.
