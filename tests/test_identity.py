import copy
import json
import socket
from typing import Any, cast

import pytest
from rdflib import RDF, BNode, Graph, Literal, Namespace, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import OWL, XSD

from ontolint_profile._blank_labels import BlankLabels
from ontolint_profile.identity import IdentityConfig, profile_identity

EX = Namespace("https://example.test/")
OTHER = Namespace("https://other.test/")

ALLOWED_STATUSES = {
    "observed_valid",
    "observed_invalid",
    "observed_unknown",
    "not_observed",
    "not_applicable",
    "not_evaluable",
    "excluded_by_scope",
}

TOP_KEYS = {
    "same_as",
    "links",
    "isolated_nodes",
    "dangling_references",
    "uri_normalization",
    "namespace_migration",
    "blank_nodes",
    "functional_conflicts",
    "duplicate_identifiers",
    "fingerprint_duplicates",
}


def g(*triples: tuple[Any, Any, Any]) -> Graph:
    graph = Graph()
    for t in triples:
        graph.add(t)
    return graph


def run(data: Graph, ontology: Graph | None = None, **cfg: Any) -> dict[str, Any]:
    config = IdentityConfig(**cfg) if cfg else None
    return profile_identity(data, ontology, config=config)


def iri_group(profile: dict[str, Any], *iris: str) -> bool:
    wanted = sorted(iris)
    return any(s["iris"] == wanted for s in profile["uri_normalization"]["samples"])


# ---------------------------------------------------------------- shape / general


def test_config_defaults_and_frozen() -> None:
    c = IdentityConfig()
    assert c.identifier_properties == frozenset()
    assert c.fingerprint_properties == frozenset()
    assert c.local_authorities == frozenset()
    assert c.sample_limit == 20
    with pytest.raises(AttributeError):
        c.sample_limit = 3  # type: ignore[misc]


def test_empty_graph_has_all_keys_and_no_zero_rates() -> None:
    p = run(Graph())
    assert set(p) >= TOP_KEYS
    assert p["same_as"]["count"] == 0
    assert p["same_as"]["reciprocal_rate"] is None
    assert p["same_as"]["self_links"] == 0
    assert p["links"]["iri_object_triples"] == 0
    assert p["links"]["external_link_count"] == 0
    assert p["links"]["external_link_rate"] is None
    assert p["links"]["external_authorities"] == []
    assert p["links"]["external_authorities_other"] == 0
    assert p["isolated_nodes"] == {"node_count": 0, "isolated_count": 0, "isolated_rate": None}
    assert p["dangling_references"]["distinct_local_objects"] == 0
    assert p["dangling_references"]["dangling_count"] == 0
    assert p["dangling_references"]["dangling_rate"] is None
    assert p["dangling_references"]["samples"] == []
    assert p["uri_normalization"] == {"collision_group_count": 0, "colliding_iri_count": 0, "samples": []}
    assert p["namespace_migration"]["candidate_group_count"] == 0
    assert p["blank_nodes"]["count"] == 0
    assert p["blank_nodes"]["ratio_of_nodes"] is None
    assert p["blank_nodes"]["referenced_more_than_once"] == 0
    assert p["blank_nodes"]["in_degree"]["count"] == 0
    assert p["blank_nodes"]["in_degree"]["max"] is None
    assert p["blank_nodes"]["per_entity"]["count"] == 0


def test_no_score_key_anywhere() -> None:
    data = g((EX.a, EX.p, EX.b), (EX.a, OWL.sameAs, EX.b))

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            for k, v in cast("dict[Any, Any]", x).items():
                assert "score" not in str(k).lower()
                walk(v)
        elif isinstance(x, list):
            for v in cast("list[Any]", x):
                walk(v)

    walk(run(data))
    walk(run(Graph()))


def test_json_serialisable_and_statuses_valid() -> None:
    data = g(
        (EX.a, EX.p, EX.b),
        (EX.a, EX.q, Literal("héllo")),
        (EX.a, EX.r, BNode()),
        (URIRef("https://example.test/é"), EX.p, OTHER.x),
    )
    p = run(data)
    json.dumps(p)
    json.dumps(run(Graph()))

    def statuses(x: Any) -> list[str]:
        out: list[str] = []
        if isinstance(x, dict):
            for k, v in cast("dict[Any, Any]", x).items():
                if k == "status":
                    out.append(v)
                out.extend(statuses(v))
        elif isinstance(x, list):
            for v in cast("list[Any]", x):
                out.extend(statuses(v))
        return out

    found = statuses(p)
    assert found
    assert set(found) <= ALLOWED_STATUSES


def test_inputs_not_mutated() -> None:
    data = g((EX.a, EX.p, EX.b), (EX.a, RDF.type, EX.C), (EX.a, EX.q, BNode("n1")))
    onto = g((EX.p, RDF.type, OWL.FunctionalProperty))
    d_before, o_before = copy.deepcopy(data), copy.deepcopy(onto)
    cfg = IdentityConfig(identifier_properties=frozenset({str(EX.p)}))
    profile_identity(data, onto, config=cfg)
    assert isomorphic(data, d_before) and len(data) == len(d_before)
    assert isomorphic(onto, o_before) and len(onto) == len(o_before)
    assert cfg == IdentityConfig(identifier_properties=frozenset({str(EX.p)}))


