"""The lexical reading changes metric values, so a profile records it and ``diff`` refuses to mix readings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from rdflib import Graph

from ontolint_profile import ProfileOptions, profile_files, profile_population
from ontolint_profile.diff import check_comparable

_DATA = '@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n<http://e.test/a> <http://e.test/p> "inf"^^xsd:double .\n'


def _caller(*, exact: bool) -> dict[str, Any]:
    data = Graph().parse(data=_DATA, format="turtle")
    return profile_population(Graph(), data, options=ProfileOptions(exact_lexical_forms=exact)).as_dict()


def test_context_says_which_reading_produced_the_numbers() -> None:
    assert _caller(exact=False)["context"]["lexical_validation"] == "lenient"
    assert _caller(exact=True)["context"]["lexical_validation"] == "exact"


def test_profiles_read_differently_are_not_comparable() -> None:
    lenient, exact = _caller(exact=False), _caller(exact=True)
    count = ("semantic", "literals", "invalid_lexical_form_count")
    assert lenient[count[0]][count[1]][count[2]] != exact[count[0]][count[1]][count[2]]
    result = check_comparable(lenient, exact)
    assert not result["comparable"]
    assert "lexical_validation differs: 'lenient' vs 'exact'" in result["reasons"]


@pytest.mark.parametrize("stripped", ["before", "after", "both"])
def test_a_profile_that_does_not_say_is_refused(stripped: str) -> None:
    before, after = _caller(exact=False), _caller(exact=False)
    assert check_comparable(before, after)["comparable"]
    for name, profile in (("before", before), ("after", after)):
        if stripped in (name, "both"):
            del profile["context"]["lexical_validation"]
    result = check_comparable(before, after)
    assert not result["comparable"]
    assert "context field lexical_validation missing" in result["reasons"]


def test_files_record_the_effective_reading_not_the_callers_option(tmp_path: Path) -> None:
    ontology, data = tmp_path / "o.ttl", tmp_path / "d.trig"
    ontology.write_text("", encoding="utf-8")
    data.write_text(
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
        '<http://e.test/g> { <http://e.test/a> <http://e.test/p> "inf"^^xsd:double . }\n',
        encoding="utf-8",
    )
    profile = profile_files(ontology, data, options=ProfileOptions(exact_lexical_forms=False))
    assert profile["context"]["lexical_validation"] == "exact"
    assert profile["provenance"] is not None
    for graph in profile["provenance"]["graphs"].values():
        assert graph["profile"]["context"]["lexical_validation"] == "exact"
