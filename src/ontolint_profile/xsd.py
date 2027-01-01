"""XSD built-in datatype derivation and the one rule for "a literal satisfies a datatype".

The derivation table is the built-in hierarchy of XML Schema 1.1 Part 2 (section 3, figure "Built-in Datatypes"),
restricted to atomic types: the list types ``NMTOKENS``, ``IDREFS`` and ``ENTITIES`` are not subtypes of their item
types and are left out. ``rdf:langString`` and other non-XSD datatypes have no parent here: they only match
themselves.

Two notions are kept apart because they answer different questions:

* :func:`derives_from` is about the datatype *name* a literal carries. ``"3"^^xsd:integer`` is typed as an
  ``xsd:decimal``, because ``xsd:integer`` is derived from it. A mapper that emits a subtype honoured the declared type.
* :func:`satisfies_range` is about the literal's *value*, as RDFS reads ``rdfs:range``: the value must lie in the
  value space of the range. Inside the decimal family the value space is shared, so ``"3"^^xsd:integer`` satisfies
  a range of ``xsd:int`` (3 is an ``xsd:int`` value) and ``"-3"^^xsd:integer`` does not satisfy
  ``xsd:nonNegativeInteger``.
  The other shared value spaces are tested the same way: the string family (``"abc"``, an ``xsd:string``, is an
  ``xsd:token`` value; ``" a "`` is not), ``xsd:dateTimeStamp`` (an ``xsd:dateTime`` with a time zone) and the two
  duration subtypes (``"P1Y"``, an ``xsd:duration``, is an ``xsd:yearMonthDuration`` value). Primitive datatypes have
  disjoint value spaces: a string is not an ``xsd:anyURI``, nor a ``float`` a ``decimal``. ``owl:real``,
  ``owl:rational`` and ``rdf:PlainLiteral`` follow OWL 2 sections 4.1 to 4.3.

An ill-typed literal (a lexical form outside its datatype's lexical space, such as ``"abc"^^xsd:integer`` or
``"300"^^xsd:unsignedByte``) has no value in the datatype's value space, so it satisfies no datatype range other than
``rdfs:Literal``.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from decimal import MAX_EMAX, MAX_PREC, MIN_EMIN, Context, Decimal, Inexact, localcontext
from fractions import Fraction

import rdflib
from rdflib import OWL, RDF, RDFS, XSD, Literal, URIRef

from ._lexical import (
    is_duration_value_of,
    is_string_datatype,
    is_string_value_of,
    lexical_validity,
    string_value,
)

XSD_NS = str(XSD)
XSD_STRING = str(XSD.string)
LANG_STRING = str(RDF.langString)

_PARENT: dict[str, str] = {
    XSD_NS + child: XSD_NS + parent
    for child, parent in {
        # strings
        "normalizedString": "string",
        "token": "normalizedString",
        "language": "token",
        "NMTOKEN": "token",
        "Name": "token",
        "NCName": "Name",
        "ID": "NCName",
        "IDREF": "NCName",
        "ENTITY": "NCName",
        # numbers
        "integer": "decimal",
        "nonPositiveInteger": "integer",
        "negativeInteger": "nonPositiveInteger",
        "long": "integer",
        "int": "long",
        "short": "int",
        "byte": "short",
        "nonNegativeInteger": "integer",
        "unsignedLong": "nonNegativeInteger",
        "unsignedInt": "unsignedLong",
        "unsignedShort": "unsignedInt",
        "unsignedByte": "unsignedShort",
        "positiveInteger": "nonNegativeInteger",
        # durations and dates
        "yearMonthDuration": "duration",
        "dayTimeDuration": "duration",
        "dateTimeStamp": "dateTime",
        # primitives
        **dict.fromkeys(
            (
                "string",
                "boolean",
                "decimal",
                "float",
                "double",
                "duration",
                "dateTime",
                "time",
                "date",
                "gYearMonth",
                "gYear",
                "gMonthDay",
                "gDay",
                "gMonth",
                "hexBinary",
                "base64Binary",
                "anyURI",
                "QName",
                "NOTATION",
            ),
            "anyAtomicType",
        ),
        "anyAtomicType": "anySimpleType",
    }.items()
}

_U64 = 2**64 - 1
# Value-space bounds (inclusive, None = unbounded) of the XSD integer family.
INT_BOUNDS: dict[str, tuple[int | None, int | None]] = {
    XSD_NS + name: bounds
    for name, bounds in {
        "integer": (None, None),
        "byte": (-(2**7), 2**7 - 1),
        "short": (-(2**15), 2**15 - 1),
        "int": (-(2**31), 2**31 - 1),
        "long": (-(2**63), 2**63 - 1),
        "unsignedByte": (0, 2**8 - 1),
        "unsignedShort": (0, 2**16 - 1),
        "unsignedInt": (0, 2**32 - 1),
        "unsignedLong": (0, _U64),
        "positiveInteger": (1, None),
        "negativeInteger": (None, -1),
        "nonPositiveInteger": (None, 0),
        "nonNegativeInteger": (0, None),
    }.items()
}
_DECIMAL = XSD_NS + "decimal"
_INTEGER = XSD_NS + "integer"
# XSD 1.1 lexical spaces, ASCII digits only, surrounding whitespace collapsed. Python's int() and Decimal() accept more
# ("NaN", "1e3", "1_000", non-ASCII digits), and rdflib inherits that leniency, so it is checked here.
_DECIMAL_LEXICAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
_INTEGER_LEXICAL = re.compile(r"[+-]?[0-9]+")
# xsd:float and xsd:double: a decimal with an optional exponent, or one of INF, -INF, NaN (``+INF`` is allowed).
# Python's float() also takes "1_0", "Inf" and "Infinity", which rdflib inherits. rdflib itself WRITES lower-case "inf",
# "-inf" and "nan" for INF, -INF, NaN and an overflowing "1e400" when it normalizes a graph, so a graph the caller
# parsed without :func:`exact_lexical_forms` holds those and they cannot be told from the author's own lower case. They
# are tolerated there only (``_FLOAT_LEXICAL_NORMALIZED``); where the package kept the text as written they are invalid.
_FLOAT_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_FLOAT_LEXICAL = re.compile(rf"(?:{_FLOAT_NUMBER}|[+-]?INF|NaN)")
_FLOAT_LEXICAL_NORMALIZED = re.compile(rf"(?:{_FLOAT_NUMBER}|[+-]?(?:INF|inf)|NaN|nan)")
_FLOAT_TYPES = frozenset({XSD_NS + "float", XSD_NS + "double"})
_BOOLEAN = XSD_NS + "boolean"
_BOOLEAN_LEXICAL = frozenset({"true", "false", "0", "1"})
# Held by whatever in this package changes state of the whole process or depends on it: ``rdflib.NORMALIZE_LITERALS``,
# which is read each time a Literal is built, the warning filters, and what pyshacl changes (``_pyshacl_state``). Each
# restores what it found. The lock cannot stop other threads of the host program from building literals meanwhile.
PROCESS_STATE_LOCK = threading.RLock()


@contextmanager
def normalized_literals(normalize: bool) -> Generator[None]:  # noqa: FBT001 - the value of the switch
    """Hold :data:`PROCESS_STATE_LOCK` with ``rdflib.NORMALIZE_LITERALS`` set to ``normalize``, and restore it."""
    with PROCESS_STATE_LOCK:
        previous = rdflib.NORMALIZE_LITERALS
        rdflib.NORMALIZE_LITERALS = normalize
        try:
            yield
        finally:
            rdflib.NORMALIZE_LITERALS = previous


@contextmanager
def exact_lexical_forms() -> Generator[None]:
    """Keep the lexical form of every literal built inside the block exactly as the source wrote it.

    By default rdflib rewrites a typed literal to the canonical form of its value while parsing: ``"1e3"^^xsd:decimal``
    becomes ``"1000"``, ``"1_000"`` and non-ASCII digits become ASCII ones, ``"TRUE"^^xsd:boolean`` becomes ``"true"``.
    The invalid original never reaches the profiler, so an invalid-lexical-form count would be a lower bound. Inside
    this block rdflib keeps the original. Two consequences, both closer to RDF: ``"01"^^xsd:integer`` and
    ``"1"^^xsd:integer`` are two different terms (so two triples), and a literal is judged on the text that was written.

    The switch is process-global (``rdflib.NORMALIZE_LITERALS``). Parses and SHACL validations done through this package
    are serialized by a lock and the previous value is always restored, but code in other threads that builds literals
    during a parse sees the un-normalized mode. Graphs the caller parsed themselves are already normalized: pass them to
    the profiler knowing that those forms cannot be seen.
    """
    with normalized_literals(False):  # noqa: FBT003
        yield


def literal_datatype(lit: Literal) -> str:
    """The datatype IRI of a literal under RDF 1.1: tagged is ``rdf:langString``, plain is ``xsd:string``."""
    if lit.language:
        return LANG_STRING
    return str(lit.datatype) if lit.datatype is not None else XSD_STRING


def derives_from(datatype: str, base: str) -> bool:
    """True when ``datatype`` is ``base`` or is derived from it by restriction (transitively)."""
    current: str | None = datatype
    while current is not None:
        if current == base:
            return True
        current = _PARENT.get(current)
    return False


def primitive_of(datatype: str) -> str | None:
    """The primitive datatype that ``datatype`` is or derives from; ``None`` outside the atomic XSD datatypes.

    The value spaces of two different primitive datatypes are disjoint (XML Schema 1.1 Part 2, section 2.1).
    """
    current = datatype
    while (parent := _PARENT.get(current)) is not None:
        if parent == XSD_NS + "anyAtomicType":
            return current
        current = parent
    return None


def _built_from_integral_fraction(lit: Literal) -> bool:
    """Whether rdflib built this ``owl:rational`` from a whole ``fractions.Fraction``.

    It then writes ``"3"`` for ``Fraction(3, 1)``, which is not a lexical form of ``owl:rational``. rdflib does not
    convert the text of this datatype, so ``"3"`` read from a document holds no ``Fraction`` and stays invalid.
    """
    return isinstance(lit.value, Fraction) and lit.value.denominator == 1 and str(lit).removeprefix("-").isdigit()


def is_ill_typed(lit: Literal, *, exact: bool) -> bool:
    """True only when the lexical form is known to be outside its datatype's lexical space.

    The integer family's bounds are part of its lexical space (``"300"^^xsd:unsignedByte`` is ill-typed); they are
    checked here too, because rdflib misses some of ``xsd:long`` and ``xsd:unsignedLong``. The whole decimal family is
    judged here alone, because rdflib flags a valid integer of more than 4,300 digits and accepts what Python's number
    parsers accept
    (``"NaN"``, ``"1e3"``, ``"1_000"``, non-ASCII digits), none of which is a valid ``xsd:decimal``. The same goes for
    ``xsd:float`` and ``xsd:double``, where Python also takes ``"1_0"``, ``"Inf"`` and ``"Infinity"`` (the XSD
    spellings are ``INF``, ``-INF`` and ``NaN``). The date, time, duration, binary, language and name datatypes are
    judged by their XSD 1.1 rules alone (``_lexical``): rdflib's flag is missing or wrong for them. A datatype rdflib
    cannot check (``ill_typed`` is ``None``) is not called ill-typed: unknown is not invalid.

    ``exact`` says where the text came from, and has no default so that no caller can forget to decide. It is true when
    the literal was parsed inside :func:`exact_lexical_forms`, i.e. the text is the author's own: lower-case ``inf`` and
    ``nan`` are then invalid float spellings. It is false for a graph the caller parsed without it: rdflib rewrote many
    forms while parsing (``"1e3"^^xsd:decimal`` became ``"1000"``, ``INF``, ``NaN`` and ``"1e400"`` became ``"inf"`` and
    ``"nan"``), the original is gone, and the spellings rdflib itself writes must not be reported as invalid.
    """
    datatype = literal_datatype(lit)  # a tagged literal is rdf:langString, which no rule below judges
    # Temporal, binary and string-derived datatypes: the XSD rule decides, not rdflib's flag (issues #46 and #69).
    if (valid := lexical_validity(datatype, str(lit), exact=exact)) is not None:
        return not (valid or (not exact and datatype == str(OWL.rational) and _built_from_integral_fraction(lit)))
    if datatype == _BOOLEAN:
        # rdflib does not collapse whitespace for booleans, so its flag cannot be used on a padded spelling. It can on a
        # bare one, and must be: a normalizing parse rewrites "yes", "abc" and " true " to "false" and keeps only the
        # flag to say that the source was not a boolean.
        text = str(lit)
        collapsed = text.strip(" \t\n\r")
        return collapsed not in _BOOLEAN_LEXICAL or (collapsed == text and lit.ill_typed is True)
    if derives_from(datatype, _DECIMAL):
        # Never rdflib's flag: int() refuses more than 4,300 digits, and rdflib then calls a valid integer ill-typed.
        return not is_lexical_form(str(lit), datatype, exact=exact)
    if lit.ill_typed is True:
        return True
    if datatype in _FLOAT_TYPES:
        pattern = _FLOAT_LEXICAL if exact else _FLOAT_LEXICAL_NORMALIZED
        return pattern.fullmatch(str(lit).strip(" \t\n\r")) is None
    return False


def boolean_value(lit: Literal) -> bool | None:
    """The value of a well-formed ``xsd:boolean``, else ``None``. rdflib reads ``" true "`` as false and ill-typed."""
    if literal_datatype(lit) != _BOOLEAN or is_ill_typed(lit, exact=True):  # ``exact`` does not matter for a boolean
        return None
    return str(lit).strip(" \t\n\r") in ("true", "1")


def _number_pattern(datatype: str, *, exact: bool) -> re.Pattern[str] | None:
    """The lexical space of a numeric datatype; ``None`` for any other."""
    if datatype in _FLOAT_TYPES:
        return _FLOAT_LEXICAL if exact else _FLOAT_LEXICAL_NORMALIZED
    if not derives_from(datatype, _DECIMAL):
        return None
    return _INTEGER_LEXICAL if derives_from(datatype, _INTEGER) else _DECIMAL_LEXICAL


def is_lexical_form(text: str, datatype: str, *, exact: bool) -> bool:
    """Whether ``text`` is in the lexical space of the XSD datatype ``datatype``; true where no rule is checked here.

    For a text whose literal carries another datatype. No literal is built, because rdflib logs or warns when it cannot
    convert one. ``exact`` is as for :func:`is_ill_typed`.
    """
    if (valid := lexical_validity(datatype, text, exact=exact)) is not None:
        return valid
    collapsed = text.strip(" \t\n\r")
    if datatype == _BOOLEAN:
        return collapsed in _BOOLEAN_LEXICAL
    if (pattern := _number_pattern(datatype, exact=exact)) is None:
        return True
    if pattern.fullmatch(collapsed) is None:
        return False
    if datatype not in INT_BOUNDS:
        return True
    low, high = INT_BOUNDS[datatype]
    value = Decimal(collapsed)  # int() refuses thousands of digits
    return (low is None or value >= low) and (high is None or value <= high)


def _value_in_integer_range(lit: Literal, datatype: str, range_: str) -> bool:
    """Inside the decimal family, whether a well-formed literal's value is in the value space of an integer range."""
    bounds = INT_BOUNDS.get(range_)
    if bounds is None or not derives_from(datatype, _DECIMAL):
        return False
    value = Decimal(str(lit).strip(" \t\n\r"))  # not lit.value: rdflib has none for thousands of digits
    if value != value.to_integral_value():
        return False
    low, high = bounds
    return (low is None or value >= low) and (high is None or value <= high)