def test_deterministic_and_insertion_order_independent() -> None:
    triples = [(EX[f"s{i}"], EX.p, EX[f"o{i % 3}"]) for i in range(30)]
    triples += [(EX[f"s{i}"], OWL.sameAs, OTHER[f"x{i}"]) for i in range(5)]
    g1 = g(*triples)
    g2 = g(*reversed(triples))
    p1, p2 = run(g1), run(g2)
    assert p1 == p2
    assert json.dumps(p1, sort_keys=False) == json.dumps(p2, sort_keys=False)
    assert run(g1) == p1


def test_no_network_access(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("network touched")

    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    data = g((EX.a, EX.p, OTHER.b), (EX.a, OWL.sameAs, URIRef("http://dbpedia.org/resource/X")))
    p = run(data)
    assert p["links"]["external_link_count"] == 2


# ---------------------------------------------------------------- same_as


def test_same_as_reciprocal_and_self() -> None:
    data = g(
        (EX.a, OWL.sameAs, EX.b),
        (EX.b, OWL.sameAs, EX.a),
        (EX.a, OWL.sameAs, EX.c),
        (EX.d, OWL.sameAs, EX.d),
    )
    s = run(data)["same_as"]
    assert s["count"] == 4
    assert s["reciprocal_count"] == 3  # a-b, b-a, and d-d is its own reverse
    assert s["reciprocal_rate"] == pytest.approx(3 / 4)
    assert s["self_links"] == 1


def test_same_as_none_reciprocal_rate_is_zero_not_none() -> None:
    s = run(g((EX.a, OWL.sameAs, EX.b)))["same_as"]
    assert s["count"] == 1
    assert s["reciprocal_count"] == 0
    assert s["reciprocal_rate"] == 0.0


def test_same_as_counts_a_literal_object_apart() -> None:
    data = g(
        (EX.a, EX.sameAs, EX.b),
        (EX.a, OWL.sameAs, EX.b),
        (EX.b, OWL.sameAs, EX.a),
        (EX.a, OWL.sameAs, BNode()),
        (EX.a, OWL.sameAs, Literal("x")),
        (EX.a, OWL.sameAs, Literal(str(EX.b))),  # an IRI written as text, the usual mapping error
    )
    assert run(data)["same_as"] == {
        "count": 3,
        "literal_object_count": 2,
        "reciprocal_count": 2,
        "reciprocal_rate": pytest.approx(2 / 3),
        "self_links": 0,
    }


def test_same_as_with_literal_objects_only_has_no_rate() -> None:
    s = run(g((EX.a, OWL.sameAs, Literal("x"))))["same_as"]
    assert (s["count"], s["literal_object_count"], s["reciprocal_rate"]) == (0, 1, None)


# ---------------------------------------------------------------- links


def test_local_authority_inferred_from_subjects() -> None:
    data = g(
        (EX.a, EX.p, EX.b),  # local
        (EX.a, EX.p, OTHER.c),  # external
        (EX.a, EX.p, Literal("lit")),  # excluded
        (EX.a, EX.p, BNode()),  # excluded
        (EX.a, RDF.type, OTHER.Class),  # excluded
    )
    li = run(data)["links"]
    assert li["iri_object_triples"] == 2
    assert li["external_link_count"] == 1
    assert li["external_link_rate"] == pytest.approx(0.5)
    assert li["external_authorities"] == [{"authority": "https://other.test", "count": 1}]
    assert li["external_authorities_other"] == 0


def test_iri_object_triples_exclude_blank_nodes_and_literals_on_purpose() -> None:
    # A blank node has no authority, so it can be neither local nor external: the denominator of the external link
    # rate counts only triples whose object is an IRI, which is what the key says.
    data = g(
        (EX.a, EX.p, EX.b),
        (EX.a, EX.p, OTHER.c),
        (EX.a, EX.p, BNode("n")),
        (EX.a, EX.p, Literal("https://other.test/not-a-link")),
    )
    li = run(data)["links"]
    assert "resource_object_triples" not in li
    assert li["iri_object_triples"] == 2
    assert li["external_link_count"] == 1
    assert li["external_link_rate"] == 0.5


def test_local_authority_includes_port_and_distinguishes_it() -> None:
    data = g(
        (URIRef("http://h.test:8080/a"), EX.p, URIRef("http://h.test:8080/b")),
        (URIRef("http://h.test:8080/a"), EX.p, URIRef("http://h.test/b")),
    )
    li = run(data)["links"]
    assert li["external_link_count"] == 1
    assert li["external_authorities"][0]["authority"] == "http://h.test"


def test_config_local_authorities_override_exactly() -> None:
    data = g((EX.a, EX.p, OTHER.b), (EX.a, EX.p, EX.c))
    li = run(data, local_authorities=frozenset({"https://other.test"}))["links"]
    assert li["external_link_count"] == 1
    assert li["external_authorities"] == [{"authority": "https://example.test", "count": 1}]
    # subject authority is NOT automatically local when config given
    li2 = run(data, local_authorities=frozenset({"https://nowhere.test"}))["links"]
    assert li2["external_link_count"] == 2


def test_external_authorities_top_ten_sorted_with_other() -> None:
    triples: list[tuple[Any, Any, Any]] = [(EX.a, EX.p, EX.local)]
    for i in range(12):
        for j in range(i + 1):
            triples.append((EX.a, EX.p, URIRef(f"https://h{i:02d}.test/r{j}")))
    li = run(g(*triples))["links"]
    auth = li["external_authorities"]
    assert len(auth) == 10
    counts = [a["count"] for a in auth]
    assert counts == sorted(counts, reverse=True)
    assert auth[0] == {"authority": "https://h11.test", "count": 12}
    assert li["external_authorities_other"] == 1 + 2  # h01 (2) and h00 (1) dropped
    assert li["external_link_count"] == sum(range(1, 13))
    assert li["iri_object_triples"] == li["external_link_count"] + 1


def test_external_authority_ties_sorted_by_authority() -> None:
    data = g((EX.a, EX.p, URIRef("https://z.test/1")), (EX.a, EX.p, URIRef("https://b.test/1")))
    auth = run(data)["links"]["external_authorities"]
    assert [a["authority"] for a in auth] == ["https://b.test", "https://z.test"]


def test_type_triples_excluded_from_link_metrics() -> None:
    data = g((EX.a, RDF.type, OTHER.Class))
    li = run(data)["links"]
    assert li["iri_object_triples"] == 0
    assert li["external_link_rate"] is None


def test_broken_external_links_not_evaluable_with_reason() -> None:
    b = run(g((EX.a, EX.p, OTHER.b)))["links"]["broken_external_links"]
    assert b["status"] == "not_evaluable"
    assert isinstance(b["reason"], str) and b["reason"].strip()
    assert "dereferenc" in b["reason"].lower()
    assert run(Graph())["links"]["broken_external_links"]["status"] == "not_evaluable"


def test_huge_fan_in_counts_correctly() -> None:
    data = g(*[(EX[f"s{i}"], EX.p, OTHER.hub) for i in range(2000)])
    p = run(data)
    assert p["links"]["external_link_count"] == 2000
    assert p["links"]["external_authorities"] == [{"authority": "https://other.test", "count": 2000}]
    assert p["isolated_nodes"]["isolated_count"] == 0


# ---------------------------------------------------------------- isolated nodes


def test_isolated_basic() -> None:
    data = g(
        (EX.a, EX.p, EX.b),
        (EX.c, RDF.type, EX.C),  # isolated: only a type
        (EX.d, EX.q, Literal("x")),  # isolated: only a literal
    )
    o = run(data)["isolated_nodes"]
    # nodes: a, b, c, d (EX.C is a type object, not a node; literals not nodes)
    assert o["node_count"] == 4
    assert o["isolated_count"] == 2
    assert o["isolated_rate"] == pytest.approx(0.5)


def test_isolated_blank_nodes_and_self_loop() -> None:
    n = BNode("n")
    data = g(
        (EX.a, EX.p, EX.a),  # self loop: incident edge, not isolated
        (n, EX.q, Literal("x")),  # isolated blank node
    )
    o = run(data)["isolated_nodes"]
    assert o["node_count"] == 2
    assert o["isolated_count"] == 1


def test_isolated_nodes_exact_block_literal_only_leaf_and_type_only_nodes() -> None:
    # a literal-only record is a node with no link in either direction: isolated, which says nothing about quality
    data = g(
        (EX.leaf, RDF.type, EX.Person),
        (EX.leaf, EX.name, Literal("Ada")),
        (EX.bare, RDF.type, EX.Person),
        (EX.a, EX.knows, EX.b),
        (EX.b, EX.name, Literal("Bob")),
    )
    assert run(data)["isolated_nodes"] == {"node_count": 4, "isolated_count": 2, "isolated_rate": 0.5}


def test_isolated_nodes_referenced_leaf_and_referencing_root_are_not_isolated() -> None:
    # root points at leaf; leaf has only literals; neither is isolated. One link is enough, in either direction.
    data = g((EX.root, EX.has, EX.leaf), (EX.leaf, EX.name, Literal("x")), (EX.root, RDF.type, EX.R))
    assert run(data)["isolated_nodes"] == {"node_count": 2, "isolated_count": 0, "isolated_rate": 0.0}


def test_isolated_nodes_blank_node_object_links_both_ends_and_type_object_is_not_a_node() -> None:
    n = BNode("n")
    data = g((EX.a, EX.p, n), (n, EX.q, Literal("x")), (EX.t, RDF.type, n))
    # the rdf:type triple adds no edge: t is a node (subject) with no resource link, n is linked through a
    assert run(data)["isolated_nodes"] == {"node_count": 3, "isolated_count": 1, "isolated_rate": 1 / 3}


def test_isolated_all_connected_rate_is_zero() -> None:
    o = run(g((EX.a, EX.p, EX.b)))["isolated_nodes"]
    assert o["isolated_rate"] == 0.0
    assert o["isolated_count"] == 0


def test_cycle_has_no_isolated_nodes() -> None:
    data = g((EX.a, EX.p, EX.b), (EX.b, EX.p, EX.c), (EX.c, EX.p, EX.a))
    o = run(data)["isolated_nodes"]
    assert o["node_count"] == 3 and o["isolated_count"] == 0


# ---------------------------------------------------------------- dangling


def test_dangling_references() -> None:
    data = g(
        (EX.a, EX.p, EX.b),  # b local, never subject -> dangling
        (EX.a, EX.p, EX.c),  # c subject below
        (EX.c, EX.q, Literal("x")),
        (EX.a, EX.p, OTHER.ext),  # external, ignored
        (EX.a, RDF.type, EX.TypeOnly),  # type object ignored
        (EX.a, EX.p, BNode()),  # ignored
    )
    d = run(data)["dangling_references"]
    assert d["distinct_local_objects"] == 2
    assert d["dangling_count"] == 1
    assert d["dangling_rate"] == pytest.approx(0.5)
    assert d["samples"] == [str(EX.b)]


def test_dangling_samples_capped_and_sorted() -> None:
    data = g(*[(EX.a, EX.p, EX[f"o{i:03d}"]) for i in range(50)])
    d = run(data, sample_limit=5)["dangling_references"]
    assert d["dangling_count"] == 50
    assert len(d["samples"]) == 5
    assert d["samples"] == [str(EX[f"o{i:03d}"]) for i in range(5)]


def test_dangling_none_when_no_local_objects() -> None:
    d = run(g((EX.a, EX.p, OTHER.b)))["dangling_references"]
    assert d["distinct_local_objects"] == 0
    assert d["dangling_rate"] is None


def test_dangling_respects_configured_authorities() -> None:
    data = g((EX.a, EX.p, OTHER.b))
    d = run(data, local_authorities=frozenset({"https://other.test"}))["dangling_references"]
    assert d["distinct_local_objects"] == 1 and d["dangling_count"] == 1


# ---------------------------------------------------------------- uri normalization


def U(s: str) -> URIRef:
    return URIRef(s)


def test_normalization_case_port_and_scheme() -> None:
    a, b, c = "http://Example.COM:80/x", "HTTP://example.com/x", "http://example.com/x"
    data = g((U(a), EX.p, U(b)), (U(c), EX.p, U("http://example.com:8080/x")))
    n = run(data)["uri_normalization"]
    assert n["collision_group_count"] == 1
    assert n["colliding_iri_count"] == 3
    assert n["samples"] == [{"normalized": "http://example.com/x", "iris": sorted([a, b, c])}]


def test_normalization_https_default_port_and_http_not_equal_https() -> None:
    data = g(
        (U("https://e.test:443/x"), EX.p, U("https://e.test/x")),
        (U("http://e.test/y"), EX.p, U("https://e.test/y")),
    )
    n = run(data)["uri_normalization"]
    assert n["collision_group_count"] == 1
    assert iri_group(run(data), "https://e.test/x", "https://e.test:443/x")


def test_normalization_non_default_port_distinct() -> None:
    data = g((U("http://e.test:81/x"), EX.p, U("http://e.test/x")))
    assert run(data)["uri_normalization"]["collision_group_count"] == 0
    data = g((U("https://e.test:80/x"), EX.p, U("https://e.test/x")))
    assert run(data)["uri_normalization"]["collision_group_count"] == 0


def test_normalization_dot_segments() -> None:
    data = g((U("http://e.test/a/b/../c"), EX.p, U("http://e.test/a/./c")), (U("http://e.test/a/c"), EX.p, EX.z))
    n = run(data)["uri_normalization"]
    assert n["collision_group_count"] == 1
    assert n["colliding_iri_count"] == 3


def test_normalization_percent_encoding() -> None:
    data = g((U("http://e.test/a%2fb"), EX.p, U("http://e.test/a%2Fb")))
    assert run(data)["uri_normalization"]["collision_group_count"] == 1
    # %7E is unreserved '~'
    data = g((U("http://e.test/%7Efoo"), EX.p, U("http://e.test/~foo")))
    assert run(data)["uri_normalization"]["collision_group_count"] == 1
    # %41 is 'A' unreserved
    data = g((U("http://e.test/%41"), EX.p, U("http://e.test/A")))
    assert run(data)["uri_normalization"]["collision_group_count"] == 1


def test_normalization_reserved_percent_not_decoded() -> None:
    # %2F is a reserved '/', must NOT be decoded into a path separator
    data = g((U("http://e.test/a%2Fb"), EX.p, U("http://e.test/a/b")))
    assert run(data)["uri_normalization"]["collision_group_count"] == 0


def test_normalization_empty_path_is_slash() -> None:
    data = g((U("http://e.test"), EX.p, U("http://e.test/")))
    assert run(data)["uri_normalization"]["collision_group_count"] == 1


def test_normalization_does_not_fold_trailing_slash_or_path_case() -> None:
    data = g(
        (U("http://e.test/a"), EX.p, U("http://e.test/a/")),
        (U("http://e.test/Foo"), EX.p, U("http://e.test/foo")),
    )
    assert run(data)["uri_normalization"]["collision_group_count"] == 0


def test_normalization_includes_predicates_and_ignores_literals_bnodes() -> None:
    data = g(
        (EX.a, U("http://P.test/p"), Literal("http://p.test/p")),
        (EX.a, U("http://p.test/p"), BNode()),
    )
    n = run(data)["uri_normalization"]
    assert n["collision_group_count"] == 1
    assert n["colliding_iri_count"] == 2


def test_normalization_unicode_iris() -> None:
    a, b = "http://E.test/café", "http://e.test/café"
    data = g((U(a), EX.p, U(b)), (U("http://e.test/cafe"), EX.p, EX.z))
    n = run(data)["uri_normalization"]
    assert n["collision_group_count"] == 1
    assert n["samples"][0]["iris"] == sorted([a, b])
    json.dumps(n, ensure_ascii=True)


def test_normalization_samples_capped_sorted_and_counts_full() -> None:
    triples: list[tuple[Any, Any, Any]] = []
    for i in range(30):
        triples.append((U(f"http://H.test/r{i:02d}"), EX.p, U(f"http://h.test/r{i:02d}")))
    n = run(g(*triples), sample_limit=4)["uri_normalization"]
    assert n["collision_group_count"] == 30
    assert n["colliding_iri_count"] == 60
    assert len(n["samples"]) == 4
    keys = [s["normalized"] for s in n["samples"]]
    assert keys == sorted(keys)


def test_sample_limit_zero_gives_empty_samples() -> None:
    data = g((U("http://H.test/a"), EX.p, U("http://h.test/a")))
    p = run(data, sample_limit=0)
    assert p["uri_normalization"]["collision_group_count"] == 1
    assert p["uri_normalization"]["samples"] == []


# ---------------------------------------------------------------- namespace migration


def test_namespace_migration_http_https() -> None:
    data = g((U("http://e.test/ns/Person"), EX.p, U("https://e.test/ns/Person")))
    m = run(data)["namespace_migration"]
    assert m["candidate_group_count"] == 1
    assert m["samples"] == [{"local_name": "Person", "iris": ["http://e.test/ns/Person", "https://e.test/ns/Person"]}]


def test_namespace_migration_host_change_fragment_and_slash() -> None:
    data = g(
        (U("http://old.test/vocab#Thing"), EX.p, U("http://new.test/vocab#Thing")),
        (U("http://old.test/v/Other"), EX.p, U("http://new.test/v/Other")),
    )
    assert run(data)["namespace_migration"]["candidate_group_count"] == 2


def test_namespace_migration_same_namespace_not_reported() -> None:
    data = g(
        (U("http://e.test/a/Thing"), EX.p, U("http://e.test/a/Thing")),
        (U("http://e.test/a/x"), EX.p, U("http://e.test/a/y")),
    )
    assert run(data)["namespace_migration"]["candidate_group_count"] == 0


def test_namespace_migration_different_namespace_same_host_not_reported() -> None:
    # same local name, same host, different path namespace: unrelated vocabularies
    data = g((U("http://e.test/a/Thing"), EX.p, U("http://e.test/b/Thing")))
    assert run(data)["namespace_migration"]["candidate_group_count"] == 0


def test_namespace_migration_different_local_names_not_reported() -> None:
    data = g((U("http://old.test/ns/A"), EX.p, U("http://new.test/ns/B")))
    assert run(data)["namespace_migration"]["candidate_group_count"] == 0


def test_namespace_migration_empty_local_name_ignored() -> None:
    data = g((U("http://old.test/ns/"), EX.p, U("http://new.test/ns/")))
    assert run(data)["namespace_migration"]["candidate_group_count"] == 0


def test_namespace_migration_samples_capped() -> None:
    triples = [(U(f"http://old.test/n/T{i}"), EX.p, U(f"http://new.test/n/T{i}")) for i in range(15)]
    m = run(g(*triples), sample_limit=3)["namespace_migration"]
    assert m["candidate_group_count"] == 15
    assert len(m["samples"]) == 3


# ---------------------------------------------------------------- blank nodes


def test_blank_nodes_stats() -> None:
    b1, b2, b3 = BNode("b1"), BNode("b2"), BNode("b3")
    data = g(
        (EX.a, EX.p, b1),
        (EX.c, EX.p, b1),  # b1 referenced twice
        (EX.a, EX.q, b2),
        (b3, EX.r, Literal("x")),  # unreferenced
    )
    bn = run(data)["blank_nodes"]
    assert bn["count"] == 3
    # nodes: a, c, b1, b2, b3
    assert bn["ratio_of_nodes"] == pytest.approx(3 / 5)
    assert bn["referenced_more_than_once"] == 1
    assert bn["in_degree"]["count"] == 3
    assert bn["in_degree"]["max"] == 2
    assert bn["in_degree"]["min"] == 0
    # per entity: a -> {b1, b2} = 2, c -> {b1} = 1
    assert bn["per_entity"]["count"] == 2
    assert bn["per_entity"]["max"] == 2
    assert bn["per_entity"]["min"] == 1


def test_blank_node_per_entity_counts_distinct_bnodes() -> None:
    b = BNode("b")
    data = g((EX.a, EX.p, b), (EX.a, EX.q, b))
    bn = run(data)["blank_nodes"]
    assert bn["per_entity"]["max"] == 1
    assert bn["in_degree"]["max"] == 2
    assert bn["referenced_more_than_once"] == 1


def test_blank_node_explosion() -> None:
    data = g(*[(EX.a, EX.p, BNode()) for _ in range(500)])
    bn = run(data)["blank_nodes"]
    assert bn["count"] == 500
    assert bn["per_entity"]["max"] == 500
    assert bn["referenced_more_than_once"] == 0


def test_blank_nodes_type_triples_excluded_from_in_degree() -> None:
    b = BNode()
    data = g((EX.a, RDF.type, b))
    bn = run(data)["blank_nodes"]
    assert bn["referenced_more_than_once"] == 0


def test_blank_node_as_subject_not_counted_per_entity() -> None:
    data = g((BNode("s"), EX.p, BNode("o")))
    bn = run(data)["blank_nodes"]
    assert bn["per_entity"]["count"] == 0


# ---------------------------------------------------------------- functional conflicts


def test_functional_conflicts_from_ontology() -> None:
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty), (EX.unused, RDF.type, OWL.FunctionalProperty))
    data = g(
        (EX.a, EX.id, Literal("1")),
        (EX.a, EX.id, Literal("2")),
        (EX.b, EX.id, Literal("1")),
        (EX.c, EX.other, Literal("1")),
        (EX.c, EX.other, Literal("2")),
    )
    f = run(data, onto)["functional_conflicts"]
    assert f == {
        "status": "observed_invalid",
        "declared_property_count": 2,
        "observed_property_count": 1,  # EX.unused is declared functional but never used; EX.other is not functional
        "conflicting_subject_count": 1,
        "samples": [{"property": str(EX.id), "subject": str(EX.a), "values": ["1", "2"]}],
    }


