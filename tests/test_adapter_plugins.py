"""``population --adapter NAME``: adapters that other packages register as entry points (#11)."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

from ontolint_profile.cli import main

HIDDEN = "s3cret"
ADAPTER = """
from rdflib import Graph
from ontolint_profile.adapters import AdapterError, SnapshotDeclaration

DECLARED = dict(
    adapter="fake", endpoint="bolt://store.test:7687", pagination={"method": "stream"}, consistency="none_guaranteed",
    inference="none", timeout_s=1.0, sampling=None, completeness="complete", named_graph=None, started_at="",
    finished_at="", triples_fetched=1,
)
SEEN = []

class Adapter:
    exact_lexical_forms = True
    placeholder_base = "http://placeholder.test/"

    def __init__(self, options):
        self.options = options

    def fetch(self):
        data = "<http://placeholder.test/a> a <http://e.test/C> ."
        return Graph().parse(data=data, format="turtle"), SnapshotDeclaration(**DECLARED)

def make(options):
    SEEN.append(dict(options))
    return Adapter(options)
"""
Install = Callable[..., None]
Run = Callable[..., tuple[int, str, str]]


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Install:
    """Install a package with one adapter, as an installer does: a module and its metadata on the path."""

    def install(code: str = ADAPTER, *, name: str = "fake", target: str = "make", package: str = "fake_store") -> None:
        site = tmp_path / package
        info = site / f"{package}-1.0.dist-info"
        info.mkdir(parents=True)
        (site / f"{package}.py").write_text(dedent(code), encoding="utf-8")
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0\n", encoding="utf-8")
        (info / "entry_points.txt").write_text(
            f"[ontolint_profile.adapters]\n{name} = {package}:{target}\n", encoding="utf-8"
        )
        monkeypatch.setattr(sys, "path", [str(site), *sys.path])
        monkeypatch.delitem(sys.modules, package, raising=False)

    return install


@pytest.fixture
def run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Run:
    ontology = tmp_path / "ontology.ttl"
    ontology.write_text("<http://e.test/C> a <http://www.w3.org/2002/07/owl#Class> .", encoding="utf-8")

    def run(*arguments: str) -> tuple[int, str, str]:
        code = main(["population", "--ontology", str(ontology), *arguments])
        out, err = capsys.readouterr()
        return code, out, err

    return run


def _error(result: tuple[int, str, str]) -> str:
    """The message of a run that failed as the command line promises: one line, exit code 2, and no secret in it."""
    code, out, err = result
    assert (code, out) == (2, "")
    assert err.startswith("error: ")
    assert err.count("\n") == 1
    assert HIDDEN not in err
    return err


def _seen() -> list[dict[str, Any]]:
    return sys.modules["fake_store"].SEEN


def test_an_installed_adapter_is_profiled(install: Install, run: Run) -> None:
    install()
    code, out, err = run("--adapter", "fake")
    assert (code, err) == (0, "")
    profile = json.loads(out)
    assert profile["context"]["snapshot"]["adapter"] == "fake"
    assert profile["context"]["dataset"]["identifier"] == "bolt://store.test:7687"
    assert profile["context"]["data_status"] == "asserted"
    assert profile["unused_classes"] == []
    # the optional attributes of an adapter still count
    assert profile["context"]["lexical_validation"] == "exact"
    assert profile["graph"]["relative_iri_count"] == 1


def test_options_come_from_the_file_and_the_command_line(install: Install, run: Run, tmp_path: Path) -> None:
    install()
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"endpoint": "bolt://x", "limit": 5, "labels": ["A", "B"]}), encoding="utf-8")
    options = ("--adapter-option", "endpoint=bolt://y?a=b", "--adapter-option", "empty=")
    assert run("--adapter", "fake", "--adapter-config", str(config), *options)[0] == 0
    assert _seen() == [{"endpoint": "bolt://y?a=b", "limit": 5, "labels": ["A", "B"], "empty": ""}]


def test_only_the_chosen_adapter_is_imported(install: Install, run: Run) -> None:
    install("raise RuntimeError", name="other", package="other_store")
    install()
    assert run("--adapter", "fake")[0] == 0
    assert "other_store" not in sys.modules


def test_an_unknown_name_lists_the_installed_ones(install: Install, run: Run) -> None:
    assert "no adapter 'fake' is installed (installed: none)" in _error(run("--adapter", "fake"))
    install()
    assert "no adapter 'fakes' is installed (installed: fake)" in _error(run("--adapter", "fakes"))
    assert "expects the name" in _error(run("--adapter", f"bolt://u:{HIDDEN}@store.test"))


@pytest.mark.parametrize("target", ["second_store:make", "fake_store:make"])  # also for the same function
def test_a_name_that_two_packages_register_is_refused(install: Install, run: Run, tmp_path: Path, target: str) -> None:
    install()
    install(package="second_store")
    entry_points = tmp_path / "second_store" / "second_store-1.0.dist-info" / "entry_points.txt"
    entry_points.write_text(f"[ontolint_profile.adapters]\nfake = {target}\n", encoding="utf-8")
    message = "adapter 'fake' is registered more than once, by: fake_store, second_store"
    assert message in _error(run("--adapter", "fake"))


@pytest.mark.parametrize(
    "option",
    [("--sparql-limit", "5"), ("--sparql-max-pages", "1"), ("--sparql-graph", "http://g"), ("--sparql-allow-partial",)],
)
def test_an_option_for_sparql_is_refused(install: Install, run: Run, option: tuple[str, ...]) -> None:
    install()
    assert f"{option[0]} applies to --sparql" in _error(run("--adapter", "fake", *option))


@pytest.mark.parametrize("name", ["exact_lexical_forms", "placeholder_base", "fetch"])
def test_an_attribute_that_raises(install: Install, run: Run, name: str) -> None:
    install(f"{ADAPTER}\ndef broken(self): raise OSError('{HIDDEN}')\nAdapter.{name} = property(broken)")
    assert "could not be set up: OSError (its text is not shown" in _error(run("--adapter", "fake"))


def test_a_base_that_is_no_text(install: Install, run: Run) -> None:
    install(f"{ADAPTER}\nAdapter.placeholder_base = object()")
    assert "placeholder_base must be a text or None" in _error(run("--adapter", "fake"))


def test_a_graph_that_still_reads_the_store_is_read_in_full_first(install: Install, run: Run) -> None:
    """A store that fails while the profiler reads it would fail outside of what is checked."""
    remote = """