def _value_in_other_range(lit: Literal, datatype: str, range_: str, *, exact: bool) -> bool:
    """Value tests outside the decimal family: the string family, ``dateTimeStamp`` and the two duration subtypes."""
    if is_string_datatype(range_):
        return is_string_datatype(datatype) and is_string_value_of(string_value(datatype, str(lit)), range_)
    if range_ == XSD_NS + "dateTimeStamp":
        return derives_from(datatype, XSD_NS + "dateTime") and lexical_validity(range_, str(lit), exact=exact) is True
    return derives_from(datatype, XSD_NS + "duration") and is_duration_value_of(str(lit), range_)


def _from_plain_literal(lit: Literal) -> Literal:
    """The string or tagged string that a well-formed ``rdf:PlainLiteral`` denotes (``text@tag``)."""
    text, _, tag = str(lit).rpartition("@")
    return Literal(text, lang=tag) if tag else Literal(text)


def _rational_in(lit: Literal, range_: str) -> bool:
    """Whether the value of a well-formed ``owl:rational`` is in the value space of the XSD datatype ``range_``."""
    decimals = (_DECIMAL, XSD_NS + "anyAtomicType", XSD_NS + "anySimpleType")
    if range_ not in INT_BOUNDS and range_ not in decimals:
        return False
    # All in Decimal: int() refuses thousands of digits, and int arithmetic (converting, gcd) is quadratic in them.
    top, _, bottom = str(lit).partition("/")  # no "/" only for a whole Fraction that rdflib wrote
    with localcontext(Context(prec=MAX_PREC, Emax=MAX_EMAX, Emin=MIN_EMIN, traps=[Inexact])):
        numerator, denominator = Decimal(top), Decimal(bottom or "1")
        if range_ in INT_BOUNDS:
            if numerator % denominator:
                return False
            value = numerator // denominator
            low, high = INT_BOUNDS[range_]
            return (low is None or value >= low) and (high is None or value <= high)
        # An xsd:decimal is a fraction over a power of ten. Neither 2 nor 5 can occur in the denominator more than four
        # times per digit of it, so if any power of ten makes the division exact, this one does.
        return not numerator.scaleb(4 * len(denominator.as_tuple().digits)) % denominator