def test_functional_conflicts_distinct_values_only() -> None:
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty))
    data = g((EX.a, EX.id, Literal("1")))  # a set cannot hold duplicates
    f = run(data, onto)["functional_conflicts"]
    assert f["conflicting_subject_count"] == 0


def test_functional_conflicts_literal_vs_iri_values_distinct() -> None:
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty))
    data = g((EX.a, EX.id, Literal("x")), (EX.a, EX.id, EX.x))
    f = run(data, onto)["functional_conflicts"]
    assert f["conflicting_subject_count"] == 1
    assert len(f["samples"][0]["values"]) == 2


def test_functional_conflicts_do_not_treat_identifier_properties_as_functional() -> None:
    # An entity may legitimately carry several identifiers (an old and a new code): the user said "identifier",
    # not "functional". Only the ontology declares functional properties.
    onto = g((EX.fn, RDF.type, OWL.FunctionalProperty))
    data = g((EX.a, EX.ident, Literal("1")), (EX.a, EX.ident, Literal("2")), (EX.a, EX.fn, Literal("x")))
    p = run(data, onto, identifier_properties=frozenset({str(EX.ident)}))
    assert p["functional_conflicts"] == {
        "status": "observed_valid",
        "declared_property_count": 1,
        "observed_property_count": 1,
        "conflicting_subject_count": 0,
        "samples": [],
    }
    # the multi-valued identifier is still not a duplicate: no value is shared by two entities
    assert p["duplicate_identifiers"]["status"] == "observed_valid"
    assert p["duplicate_identifiers"]["duplicate_value_count"] == 0


