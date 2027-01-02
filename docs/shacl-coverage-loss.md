# How much SHACL coverage is lost, and what that does to the rates

A node gets no verdict when a shape that targets it was not checked in full and nothing found shows that it fails
([SHACL support](shacl-support.md) lists the constructs). That is safer than calling it conforming, but it has a price,
measured here. **A rate over the remaining nodes is not a better estimate of the data's quality:** failing nodes keep
their verdict and passing ones lose it, so `violation_rate` rises with the loss, up to 100%.

## Read it in a report

- `target_node_count` holds only the nodes with a verdict, so the nodes found are `target_node_count` +
  `unevaluated_node_count`, and **the share without a verdict is `unevaluated_node_count` / (`target_node_count` +
  `unevaluated_node_count`)**. Nodes that only a custom `sh:target` selects are unknown and in neither.
- `unevaluated_by_construct`: for each construct, how many of the unevaluated nodes it withholds the verdict of. These
  are overlapping sets, not a partition: a node withheld by two constructs is counted under both. Do not add them up,
  and do not divide them by `target_node_count`. A shape with an ill-formed `sh:deactivated` is not run, so the
  constructs of the shapes it refers to are not among its causes.
- `shapes.graph.skipped_constraints`: which shapes use the construct. A shape that only depends on one of them is in
  `unevaluable_shapes`.
- The rate over all targets lies between `violating` / (`target` + `unevaluated`) and (`violating` + `unevaluated`) /
  (`target` + `unevaluated`). The first is what schema 3 reported for most of these cases.

## Real shapes