def satisfies_range(lit: Literal, range_: URIRef, *, exact: bool) -> bool:
    """Whether a literal's value is in the value space of the datatype ``range_`` (see the module docstring).

    ``exact`` is as for :func:`is_ill_typed`: whether the literal's text is the author's own.
    """
    if range_ == RDFS.Literal:
        return True
    if is_ill_typed(lit, exact=exact):
        return False
    if literal_datatype(lit) == str(RDF.PlainLiteral):
        lit = _from_plain_literal(lit)
    datatype, target = literal_datatype(lit), str(range_)
    if datatype == str(OWL.rational) and target.startswith(XSD_NS):
        return _rational_in(lit, target)
    if target == str(RDF.PlainLiteral):
        # OWL 2 section 4.3: the strings and the language-tagged strings.
        return datatype == LANG_STRING or derives_from(datatype, XSD_STRING)
    if range_ in (OWL.real, OWL.rational):
        # OWL 2 section 4.1: every decimal is a rational and every rational a real; float and double are disjoint.
        rationals = (str(OWL.rational), _DECIMAL)
        return datatype == target or any(derives_from(datatype, base) for base in rationals)
    return (
        derives_from(datatype, target)
        or _value_in_integer_range(lit, datatype, target)
        or _value_in_other_range(lit, datatype, target, exact=exact)
    )