def test_identifier_that_is_also_functional_is_reported_by_both_checks_as_different_facts() -> None:
    # a holds two values (one entity, two values: a functional conflict); value 1 is also held by b (one value, two
    # entities: a duplicate). Same property, two distinct findings, each stated once.
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty))
    data = g((EX.a, EX.id, Literal("1")), (EX.a, EX.id, Literal("2")), (EX.b, EX.id, Literal("1")))
    p = run(data, onto, identifier_properties=frozenset({str(EX.id)}))
    assert p["functional_conflicts"]["conflicting_subject_count"] == 1
    assert p["functional_conflicts"]["samples"] == [
        {"property": str(EX.id), "subject": str(EX.a), "values": ["1", "2"]}
    ]
    assert p["duplicate_identifiers"]["duplicate_value_count"] == 1
    assert p["duplicate_identifiers"]["samples"] == [
        {"property": str(EX.id), "value": "1", "entities": [str(EX.a), str(EX.b)]}
    ]


def test_functional_conflicts_not_evaluable_without_ontology() -> None:
    expected = {
        "status": "not_evaluable",
        "reason": "no ontology: functional properties are declared there, and identifier properties are not assumed "
        "functional",
    }
    assert run(g((EX.a, EX.p, Literal("1"))))["functional_conflicts"] == expected
    assert run(Graph())["functional_conflicts"] == expected
    # configuring identifier properties does not make the check evaluable
    configured = run(g((EX.a, EX.p, Literal("1"))), None, identifier_properties=frozenset({str(EX.p)}))
    assert configured["functional_conflicts"] == expected


