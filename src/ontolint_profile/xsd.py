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
  Outside the decimal family only derivation is used: a value-based test for strings, durations or dates is not
  implemented, so for example ``"abc"`` (an ``xsd:string``) is not accepted for a range of ``xsd:token`` even though
  that value is a valid token.

An ill-typed literal (a lexical form outside its datatype's lexical space, such as ``"abc"^^xsd:integer`` or
``"300"^^xsd:unsignedByte``) has no value in the datatype's value space, so it satisfies no datatype range other than
``rdfs:Literal``.
"""

from __future__ import annotations

import re
from decimal import Decimal

from rdflib import RDF, RDFS, XSD, Literal, URIRef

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


def is_ill_typed(lit: Literal) -> bool:
    """True only when the lexical form is known to be outside its datatype's lexical space.

    rdflib checks the integer family's bounds too (``"300"^^xsd:unsignedByte`` is ill-typed). For the decimal family
    the XSD lexical space is also checked here, because rdflib accepts what Python's number parsers accept
    (``"NaN"``, ``"1e3"``, ``"1_000"``, non-ASCII digits), none of which is a valid ``xsd:decimal``. A datatype
    rdflib cannot check (``ill_typed`` is ``None``) is not called ill-typed: unknown is not invalid.

    Limitation: rdflib normalizes many numeric lexical forms while parsing (``"1e3"^^xsd:decimal`` becomes ``"1000"``,
    ``"1_000"`` and non-ASCII digits likewise), so those invalid originals are never seen. ``"NaN"`` and ``"INF"``
    survive normalization and are caught.
    """
    if lit.language is not None:
        return False
    if lit.ill_typed is True:
        return True
    datatype = literal_datatype(lit)
    if not derives_from(datatype, _DECIMAL):
        return False
    pattern = _INTEGER_LEXICAL if derives_from(datatype, _INTEGER) else _DECIMAL_LEXICAL
    return pattern.fullmatch(str(lit).strip(" \t\n\r")) is None


def _integral_value(lit: Literal) -> int | None:
    value = lit.value
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, Decimal) and value.is_finite() and value == value.to_integral_value():
        return int(value)
    return None


def _value_in_integer_range(lit: Literal, datatype: str, range_: str) -> bool:
    """Inside the decimal family, whether the literal's value lies in the value space of an integer-family range."""
    bounds = INT_BOUNDS.get(range_)
    if bounds is None or not derives_from(datatype, _DECIMAL):
        return False
    value = _integral_value(lit)
    if value is None:
        return False
    low, high = bounds
    return (low is None or value >= low) and (high is None or value <= high)


def satisfies_range(lit: Literal, range_: URIRef) -> bool:
    """Whether a literal's value is in the value space of the datatype ``range_`` (see the module docstring)."""
    if range_ == RDFS.Literal:
        return True
    if is_ill_typed(lit):
        return False
    datatype, target = literal_datatype(lit), str(range_)
    return derives_from(datatype, target) or _value_in_integer_range(lit, datatype, target)
