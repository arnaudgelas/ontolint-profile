"""Predicates and vocabularies left out of the statistics (issue #17)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from rdflib import RDF, Graph, URIRef

from ontolint_profile import ObservationContext, ProfileOptions, profile_files, profile_population
from ontolint_profile.cli import main
from ontolint_profile.diff import check_comparable
from ontolint_profile.exclusions import Exclusions
from ontolint_profile.identity import IdentityConfig

FIXED = datetime(2026, 1, 1, tzinfo=UTC)
PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
    "@prefix prov: <http://www.w3.org/ns/prov#> .\n@prefix e: <https://e.test/> .\n"
)
RDFS_NS = "http://www.w3.org/2000/01/rdf-schema#"
PROV_NS = "http://www.w3.org/ns/prov#"
OWL_NS = "http://www.w3.org/2002/07/owl#"
E_P = "https://e.test/p"
ONTOLOGY = (
    PREFIXES
    + "e:A a owl:Class . e:Unused a owl:Class .\n"
    + "e:p a owl:DatatypeProperty ; rdfs:domain e:A ; rdfs:range xsd:integer .\n"
    + "e:q a owl:DatatypeProperty .\n"
    + "prov:wasDerivedFrom a owl:ObjectProperty .\n"
    + "prov:Activity a owl:Class .\n"
)
DATA = (
    PREFIXES
    + 'e:x a e:A ; e:p 1 ; rdfs:label "x" ; rdfs:comment "c" ; prov:wasDerivedFrom e:y .\n'
    + 'e:y a prov:Activity ; e:p "oops"^^xsd:integer ; e:q "bad"^^xsd:integer .\n'
    + 'e:z e:p 2 ; owl:sameAs e:x ; rdfs:label "z" .\n'
)
INPUT_TRIPLES = 11


def _profile(tmp_path: Path, data: str = DATA, onto: str = ONTOLOGY, **options: Any) -> dict[str, Any]:
    (tmp_path / "o.ttl").write_text(onto)
    (tmp_path / "d.ttl").write_text(data)
    return profile_files(tmp_path / "o.ttl", tmp_path / "d.ttl", observed_at=FIXED, options=ProfileOptions(**options))


def _terms(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["term"]: t for t in profile["terms"]}


# ------------------------------------------------------------------ the value object


@pytest.mark.parametrize(
    "bad",
    ["", "p", "e:p", "rdfs:label", "https://e.test/a b", "https://e.test/<x>", "/relative/path", "#frag"],
)
def test_an_excluded_predicate_or_namespace_must_be_an_absolute_iri(bad: str) -> None:
    with pytest.raises(ValueError, match="absolute IRI"):
        Exclusions(predicates=frozenset({bad}))
    with pytest.raises(ValueError, match="absolute IRI"):
        Exclusions(namespaces=frozenset({bad}))


@pytest.mark.parametrize("good", ["https://e.test/p", "http://e.test/ns#", "urn:example:p", "file:///vocab/p"])
def test_absolute_iris_are_accepted(good: str) -> None:
    assert Exclusions(predicates=frozenset({good}), namespaces=frozenset({good})).active


def test_rdf_type_cannot_be_excluded_as_a_predicate() -> None:
    with pytest.raises(ValueError, match=r"rdf:type cannot be excluded"):
        Exclusions(predicates=frozenset({str(RDF.type)}))


@pytest.mark.parametrize(
    "namespace", [str(RDF), "http://www.w3.org/1999/02/22-rdf-syntax-ns#t", "http://www.w3.org/", "http://www.w3.org"]
)
def test_a_namespace_containing_rdf_type_is_refused(namespace: str) -> None:
    with pytest.raises(ValueError, match="contains rdf:type"):
        Exclusions(namespaces=frozenset({namespace}))


def test_a_sibling_of_rdf_type_is_allowed() -> None:
    exclusions = Exclusions(predicates=frozenset({str(RDF.first), str(RDF.rest)}))
    assert exclusions.excludes(RDF.first)
    assert not exclusions.excludes(RDF.type)


def test_a_namespace_is_a_plain_string_prefix() -> None:
    exclusions = Exclusions(namespaces=frozenset({"https://e.test/vocab"}))
    # Written without its separator it also leaves out a lookalike: documented, so a caller ends it with / or #.
    assert exclusions.excludes("https://e.test/vocab/a")
    assert exclusions.excludes("https://e.test/vocabulary/a")
    assert not Exclusions(namespaces=frozenset({"https://e.test/vocab/"})).excludes("https://e.test/vocabulary/a")


def test_nothing_excluded_returns_the_same_graph_without_copying() -> None:
    graph = Graph()
    kept, removed = Exclusions().apply(graph)
    assert kept is graph
    assert removed == 0


# --------------------------------------------------------------- the population profile


def test_without_exclusions_nothing_changes_and_the_context_says_so(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    assert profile["context"]["excluded_namespaces"] == []
    assert profile["context"]["excluded_predicates"] == [str(RDF.type)]
    assert profile["graph"]["excluded_triple_count"] == 0
    assert profile["graph"]["triples"] == INPUT_TRIPLES


def test_an_excluded_predicate_leaves_every_statistic(tmp_path: Path) -> None:
    base = _profile(tmp_path)
    profile = _profile(tmp_path, excluded_predicates=frozenset({E_P}))
    assert profile["graph"]["excluded_triple_count"] == 3
    assert profile["graph"]["triples"] + profile["graph"]["excluded_triple_count"] == INPUT_TRIPLES
    assert profile["graph"]["triples"] == base["graph"]["triples"] - 3
    assert E_P not in profile["observed_predicates"]
    assert E_P not in profile["undeclared_predicates"]
    assert profile["graph"]["predicates"] == base["graph"]["predicates"] - 1
    assert profile["context"]["excluded_predicates"] == sorted([str(RDF.type), E_P])
    # The invalid "oops"^^xsd:integer lived under the excluded predicate, "bad" under e:q does not.
    assert base["semantic"]["literals"]["invalid_lexical_form_count"] == 2
    assert profile["semantic"]["literals"]["invalid_lexical_form_count"] == 1
    assert base["semantic"]["domain_range"]["domain"]["applicable"] == 3
    assert profile["semantic"]["domain_range"]["domain"]["applicable"] == 0


def test_an_excluded_namespace_leaves_every_predicate_it_starts(tmp_path: Path) -> None:
    profile = _profile(tmp_path, excluded_namespaces=frozenset({RDFS_NS, PROV_NS}))
    assert profile["graph"]["excluded_triple_count"] == 4  # 2 labels, 1 comment, 1 wasDerivedFrom
    assert not any(p.startswith((RDFS_NS, PROV_NS)) for p in profile["observed_predicates"])
    assert profile["context"]["excluded_namespaces"] == sorted([RDFS_NS, PROV_NS])


def test_a_class_in_an_excluded_namespace_is_still_counted(tmp_path: Path) -> None:
    profile = _profile(tmp_path, excluded_namespaces=frozenset({PROV_NS}))
    activity = _terms(profile)[PROV_NS + "Activity"]
    assert activity["assertion_count"] == 1
    assert activity["predicate_excluded"] is False
    assert activity["eligible"] is True


def test_an_entity_described_only_by_excluded_predicates_is_not_a_subject(tmp_path: Path) -> None:
    data = PREFIXES + 'e:x a e:A .\ne:ghost rdfs:label "only a label" .\n'
    assert _profile(tmp_path, data)["graph"]["subjects"] == 2
    assert _profile(tmp_path, data, excluded_namespaces=frozenset({RDFS_NS}))["graph"]["subjects"] == 1


def test_a_declared_excluded_property_is_excluded_by_scope_not_unused(tmp_path: Path) -> None:
    base = _profile(tmp_path)
    profile = _profile(tmp_path, excluded_namespaces=frozenset({PROV_NS}))
    derived = _terms(profile)[PROV_NS + "wasDerivedFrom"]
    assert derived["assertion_count"] == 0
    assert derived["status"] == "excluded_by_scope"
    assert derived["eligible"] is False
    assert derived["predicate_excluded"] is True
    assert PROV_NS + "wasDerivedFrom" not in profile["unused_properties"]
    assert _terms(base)[PROV_NS + "wasDerivedFrom"]["status"] == "observed_valid"
    adoption = profile["adoption"]["properties"]
    assert adoption["excluded_by_scope"] == 1
    assert adoption["eligible_declared"] == base["adoption"]["properties"]["eligible_declared"] - 1
    assert adoption["adoption_rate_by_term"] is not None


def test_excluded_predicates_leave_zero_value_and_inverse_metrics_undefined(tmp_path: Path) -> None:
    ontology = ONTOLOGY + "e:parent a owl:ObjectProperty ; owl:inverseOf e:child . e:child a owl:ObjectProperty ."
    data = DATA + "e:x e:parent e:y . e:y e:child e:x ."
    parent = "https://e.test/parent"
    child = "https://e.test/child"
    full = _terms(_profile(tmp_path, data, ontology))
    assert full[parent]["inverse"]["reciprocal_rate"] == 1.0

    scoped = _terms(_profile(tmp_path, data, ontology, excluded_predicates=frozenset({E_P, child})))
    assert scoped[E_P]["zero_value_applicability"] == "not_applicable"
    for key in ("domain_subject_count", "zero_value_subject_count", "zero_value_rate"):
        assert scoped[E_P][key] is None
    for prop, inverse in [(parent, child), (child, parent)]:
        assert scoped[prop]["inverse"] == {
            "inverse_of": [inverse],
            "inverse_assertion_count": None,
            "reciprocal_count": None,
            "reciprocal_rate": None,
        }


def test_an_excluded_property_reports_no_usage_finding(tmp_path: Path) -> None:
    data = DATA + 'e:p rdfs:label "p" .'
    assert _terms(_profile(tmp_path, data))[E_P]["usage_rate"] > 0

    profile = _profile(tmp_path, data, excluded_predicates=frozenset({E_P}))
    term = _terms(profile)[E_P]
    assert term["usage_rate"] is None  # not 0.0: its triples were left out, not absent
    assert term["observed_only_in_metadata"] is False  # it is asserted in the input, not only mentioned
    assert profile["adoption"]["properties"]["observed_only_in_metadata"] == 0


def test_an_excluded_property_does_not_say_that_no_source_asserts_it(tmp_path: Path) -> None:
    trig = PREFIXES + 'e:g1 { e:x a e:A ; e:p 1 ; e:q "kept" . }\n'
    (tmp_path / "d.trig").write_text(trig, encoding="utf-8")
    (tmp_path / "o.ttl").write_text(ONTOLOGY, encoding="utf-8")
    options = ProfileOptions(excluded_predicates=frozenset({E_P}))
    terms = _terms(profile_files(tmp_path / "o.ttl", tmp_path / "d.trig", options=options))

    assert terms[E_P]["sources"] is None
    assert terms[E_P]["source_assertion_counts"] is None
    assert terms["https://e.test/q"]["sources"] == ["unattributed"]


def test_an_excluded_symmetric_property_has_no_reciprocal_counts(tmp_path: Path) -> None:
    ontology = ONTOLOGY + "e:near a owl:ObjectProperty, owl:SymmetricProperty ."
    data = DATA + "e:x e:near e:y . e:y e:near e:x ."
    near = "https://e.test/near"
    assert _terms(_profile(tmp_path, data, ontology))[near]["inverse"]["reciprocal_rate"] == 1.0

    scoped = _terms(_profile(tmp_path, data, ontology, excluded_predicates=frozenset({near})))
    assert scoped[near]["inverse"] == {
        "inverse_of": [near],
        "inverse_assertion_count": None,
        "reciprocal_count": None,
        "reciprocal_rate": None,
    }


def test_excluded_triples_are_in_neither_side_of_adoption_by_volume(tmp_path: Path) -> None:
    data = PREFIXES + "e:x a e:A ; e:p 1 ; e:undeclared 2 ."
    assert _profile(tmp_path, data)["adoption"]["properties"]["adoption_rate_by_volume"] == 0.5
    scoped = _profile(tmp_path, data, excluded_predicates=frozenset({E_P}))
    assert scoped["adoption"]["properties"]["adoption_rate_by_volume"] == 0.0


def test_exclusions_and_the_distribution_limit_apply_together(tmp_path: Path) -> None:
    ontology = ONTOLOGY + "e:r a owl:ObjectProperty ."
    data = DATA + "e:x e:r e:w . e:w a e:A ."
    (tmp_path / "o.ttl").write_text(ontology, encoding="utf-8")
    (tmp_path / "d.ttl").write_text(data, encoding="utf-8")
    options = ProfileOptions(excluded_predicates=frozenset({E_P}), distribution_limit=0)
    terms = _terms(profile_files(tmp_path / "o.ttl", tmp_path / "d.ttl", options=options))

    kept = terms["https://e.test/r"]
    assert kept["object_types"]["other"] == 1
    assert kept["object_types"]["truncated"] is True
    assert kept["object_namespaces_truncated"] is True
    left_out = terms[E_P]
    assert left_out["subject_types"] == {"classes": [], "untyped": 0, "other": 0, "truncated": False}
    assert left_out["object_namespaces_truncated"] is False


def test_an_unused_declared_property_outside_the_exclusions_is_still_unused(tmp_path: Path) -> None:
    profile = _profile(tmp_path, excluded_namespaces=frozenset({PROV_NS}), data=PREFIXES + "e:x a e:A .\n")
    assert "https://e.test/q" in profile["unused_properties"]
    assert PROV_NS + "wasDerivedFrom" not in profile["unused_properties"]
    assert _terms(profile)["https://e.test/q"]["status"] == "not_observed"


def test_reasoning_and_exclusions_compose(tmp_path: Path) -> None:
    profile = _profile(tmp_path, reasoning="rdfs", excluded_predicates=frozenset({E_P}))
    assert profile["context"]["reasoning"] == "rdfs"
    assert profile["graph"]["excluded_triple_count"] == 3


def test_options_and_context_exclusions_are_added_together() -> None:
    ontology, data = Graph().parse(data=ONTOLOGY, format="turtle"), Graph().parse(data=DATA, format="turtle")
    context = ObservationContext(exclusions=Exclusions(namespaces=frozenset({PROV_NS})))
    options = ProfileOptions(excluded_predicates=frozenset({E_P}), excluded_namespaces=frozenset({PROV_NS}))
    profile = profile_population(ontology, data, context=context, options=options).as_dict()
    assert profile["context"]["excluded_namespaces"] == [PROV_NS]
    assert profile["context"]["excluded_predicates"] == sorted([str(RDF.type), E_P])
    assert profile["graph"]["excluded_triple_count"] == 4  # three e:p triples and one prov triple


def test_the_input_graph_is_not_modified() -> None:
    ontology, data = Graph().parse(data=ONTOLOGY, format="turtle"), Graph().parse(data=DATA, format="turtle")
    before = set(data)
    profile_population(ontology, data, options=ProfileOptions(excluded_namespaces=frozenset({RDFS_NS})))
    assert set(data) == before


def test_shapes_and_identity_see_the_whole_input(tmp_path: Path) -> None:
    # A constraint on an excluded predicate is still checked, and an owl:sameAs link is still a link: exclusions scope
    # the statistics, not the data.
    (tmp_path / "shapes.ttl").write_text(
        PREFIXES + "e:S a sh:NodeShape ; sh:targetClass e:A ; sh:property [ sh:path rdfs:label ; sh:minCount 2 ] .\n"
    )
    kwargs: dict[str, Any] = {
        "shapes_path": tmp_path / "shapes.ttl",
        "identity": IdentityConfig(),
    }
    base = _profile(tmp_path, **kwargs)
    profile = _profile(tmp_path, excluded_namespaces=frozenset({RDFS_NS, OWL_NS}), **kwargs)
    assert base["shapes"]["graph"]["violation_result_count"] >= 1
    assert profile["shapes"] == base["shapes"]
    assert profile["identity"] == base["identity"]


# ------------------------------------------------------------------------- diff


def test_profiles_with_different_exclusions_are_not_comparable(tmp_path: Path) -> None:
    plain = _profile(tmp_path)
    scoped = _profile(tmp_path, excluded_namespaces=frozenset({PROV_NS}))
    check = check_comparable(plain, scoped)
    assert check["comparable"] is False
    assert any(reason.startswith("excluded_namespaces differs") for reason in check["reasons"])
    other = _profile(tmp_path, excluded_predicates=frozenset({E_P}))
    assert any(r.startswith("excluded_predicates differs") for r in check_comparable(plain, other)["reasons"])


def test_profiles_with_the_same_exclusions_are_comparable_whatever_the_order(tmp_path: Path) -> None:
    one = _profile(tmp_path, excluded_namespaces=frozenset({PROV_NS, RDFS_NS}))
    two = _profile(tmp_path, excluded_namespaces=frozenset({RDFS_NS, PROV_NS}))
    assert check_comparable(one, two)["comparable"] is True


# -------------------------------------------------------------------- named graphs


G_A, G_B = "https://g.test/a", "https://g.test/b"
TRIG = (
    PREFIXES
    + f'<{G_A}> {{ e:x a e:A ; e:p 1 ; rdfs:label "x" . e:y a e:A ; rdfs:label "y" . }}\n'
    + f"<{G_B}> {{ e:z a e:A ; e:p 2 ; prov:wasDerivedFrom e:x . }}\n"
)


def _quads(tmp_path: Path, manifest: dict[str, Any] | None = None, **options: Any) -> dict[str, Any]:
    (tmp_path / "o.ttl").write_text(ONTOLOGY)
    (tmp_path / "d.trig").write_text(TRIG)
    if manifest is not None:
        (tmp_path / "m.json").write_text(json.dumps(manifest))
        options["manifest_path"] = tmp_path / "m.json"
    options["source_map"] = {G_A: "crm", G_B: "registry"}
    return profile_files(tmp_path / "o.ttl", tmp_path / "d.trig", observed_at=FIXED, options=ProfileOptions(**options))


def test_per_graph_and_per_source_statistics_leave_the_same_predicates_out(tmp_path: Path) -> None:
    profile = _quads(tmp_path, excluded_namespaces=frozenset({RDFS_NS, PROV_NS}))
    provenance = profile["provenance"]
    assert provenance["sources"]["crm"]["triples"] == 3  # two types and e:p; the labels are out
    assert provenance["sources"]["crm"]["excluded_triple_count"] == 2
    assert provenance["sources"]["registry"]["excluded_triple_count"] == 1
    assert provenance["graphs"][G_A]["triples"] == 5  # what was read
    graph_profile = provenance["graphs"][G_A]["profile"]
    assert graph_profile["graph"]["excluded_triple_count"] == 2
    assert graph_profile["context"]["excluded_namespaces"] == sorted([RDFS_NS, PROV_NS])
    comparison = provenance["comparison"]["predicates"]
    assert set(comparison) == {E_P}
    assert RDFS_NS + "label" not in {t["term"] for t in profile["terms"]}


def test_a_manifest_still_reconciles_with_what_was_read(tmp_path: Path) -> None:
    manifest = {
        "sources": [
            {"name": "crm", "records_read": 1, "triples_generated": 5},
            {"name": "registry", "records_read": 1, "triples_generated": 3},
        ]
    }
    scoped = _quads(tmp_path, manifest, excluded_namespaces=frozenset({RDFS_NS, PROV_NS}))
    plain = _quads(tmp_path, manifest)
    for name in ("crm", "registry"):
        row = scoped["manifest"]["reconciliation"][name]
        assert row == plain["manifest"]["reconciliation"][name]
        assert row["relation"] == "matches"


SAME_TRIG = PREFIXES + f'<{G_A}> {{ e:x a e:A ; rdfs:label "x" . }}\n' + f'<{G_B}> {{ e:x a e:A ; rdfs:label "x" . }}\n'


def _same_source(tmp_path: Path, **options: Any) -> dict[str, Any]:
    """Two graphs of one source holding the same two triples: four read, two distinct."""
    (tmp_path / "o.ttl").write_text(ONTOLOGY)
    (tmp_path / "d.trig").write_text(SAME_TRIG)
    (tmp_path / "m.json").write_text(
        json.dumps({"sources": [{"name": "s", "records_read": 1, "triples_generated": 4}]})
    )
    options.update(source_map={G_A: "s", G_B: "s"}, manifest_path=tmp_path / "m.json")
    return profile_files(tmp_path / "o.ttl", tmp_path / "d.trig", observed_at=FIXED, options=ProfileOptions(**options))


def test_duplicate_triples_across_graphs_of_a_source_count_once_with_or_without_exclusions(tmp_path: Path) -> None:
    # The source union deduplicates (documented): a triple in two graphs of the source is one triple, whether it is
    # profiled or left out. Exclusions only move triples between ``triples`` and ``excluded_triple_count``; they
    # never change the reconciliation, and the graphs' own ``triples`` still add up to what was physically read.
    plain = _same_source(tmp_path)
    scoped = _same_source(tmp_path, excluded_namespaces=frozenset({RDFS_NS}))
    for profile, profiled, left_out in ((plain, 2, 0), (scoped, 1, 1)):
        source = profile["provenance"]["sources"]["s"]
        assert (source["triples"], source["excluded_triple_count"]) == (profiled, left_out)
        assert sum(profile["provenance"]["graphs"][g]["triples"] for g in (G_A, G_B)) == 4
        row = profile["manifest"]["reconciliation"]["s"]
        assert (row["manifest_triples"], row["observed_triples"], row["delta"]) == (4, 2, -2)
        assert row["relation"] == "delta_nonzero"  # the duplicates are visible, not hidden
    assert scoped["manifest"]["reconciliation"] == plain["manifest"]["reconciliation"]


def test_exclusions_and_input_inference_both_reach_every_graph_profile(tmp_path: Path) -> None:
    profile = _quads(tmp_path, input_inference="materialized", excluded_namespaces=frozenset({RDFS_NS}))
    for graph in profile["provenance"]["graphs"].values():
        context = graph["profile"]["context"]
        assert context["input_inference"] == "materialized"
        assert context["excluded_namespaces"] == [RDFS_NS]
        assert RDFS_NS + "label" not in graph["profile"]["observed_predicates"]


def test_materialization_evidence_is_about_the_whole_input(tmp_path: Path) -> None:
    # Evidence describes the input, like shapes and identity: leaving a superproperty out of the statistics must not
    # make the data look less closed.
    onto = (
        PREFIXES
        + "e:A a owl:Class . e:sub a owl:ObjectProperty ; rdfs:subPropertyOf e:sup . e:sup a owl:ObjectProperty .\n"
    )
    data = PREFIXES + "e:a e:sub e:b ; e:sup e:b .\n"
    base = _profile(tmp_path, data, onto)
    scoped = _profile(tmp_path, data, onto, excluded_predicates=frozenset({"https://e.test/sup"}))
    assert base["context"]["materialization_evidence"] is not None
    assert base["context"]["materialization_evidence"] == scoped["context"]["materialization_evidence"]


# -------------------------------------------------------------------------- CLI


def _cli(tmp_path: Path, capsys: pytest.CaptureFixture[str], *flags: str) -> tuple[int, str, str]:
    (tmp_path / "o.ttl").write_text(ONTOLOGY)
    (tmp_path / "d.ttl").write_text(DATA)
    code = main(["population", "--ontology", str(tmp_path / "o.ttl"), "--data", str(tmp_path / "d.ttl"), *flags])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_the_flags_are_repeatable_and_recorded(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _cli(
        tmp_path,
        capsys,
        "--exclude-namespace",
        RDFS_NS,
        "--exclude-namespace",
        PROV_NS,
        "--exclude-predicate",
        E_P,
        "--exclude-predicate",
        "https://e.test/q",
    )
    context = json.loads(out)["context"]
    assert code == 0
    assert context["excluded_namespaces"] == sorted([RDFS_NS, PROV_NS])
    assert context["excluded_predicates"] == sorted([str(RDF.type), E_P, "https://e.test/q"])


@pytest.mark.parametrize(
    "flags",
    [
        ["--exclude-predicate", str(RDF.type)],
        ["--exclude-namespace", str(RDF)],
        ["--exclude-predicate", "not-an-iri"],
        ["--exclude-namespace", ""],
    ],
)
def test_a_bad_exclusion_is_a_usage_error_not_a_silent_profile(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flags: list[str]
) -> None:
    code, out, err = _cli(tmp_path, capsys, *flags)
    assert code == 2
    assert out == ""
    assert err.startswith("error:")


def test_the_text_report_says_what_was_left_out(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = _cli(tmp_path, capsys, "--format", "text", "--exclude-namespace", RDFS_NS)
    assert "left out of the statistics: 3 triples (1 namespaces, 0 predicates)" in out
    _, plain, _ = _cli(tmp_path, capsys, "--format", "text")
    assert "left out of the statistics" not in plain


def test_rdf_type_is_the_only_exclusion_without_flags() -> None:
    assert Exclusions().context_predicates() == [str(RDF.type)]
    assert URIRef(str(RDF.type)) not in Exclusions().predicates