from rdflib.plugins.stores.memory import Memory
class Remote(Memory):
    down = False
    def triples(self, *args, **kwargs):
        if Remote.down: raise OSError("s3cret")
        return super().triples(*args, **kwargs)
def fetch(self):
    graph = Graph(store=Remote())
    graph.parse(data="<http://e.test/a> a <http://e.test/C> .", format="turtle")
    Remote.down = self.options.get("down") == "yes"
    return graph, SnapshotDeclaration(**DECLARED)
Adapter.fetch = fetch
"""
    install(f"{ADAPTER}\n{remote}")
    assert run("--adapter", "fake")[0] == 0
    assert "unusable result: OSError" in _error(run("--adapter", "fake", "--adapter-option", "down=yes"))


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ((), "exactly one of --data, --sparql or --adapter"),
        (("--adapter", "fake", "--data", "d.ttl"), "exactly one of --data, --sparql or --adapter"),
        (("--adapter", "fake", "--sparql", "http://x.test"), "exactly one of --data, --sparql or --adapter"),
        (("--data", "d.ttl", "--adapter-option", f"password={HIDDEN}"), "need --adapter"),
        (("--data", "d.ttl", "--adapter-config", "c.json"), "need --adapter"),
        (("--adapter", "fake", "--input-inference", "none"), "an option of its adapter"),
        (("--adapter", "fake", "--adapter-option", HIDDEN), "expects KEY=VALUE"),
        (("--adapter", "fake", "--adapter-option", f"={HIDDEN}"), "expects KEY=VALUE"),
        (("--adapter", "fake", "--adapter-option", "a=1", "--adapter-option", f"a={HIDDEN}"), "a is given twice"),
        (("--adapter", "fake", "--adapter-config", "missing.json"), "missing.json"),
    ],
)
def test_wrong_arguments(install: Install, run: Run, arguments: tuple[str, ...], message: str) -> None:
    install()
    assert message in _error(run(*arguments))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (f'{{"password": "{HIDDEN}",\n}}'.encode(), "not valid JSON in UTF-8 (line "),
        (f'["{HIDDEN}"]'.encode(), "expected a JSON object"),
        (b"[" * 200_000, "not valid JSON in UTF-8"),
        (f'{{"password": "{HIDDEN}\xe9"}}'.encode("latin-1"), "not valid JSON in UTF-8"),
    ],
)
def test_a_wrong_config_file(install: Install, run: Run, tmp_path: Path, content: bytes, message: str) -> None:
    install()
    config = tmp_path / "config.json"
    config.write_bytes(content)
    error = _error(run("--adapter", "fake", "--adapter-config", str(config)))
    assert message in error
    assert "config.json" in error


def test_a_mistyped_option_does_not_print_its_value(run: Run, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        run("--adapter", "fake", "--adaptor-option", f"password={HIDDEN}")
    assert caught.value.code == 2
    assert HIDDEN not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("import no_such_driver", "could not be loaded: ModuleNotFoundError: No module named 'no_such_driver'"),
        (f"raise RuntimeError('{HIDDEN}')", "could not be loaded: RuntimeError (its text is not shown"),
        ("x = 1", "could not be loaded: AttributeError"),
        ("make = 1", "could not be set up: TypeError"),
        ("def make(options): return options['endpoint']", "could not be set up: KeyError"),
        (f"def make(options): raise ValueError('{HIDDEN}')", "could not be set up: ValueError (its text is not shown"),
        ("def make(options): return None", "could not be set up: its factory returned no adapter"),
        (
            "from ontolint_profile.adapters import AdapterError\ndef make(o): raise AdapterError('no endpoint')",
            "adapter 'fake' could not be set up: no endpoint",
        ),
    ],
)
def test_an_adapter_that_cannot_be_made(install: Install, run: Run, code: str, message: str) -> None:
    install(code)
    assert message in _error(run("--adapter", "fake"))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (f"def fetch(self): raise OSError('bolt://u:{HIDDEN}@x')", "could not read the store: OSError"),
        ("def fetch(self): raise AdapterError('the store is down')", "could not read the store: the store is down"),
        ("def fetch(self): return Graph()", "must return a Graph and a SnapshotDeclaration"),
        ("def fetch(self): return None", "must return a Graph and a SnapshotDeclaration"),
        (f"DECLARED['endpoint'] = 'bolt://u:{HIDDEN}@x'", "the declared endpoint must have no user name"),
        (f"DECLARED['endpoint'] = 'https://x/?key={HIDDEN}'", "the declared endpoint must have no user name"),
        (f"DECLARED['completeness'] = '{HIDDEN}'", "completeness must be one of complete, partial"),
        (f"DECLARED['consistency'] = '{HIDDEN}'", "consistency must be one of none_guaranteed"),
        (f"DECLARED['inference'] = '{HIDDEN}'", "inference must be one of unknown, none"),
        ("DECLARED['pagination'] = {'method': object()}", "returned an unusable result: TypeError"),
        ("DECLARED['endpoint'] = None", "returned an unusable result: TypeError"),
        ("DECLARED['pagination'] = {1: 1, 'a': 1}", "returned an unusable result: TypeError"),
        ("DECLARED['warnings'] = None", "warnings must be a list of texts"),
        ("DECLARED['warnings'] = 'text'", "warnings must be a list of texts"),
        ("DECLARED['warnings'] = [1]", "warnings must be a list of texts"),
        ("DECLARED['projection'] = {'source_model': 'x'}", "projection must be a Projection or None"),
        (
            "def fetch(self): import rdflib; return rdflib.Dataset(), SnapshotDeclaration(**DECLARED)",
            "must return a Graph and a SnapshotDeclaration",
        ),
    ],
)
def test_an_adapter_that_fails_or_breaks_the_contract(install: Install, run: Run, change: str, message: str) -> None:
    replaced = f"{change}\nAdapter.fetch = fetch" if change.startswith("def") else change
    install(f"{ADAPTER}\n{replaced}")
    for output in ("json", "text"):
        assert message in _error(run("--adapter", "fake", "--format", output))
