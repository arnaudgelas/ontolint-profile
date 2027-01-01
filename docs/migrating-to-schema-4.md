# Migrating SHACL dashboards to output schema 4

Release 0.4.0 writes `context.schema_version` `"4"`; 0.3.0 wrote `"3"`. The JSON of the `shapes` section is still valid
for a reader of the old one, but the numbers mean something else. Read `context.schema_version` first, and do not put
values of both schemas on one line of a chart. `diff` and `regression` refuse to compare the two. This page covers
the `shapes` section; the [changelog](../CHANGELOG.md) lists every other change of 0.4.0.

## The contract

1. **Unevaluated is not conforming.** A targeted node has one of three states: conforming, violating, or without a
   verdict because a shape that targets it was not checked in full and nothing found shows that it fails.
2. **The rates have one denominator.** In `shapes.graph`, `violation_rate` is `violating_node_count` /
   `target_node_count`, and `target_node_count` holds only the nodes with a verdict:
   `conforming_node_count` + `violating_node_count`. The nodes without one are in `unevaluated_node_count` only.
3. **`null` is not zero.** `violation_rate` is `null` when no node has a verdict. After a failed validation
   (`shapes.error`) every count read from the report is `null`, `unevaluated_node_count` included, and
   `target_node_count` holds the nodes that were found, none of which was checked.
4. **What was judged is a number of its own:** `target_node_count` / (`target_node_count` +
   `unevaluated_node_count`). Show it beside the rate.
5. Nodes that only a custom `sh:target` selects are unknown and in no count. `shapes_with_unknown_targets`
   names the shape. A node it may select still counts as conforming if it passes the shapes known to target it.

A key that is removed or changes its meaning gets a new schema version. A new key does not.

## The same input, before and after

The folders of [`tests/fixtures/shacl-schema-4`](../tests/fixtures/shacl-schema-4/README.md) hold the input and both
reports. Numbers are those of `shapes.graph`: conforming / violating / unevaluated, then `violation_rate`.

| Fixture | Schema 3 | Schema 4 | What changed |
| --- | --- | --- | --- |
| `fully-checked` | 2 / 1 / -, 0.33 | 2 / 1 / 0, 0.33 | nothing |
| `unrun-constraint` | 3 / 1 / -, 0.25 | 1 / 1 / 2, 0.5 | two nodes of a `sh:js` shape were called conforming; the rate rises, the data did not change |
| `nothing-checked` | 2 / 0 / -, 0.0 | 0 / 0 / 2, null | a perfect score for a check that never ran |
| `recursion` | 2 / 0 / -, 0.0 | 0 / 0 / 2, null | a recursive shape is not followed to its end |
| `partly-checked-and-failing` | 1 / 1 / -, 0.5 | 0 / 1 / 1, 1.0 | a finding still counts; the node without one has no verdict |
| `nested-path` | 2 / 0 / -, 0.0 | 1 / 1 / 0, 0.5 | a failing value now fails the node that leads to it |
| `failed-validation` | null / null / -, null | null / null / null, null | `violation_result_count` and `violations` go from `0` and `[]` to `null` |

## What to change

- **Passes.** Read `conforming_node_count`. In schema 3, `target_node_count - violating_node_count` also counts the
  nodes that were not checked. In schema 4 it equals `conforming_node_count`, except after a failed validation, where
  both `violating_node_count` and `conforming_node_count` are `null`.
- **Alerts on the rate.** A rate over few nodes, or `null`, is not good news. Alert on `shapes.error`, on
  `unevaluated_node_count` above 0, and on `unevaluable_shapes` as well.
- **Trends.** Start a new series at schema 4 and profile the old data again if you need the history. A change
  between the two series is not a change in the data.
- **Per shape.** `shapes.shapes.*` has no `unevaluated_node_count`. For a `not_evaluable` shape the node counts and
  rates are `null`, and `target_node_count` is what the shape targets, not what was judged.

This example never reports a node as passing that has no verdict. It expects a whole population report as written by
0.3.0 or later, with `context` and `shapes`, and does not check that: a file from anywhere else raises `KeyError`. It
takes no numbers from a schema 3 report, because the report does not say which of its nodes were checked. A schema later
than 4 is refused:

```python
def shacl_health(report):
    shapes = report["shapes"]
    if shapes is None:
        return {"state": "not requested"}
    if "error" in shapes:
        return {"state": "failed", "why": shapes["error"]}
    graph = shapes["graph"]
    if report["context"]["schema_version"] not in ("3", "4"):
        raise ValueError("read the migration notes of this schema first")
    if report["context"]["schema_version"] == "3":
        return {"state": "unknown", "why": "schema 3 counts unchecked nodes as conforming"}
    judged = graph["target_node_count"]
    found = judged + graph["unevaluated_node_count"]
    if graph["violating_node_count"]:
        state = "violations"
    elif graph["unevaluable_shapes"]:
        state = "incomplete"
    elif not judged:
        state = "no targets"
    else:
        state = "conforming"
    return {
        "state": state,
        "violation_rate": graph["violation_rate"],
        "judged_share": judged / found if found else None,
    }
```
