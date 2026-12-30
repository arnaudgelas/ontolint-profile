"""Phases 3-5 wiring: named graphs, shapes, manifests, diff/regression, live SPARQL."""

import json
from pathlib import Path

import pytest

from ontolint_profile import ProfileOptions, profile_files
from ontolint_profile.cli import main
from tests.conftest import Fake

G_CRM = "https://g.test/crm"
G_REG = "https://g.test/reg"
ONTOLOGY = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix e: <https://e.test/> .\n"
    "e:P a owl:Class . e:n a owl:DatatypeProperty .\n"
)
TRIG = (
    "@prefix e: <https://e.test/> .\n"
    f'<{G_CRM}> {{ e:a a e:P . e:a e:n "x" . }}\n'
    f"<{G_REG}> {{ e:b a e:P . e:b e:z e:a . }}\n"
)
TURTLE = '@prefix e: <https://e.test/> .\ne:a a e:P ; e:n "x" .\ne:b a e:P ; e:z e:a .\n'
SHAPES = (
    "@prefix sh: <http://www.w3.org/ns/shacl#> .\n@prefix e: <https://e.test/> .\n"
    "e:PShape a sh:NodeShape ; sh:targetClass e:P ; sh:property [ sh:path e:n ; sh:minCount 1 ] .\n"
    "e:GhostShape a sh:NodeShape ; sh:targetClass e:Nope ; sh:property [ sh:path e:n ; sh:minCount 1 ] .\n"
)
MANIFEST = {
    "pipeline_version": "p1",
    "mapping_version": "m1",
    "sources": [
        {"name": "crm", "records_read": 10, "records_accepted": 9, "records_rejected": 1, "triples_generated": 2},
        {"name": "registry", "records_read": 5, "records_accepted": 5, "records_rejected": 0, "triples_generated": 2},
    ],
}
SOURCE_MAP = {G_CRM: "crm", G_REG: "registry"}


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    paths = {
        "onto": tmp_path / "o.ttl",
        "trig": tmp_path / "d.trig",
        "ttl": tmp_path / "d.ttl",
        "shapes": tmp_path / "s.ttl",
        "manifest": tmp_path / "m.json",
    }
    paths["onto"].write_text(ONTOLOGY)
    paths["trig"].write_text(TRIG)
    paths["ttl"].write_text(TURTLE)
    paths["shapes"].write_text(SHAPES)
    paths["manifest"].write_text(json.dumps(MANIFEST))
    return paths


def test_named_graph_input_is_profiled_as_union_with_provenance(files: dict[str, Path]) -> None:
    out = profile_files(files["onto"], files["trig"], options=ProfileOptions(source_map=SOURCE_MAP))
    assert out["context"]["named_graph_scope"] == "named_graphs"
    assert out["graph"]["triples"] == 4
    prov = out["provenance"]
    assert prov["graph_count"] == 2
    assert set(prov["sources"]) == {"crm", "registry"}
    assert prov["sources"]["crm"]["triples"] == 2


def test_unmapped_named_graphs_are_unattributed_not_guessed(files: dict[str, Path]) -> None:
    out = profile_files(files["onto"], files["trig"])
    assert set(out["provenance"]["sources"]) == {"unattributed"}


def test_plain_turtle_has_no_provenance_section(files: dict[str, Path]) -> None:
    out = profile_files(files["onto"], files["ttl"])
    assert out["provenance"] is None
    assert out["shapes"] is None
    assert out["manifest"] is None
    assert out["context"]["named_graph_scope"] == "single_graph"


def test_shapes_section_marks_zero_target_shape_unobserved(files: dict[str, Path]) -> None:
    out = profile_files(files["onto"], files["ttl"], options=ProfileOptions(shapes_path=files["shapes"]))
    shapes = out["shapes"]
    assert shapes["graph"]["violation_result_count"] >= 1  # e:b lacks e:n
    ghost = next(v for k, v in shapes["shapes"].items() if k.endswith("GhostShape"))
    assert ghost["status"] == "not_observed"
    assert shapes["graph"]["shape_coverage_rate"] is not None
    assert shapes["graph"]["shape_coverage_rate"] < 1


