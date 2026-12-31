"""Input that cannot be parsed is a usage error that names the file, whatever rdflib raises (#202)."""

from pathlib import Path
from typing import NoReturn

import pytest
from rdflib import Graph
from rdflib.exceptions import ParserError
from rdflib.plugins.parsers.notation3 import BadSyntax

from ontolint_profile import profile_files
from ontolint_profile.cli import main

_GOOD = "@prefix e: <https://example.test/> . e:a a e:C .\n"
_MALFORMED = [
    ("ttl", "@@@"),  # IndexError in rdflib
    ("ttl", "@prefix"),
    ("ttl", "@prefix e: <x:> . e:a e:b"),
    ("ttl", '@prefix e: <x:> . e:a e:b "open'),  # AssertionError
    ("ttl", "@prefix e: <x:> . e:a e:b ."),  # BadSyntax, over several lines
    ("trig", "@"),
    ("rdf", "<rdf:RDF"),  # SAXParseException
    ("rdf", ""),
    ("jsonld", "null"),  # UnboundLocalError
    ("jsonld", "{"),  # a ValueError
    ("nt", "<x:a> <x:b>"),  # ParserError
]


def _run(files: dict[str, Path]) -> int:
    return main(["population", *(part for option, path in files.items() for part in (f"--{option}", str(path)))])


@pytest.mark.parametrize("role", ["ontology", "data", "shapes"])
@pytest.mark.parametrize(("suffix", "text"), _MALFORMED)
def test_malformed_input_is_one_error_line_that_names_the_file(
    suffix: str, text: str, role: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {name: tmp_path / f"{name}.ttl" for name in ("ontology", "data", "shapes")}
    for path in files.values():
        path.write_text(_GOOD, encoding="utf-8")
    files[role] = tmp_path / f"junk.{suffix}"
    files[role].write_text(text, encoding="utf-8")

    assert _run(files) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(f"error: {files[role]}: ")
    assert err.count("\n") == 1
    assert err.endswith("\n")


@pytest.mark.parametrize(
    ("suffix", "text", "expected"),
    [("ttl", "@prefix e: <x:> . e:a e:b .", BadSyntax), ("nt", "<x:a> <x:b>", ParserError), ("rdf", "", ValueError)],
)
def test_a_caller_of_the_library_still_catches_what_it_caught(
    suffix: str, text: str, expected: type[Exception], tmp_path: Path
) -> None:
    good, junk = tmp_path / "good.ttl", tmp_path / f"junk.{suffix}"
    good.write_text(_GOOD, encoding="utf-8")
    junk.write_text(text, encoding="utf-8")
    with pytest.raises(expected) as caught:
        profile_files(good, junk)
    assert any(str(junk) in note for note in caught.value.__notes__)


def test_a_defect_outside_parsing_is_not_disguised_as_bad_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = tmp_path / "good.ttl"
    good.write_text(_GOOD, encoding="utf-8")

    def broken(*_: object, **__: object) -> NoReturn:
        raise IndexError("ours")

    monkeypatch.setattr("ontolint_profile.pipeline.profile_population", broken)
    with pytest.raises(IndexError, match="ours"):
        _run({"ontology": good, "data": good})


def test_running_out_of_memory_is_not_bad_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good = tmp_path / "good.ttl"
    good.write_text(_GOOD, encoding="utf-8")

    def exhausted(*_: object, **__: object) -> NoReturn:
        raise MemoryError

    monkeypatch.setattr(Graph, "parse", exhausted)
    with pytest.raises(MemoryError):
        _run({"ontology": good, "data": good})