Measured with `scripts/measure_shacl_coverage.py`, pyshacl 0.40.2 and rdflib 7.6.0, on the files listed under
[Inputs](#inputs). "Targeted" is all nodes found, with and without a verdict.

| Shapes | Data | Targeted | No verdict | Construct | Reported rate | Rate over all targets |
| --- | --- | --- | --- | --- | --- | --- |
| [Brick](https://brickschema.org) 1.5.0 | eight example buildings of its repository | 272 | 0 | | 0.4% | 0.4% |
| Brick 1.5.0 | the same and Brick itself | 1,239 | 0 | | 9.8% | 9.8% |
| DCAT-AP 3.0.0 | catalogue page of data.gov.ie | 1,422 | 0 | | 7.2% | 7.2% |
| DCAT-AP 3.0.0 | catalogue page of open.canada.ca | 917 | 0 | | 100% | 100% |
| DCAT-AP 3.0.0 | catalogue page of data.nsw.gov.au | 501 | 0 | | 79.4% | 79.4% |
| SHACL for SHACL (W3C) | the QUDT shapes | 289 | 0 | | 2.4% | 2.4% |
| SHACL for SHACL (W3C) | the DCAT-AP shapes | 342 | 0 | | 0% | 0% |

The QUDT shapes themselves could not be used: pyshacl rejects one of their lists, which is reported as
`shapes.error`. The shapes above that use only SHACL Core and no recursion lose nothing. Brick has rules (`sh:rule`) on
1,310 of its 2,461 shapes. They are not applied, and withhold no verdict: a rule adds triples and checks none. With the
rules removed from the shapes graph, the results are the same.

Until version 0.4.3 these rows were 230 of 272 nodes without a verdict and a reported rate of 14.3%, and 1,108 of 1,239
and 96.2%. Rules withheld the verdict, and 8 of the 14 results on the buildings were wrong: one of them writes
`"AC"^^xsd:string` where the shapes list `"AC"`, which is the same value (#87).

On the 121 validation tests of the W3C SHACL test suite no node is without a verdict where validation succeeds, 111
agree and 7 fail where a
failure is expected. Three differ: `uniqueLang-002` (pyshacl reads `"1"^^xsd:boolean` as true, which gives a violation
the suite does not expect), and two whose validation fails, `prefixes-001` (a prefix declared by an ontology that is
reached through `owl:imports`) and `shapesGraph-001` (`$shapesGraph`). None reads as conforming by mistake.
"Agree" compares whether the data conforms, not each result.

## How a construct spreads

100 targeted nodes in ten classes, one shape per class, and 10 nodes that fail a core constraint. The true rate is 10%.
`--synthetic` prints these.

| Pattern | No verdict | Reported rate |
| --- | --- | --- |
| core only | 0% | 10.0% |
| one shape of ten with sh:js | 9% | 11.0% |
| ten shapes sharing one base with sh:js | 90% | 100.0% |
| one shape of ten using a recursive one | 9% | 11.0% |
| ten shapes using one recursive shape | 90% | 100.0% |
| ten shapes negating one base with sh:js | 90% | 100.0% |

All 10 certain failures stay in every pattern, and none is made up. What decides the loss is how many shapes share the
construct, not which construct it is.

The usual recursions are a shape whose property points to nodes of the same kind (`next`, `parent`, `part of`) through
`sh:node`, and two shapes that refer to each other. Where the values are typed, `sh:class` in place of `sh:node`
checks the same link without recursion, because each value is then checked as a target of its own.

## Cost

The causes are found by passing each construct along the references between shapes, at most once per construct and
reference, and by one set of nodes per construct. That grows with the number of references and with the number of
unevaluated nodes, and by neither squared: about 5% of the time of the `shapes` section for 500 to 2,000 shapes with 20
references each, and 3% for 20,000 to 80,000 unevaluated nodes under four constructs.

## Inputs

None of these files is stored here. The portals and the QUDT and W3C pages change; if a digest differs, so may the numbers.

| File | URL | Fetched | sha256 |
| --- | --- | --- | --- |
| `Brick.ttl` | <https://github.com/BrickSchema/Brick/releases/download/v1.5.0/Brick.ttl> | 2026-12-31 | `f665c93e5426a66257a8f34173ceb87a4674b9b15286e0390a5a61cfb905f8a9` |
| `dcat-ap-SHACL.ttl` | <https://raw.githubusercontent.com/SEMICeu/DCAT-AP/fff059bd9c14c1adff5abfd6f32ff437eaec3390/releases/3.0.0/shacl/dcat-ap-SHACL.ttl> | 2026-12-31 | `92f76609d78d257123e75bc6b7155df5cc0a63f14c29fbc12b0ac95c56af2059` |
| `shacl-shacl.ttl` | <https://www.w3.org/ns/shacl-shacl.ttl> | 2026-12-31 | `250d6274cadc8fa5359d5dbc28bc943f1de01adb7ffc3369681216b583122e4a` |
| `qudt.ttl` | <https://qudt.org/schema/shacl/qudt> | 2026-12-31 | `2677bd4d191653c2bd02950eb40325884ecf6c42523319ebc8e32c15ae204e67` |
| `ie.ttl` | <https://data.gov.ie/catalog.ttl> | 2026-12-30 | `cbf42001219979465287ba41b21671e4a69027a3ddd2f046cc69f44811c6bd2b` |
| `ca.ttl` | <https://open.canada.ca/data/catalog.ttl> | 2026-12-30 | `ca45ea6328b34e702974c10274c1eaee9a0edc0263b7482b43b0abfe04fe7273` |
| `nsw.ttl` | <https://data.nsw.gov.au/data/catalog.ttl> | 2026-12-30 | `4e0a444cd3b11de4fe513f6cd65c684d3a937761a52a4da4624318cacf5f8b3f` |

The buildings are the `.ttl` files below in `examples/` of
[Brick at `104c81a`](https://github.com/BrickSchema/Brick/tree/104c81a9aaefaf2d5e5eff7ca5b6c218da35afe7/examples), and
the W3C suite is `data-shapes-test-suite/tests` of
[data-shapes at `a8d8ab1`](https://github.com/w3c/data-shapes/tree/a8d8ab1d4b4f3a7b62bd6ae70cff1c146686675a).

| Building | sha256 |
| --- | --- |
| `air_quality_sensors/air_quality_sensor_example.ttl` | `d446a0875ce41a46deffca3fd96376cae12a18f049435c483fdef6bcc2388878` |
| `building_meter/building_meter.ttl` | `adbff7c0e9835743c2d328220489f82188d87576ae45b92fdb6914a9965803f4` |
| `chiller-system/chiller-plant.ttl` | `26b747184e822ff47db34ddc2bb6f5448f0d6bba88fed0be5f2ecca21fb42477` |
| `district-heating/district-heating.ttl` | `09cb3ceb8d1f969320e63bbd7f3227510b840b784c747e85f6545638e5638ad2` |
| `evse/evse.ttl` | `d186f6fb7326f0ae482c4dd07d706cce542454e9148fb6066894e493757cd5db` |
| `example1/example.ttl` | `8af90dd3c060277d2fb456c2481e58606e79a6aedcce3519bce6a963d61607bc` |
| `g36/g36-ahu-a9.ttl` | `38e94e1f77a5be5ff4d7dffefb71de9f8a3eb95900d527c573a9407681480fee` |
| `iaq_sensor_deployment/iaq_sensor_deployment.ttl` | `1887f5588c88099a26d411aca72cd5b49ff86559cd922448149804e1dd652009` |

```bash
python scripts/measure_shacl_coverage.py Brick.ttl buildings/*.ttl
python scripts/measure_shacl_coverage.py Brick.ttl Brick.ttl buildings/*.ttl
python scripts/measure_shacl_coverage.py dcat-ap-SHACL.ttl ie.ttl
python scripts/measure_shacl_coverage.py shacl-shacl.ttl qudt.ttl
python scripts/measure_shacl_coverage.py --synthetic
python scripts/measure_shacl_coverage.py --w3c data-shapes/data-shapes-test-suite/tests
```

The SPARQL in a shapes graph is executed on the data: read downloaded shapes first.

## Not measured

Private shapes, large data, and shapes graphs in which custom targets do most of the work: the nodes these select are
unknown and in no number above.