def test_functional_conflicts_ontology_without_functional_props_is_not_applicable() -> None:
    f = run(g((EX.a, EX.p, Literal("1")), (EX.a, EX.p, Literal("2"))), Graph())["functional_conflicts"]
    assert f == {
        "status": "not_applicable",
        "reason": "the ontology declares no owl:FunctionalProperty",
        "declared_property_count": 0,
        "observed_property_count": 0,
        "conflicting_subject_count": 0,
        "samples": [],
    }


def test_functional_conflicts_declared_but_never_used_is_not_observed() -> None:
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty))
    for data in (Graph(), g((EX.a, EX.other, Literal("1")))):
        f = run(data, onto)["functional_conflicts"]
        assert f == {
            "status": "not_observed",
            "reason": "no declared functional property is used in the data",
            "declared_property_count": 1,
            "observed_property_count": 0,
            "conflicting_subject_count": 0,
            "samples": [],
        }


def test_functional_conflicts_multi_valued_non_functional_and_blank_subject() -> None:
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty))
    n = BNode("n")
    data = g(
        (n, EX.id, Literal("1")),
        (n, EX.id, Literal("2")),
        (EX.a, EX.multi, Literal("1")),
        (EX.a, EX.multi, Literal("2")),
    )
    f = run(data, onto)["functional_conflicts"]
    assert f["status"] == "observed_invalid"
    assert f["conflicting_subject_count"] == 1  # the blank node; EX.multi is not functional
    assert f["samples"] == [{"property": str(EX.id), "subject": BlankLabels(data)(n), "values": ["1", "2"]}]