def test_manifest_summary_and_reconciliation_with_named_graphs(files: dict[str, Path]) -> None:
    out = profile_files(
        files["onto"],
        files["trig"],
        options=ProfileOptions(source_map=SOURCE_MAP, manifest_path=files["manifest"]),
    )
    manifest = out["manifest"]
    assert manifest["summary"]["sources"]["crm"]["acceptance_rate"] == pytest.approx(0.9)
    assert manifest["reconciliation"]["crm"]["relation"] == "matches"


def test_manifest_without_named_graphs_is_not_reconciled(files: dict[str, Path]) -> None:
    out = profile_files(files["onto"], files["ttl"], options=ProfileOptions(manifest_path=files["manifest"]))
    assert out["manifest"]["summary"]["pooled"]
    assert out["manifest"]["reconciliation"] is None  # no per-source observation to compare with


def test_cli_rejects_invalid_manifest_cleanly(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    files["manifest"].write_text(json.dumps({"sources": [{"name": "x", "records_read": -1}]}))
    code = main(
        [
            "population",
            "--ontology",
            str(files["onto"]),
            "--data",
            str(files["ttl"]),
            "--manifest",
            str(files["manifest"]),
        ]
    )
    assert code == 2
    assert "error:" in capsys.readouterr().err


def test_cli_source_map_flag(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    args = ["population", "--ontology", str(files["onto"]), "--data", str(files["trig"])]
    args += ["--source-map", f"{G_CRM}=crm", "--source-map", f"{G_REG}=registry"]
    assert main(args) == 0
    assert set(json.loads(capsys.readouterr().out)["provenance"]["sources"]) == {"crm", "registry"}


def test_cli_rejects_malformed_source_map(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    args = ["population", "--ontology", str(files["onto"]), "--data", str(files["ttl"]), "--source-map", "nonsense"]
    assert main(args) == 2
    assert "source-map" in capsys.readouterr().err


def _profile_to(path: Path, files: dict[str, Path], capsys: pytest.CaptureFixture[str], *extra: str) -> None:
    assert main(["population", "--ontology", str(files["onto"]), "--data", str(files["ttl"]), *extra]) == 0
    path.write_text(capsys.readouterr().out)


def test_diff_cli_comparable_exit_zero(
    files: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before, after = tmp_path / "a.json", tmp_path / "b.json"
    _profile_to(before, files, capsys)
    files["ttl"].write_text(TURTLE + "<https://e.test/c> a <https://e.test/P> .\n")
    _profile_to(after, files, capsys)
    assert main(["diff", str(before), str(after)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["comparable"] is True
    assert out["growth"]["graph"]["triples"]["delta"] == 1
    assert out["attribution"]["dataset"] == "changed"
    assert out["attribution"]["ontology"] == "unchanged"


@pytest.mark.parametrize("before_case", ["populated", "missing_block", "no_evaluated_literals"])
def test_diff_cli_declared_range_conformance_drift(
    files: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str], before_case: str
) -> None:
    prefixes = "@prefix e: <https://e.test/> .\n@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    files["onto"].write_text(
        ONTOLOGY + "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
        "e:n rdfs:range xsd:integer . e:m a owl:DatatypeProperty ; rdfs:range xsd:date .\n"
    )
    before, after = tmp_path / "a.json", tmp_path / "b.json"
    # Three literals on one evaluated property and one on another: the graph-wide
    # denominator is four, not the property count, and excludes the undeclared e:z.
    before_data = (
        'e:a e:z "ignored" .\n'
        if before_case == "no_evaluated_literals"
        else 'e:a e:n 1, 2, 3 ; e:m "missing" ; e:z "ignored" .\n'
    )
    files["ttl"].write_text(prefixes + before_data)
    _profile_to(before, files, capsys)
    profile = json.loads(before.read_text())
    rates = profile["semantic"]["literals"]["declared_range_conformance"]
    empty = before_case == "no_evaluated_literals"
    assert rates["literal_count"] == (0 if empty else 4)
    assert rates["conformance_rate"] == (None if empty else 0.75)
    assert rates["omission_rate"] == (None if empty else 0.25)
    if before_case == "missing_block":
        # Model an older serialized profile without this metric, retaining its
        # real context and other output rather than constructing one by hand.
        del profile["semantic"]["literals"]["declared_range_conformance"]
        before.write_text(json.dumps(profile))
    files["ttl"].write_text(prefixes + 'e:a e:n 1, "missing", "2.5"^^xsd:decimal ; e:m "missing" ; e:z "ignored" .\n')
    _profile_to(after, files, capsys)
    assert main(["diff", str(before), str(after)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["comparable"] is True
    drift = out["drift"]["literals"]
    assert drift["declared_range_conformance"] == {
        "conformance_rate": {
            "before": None if before_case != "populated" else 0.75,
            "after": 0.25,
            "delta": None if before_case != "populated" else -0.5,
        },
        "omission_rate": {
            "before": None if before_case != "populated" else 0.25,
            "after": 0.5,
            "delta": None if before_case != "populated" else 0.25,
        },
    }
    assert drift["invalid_lexical_form_rate"] == {"before": 0.0, "after": 0.0, "delta": 0.0}


def test_diff_cli_refuses_non_comparable_unless_forced(
    files: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before, after = tmp_path / "a.json", tmp_path / "b.json"
    _profile_to(before, files, capsys)
    _profile_to(after, files, capsys, "--reasoning", "rdfs")
    assert main(["diff", str(before), str(after)]) == 3
    refused = json.loads(capsys.readouterr().out)
    assert refused["comparable"] is False
    assert refused["changes"] is None
    assert main(["diff", str(before), str(after), "--force"]) == 0
    assert json.loads(capsys.readouterr().out)["forced"] is True


def test_diff_cli_unreadable_input_is_a_clean_error(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "bad.json").write_text("{not json")
    assert main(["diff", str(tmp_path / "bad.json"), str(tmp_path / "bad.json")]) == 2
    assert "error:" in capsys.readouterr().err


def test_regression_cli_reports_series_and_gaps(
    files: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    paths = [tmp_path / f"p{i}.json" for i in range(3)]
    _profile_to(paths[0], files, capsys)
    _profile_to(paths[1], files, capsys)
    _profile_to(paths[2], files, capsys, "--reasoning", "rdfs")
    assert main(["regression", *map(str, paths)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["non_comparable_pairs"]) == 1
    assert "triples" in out["series"]


def test_sparql_source_is_profiled_and_declared(
    files: dict[str, Path], fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["population", "--ontology", str(files["onto"]), "--sparql", fake.url, "--sparql-page-size", "3"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["graph"]["triples"] == 10
    assert out["context"]["completeness"] == "complete"
    assert out["context"]["snapshot"]["adapter"] == "sparql"
    assert out["context"]["snapshot"]["pagination"]["pages_fetched"] == 5  # 4 with triples, 1 empty
    assert out["context"]["dataset"]["digest"] is None  # a live store has no byte digest


def test_sparql_limit_is_recorded_as_a_sample(
    files: dict[str, Path], fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["population", "--ontology", str(files["onto"]), "--sparql", fake.url, "--sparql-limit", "4"]
    assert main(args) == 0
    ctx = json.loads(capsys.readouterr().out)["context"]
    assert ctx["completeness"] == "sampled"
    assert ctx["sample"] == {"method": "limit", "limit": 4}


def test_sparql_credentials_never_reach_the_output(
    files: dict[str, Path], fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    url = fake.url.replace("http://", "http://alice:s3cret@")
    assert main(["population", "--ontology", str(files["onto"]), "--sparql", url]) == 0
    text = capsys.readouterr().out
    assert "s3cret" not in text
    assert "alice" not in text


def test_sparql_and_data_are_mutually_exclusive(
    files: dict[str, Path], fake: Fake, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ["population", "--ontology", str(files["onto"]), "--data", str(files["ttl"]), "--sparql", fake.url]
    assert main(args) == 2
    assert "exactly one" in capsys.readouterr().err


def test_a_data_source_is_required(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["population", "--ontology", str(files["onto"])]) == 2
    assert "exactly one" in capsys.readouterr().err


def test_sparql_failure_is_a_clean_error(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["population", "--ontology", str(files["onto"]), "--sparql", "http://127.0.0.1:9/x"]) == 2
    assert "error:" in capsys.readouterr().err
