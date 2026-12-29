# Real-data example: the FOAF vocabulary and a FOAF card

This is the real-data example the metrics document asks for (acceptance criterion 7). It profiles a small, real,
hand-written RDF document against the vocabulary it uses, and records what the profile said, what was wrong with the
tool, and what the numbers do not mean. Synthetic tests show that the code does what its author intended; only
real data showed whether the defaults were sensible. It found two bugs, described at the end.

## Inputs

Neither file is stored in this repository, because they belong to their publishers. Fetch them yourself:

```bash
curl -sSL -o foaf.rdf http://xmlns.com/foaf/spec/index.rdf
curl -sSL -o card.rdf  https://www.w3.org/People/Berners-Lee/card.rdf
shasum -a 256 foaf.rdf card.rdf
```

| File | What it is | Fetched | sha256 |
|---|---|---|---|
| `foaf.rdf` | the FOAF vocabulary, RDFS and OWL, 631 triples | 2026-12-13 | `3d859b5d92a2c3d041545d014fa826f682ca06d056af8c7b31e32d930abf2bc5` |
| `card.rdf` | Tim Berners-Lee's public FOAF card, RDF/XML, 86 triples | 2026-12-13 | `cf2d9f06da7b663ae9347e8ea48abf3452e234cf0ecfe7f0c0c782798b7abc0b` |

If your digests differ, the publishers changed the documents and your numbers will differ too. The profile records
these digests in `context`, so two runs can be compared only when they match.

## Run

```bash
ontolint-profile population --ontology foaf.rdf --data card.rdf \
    --base-iri https://www.w3.org/People/Berners-Lee/card.rdf --identity --source-system w3.org
ontolint-profile population --ontology foaf.rdf --data card.rdf \
    --base-iri https://www.w3.org/People/Berners-Lee/card.rdf --identity --reasoning rdfs
```

`--base-iri` matters: the card uses relative references (`images/`, `./`) that mean something only relative to its
own URL. Without it the profile still runs and counts them (`graph.relative_iri_count`), and says so.

## What the profile says

| Metric | Value | Reading |
|---|---|---|
| Subjects, typed | 20, 5 (`typed_entity_rate` 0.25) | Most nodes in the card are described without a type. That is how people write FOAF; it is not a defect. |
| Declared classes observed | 2 of 15 by term (0.133), 0.5 by volume | The card exercises two classes (`Person` and `PersonalProfileDocument`) of a general-purpose vocabulary. Thirteen unused is expected. |
| Declared properties observed | 18 of 68 (0.265), 0.4 by volume | Same reading. By volume, 40% of the card's statements use a FOAF property. |
| Undeclared predicates, classes | 39, 3 | The card mixes FOAF with other vocabularies (`cert`, `contact`, `dc`, `rsa`). Not declared in FOAF means not known to FOAF, not wrong. |
| Domain, asserted mode | 23 applicable: 11 compatible, **10 incompatible**, 2 unknown | See below. |
| Range, asserted mode | 23 applicable: 6 compatible, **8 incompatible**, 9 unknown | See below. |
| Domain and range, `rdfs` mode | **0 incompatible**, 2 and 9 unknown | Every incompatible result disappears once subclass reasoning is applied. |
| Literals | 34, none invalid, one normalization collision, no language tags | Clean. A language coverage of 0.0 means no string carries a tag; it does not mean the tags are missing where they should be. |
| External links | 9 of 40 IRI-object triples (0.225) | About a fifth of the links leave the card's own site. |
| Dangling local references | 11 of 14 distinct local objects | Most local IRIs the card points at are not described in the card. Normal for a card that links to other pages. |
| Isolated nodes, `owl:sameAs` | 0 of 39 nodes, 0 | Nothing is disconnected; the card makes no identity claims. |

The line to read twice is domain and range. In asserted mode the profile reports a 43% domain violation rate and
a 35% range violation rate for a document nobody would call broken. The cause: the card's subject is typed
`foaf:Person`, and properties such as `foaf:mbox` and `foaf:account` declare domain `foaf:Agent`. `Person` is a
subclass of `Agent`, so there is no violation, but asserted mode does not apply the hierarchy. The profile now says
so itself: `semantic.reasoning_sensitivity` reports that 10 domain and 8 range results are resolved by subclass
reasoning, and the text report prints a line for each. Report an asserted-mode violation rate without that
context, and you will send someone to fix correct data.

## What it does not show

- It is one small document by one author. Rates here say nothing about the distribution of rates on other data.
- Nothing here validates the ontology. FOAF's 13 unused classes are not evidence about FOAF.
- The run has no named graphs, no shapes and no manifest, so `provenance`, `shapes` and `manifest` are `null`.
  The [catalogue example](dcat-catalogues.md) covers named graphs and shapes.
- Identity metrics need configuration to say much: no identifier or fingerprint properties were given, so duplicate
  detection is `not_evaluable`, on purpose.

## What the run found wrong with the tool

1. **A misleading default.** The 43% above. Asserted-only results were the only view offered, although the metrics
   document asks for "asserted-only versus inferred results". Fixed: both views are always reported.
2. **Results depended on where the tool was run.** Re-serializing the card and profiling the copies gave different
   profiles. The cause was not the serialization: rdflib resolves a relative Turtle IRI against the current
   directory as a `file://` URI when no base is given. So the same file profiled from two directories differed,
   and local paths, including a home directory and user name, leaked into namespaces and samples. Fixed: every
   input is parsed against an explicit base, a fixed placeholder on the reserved `.invalid` host when none is
   given, and the affected IRIs are counted.

## Stability on this data (criterion 8)

The card was re-serialized as Turtle and as N-Triples, resolving relative references against its real URL, and all
three were profiled in both reasoning modes. The profiles were identical in all four comparisons once the fields
that describe the input itself (identifier, digest, format) were set aside. Reproduce with the commands above.
