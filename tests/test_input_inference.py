"""Inferred data must never be reported as asserted (docs/population-metrics.md, "inferred into asserted").

The profiler cannot tell from a graph whether a reasoner already wrote entailed triples into it, so the input's
status is a declaration: ``--input-inference`` for a file, the adapter's ``inference`` for a live store. Absent a
declaration it is ``unknown``, and ``context.data_status`` says so instead of claiming ``asserted``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from rdflib import Graph

from ontolint_profile import ProfileOptions, profile_files, profile_population, profile_snapshot
from ontolint_profile.adapters.base import Inference, SnapshotDeclaration
from ontolint_profile.cli import main
from ontolint_profile.diff import check_comparable
from ontolint_profile.pipeline import profile_files_as_profile, text_report
from ontolint_profile.population import ObservationContext, data_status
from tests.conftest import EX, graph

ONTOLOGY = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n<https://example.test/Person> a owl:Class .\n"
DATA = "<https://example.test/a> a <https://example.test/Person> .\n"
TRIG = "<https://example.test/g1> { <https://example.test/a> a <https://example.test/Person> . }\n"
FIXED = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    paths = {"onto": tmp_path / "o.ttl", "data": tmp_path / "d.ttl", "trig": tmp_path / "d.trig"}
    paths["onto"].write_text(ONTOLOGY)
    paths["data"].write_text(DATA)
    paths["trig"].write_text(TRIG)
    return paths


@pytest.mark.parametrize(
    ("declared", "mode", "expected"),
    [
        ("none", "asserted", "asserted"),
        ("none", "rdfs", "asserted_and_inferred"),
        ("materialized", "asserted", "materialized"),
        ("materialized", "rdfs", "materialized_and_inferred"),
        ("unknown", "asserted", "unknown"),
        ("unknown", "rdfs", "unknown_and_inferred"),
    ],
)
def test_data_status_composes_the_input_status_and_the_profilers_reasoning(
    declared: str, mode: str, expected: str
) -> None:
    assert data_status(declared, mode) == expected  # type: ignore[arg-type]


def test_an_unsupported_declaration_is_refused() -> None:
    with pytest.raises(ValueError, match="unsupported input inference"):
        data_status("partly", "asserted")  # type: ignore[arg-type]


def test_an_undeclared_file_is_unknown_not_asserted(files: dict[str, Path]) -> None:
    ctx = profile_files(files["onto"], files["data"], observed_at=FIXED)["context"]
    assert (ctx["input_inference"], ctx["data_status"]) == ("unknown", "unknown")


@pytest.mark.parametrize(("declared", "status"), [("none", "asserted"), ("materialized", "materialized")])
def test_a_file_declaration_is_recorded(files: dict[str, Path], declared: str, status: str) -> None:
    options = ProfileOptions(input_inference=declared)  # type: ignore[arg-type]
    ctx = profile_files(files["onto"], files["data"], observed_at=FIXED, options=options)["context"]
    assert (ctx["input_inference"], ctx["data_status"]) == (declared, status)


def test_conflicting_declarations_in_context_and_options_are_an_error() -> None:
    context = ObservationContext(input_inference="materialized")
    with pytest.raises(ValueError, match="declared twice"):
        profile_population(Graph(), Graph(), context=context, options=ProfileOptions(input_inference="none"))
    same = profile_population(Graph(), Graph(), context=context, options=ProfileOptions(input_inference="materialized"))
    assert same.context["data_status"] == "materialized"


class _Adapter:
    def __init__(self, inference: Inference) -> None:
        self.inference: Inference = inference

    def fetch(self) -> tuple[Graph, SnapshotDeclaration]:
        declaration = SnapshotDeclaration(
            adapter="fake",
            endpoint="https://store.test/sparql",
            pagination={},
            consistency="none_guaranteed",
            inference=self.inference,
            timeout_s=1.0,
            sampling=None,
            completeness="complete",
            named_graph=None,
            started_at="2026-01-01T00:00:00+00:00",
            finished_at="2026-01-01T00:00:01+00:00",
            triples_fetched=1,
        )
        return graph((EX.a, EX.p, EX.b)), declaration


@pytest.mark.parametrize(
    ("inference", "recorded", "status"),
    [
        ("store_inference_enabled", "materialized", "materialized"),  # used to be reported as "asserted"
        ("none", "none", "asserted"),
        ("unknown", "unknown", "unknown"),  # the adapter's default: used to be reported as "asserted"
    ],
)
def test_a_live_store_records_what_its_adapter_declared(
    files: dict[str, Path], inference: Inference, recorded: str, status: str
) -> None:
    ctx = profile_snapshot(files["onto"], _Adapter(inference), observed_at=FIXED).context
    assert ctx["snapshot"]["inference"] == inference
    assert (ctx["input_inference"], ctx["data_status"]) == (recorded, status)


def test_a_live_store_refuses_a_file_declaration(files: dict[str, Path]) -> None:
    with pytest.raises(ValueError, match="--sparql-inference"):
        profile_snapshot(files["onto"], _Adapter("none"), options=ProfileOptions(input_inference="none"))


def test_diff_refuses_to_compare_materialized_with_asserted_data(files: dict[str, Path]) -> None:
    asserted = profile_files(files["onto"], files["data"], options=ProfileOptions(input_inference="none"))
    materialized = profile_files(files["onto"], files["data"], options=ProfileOptions(input_inference="materialized"))
    check = check_comparable(asserted, materialized)
    assert check["comparable"] is False
    assert "data_status differs: 'asserted' vs 'materialized'" in check["reasons"]


def test_each_named_graph_inherits_the_declaration(files: dict[str, Path]) -> None:
    options = ProfileOptions(input_inference="materialized")
    out = profile_files(files["onto"], files["trig"], observed_at=FIXED, options=options)
    assert out["context"]["data_status"] == "materialized"
    for entry in out["provenance"]["graphs"].values():
        assert entry["profile"]["context"]["data_status"] == "materialized"


def test_the_text_report_states_the_input_status(files: dict[str, Path]) -> None:
    text = text_report(profile_files_as_profile(files["onto"], files["data"], observed_at=FIXED))
    assert "input inference (declared, not detected): unknown; data status: unknown" in text


def test_cli_flag(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["population", "--ontology", str(files["onto"]), "--data", str(files["data"])]
    assert main([*argv, "--input-inference", "materialized", "--reasoning", "rdfs"]) == 0
    ctx = json.loads(capsys.readouterr().out)["context"]
    assert (ctx["input_inference"], ctx["data_status"]) == ("materialized", "materialized_and_inferred")


def test_cli_refuses_the_file_flag_with_a_live_store(
    files: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["population", "--ontology", str(files["onto"]), "--sparql", "https://store.test/sparql"]
    assert main([*argv, "--input-inference", "none"]) == 2
    assert "--sparql-inference" in capsys.readouterr().err


def test_cli_rejects_an_unknown_value(files: dict[str, Path]) -> None:
    argv = ["population", "--ontology", str(files["onto"]), "--data", str(files["data"])]
    with pytest.raises(SystemExit) as exit_info:
        main([*argv, "--input-inference", "partly"])
    assert exit_info.value.code == 2


def test_an_unsupported_option_is_refused_before_profiling() -> None:
    with pytest.raises(ValueError, match="unsupported input inference"):
        profile_population(Graph(), Graph(), options=ProfileOptions(input_inference="partly"))  # type: ignore[arg-type]


def test_an_unsupported_context_value_is_refused() -> None:
    context = ObservationContext(input_inference="partly")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unsupported input inference"):
        profile_population(Graph(), Graph(), context=context)


def test_a_live_store_refuses_an_adapter_declaration_outside_the_contract(files: dict[str, Path]) -> None:
    with pytest.raises(ValueError, match="unsupported inference 'partly'"):
        profile_snapshot(files["onto"], _Adapter("partly"))  # type: ignore[arg-type]


def test_diff_gates_on_the_declaration_itself(files: dict[str, Path]) -> None:
    before = profile_files(files["onto"], files["data"], options=ProfileOptions(input_inference="none"))
    after = json.loads(json.dumps(before))
    after["context"]["input_inference"] = "materialized"  # data_status left as is: the fields disagree
    check = check_comparable(before, after)
    assert check["comparable"] is False
    assert "input_inference differs: 'none' vs 'materialized'" in check["reasons"]


def test_two_undeclared_profiles_stay_comparable(files: dict[str, Path]) -> None:
    before = profile_files(files["onto"], files["data"], observed_at=FIXED)
    after = profile_files(files["onto"], files["data"], observed_at=FIXED)
    assert check_comparable(before, after)["comparable"] is True


def test_named_graph_profiles_compose_the_declaration_with_rdfs(files: dict[str, Path]) -> None:
    options = ProfileOptions(input_inference="none", reasoning="rdfs")
    out = profile_files(files["onto"], files["trig"], observed_at=FIXED, options=options)
    assert out["context"]["data_status"] == "asserted_and_inferred"
    for entry in out["provenance"]["graphs"].values():
        ctx = entry["profile"]["context"]
        assert (ctx["input_inference"], ctx["data_status"]) == ("none", "asserted_and_inferred")
