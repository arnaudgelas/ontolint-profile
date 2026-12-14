"""Phase 2 wiring: asserted vs inferred modes feed domain/range, literals and hierarchy."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from rdflib import RDF, RDFS
from rdflib.namespace import OWL

from ontolint_profile import profile_population
from ontolint_profile.cli import main
from tests.conftest import EX, graph


def _ontology():
    return graph(
        (EX.Animal, RDF.type, OWL.Class),
        (EX.Dog, RDF.type, OWL.Class),
        (EX.Dog, RDFS.subClassOf, EX.Animal),
        (EX.owns, RDF.type, OWL.ObjectProperty),
        (EX.owns, RDFS.domain, EX.Animal),
    )


def _data():
    return graph((EX.rex, RDF.type, EX.Dog), (EX.rex, EX.owns, EX.bone), (EX.ghost, EX.owns, EX.bone))


def test_default_mode_is_asserted_and_declared_as_such() -> None:
    d = profile_population(_ontology(), _data()).as_dict()
    assert d["semantic"]["mode"] == "asserted"
    assert d["context"]["reasoning"] == "none"
    assert d["context"]["data_status"] == "asserted"


def test_same_data_differs_by_mode_and_each_is_labelled() -> None:
    asserted = profile_population(_ontology(), _data()).as_dict()["semantic"]["domain_range"]["domain"]
    rdfs = profile_population(_ontology(), _data(), reasoning="rdfs").as_dict()["semantic"]["domain_range"]["domain"]
    assert asserted["incompatible"] == 1  # rex is a Dog, not asserted Animal
    assert rdfs["incompatible"] == 0
    assert rdfs["compatible"] == 1
    # ghost has no type: unknown in both modes, never invalid.
    assert asserted["unknown"] == rdfs["unknown"] == 1


def test_rdfs_mode_declares_inference_in_context() -> None:
    ctx = profile_population(_ontology(), _data(), reasoning="rdfs").as_dict()["context"]
    assert ctx["reasoning"] == "rdfs"
    assert ctx["data_status"] == "asserted_and_inferred"


def test_inferred_counts_never_inflate_asserted_counts() -> None:
    terms = {t["term"]: t for t in profile_population(_ontology(), _data(), reasoning="rdfs").as_dict()["terms"]}
    animal = terms[str(EX.Animal)]
    assert animal["assertion_count"] == 0
    assert animal["inferred_count"] == 1
    assert animal["status"] == "not_observed"  # inferred is not adopted
    asserted_terms = {t["term"]: t for t in profile_population(_ontology(), _data()).as_dict()["terms"]}
    assert asserted_terms[str(EX.Animal)]["inferred_count"] == 0


def test_class_records_report_direct_and_inherited_entities_in_both_modes() -> None:
    ontology = graph(
        (EX.Animal, RDF.type, OWL.Class),
        (EX.Mammal, RDF.type, OWL.Class),
        (EX.Dog, RDF.type, OWL.Class),
        (EX.Dog, RDFS.subClassOf, EX.Mammal),
        (EX.Mammal, RDFS.subClassOf, EX.Animal),
    )
    data = graph(
        (EX.a, RDF.type, EX.Dog),
        (EX.a, RDF.type, EX.Mammal),
        (EX.b, RDF.type, EX.Mammal),
    )

    asserted = {r["term"]: r for r in profile_population(ontology, data).as_dict()["terms"]}
    rdfs = {
        r["term"]: r
        for r in profile_population(ontology, data, reasoning="rdfs").as_dict()["terms"]
    }
    for records in (asserted, rdfs):
        assert records[str(EX.Dog)]["direct_entity_count"] == 1
        assert records[str(EX.Dog)]["inherited_entity_count"] == 1
        assert records[str(EX.Mammal)]["direct_entity_count"] == 2
        assert records[str(EX.Mammal)]["inherited_entity_count"] == 2
        assert records[str(EX.Animal)]["direct_entity_count"] == 0
        assert records[str(EX.Animal)]["inherited_entity_count"] == 2


def test_semantic_sections_present() -> None:
    sem = profile_population(_ontology(), _data()).as_dict()["semantic"]
    assert {"mode", "domain_range", "literals", "hierarchy"} <= set(sem)
    assert sem["hierarchy"]["graph"]["typed_entities"] == 1
    assert "literal_count" in sem["literals"]


def test_unknown_reasoning_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="reasoning"):
        profile_population(_ontology(), _data(), reasoning="owl")  # type: ignore[arg-type]


def test_include_terms_false_keeps_semantic_aggregates() -> None:
    d = profile_population(_ontology(), _data(), include_terms=False).as_dict()
    assert d["terms"] == ()
    assert d["semantic"]["domain_range"]["domain"]["applicable"] == 2


def test_no_score_anywhere_in_semantic() -> None:
    text = json.dumps(profile_population(_ontology(), _data(), reasoning="rdfs").as_dict()["semantic"]).lower()
    assert '"score"' not in text
    assert '"quality' not in text


@pytest.fixture
def files(tmp_path: Path) -> tuple[str, str]:
    (tmp_path / "o.ttl").write_text(
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
        "@prefix e: <https://e.test/> .\ne:A a owl:Class . e:B a owl:Class ; rdfs:subClassOf e:A .\n"
        "e:p a owl:DatatypeProperty ; rdfs:domain e:A .\n"
    )
    (tmp_path / "d.ttl").write_text(
        "@prefix e: <https://e.test/> .\n@prefix x: <http://www.w3.org/2001/XMLSchema#> .\n"
        'e:b a e:B ; e:p "abc"^^x:integer .\n'
    )
    return str(tmp_path / "o.ttl"), str(tmp_path / "d.ttl")


def test_cli_reasoning_flag(files: tuple[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["population", "--ontology", files[0], "--data", files[1], "--reasoning", "rdfs"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["semantic"]["mode"] == "rdfs"
    assert out["semantic"]["domain_range"]["domain"]["incompatible"] == 0


def test_cli_default_is_asserted(files: tuple[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["population", "--ontology", files[0], "--data", files[1]]) == 0
    assert json.loads(capsys.readouterr().out)["semantic"]["mode"] == "asserted"


def test_ill_typed_literals_are_counted_without_stderr_noise(
    files: tuple[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["population", "--ontology", files[0], "--data", files[1]]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["semantic"]["literals"]["invalid_lexical_form_count"] == 1
    assert captured.err == ""


def test_text_report_mentions_mode_and_domain_range(files: tuple[str, str], capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["population", "--ontology", files[0], "--data", files[1], "--format", "text", "--reasoning", "rdfs"]) == 0
    )
    out = capsys.readouterr().out
    assert "reasoning: rdfs" in out
    assert "domain incompatible:" in out
    assert "domain unknown:" in out


def test_real_cli_process_has_clean_stderr_for_ill_typed_literals(files: tuple[str, str]) -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "ontolint_profile.cli", "population", "--ontology", files[0], "--data", files[1]],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stderr == ""
