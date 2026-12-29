"""End-to-end wiring of the second round of metrics: files and CLI in, one coherent profile out."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from rdflib.graph import DATASET_DEFAULT_GRAPH_ID

from ontolint_profile import SCHEMA_VERSION, ProfileOptions, profile_files
from ontolint_profile.cli import main
from ontolint_profile.identity import IdentityConfig

FIXED = datetime(2026, 1, 1, tzinfo=UTC)
PREFIXES = (
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n@prefix e: <https://e.test/> .\n"
)
ONTOLOGY = (
    PREFIXES + "e:A a owl:Class . e:B a owl:Class . e:Unused a owl:Class .\n"
    "e:p a owl:ObjectProperty ; rdfs:domain e:A .\n"
    "e:n a owl:DatatypeProperty ; rdfs:range xsd:integer .\n"
)
IMPORT = "<https://e.test/onto> owl:imports <https://e.test/imported> .\n"
DATA = PREFIXES + 'e:x a e:A ; e:p e:y ; e:q e:y ; e:n 1, "two" .\ne:y a e:B .\n'
G_CRM, G_REG = "https://g.test/crm", "https://g.test/reg"
TRIG = (
    PREFIXES
    + f"<{G_CRM}> {{ e:x a e:A ; e:p e:y . e:y a e:B . }}\n"
    + f"<{G_REG}> {{ e:z a e:A ; e:p e:y ; e:q e:y . }}\n"
)
SOURCE_MAP = {G_CRM: "crm", G_REG: "registry"}


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    paths = {
        "onto": tmp_path / "o.ttl",
        "imports": tmp_path / "oi.ttl",
        "ttl": tmp_path / "d.ttl",
        "trig": tmp_path / "d.trig",
    }
    paths["onto"].write_text(ONTOLOGY)
    paths["imports"].write_text(ONTOLOGY + IMPORT)
    paths["ttl"].write_text(DATA)
    paths["trig"].write_text(TRIG)
    return paths


def _cli(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, dict[str, Any], str]:
    code = main(list(args))
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if captured.out.strip() else {}, captured.err


def test_schema_version_records_the_changes_of_meaning_since_the_last_release(files: dict[str, Path]) -> None:
    assert SCHEMA_VERSION == "4"
    assert profile_files(files["onto"], files["ttl"], observed_at=FIXED)["context"]["schema_version"] == "4"


def test_the_documents_and_pending_entries_quote_the_current_schema_version() -> None:
    root = Path(__file__).resolve().parent.parent
    catalog = (root / "docs" / "metric-catalog.md").read_text(encoding="utf-8")
    assert f'(currently the string "{SCHEMA_VERSION}")' in catalog
    metrics = (root / "docs" / "population-metrics.md").read_text(encoding="utf-8")
    assert f"Output schema version: `{SCHEMA_VERSION}`." in metrics
    for entry in (root / ".changelog.d").glob("*.*.md"):  # released together, so they must agree
        claims = re.findall(
            r"schema(?: version)? (?:stays|is still|remains) `(\d+)`", entry.read_text(encoding="utf-8")
        )
        assert all(claim == SCHEMA_VERSION for claim in claims), entry.name


def test_unresolved_imports_make_unconstrained_assertions_not_evaluable(files: dict[str, Path]) -> None:
    plain = profile_files(files["onto"], files["ttl"])["semantic"]["domain_range"]
    imported = profile_files(files["imports"], files["ttl"])["semantic"]["domain_range"]
    assert plain["import_caveat"] is None
    assert plain["domain"]["not_applicable"] >= 1  # e:q and e:n have no declared domain
    assert plain["domain"]["not_evaluable_unresolved_imports"] == 0
    assert imported["import_caveat"]["unresolved_imports"] is True
    assert imported["domain"]["not_applicable"] == 0
    assert imported["domain"]["not_evaluable_unresolved_imports"] == plain["domain"]["not_applicable"]
    assert (
        imported["domain"]["applicable"] == plain["domain"]["applicable"]
    )  # applicability is unchanged for declared ones


def test_declared_datatype_ranges_are_checked_against_the_ontology(files: dict[str, Path]) -> None:
    conformance = profile_files(files["onto"], files["ttl"])["semantic"]["literals"]["declared_range_conformance"]
    assert conformance["conforming"] == 1
    assert conformance["omitted"] == 1  # "two" is a plain string where xsd:integer was declared
    assert conformance["conformance_rate"] == pytest.approx(0.5)


def test_per_source_results_carry_the_same_import_caveat(files: dict[str, Path]) -> None:
    out = profile_files(files["imports"], files["trig"], options=ProfileOptions(source_map=SOURCE_MAP))
    registry = out["provenance"]["sources"]["registry"]["domain_range"]["domain"]
    assert registry["not_evaluable_unresolved_imports"] >= 1
    assert registry["not_applicable"] == 0


def test_terms_list_the_sources_that_observed_them(files: dict[str, Path]) -> None:
    out = profile_files(files["onto"], files["trig"], options=ProfileOptions(source_map=SOURCE_MAP))
    terms = {t["term"]: t for t in out["terms"]}
    assert terms["https://e.test/A"]["sources"] == ["crm", "registry"]
    assert terms["https://e.test/B"]["sources"] == ["crm"]
    assert terms["https://e.test/q"]["sources"] == ["registry"]
    assert terms["https://e.test/Unused"]["sources"] == []  # observed by nobody, which is not the same as unknown
    assert terms["https://e.test/A"]["source_assertion_counts"] == {"crm": 1, "registry": 1}


def test_sources_are_null_when_there_is_no_attribution_to_report(files: dict[str, Path]) -> None:
    out = profile_files(files["onto"], files["ttl"])
    assert all(t["sources"] is None for t in out["terms"])


def test_named_graph_count_scope_and_provenance_section(files: dict[str, Path]) -> None:
    quads = profile_files(files["onto"], files["trig"])
    assert quads["graph"]["named_graph_count"] == 2
    assert quads["context"]["named_graph_scope"] == "named_graphs"
    assert quads["provenance"] is not None
    # a per-graph profile is one graph of a kept dataset, with no provenance section of its own
    for entry in quads["provenance"]["graphs"].values():
        assert entry["profile"]["context"]["named_graph_scope"] == "single_named_graph"
        assert entry["profile"]["provenance"] is None
    plain = profile_files(files["onto"], files["ttl"])
    assert plain["graph"]["named_graph_count"] == 1
    assert plain["context"]["named_graph_scope"] == "single_graph"
    assert plain["provenance"] is None


def _trix_graph(identifier: str, subject: str) -> str:
    # rdflib gives an anonymous TriX graph a blank node, so name its default graph explicitly.
    return (
        f"<graph><uri>{identifier}</uri><triple><uri>https://e.test/{subject}</uri>"
        "<uri>https://e.test/p</uri><uri>https://e.test/o</uri></triple></graph>"
    )


@pytest.mark.parametrize("count", [0, 1], ids=["default-only", "mixed"])
@pytest.mark.parametrize(
    ("suffix", "default", "named"),
    [
        ("trig", PREFIXES + "e:x a e:A .\n", f"<{G_CRM}> {{ e:y a e:B . }}"),
        (
            "nq",
            "<https://e.test/x> <https://e.test/p> <https://e.test/o> .\n",
            f"<https://e.test/y> <https://e.test/p> <https://e.test/o> <{G_CRM}> .\n",
        ),
        ("trix", _trix_graph(str(DATASET_DEFAULT_GRAPH_ID), "x"), _trix_graph(G_CRM, "y")),
    ],
    ids=["TriG", "N-Quads", "TriX"],
)
def test_default_graph_contributes_to_union_and_provenance_but_is_not_named(
    files: dict[str, Path], suffix: str, default: str, named: str, count: int
) -> None:
    data = default + (named if count else "")
    if suffix == "trix":
        data = f'<TriX xmlns="http://www.w3.org/2004/03/trix/trix-1/">{data}</TriX>'
    path = files["trig"].with_suffix(f".{suffix}")
    path.write_text(data, encoding="utf-8")
    profile = profile_files(files["onto"], path)
    assert profile["graph"]["named_graph_count"] == count
    assert profile["graph"]["triples"] == count + 1
    assert profile["provenance"]["graph_count"] == count + 1
    assert "default" in profile["provenance"]["graphs"]
    if count:
        assert G_CRM in profile["provenance"]["graphs"]


def test_identity_section_is_absent_unless_requested(files: dict[str, Path]) -> None:
    assert profile_files(files["onto"], files["ttl"])["identity"] is None
    out = profile_files(files["onto"], files["ttl"], options=ProfileOptions(identity=IdentityConfig()))
    assert out["identity"]["same_as"]["count"] == 0
    assert out["identity"]["links"]["broken_external_links"]["status"] == "not_evaluable"


def test_options_reach_the_profiler_through_the_pipeline(files: dict[str, Path]) -> None:
    out = profile_files(
        files["onto"],
        files["ttl"],
        options=ProfileOptions(top_k=1, terms_limit=2, abstract_terms=frozenset({"https://e.test/Unused"})),
    )
    assert len(out["top_terms"]["classes"]) == 1
    assert out["terms_page"]["returned"] == 2
    assert out["terms_page"]["total"] > 2


def test_cli_context_flags(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _cli(
        capsys,
        "population", "--ontology", str(files["onto"]), "--data", str(files["ttl"]),
        "--source-system", "crm", "--tenant", "acme", "--pipeline-version", "p-7", "--dataset-version", "2026.1",
        "--time-window-start", "2026-01-01T00:00:00+00:00", "--time-window-end", "2026-01-31T00:00:00+00:00",
    )  # fmt: skip
    ctx = out["context"]
    assert code == 0
    assert (ctx["source_system"], ctx["tenant"], ctx["pipeline_version"]) == ("crm", "acme", "p-7")
    assert ctx["dataset"]["version"] == "2026.1"
    assert ctx["time_window"] == {"start": "2026-01-01T00:00:00+00:00", "end": "2026-01-31T00:00:00+00:00"}


def test_cli_context_defaults_are_null_not_invented(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = _cli(capsys, "population", "--ontology", str(files["onto"]), "--data", str(files["ttl"]))
    ctx = out["context"]
    assert (ctx["source_system"], ctx["tenant"], ctx["pipeline_version"], ctx["time_window"]) == (
        None,
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    "extra",
    [
        ["--time-window-start", "not-a-date"],
        ["--time-window-start", "2026-02-01T00:00:00+00:00", "--time-window-end", "2026-01-01T00:00:00+00:00"],
        ["--time-window-start", "2026-01-01T00:00:00"],  # naive timestamps are ambiguous and refused
        ["--top-k", "-1"],
        ["--terms-offset", "-1"],
        ["--terms-limit", "-1"],
    ],
)
def test_cli_rejects_invalid_values_cleanly(
    files: dict[str, Path], capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    code, _, err = _cli(capsys, "population", "--ontology", str(files["onto"]), "--data", str(files["ttl"]), *extra)
    assert code == 2
    assert err.startswith("error: ")
    assert "Traceback" not in err


def test_cli_output_flags(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = _cli(
        capsys,
        "population", "--ontology", str(files["onto"]), "--data", str(files["ttl"]),
        "--top-k", "1", "--terms-limit", "2", "--abstract-term", "https://e.test/Unused",
    )  # fmt: skip
    assert len(out["top_terms"]["classes"]) == 1
    assert out["terms_page"]["returned"] == 2
    unused = [t for t in out["terms"] if t["term"] == "https://e.test/Unused"]
    assert unused == [] or unused[0]["abstract"] is True


def test_cli_identity_flags(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    base = ["population", "--ontology", str(files["onto"]), "--data", str(files["ttl"])]
    assert _cli(capsys, *base)[1]["identity"] is None
    with_flag = _cli(capsys, *base, "--identity")[1]["identity"]
    assert with_flag["duplicate_identifiers"]["status"] == "not_evaluable"  # nothing configured, nothing claimed
    configured = _cli(
        capsys, *base, "--identifier-property", "https://e.test/n", "--local-authority", "https://e.test"
    )[1]
    assert (
        configured["identity"]["duplicate_identifiers"]["status"] == "observed_valid"
    )  # naming a property implies --identity


def test_cli_pipeline_version_feeds_the_diff_attribution(
    files: dict[str, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, version in (("a.json", "p-1"), ("b.json", "p-2")):
        _, out, _ = _cli(
            capsys,
            "population",
            "--ontology",
            str(files["onto"]),
            "--data",
            str(files["ttl"]),
            "--pipeline-version",
            version,
        )
        (tmp_path / name).write_text(json.dumps(out))
    _, diff, _ = _cli(capsys, "diff", str(tmp_path / "a.json"), str(tmp_path / "b.json"))
    assert diff["attribution"]["mapper"] == "changed"


def test_text_report_states_the_import_caveat(files: dict[str, Path], capsys: pytest.CaptureFixture[str]) -> None:
    main(["population", "--ontology", str(files["imports"]), "--data", str(files["ttl"]), "--format", "text"])
    assert "unresolved imports: 1" in capsys.readouterr().out


def test_text_report_says_when_subclass_reasoning_would_resolve_violations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "o.ttl").write_text(
        PREFIXES + "e:Animal a owl:Class . e:Dog a owl:Class ; rdfs:subClassOf e:Animal .\n"
        "e:eats a owl:ObjectProperty ; rdfs:domain e:Animal .\n"
    )
    (tmp_path / "d.ttl").write_text(PREFIXES + "e:rex a e:Dog ; e:eats e:bone .\n")
    main(["population", "--ontology", str(tmp_path / "o.ttl"), "--data", str(tmp_path / "d.ttl"), "--format", "text"])
    out = capsys.readouterr().out
    assert "domain incompatible: 1" in out
    assert "domain incompatible resolved by subclass reasoning: 1 (of 1 without subclass reasoning)" in out
