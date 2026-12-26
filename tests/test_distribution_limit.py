"""`--distribution-limit`: one cap for every capped distribution (#25)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from rdflib import OWL, RDF, Graph, Literal, Namespace

from ontolint_profile import profile_population
from ontolint_profile.cli import main
from ontolint_profile.diff import diff_profiles
from ontolint_profile.identity import profile_identity
from ontolint_profile.population import ProfileOptions

EX = Namespace("https://example.test/")
CLASSES = 12


def _graphs() -> tuple[Graph, Graph]:
    """One property used by CLASSES classes, towards CLASSES namespaces and authorities."""
    ontology, data = Graph(), Graph()
    for index in range(CLASSES):
        ontology.add((EX[f"C{index:02}"], RDF.type, OWL.Class))
        subject = EX[f"s{index}"]
        data.add((subject, RDF.type, EX[f"C{index:02}"]))
        data.add((subject, EX.p, Namespace(f"https://h{index:02}.test/")["x"]))
    return ontology, data


def _lists(limit: int) -> list[tuple[list[dict[str, Any]], int, bool]]:
    """Every capped distribution as (entries, other, truncated)."""
    ontology, data = _graphs()
    result = profile_population(ontology, data, options=ProfileOptions(distribution_limit=limit)).as_dict()
    assert result["context"]["distribution_limit"] == limit
    term = next(t for t in result["terms"] if t["term"] == str(EX.p))
    links = profile_identity(data, distribution_limit=limit)["links"]
    subjects, objects = term["subject_types"], term["object_types"]
    return [
        (subjects["classes"], subjects["other"], subjects["truncated"]),
        (objects["classes"], objects["other"], objects["truncated"]),
        (term["object_namespaces"], term["object_namespaces_other"], term["object_namespaces_truncated"]),
        (links["external_authorities"], links["external_authorities_other"], links["external_authorities_truncated"]),
    ]


@pytest.mark.parametrize("limit", [0, 1, CLASSES - 1, CLASSES, CLASSES + 1])
def test_every_capped_distribution_follows_the_limit(limit: int) -> None:
    subjects, objects, *others = _lists(limit)
    # The objects of `p` are untyped, so their class list is empty and nothing is cut.
    assert (objects[0], objects[1], objects[2]) == ([], 0, False)
    for entries, other, truncated in (subjects, *others):
        assert len(entries) == min(limit, CLASSES)
        assert other == CLASSES - len(entries)
        assert truncated is (other > 0)


def test_the_cut_keeps_the_first_entries_in_a_stable_order() -> None:
    full = _lists(CLASSES)
    for (short, _, _), (entries, _, _) in zip(_lists(3), full, strict=True):
        assert short == entries[:3]


def test_a_negative_limit_is_refused() -> None:
    with pytest.raises(ValueError, match="distribution_limit"):
        profile_population(Graph(), Graph(), options=ProfileOptions(distribution_limit=-1))
    with pytest.raises(ValueError, match="distribution_limit"):
        profile_identity(Graph(), distribution_limit=-1)


def test_the_command_line_option_reaches_terms_and_identity(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ontology, data = _graphs()
    data.add((EX.s0, EX.name, Literal("a")))
    paths = [tmp_path / "o.ttl", tmp_path / "d.ttl"]
    ontology.serialize(paths[0], format="turtle")
    data.serialize(paths[1], format="turtle")
    arguments = ["population", "--ontology", str(paths[0]), "--data", str(paths[1]), "--identity"]
    assert main([*arguments, "--distribution-limit", "2"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["context"]["distribution_limit"] == 2
    assert len(result["identity"]["links"]["external_authorities"]) == 2
    term = next(t for t in result["terms"] if t["term"] == str(EX.p))
    assert len(term["subject_types"]["classes"]) == 2


def _warnings(before: int | None, after: int | None) -> list[str]:
    ontology, data = _graphs()
    profiles = []
    for limit in (before, after):
        profile = profile_population(ontology, data, options=ProfileOptions(distribution_limit=limit or 10)).as_dict()
        if limit is None:
            del profile["context"]["distribution_limit"]
        profiles.append(profile)
    result = diff_profiles(*profiles)
    assert result["comparable"] is True
    return [w for w in result["warnings"] if w.startswith("distribution limit")]


def test_diff_warns_only_when_the_limits_really_differ() -> None:
    assert _warnings(10, 10) == []
    assert _warnings(10, 3) == ["distribution limit differs: 10 vs 3"]
    # A 0.3.0 profile has no such key, and cut at 10.
    assert _warnings(None, 10) == []
    assert _warnings(None, 3) == ["distribution limit differs: 10 vs 3"]