def test_functional_conflicts_single_value_everywhere_is_observed_valid() -> None:
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty))
    f = run(g((EX.a, EX.id, Literal("1")), (EX.b, EX.id, Literal("1"))), onto)["functional_conflicts"]
    assert f["status"] == "observed_valid"
    assert (f["declared_property_count"], f["observed_property_count"]) == (1, 1)


def test_functional_conflicts_samples_capped_and_sorted() -> None:
    onto = g((EX.id, RDF.type, OWL.FunctionalProperty))
    triples: list[tuple[Any, Any, Any]] = []
    for i in range(10):
        triples += [(EX[f"s{i}"], EX.id, Literal("a")), (EX[f"s{i}"], EX.id, Literal("b"))]
    f = run(g(*triples), onto, sample_limit=3)["functional_conflicts"]
    assert f["conflicting_subject_count"] == 10
    assert [s["subject"] for s in f["samples"]] == [str(EX[f"s{i}"]) for i in range(3)]


# ---------------------------------------------------------------- duplicate identifiers


def test_duplicate_identifiers_not_observed_when_no_entity_carries_the_property() -> None:
    # a mistyped identifier property must not read as a clean result
    ident = frozenset({str(EX.id)})
    expected: dict[str, Any] = {
        "status": "not_observed",
        "reason": "no entity carries a configured identifier property",
        "duplicate_value_count": 0,
        "entities_involved": 0,
        "samples": [],
    }
    assert run(Graph(), identifier_properties=ident)["duplicate_identifiers"] == expected
    assert run(g((EX.a, EX.other, Literal("1"))), identifier_properties=ident)["duplicate_identifiers"] == expected


