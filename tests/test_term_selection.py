"""The comparison gate must distinguish term policies from changes in the data."""

import json
from pathlib import Path
from typing import Any

import pytest
from rdflib import OWL, RDF, Graph, Literal

from ontolint_profile import profile_population
from ontolint_profile.cli import main
from ontolint_profile.diff import check_comparable, diff_profiles
from ontolint_profile.population import ProfileOptions
from tests.conftest import EX, graph


def _profile(options: ProfileOptions) -> dict[str, Any]:
    ontology = graph((EX.P, RDF.type, OWL.Class), (EX.Q, RDF.type, OWL.Class), (EX.Q, OWL.deprecated, Literal(True)))
    return profile_population(ontology, Graph(), options=options).as_dict()


@pytest.mark.parametrize(
    ("options", "unused"),
    [
        (ProfileOptions(abstract_terms=frozenset({str(EX.P)})), ()),
        (ProfileOptions(include_deprecated=True), (str(EX.P), str(EX.Q))),
    ],
)
def test_term_policy_changes_are_not_data_changes(options: ProfileOptions, unused: tuple[str, ...]) -> None:
    before, after = _profile(ProfileOptions()), _profile(options)
    assert before["unused_classes"] == (str(EX.P),)
    assert after["unused_classes"] == unused
    result = diff_profiles(before, after)
    assert not result["comparable"]
    assert result["changes"] is None
    assert result["reasons"] == ["term_selection differs"]
    assert diff_profiles(before, after, force=True)["forced"]


def test_cli_records_sorted_unique_terms_even_without_inventory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ontology, data = tmp_path / "o.ttl", tmp_path / "d.ttl"
    graph((EX.P, RDF.type, OWL.Class)).serialize(ontology, format="turtle")
    graph((EX.a, RDF.type, EX.C)).serialize(data, format="turtle")
    args = ["population", "--ontology", str(ontology), "--data", str(data), "--no-terms", "--include-deprecated"]
    for term in (EX.Q, EX.P, EX.Q):
        args.extend(["--abstract-term", str(term)])
    assert main(args) == 0
    profile = json.loads(capsys.readouterr().out)
    assert profile["context"]["term_selection"] == {
        "include_deprecated": True,
        "abstract_terms": [str(EX.P), str(EX.Q)],
    }


def test_missing_legacy_policy_is_not_assumed_to_be_the_default() -> None:
    current, legacy = _profile(ProfileOptions()), _profile(ProfileOptions())
    assert legacy["context"].pop("term_selection") == {"include_deprecated": False, "abstract_terms": []}
    for left, right in ((current, legacy), (legacy, current)):
        check = check_comparable(left, right)
        assert check["comparable"]
        assert any("term_selection" in w for w in check["warnings"])
    assert check_comparable(legacy, legacy)["comparable"]


def test_top_k_does_not_change_term_selection() -> None:
    before, after = _profile(ProfileOptions()), _profile(ProfileOptions(top_k=1))
    assert check_comparable(before, after)["comparable"]
    assert before["context"]["term_selection"] == after["context"]["term_selection"]
