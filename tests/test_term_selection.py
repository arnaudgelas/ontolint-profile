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
    ("options", "unused", "reason"),
    [
        (
            ProfileOptions(abstract_terms=frozenset({str(EX.P)})),
            (),
            "term_selection.abstract_terms differs: 1 added, 0 removed",
        ),
        (
            ProfileOptions(include_deprecated=True),
            (str(EX.P), str(EX.Q)),
            "term_selection.include_deprecated differs",
        ),
    ],
)
def test_term_policy_changes_are_not_data_changes(
    options: ProfileOptions, unused: tuple[str, ...], reason: str
) -> None:
    before, after = _profile(ProfileOptions()), _profile(options)
    assert before["unused_classes"] == (str(EX.P),)
    assert after["unused_classes"] == unused
    result = diff_profiles(before, after)
    assert not result["comparable"]
    assert result["changes"] is None
    assert result["reasons"] == [reason]
    assert diff_profiles(before, after, force=True)["forced"]


def test_term_selection_reports_both_changes_without_listing_iris() -> None:
    before = _profile(ProfileOptions(abstract_terms=frozenset({str(EX.P), str(EX.Q)})))
    after = _profile(
        ProfileOptions(abstract_terms=frozenset({str(EX.Q), str(EX.R), str(EX.S)}), include_deprecated=True)
    )
    assert diff_profiles(before, after)["reasons"] == [
        "term_selection.abstract_terms differs: 2 added, 1 removed",
        "term_selection.include_deprecated differs",
    ]
    assert diff_profiles(after, before, force=True)["reasons"] == [
        "term_selection.abstract_terms differs: 1 added, 2 removed",
        "term_selection.include_deprecated differs",
    ]


_UNRECOGNIZED: list[object] = [None, {"future_option": True}, {"abstract_terms": [{}]}]


@pytest.mark.parametrize("policy", _UNRECOGNIZED)
def test_unrecognized_term_selection_still_blocks_comparison(policy: object) -> None:
    before, after = _profile(ProfileOptions()), _profile(ProfileOptions())
    after["context"]["term_selection"] = policy
    assert diff_profiles(before, after) == {"comparable": False, "reasons": ["term_selection differs"], "changes": None}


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


@pytest.mark.parametrize("legacy_first", [False, True])
@pytest.mark.parametrize("legacy_options", [ProfileOptions(), ProfileOptions(include_deprecated=True)])
def test_one_missing_legacy_policy_blocks_comparison(legacy_first: bool, legacy_options: ProfileOptions) -> None:
    current, legacy = _profile(ProfileOptions()), _profile(legacy_options)
    assert current["context"]["term_selection"] == {"include_deprecated": False, "abstract_terms": []}
    legacy["context"].pop("term_selection")
    before, after = (legacy, current) if legacy_first else (current, legacy)
    check = check_comparable(before, after)
    reason = "term_selection missing from one profile"
    warning = f"{reason}: term eligibility cannot be verified"
    assert check["comparable"] is False
    assert check["reasons"] == [reason]
    assert warning in check["warnings"]
    assert diff_profiles(before, after) == {"comparable": False, "reasons": [reason], "changes": None}

    forced = diff_profiles(before, after, force=True)
    assert forced["comparable"] is True
    assert forced["forced"] is True
    assert forced["reasons"] == [reason]
    assert warning in forced["warnings"]
    assert "changes" not in forced
    assert forced["growth"]["graph"]["triples"]["delta"] == 0


def test_two_missing_legacy_policies_preserve_backward_compatibility() -> None:
    before, after = _profile(ProfileOptions()), _profile(ProfileOptions(include_deprecated=True))
    before["context"].pop("term_selection")
    after["context"].pop("term_selection")
    assert before["unused_classes"] != after["unused_classes"]
    check = check_comparable(before, after)
    # Neither policy is known: this preserves compatibility, not verified policy equality.
    assert check["comparable"] is True
    assert check["reasons"] == []
    assert not any("term_selection" in w for w in check["warnings"])
    result = diff_profiles(before, after)
    assert result["comparable"] is True
    assert result["forced"] is False
    assert result["reasons"] == []
    assert "changes" not in result
    assert not any("term_selection" in w for w in result["warnings"])
    assert result["growth"]["graph"]["triples"]["delta"] == 0


def test_cli_diff_mixed_legacy_policy(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    current, legacy = _profile(ProfileOptions()), _profile(ProfileOptions(include_deprecated=True))
    legacy["context"].pop("term_selection")
    before, after = tmp_path / "current.json", tmp_path / "legacy.json"
    before.write_text(json.dumps(current))
    after.write_text(json.dumps(legacy))
    args = ["diff", str(before), str(after)]
    reason = "term_selection missing from one profile"
    assert main(args) == 3
    assert json.loads(capsys.readouterr().out) == {"comparable": False, "reasons": [reason], "changes": None}
    assert main([*args, "--force"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["comparable"] is True
    assert result["forced"] is True
    assert result["reasons"] == [reason]
    assert f"{reason}: term eligibility cannot be verified" in result["warnings"]
    assert result["growth"]["graph"]["triples"]["delta"] == 0


def test_top_k_does_not_change_term_selection() -> None:
    before, after = _profile(ProfileOptions()), _profile(ProfileOptions(top_k=1))
    assert check_comparable(before, after)["comparable"]
    assert before["context"]["term_selection"] == after["context"]["term_selection"]