def test_duplicate_identifiers_exact_valid_block_and_multivalued_identifier() -> None:
    # one entity with two distinct identifier values shares nothing
    data = g((EX.a, EX.id, Literal("1")), (EX.a, EX.id, Literal("2")), (EX.b, EX.id, Literal("3")))
    d = run(data, identifier_properties=frozenset({str(EX.id)}))["duplicate_identifiers"]
    assert d == {"status": "observed_valid", "duplicate_value_count": 0, "entities_involved": 0, "samples": []}


def test_duplicate_identifiers_not_evaluable_without_config() -> None:
    d = run(g((EX.a, EX.id, Literal("1"))))["duplicate_identifiers"]
    assert d["status"] == "not_evaluable"
    assert isinstance(d["reason"], str) and d["reason"]


def test_duplicate_identifiers_detected() -> None:
    data = g(
        (EX.a, EX.id, Literal("1")),
        (EX.b, EX.id, Literal("1")),
        (EX.c, EX.id, Literal("1")),
        (EX.d, EX.id, Literal("2")),
        (EX.e, EX.id, Literal("3")),
        (EX.f, EX.id, Literal("3")),
        (EX.g, EX.other, Literal("2")),
    )
    d = run(data, identifier_properties=frozenset({str(EX.id)}))["duplicate_identifiers"]
    assert d["status"] == "observed_invalid"
    assert d["duplicate_value_count"] == 2
    assert d["entities_involved"] == 5
    assert d["samples"] == [
        {"property": str(EX.id), "value": "1", "entities": sorted([str(EX.a), str(EX.b), str(EX.c)])},
        {"property": str(EX.id), "value": "3", "entities": sorted([str(EX.e), str(EX.f)])},
    ]


def test_duplicate_identifiers_same_subject_twice_is_not_duplicate() -> None:
    data = g((EX.a, EX.id, Literal("1")), (EX.a, EX.id2, Literal("1")))
    d = run(data, identifier_properties=frozenset({str(EX.id), str(EX.id2)}))["duplicate_identifiers"]
    assert d["status"] == "observed_valid"
    assert d["duplicate_value_count"] == 0
    assert d["entities_involved"] == 0


def test_duplicate_identifiers_literal_datatypes_distinct_and_blank_subjects() -> None:
    data = g(
        (EX.a, EX.id, Literal("1", datatype=XSD.integer)),
        (EX.b, EX.id, Literal("1")),
        (BNode("x"), EX.id, Literal("z")),
        (BNode("y"), EX.id, Literal("z")),
    )
    d = run(data, identifier_properties=frozenset({str(EX.id)}))["duplicate_identifiers"]
    assert d["duplicate_value_count"] == 1  # only z shared; typed "1" differs from plain "1"
    assert d["entities_involved"] == 2


def test_duplicate_identifiers_samples_capped() -> None:
    triples: list[tuple[Any, Any, Any]] = []
    for i in range(10):
        triples += [(EX[f"a{i}"], EX.id, Literal(f"v{i}")), (EX[f"b{i}"], EX.id, Literal(f"v{i}"))]
    d = run(g(*triples), identifier_properties=frozenset({str(EX.id)}), sample_limit=2)["duplicate_identifiers"]
    assert d["duplicate_value_count"] == 10
    assert d["entities_involved"] == 20
    assert d["samples"] == [
        {"property": str(EX.id), "value": f"v{i}", "entities": [str(EX[f"a{i}"]), str(EX[f"b{i}"])]} for i in range(2)
    ]


# ---------------------------------------------------------------- fingerprint duplicates


def test_fingerprint_not_observed_when_no_entity_carries_a_fingerprint_property() -> None:
    expected: dict[str, Any] = {
        "status": "not_observed",
        "reason": "no entity carries a configured fingerprint property",
        "group_count": 0,
        "entities_involved": 0,
        "entities_with_incomplete_fingerprint": 0,
        "samples": [],
    }
    props = frozenset({str(EX.name)})
    assert run(Graph(), fingerprint_properties=props)["fingerprint_duplicates"] == expected
    other = g((EX.a, EX.other, Literal("x")), (EX.a, RDF.type, EX.C))
    assert run(other, fingerprint_properties=props)["fingerprint_duplicates"] == expected


