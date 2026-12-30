"""Claims of docs/metric-catalog.md that are easy to get wrong, tied to behaviour.

The catalog test can see that a row exists, not that it is true. Each test here is a sentence of the catalog; when one
fails, either the code changed and the row must be read again, or the row was wrong.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest

from ontolint_profile import ProfileOptions, profile_files, profile_snapshot
from ontolint_profile.adapters import SparqlAdapter
from ontolint_profile.diff import diff_profiles
from ontolint_profile.identity import IdentityConfig
from tests.conftest import Fake

PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
    "@prefix e: <https://e.test/> .\n"
)
_RATE = re.compile(r"(^|_)(rate|ratio|share)(_|$)")


def _profile(tmp: Path, ontology: str, data: str, *, name: str = "d.ttl", **options: Any) -> dict[str, Any]:
    (tmp / "o.ttl").write_text(PREFIXES + ontology)
    (tmp / name).write_text(PREFIXES + data)
    return profile_files(tmp / "o.ttl", tmp / name, options=ProfileOptions(**options))


def _rate_leaves(value: Any, path: str = "", inside: bool = False) -> Iterator[tuple[str, Any]]:
    """Every scalar under a key named like a rate, ``before``/``after``/``delta`` of a diff included."""
    if isinstance(value, dict):
        for key, child in cast("dict[Any, Any]", value).items():
            yield from _rate_leaves(child, f"{path}.{key}", inside or bool(_RATE.search(key)))
    elif isinstance(value, list):
        for child in cast("list[Any]", value):
            yield from _rate_leaves(child, f"{path}.[]", inside)
    elif inside and not path.endswith((".status", ".reason")):  # a `not_evaluable` marker is not a number
        yield path, value


def test_every_rate_is_null_never_zero_when_nothing_can_be_counted(tmp_path: Path) -> None:
    (tmp_path / "shapes.ttl").write_text(PREFIXES)
    (tmp_path / "m.json").write_text(
        json.dumps({"sources": [{"name": "s", "records_read": 0, "records_accepted": 0, "records_rejected": 0}]})
    )
    profile = _profile(
        tmp_path,
        "",
        "",
        name="d.trig",
        identity=IdentityConfig(),
        shapes_path=tmp_path / "shapes.ttl",
        manifest_path=tmp_path / "m.json",
    )
    for output in (profile, diff_profiles(profile, profile)):
        leaves = list(_rate_leaves(output))
        assert len(leaves) > 10
        # triple_share and the two per-source diff blocks name sources; with none there is nothing under them
        assert [leaf for leaf in leaves if leaf[1] not in (None, {})] == []


def test_the_pooled_typed_rate_is_the_main_profile_rate(tmp_path: Path) -> None:
    profile = _profile(
        tmp_path,
        "",
        "e:x a e:C . e:g1 { e:y e:p e:z . } e:g2 { e:x e:p e:z . e:w a e:C . }",
        name="d.trig",
        source_map={"https://e.test/g1": "one"},
    )
    pooled = profile["provenance"]["comparison"]["typed_entity_rate"]["pooled"]
    assert pooled == profile["graph"]["typed_entity_rate"] == 2 / 3


def test_a_node_with_only_an_info_result_is_not_conforming(tmp_path: Path) -> None:
    (tmp_path / "shapes.ttl").write_text(
        PREFIXES + "e:S a sh:NodeShape ; sh:targetClass e:C ;"
        " sh:property [ sh:path e:p ; sh:minCount 1 ; sh:severity sh:Info ] ."
    )
    graph = _profile(tmp_path, "", "e:a a e:C .", shapes_path=tmp_path / "shapes.ttl")["shapes"]["graph"]
    assert (graph["violating_node_count"], graph["conforming_node_count"], graph["violation_rate"]) == (1, 0, 1.0)


def test_a_forced_diff_reports_comparable_and_forced(tmp_path: Path) -> None:
    asserted = _profile(tmp_path, "", "e:a a e:C .")
    inferred = _profile(tmp_path, "", "e:a a e:C .", reasoning="rdfs")
    forced = diff_profiles(asserted, inferred, force=True)
    assert (forced["comparable"], forced["forced"]) == (True, True)
    assert forced["reasons"]


def test_only_a_refused_diff_has_the_changes_key(tmp_path: Path) -> None:
    asserted = _profile(tmp_path, "", "e:a a e:C .")
    inferred = _profile(tmp_path, "", "e:a a e:C .", reasoning="rdfs")
    assert "changes" not in diff_profiles(asserted, asserted)
    assert diff_profiles(asserted, inferred)["changes"] is None


def test_iri_spelling_checks_do_not_read_the_ontology(tmp_path: Path) -> None:
    identity = _profile(
        tmp_path,
        "<HTTPS://E.test/C> a owl:Class . <http://other.test/C> a owl:Class .",
        "e:a a e:C .",
        identity=IdentityConfig(),
    )["identity"]
    assert identity["uri_normalization"]["collision_group_count"] == 0
    assert identity["namespace_migration"]["candidate_group_count"] == 0


def test_a_self_link_counts_as_reciprocal(tmp_path: Path) -> None:
    identity = _profile(tmp_path, "", "e:a owl:sameAs e:a .", identity=IdentityConfig())["identity"]
    assert identity["same_as"]["reciprocal_count"] == 1


def test_an_undeclared_subclass_makes_a_class_not_a_leaf(tmp_path: Path) -> None:
    profile = _profile(tmp_path, "e:A a owl:Class . e:B rdfs:subClassOf e:A .", "")
    row = profile["semantic"]["hierarchy"]["classes"]["https://e.test/A"]
    assert (row["is_leaf"], row["direct_subclass_count"]) == (False, 1)


def test_thing_accepts_an_untyped_node_and_resource_accepts_an_ill_typed_literal(tmp_path: Path) -> None:
    sides = _profile(
        tmp_path,
        "e:p rdfs:domain owl:Thing ; rdfs:range rdfs:Resource .",
        'e:a e:p "abc"^^xsd:integer .',
    )["semantic"]["domain_range"]
    assert sides["domain"]["compatible"] == sides["range"]["compatible"] == 1


def test_the_axiom_count_counts_triples_not_pairs(tmp_path: Path) -> None:
    profile = _profile(tmp_path, "e:A owl:disjointWith e:B . e:B owl:disjointWith e:A .", "")
    assert profile["semantic"]["hierarchy"]["disjointness"]["axiom_count"] == 2


def test_a_limit_is_recorded_as_a_sample_even_when_it_cut_nothing(tmp_path: Path, fake: Fake) -> None:
    (tmp_path / "o.ttl").write_text(PREFIXES)
    adapter = SparqlAdapter(endpoint=fake.url, limit=99)
    context = profile_snapshot(tmp_path / "o.ttl", adapter).as_dict()["context"]
    assert context["sample"] == {"method": "limit", "limit": 99}
    assert context["completeness"] == "complete"


# The next five pin behaviour that rows describe as defective or surprising: the fix for one must rewrite its row.


def _shapes(tmp: Path, shapes: str, data: str) -> dict[str, Any]:
    (tmp / "shapes.ttl").write_text(PREFIXES + shapes)
    return _profile(tmp, "", data, shapes_path=tmp / "shapes.ttl")["shapes"]


@pytest.mark.parametrize("constraint", ['sh:js [ sh:jsFunctionName "f" ]', "sh:rule [ a sh:TripleRule ]"])
def test_a_node_of_a_shape_that_is_never_run_does_not_count_as_conforming(tmp_path: Path, constraint: str) -> None:
    out = _shapes(tmp_path, f"e:S a sh:NodeShape ; sh:targetClass e:C ; {constraint} .", "e:a a e:C .")
    assert out["shapes"]["https://e.test/S"]["status"] == "not_evaluable"
    graph = out["graph"]
    assert (graph["target_node_count"], graph["conforming_node_count"], graph["violation_rate"]) == (0, 0, None)
    assert graph["unevaluated_node_count"] == 1


def test_a_sparql_shape_is_evaluated(tmp_path: Path) -> None:
    out = _shapes(
        tmp_path,
        'e:S a sh:NodeShape ; sh:targetClass e:C ; sh:sparql [ sh:select "SELECT $this WHERE { $this a ?c }" ] .',
        "e:a a e:C .",
    )
    assert out["shapes"]["https://e.test/S"]["status"] == "observed_invalid"
    assert (out["graph"]["violating_node_count"], out["graph"]["violation_result_count"]) == (1, 1)


def test_a_shared_property_shape_does_not_mark_the_node_shape_that_did_not_fail(tmp_path: Path) -> None:
    out = _shapes(
        tmp_path,
        "e:A a sh:NodeShape ; sh:targetClass e:CA ; sh:property e:P . "
        "e:B a sh:NodeShape ; sh:targetClass e:CB ; sh:property e:P . e:P sh:path e:p ; sh:minCount 1 .",
        "e:a a e:CA ; e:p 1 . e:b a e:CB .",
    )
    a, b = out["shapes"]["https://e.test/A"], out["shapes"]["https://e.test/B"]
    assert (a["status"], a["violation_result_count"], a["violating_node_count"]) == ("observed_valid", 0, 0)
    assert (b["status"], b["violation_result_count"], b["violating_node_count"]) == ("observed_invalid", 1, 1)


def test_an_excluded_shape_has_zero_bucket_counts_and_null_rates(tmp_path: Path) -> None:
    out = _shapes(
        tmp_path,
        "e:S a sh:NodeShape ; sh:deactivated true ; sh:targetClass e:C ; sh:property [ sh:path e:p ; sh:minCount 1 ] .",
        "e:a a e:C .",
    )
    shape = out["shapes"]["https://e.test/S"]
    assert (shape["status"], shape["target_node_count"], out["graph"]["target_node_count"]) == (
        "excluded_by_scope",
        1,
        0,
    )
    for name in ("missing_property", "invalid_value", "excess_value"):
        assert (shape[f"{name}_node_count"], shape[f"{name}_rate"]) == (0, None)


@pytest.mark.parametrize(
    ("range_", "outcome"),
    [("xsd:token", "omitted"), ("xsd:integer", "omitted"), ("xsd:string", "conforming")],
)
def test_plain_and_explicit_string_have_the_same_declared_range_outcome(
    tmp_path: Path, range_: str, outcome: str
) -> None:
    ontology = f"e:p a owl:DatatypeProperty ; rdfs:range {range_} ."
    for spelling in ('"x"', '"x"^^xsd:string'):
        profile = _profile(tmp_path, ontology, f"e:a e:p {spelling} .")
        counts = profile["semantic"]["literals"]["declared_range_conformance"]
        assert (counts["literal_count"], counts[outcome]) == (1, 1), spelling


@pytest.mark.filterwarnings("ignore:Parsing weird boolean:UserWarning")
def test_xsd_boolean_accepts_surrounding_whitespace_only(tmp_path: Path) -> None:
    data = 'e:a e:p " true "^^xsd:boolean, " 0 "^^xsd:boolean, " tr ue "^^xsd:boolean .'
    literals = _profile(tmp_path, "", data)["semantic"]["literals"]
    assert literals["invalid_lexical_form_count"] == 1
    assert [sample["lexical"] for sample in literals["invalid_lexical_form_samples"]] == [" tr ue "]
