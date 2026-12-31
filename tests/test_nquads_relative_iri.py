"""An IRI without a scheme in N-Quads is an error, not one IRI together with what follows it (#159)."""

from pathlib import Path

import pytest

from ontolint_profile import profile_files
from ontolint_profile.cli import main

G = "<http://e.test/g>"
S, P, OBJ = "<http://e.test/s>", "<http://e.test/p>", "<http://e.test/o>"
GOOD = f"{S} {P} {OBJ} {G} .\n"


def _run(tmp_path: Path, text: str | bytes, suffix: str = "nq") -> int:
    ontology, data = tmp_path / "o.ttl", tmp_path / f"d.{suffix}"
    ontology.write_text("", encoding="utf-8")
    data.write_bytes(text.encode() if isinstance(text, str) else text)
    return main(["population", "--ontology", str(ontology), "--data", str(data)])


@pytest.mark.parametrize(
    ("line", "culprit"),
    [
        (f"{S} {P} <www.example.org> {G} .", "www.example.org"),
        (f"{S} {P} <www.example.org>{G} .", "www.example.org"),
        (f"<s> {P} {OBJ} {G} .", "s"),
        (f"{S} <p> {OBJ} {G} {G} .", "p"),
        (f'{S} {P} "x"^^<integer> {G} .', "integer"),
        (f"{S} {P} <www.example.org> . # see <http://e.test/x> .", "www.example.org"),
        (f"{S} {P} <> {G} .", ""),
        (f"{S} {P} <caf\\u00E9> {G} .", "caf"),
    ],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_an_iri_without_a_scheme_is_an_error_that_names_the_line(
    line: str, culprit: str, newline: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = newline.join([GOOD.strip(), "# a comment", "", line, GOOD.strip(), ""])
    assert _run(tmp_path, text) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(f"error: {tmp_path / 'd.nq'}: cannot be read as nquads: ")
    assert f"<{culprit}" in err
    assert "line 4" in err
    assert err.count("\n") == 1


@pytest.mark.parametrize(
    "line",
    [
        f"{S} {P} <urn:isbn:0451450523> {G} .",
        f"{S} {P} <mailto:a@e.test> {G} .",
        f'{S} {P} "<www.example.org> <http://e.test/x>" {G} .',  # text, not an IRI
        f'{S} {P} "a > b: c"@en {G} .',
        f"{S} {P} {OBJ} . # <www.example.org> <http://e.test/x>",
        f"_:a {P} _:b {G} .",
        f"{S} {P} <http://e.test/caf\\u00E9> {G} .",
        f"{S} {P} <http://e.test/a%3Eb:c> {G} .",
    ],
)
def test_valid_lines_are_read_as_before(line: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(tmp_path, f"{GOOD}{line}\n") == 0
    assert capsys.readouterr().err == ""


def test_the_library_raises_a_value_error(tmp_path: Path) -> None:
    ontology, data = tmp_path / "o.ttl", tmp_path / "d.nq"
    ontology.write_text("", encoding="utf-8")
    data.write_text(f"{S} {P} <www.example.org> {G} .\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"line 1: <www\.example\.org> "):
        profile_files(ontology, data)


def test_a_relative_iri_in_trig_is_still_resolved(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(tmp_path, f"{G} {{ {S} {P} <www.example.org> }}", "trig") == 0
    assert '"relative_iri_count": 1' in capsys.readouterr().out