def test_fingerprint_incomplete_counts_entities_with_some_property_and_not_those_with_none() -> None:
    props = frozenset({str(EX.name), str(EX.born)})
    n = BNode("n")
    data = g(
        (EX.only_name, EX.name, Literal("x")),  # some, not all: counted
        (EX.blank_born, EX.name, Literal("y")),
        (EX.blank_born, EX.born, Literal("   ")),  # property present but nothing usable: counted
        (n, EX.born, Literal("1990")),  # blank-node entity with some: counted
        (EX.none, EX.other, Literal("z")),  # no fingerprint property at all: not counted
        (EX.complete, EX.name, Literal("w")),
        (EX.complete, EX.born, Literal("2000")),
    )
    d = run(data, fingerprint_properties=props)["fingerprint_duplicates"]
    assert d["status"] == "observed_valid"
    assert d["entities_with_incomplete_fingerprint"] == 3
    assert d["group_count"] == 0


def test_fingerprint_not_evaluable_without_config() -> None:
    d = run(g((EX.a, EX.name, Literal("x"))))["fingerprint_duplicates"]
    assert d["status"] == "not_evaluable"
    assert isinstance(d["reason"], str) and d["reason"]


def test_fingerprint_duplicates_normalization() -> None:
    props = frozenset({str(EX.name), str(EX.born)})
    data = g(
        (EX.a, EX.name, Literal("  Jean   DUPONT ")),
        (EX.a, EX.born, Literal("1990")),
        (EX.b, EX.name, Literal("jean dupont")),
        (EX.b, EX.born, Literal("1990")),
        (EX.c, EX.name, Literal("jean dupont")),  # lacks born
        (EX.d, EX.name, Literal("Jean Dupont")),
        (EX.d, EX.born, Literal("1991")),  # differs
        (EX.e, EX.unrelated, Literal("x")),  # lacks all
    )
    d = run(data, fingerprint_properties=props)["fingerprint_duplicates"]
    assert d["status"] == "observed_invalid"
    assert d["group_count"] == 1
    assert d["entities_involved"] == 2
    # c lacks born; e has no fingerprint property at all. Entities considered are
    # subjects having at least one fingerprint property, so c is counted, e is not.
    assert d["entities_with_incomplete_fingerprint"] == 1
    assert d == {
        "status": "observed_invalid",
        "group_count": 1,
        "entities_involved": 2,
        "entities_with_incomplete_fingerprint": 1,
        "samples": [{"fingerprint": ["1990", "jean dupont"], "entities": [str(EX.a), str(EX.b)]}],
    }


def test_fingerprint_nfkc_and_casefold() -> None:
    props = frozenset({str(EX.name)})
    data = g(
        (EX.a, EX.name, Literal("ＡＢＣ")),  # fullwidth
        (EX.b, EX.name, Literal("abc")),
        (EX.c, EX.name, Literal("Straße")),
        (EX.d, EX.name, Literal("STRASSE")),
    )
    d = run(data, fingerprint_properties=props)["fingerprint_duplicates"]
    assert d["group_count"] == 2
    assert d["entities_involved"] == 4


def test_fingerprint_multivalued_property_is_order_independent() -> None:
    props = frozenset({str(EX.name)})
    data = g(
        (EX.a, EX.name, Literal("x")),
        (EX.a, EX.name, Literal("y")),
        (EX.b, EX.name, Literal("Y")),
        (EX.b, EX.name, Literal("X")),
    )
    d = run(data, fingerprint_properties=props)["fingerprint_duplicates"]
    assert d["group_count"] == 1 and d["entities_involved"] == 2


def test_fingerprint_empty_after_normalization_is_excluded() -> None:
    props = frozenset({str(EX.name)})
    data = g((EX.a, EX.name, Literal("   ")), (EX.b, EX.name, Literal("")))
    d = run(data, fingerprint_properties=props)["fingerprint_duplicates"]
    assert d["status"] == "observed_valid"
    assert d["group_count"] == 0
    assert d["entities_involved"] == 0


def test_fingerprint_samples_capped_and_deterministic() -> None:
    props = frozenset({str(EX.name)})
    triples: list[tuple[Any, Any, Any]] = []
    for i in range(10):
        triples += [(EX[f"a{i}"], EX.name, Literal(f"n{i}")), (EX[f"b{i}"], EX.name, Literal(f"N{i}"))]
    d1 = run(g(*triples), fingerprint_properties=props, sample_limit=3)["fingerprint_duplicates"]
    d2 = run(g(*reversed(triples)), fingerprint_properties=props, sample_limit=3)["fingerprint_duplicates"]
    assert d1["group_count"] == 10
    assert d1["samples"] == [
        {"fingerprint": [f"n{i}"], "entities": [str(EX[f"a{i}"]), str(EX[f"b{i}"])]} for i in range(3)
    ]
    assert d1 == d2
    json.dumps(d1)


def test_fingerprint_ignores_type_only_entities() -> None:
    props = frozenset({str(EX.name)})
    data = g((EX.a, RDF.type, EX.C), (EX.b, RDF.type, EX.C))
    d = run(data, fingerprint_properties=props)["fingerprint_duplicates"]
    assert d["group_count"] == 0
