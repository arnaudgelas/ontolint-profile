"""Lexical spaces of XSD 1.1 datatypes that rdflib does not check, or checks wrongly.

The rules are transcribed from the productions and regular expressions of XML Schema 1.1 Part 2
(https://www.w3.org/TR/xmlschema11-2/); the section of each datatype is named beside its rule. For the datatypes listed
here they replace rdflib's ``ill_typed`` flag in both directions: rdflib 7.6.0 accepts ``"2020-01-01 00:00:00"`` as an
``xsd:dateTime`` and rejects the valid ``"24:00:00"`` as an ``xsd:time`` and ``"-0044-03-15"`` as an ``xsd:date``.

``whiteSpace`` is ``collapse`` for every datatype here, so XML whitespace (space, tab, line feed, carriage return)
around a value is removed before the text is judged.

``xsd:anyURI``, ``xsd:normalizedString`` and ``xsd:token`` have nothing to check (:func:`has_no_lexical_rule`): the
lexical space of ``anyURI`` is every string of XML characters (section 3.3.17.2; whether it is a legal IRI is not part
of the datatype), and whitespace processing turns any string into a ``normalizedString`` or a ``token``.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from rdflib import OWL, RDF, XSD

_NS = str(XSD)
_XML_SPACE = " \t\n\r"

# Date and time fragments, XSD 1.1 Part 2 sections 3.3.7 to 3.3.14. ASCII digits only.
_YEAR = r"-?(?:[1-9][0-9]{3,}|0[0-9]{3})"
_MONTH = r"(?:0[1-9]|1[0-2])"
_DAY = r"(?:0[1-9]|[12][0-9]|3[01])"
_TIME = r"(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?|24:00:00(?:\.0+)?)"
_TZ = r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))"

# Durations, section 3.3.6.2. The section states the language as regular expressions, which want a digit on both sides
# of a decimal point in the seconds, as XSD 1.0 did. Its production [11] would also admit ``1.S`` and ``.5S`` through a
# generic numeral; the regular expressions are followed, so those stay invalid, as rdflib already had them.
_SECONDS = r"[0-9]+(?:\.[0-9]+)?S"
_YEAR_MONTH = r"(?:[0-9]+Y(?:[0-9]+M)?|[0-9]+M)"
_TIME_PART = rf"T(?:[0-9]+H(?:[0-9]+M)?(?:{_SECONDS})?|[0-9]+M(?:{_SECONDS})?|{_SECONDS})"
_DAY_TIME = rf"(?:[0-9]+D(?:{_TIME_PART})?|{_TIME_PART})"

# Names, XML 1.0 fifth edition (https://www.w3.org/TR/xml/) productions [4], [4a], [5] and [7]; XML 1.1 has the same
# characters. NCName is a Name without a colon (Namespaces in XML).
_NAME_START = (
    "A-Z_a-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u037d\u037f-\u1fff\u200c-\u200d\u2070-\u218f"
    "\u2c00-\u2fef\u3001-\ud7ff\uf900-\ufdcf\ufdf0-\ufffd\U00010000-\U000effff"
)
_NAME_REST = _NAME_START + "\\-.0-9\u00b7\u0300-\u036f\u203f-\u2040"
_NC_NAME = f"[{_NAME_START}][{_NAME_REST}]*"

_PATTERNS: dict[str, re.Pattern[str]] = {
    _NS + name: re.compile(pattern)
    for name, pattern in {
        "gYear": rf"{_YEAR}{_TZ}?",
        "gYearMonth": rf"{_YEAR}-{_MONTH}{_TZ}?",
        "gMonth": rf"--{_MONTH}{_TZ}?",
        "gDay": rf"---{_DAY}{_TZ}?",
        "time": rf"{_TIME}{_TZ}?",
        "duration": rf"-?P(?:{_YEAR_MONTH}(?:{_DAY_TIME})?|{_DAY_TIME})",
        # sections 3.4.26 and 3.4.27
        "yearMonthDuration": rf"-?P{_YEAR_MONTH}",
        "dayTimeDuration": rf"-?P{_DAY_TIME}",
        # section 3.4.3: the pattern, not the BCP 47 registry
        "language": r"[a-zA-Z]{1,8}(?:-[a-zA-Z0-9]{1,8})*",
        # sections 3.4.4 and 3.4.6 to 3.4.11
        "NMTOKEN": f"[:{_NAME_REST}]+",
        "Name": f"[:{_NAME_START}][:{_NAME_REST}]*",
        "NCName": _NC_NAME,
        "ID": _NC_NAME,
        "IDREF": _NC_NAME,
        "ENTITY": _NC_NAME,
    }.items()
}

# Datatypes with a day of the month, which must also exist in that month ("Day-of-month Representations").
_CALENDAR: dict[str, re.Pattern[str]] = {
    _NS + name: re.compile(pattern)
    for name, pattern in {
        "date": rf"(?P<year>{_YEAR})-(?P<month>{_MONTH})-(?P<day>{_DAY}){_TZ}?",
        "dateTime": rf"(?P<year>{_YEAR})-(?P<month>{_MONTH})-(?P<day>{_DAY})T{_TIME}{_TZ}?",
        # section 3.4.28: the time zone is required
        "dateTimeStamp": rf"(?P<year>{_YEAR})-(?P<month>{_MONTH})-(?P<day>{_DAY})T{_TIME}{_TZ}",
        "gMonthDay": rf"--(?P<month>{_MONTH})-(?P<day>{_DAY}){_TZ}?",
    }.items()
}
_DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_FEBRUARY = 2


def _calendar(match: re.Match[str]) -> bool:
    month, day = int(match["month"]), int(match["day"])
    if day > _DAYS_IN_MONTH[month - 1]:
        return False
    year = match.groupdict().get("year")
    if year is None or month != _FEBRUARY or day < _DAYS_IN_MONTH[1]:
        return True
    # 10000 is a multiple of 400, so the last four digits decide, whatever the sign and however long the year.
    last = int(year[-4:])
    return last % 4 == 0 and (last % 100 != 0 or last % 400 == 0)


# base64Binary, section 3.3.16.2. Collapsing whitespace leaves single spaces, which the grammar allows between any two
# characters, so whitespace is removed and the rest is checked: groups of four, padding only at the end, and the last
# character before the padding must have its unused bits zero (productions [36] and [38]).
_BASE64 = re.compile(r"[A-Za-z0-9+/]*(?:(?<=[AEIMQUYcgkosw048])=|(?<=[AQgw])==)?")


# hexBinary, section 3.3.15.2: pairs of hex digits. Counted rather than matched pair by pair, which would cost memory on
# a large value.
_HEX = re.compile(r"[0-9a-fA-F]*")


def _hex(text: str) -> bool:
    return len(text) % 2 == 0 and _HEX.fullmatch(text) is not None


def _base64(text: str) -> bool:
    # Only XML whitespace: str.split() would also drop a no-break space or a form feed.
    packed = re.sub(f"[{_XML_SPACE}]+", "", text)
    return len(packed) % 4 == 0 and _BASE64.fullmatch(packed) is not None


def _pattern(datatype: str) -> Callable[[str], bool]:
    pattern = _PATTERNS[datatype]
    return lambda text: pattern.fullmatch(text) is not None


def _dated(datatype: str) -> Callable[[str], bool]:
    pattern = _CALENDAR[datatype]

    def check(text: str) -> bool:
        match = pattern.fullmatch(text)
        return match is not None and _calendar(match)

    return check


_CHECKS: dict[str, Callable[[str], bool]] = {
    **{datatype: _pattern(datatype) for datatype in _PATTERNS},
    **{datatype: _dated(datatype) for datatype in _CALENDAR},
    _NS + "hexBinary": _hex,
    _NS + "base64Binary": _base64,
}

_NO_LEXICAL_RULE = frozenset(_NS + name for name in ("anyURI", "normalizedString", "token"))

# Outside XSD and unknown to rdflib. No whitespace processing is defined for them, so the text is judged as it is.
# OWL 2 section 4.1: owl:real has no lexical forms; owl:rational is ``numerator '/' denominator``, two xsd:integer
# numerals, the denominator positive and without a plus sign, and no whitespace. rdf:PlainLiteral section 3:
# ``text@tag`` with the tag empty or a language tag (judged by shape, as xsd:language is).
_RATIONAL = re.compile(r"[+-]?[0-9]+/0*[1-9][0-9]*")


def _plain_literal(text: str) -> bool:
    _, at, tag = text.rpartition("@")
    return bool(at) and (not tag or _CHECKS[_NS + "language"](tag))


_AS_WRITTEN: dict[str, Callable[[str], bool]] = {
    str(OWL.real): lambda _: False,
    str(OWL.rational): lambda text: _RATIONAL.fullmatch(text) is not None,
    str(RDF.PlainLiteral): _plain_literal,
    # RDF 1.1 Concepts, section 5.2: any string. rdflib wants what a strict HTML parser takes without recovering.
    str(RDF.HTML): lambda _: True,
}

# What rdflib's normalization writes although it is outside the lexical space: any zero duration becomes "P0D", also
# for xsd:yearMonthDuration. In a graph the caller parsed it cannot be told from the author's own text.
_WRITTEN_BY_RDFLIB = frozenset({(_NS + "yearMonthDuration", "P0D")})


def is_checked(datatype: str) -> bool:
    """True when :func:`lexical_validity` judges this datatype."""
    return datatype in _CHECKS or datatype in _AS_WRITTEN


def has_no_lexical_rule(datatype: str) -> bool:
    """True for a datatype whose lexical form cannot be wrong, so a literal of it is not one that was checked."""
    return datatype in _NO_LEXICAL_RULE


# The string family: what whitespace processing does (whiteSpace facet: preserve, replace or collapse) and, below
# ``token``, the pattern of the value space. Sections 3.3.1 and 3.4.1 to 3.4.11.
_STRING_FAMILY = tuple(
    _NS + name
    for name in (
        "string",
        "normalizedString",
        "token",
        "language",
        "NMTOKEN",
        "Name",
        "NCName",
        "ID",
        "IDREF",
        "ENTITY",
    )
)
_DURATION_PARTS = re.compile(r"-?P([0-9]+Y)?([0-9]+M)?(?P<day_time>.*)")


def string_value(datatype: str, text: str) -> str:
    """The value of a valid literal of a string datatype: ``text`` after that datatype's whitespace processing."""
    if datatype == _NS + "string":
        return text
    replaced = text.translate(str.maketrans("\t\n\r", "   "))
    if datatype == _NS + "normalizedString":
        return replaced
    return " ".join(part for part in replaced.split(" ") if part)


def is_string_value_of(value: str, datatype: str) -> bool:
    """Whether the string ``value``, taken as it is, is in the value space of the string datatype ``datatype``."""
    if datatype == _NS + "string":
        return True
    if any(character in value for character in "\t\n\r"):
        return False
    if datatype == _NS + "normalizedString":
        return True
    if datatype == _NS + "token":
        return value == string_value(datatype, value)
    return _CHECKS[datatype](value)


def is_string_datatype(datatype: str) -> bool:
    """True for ``xsd:string`` and the atomic datatypes derived from it."""
    return datatype in _STRING_FAMILY


def is_duration_value_of(text: str, datatype: str) -> bool:
    """Whether a valid ``xsd:duration`` lexical form denotes a value of ``datatype``.

    A duration value is a number of months and a number of seconds. ``yearMonthDuration`` holds those with no seconds,
    ``dayTimeDuration`` those with no months, so the zero duration is in both (sections 3.4.26 and 3.4.27).
    """
    match = _DURATION_PARTS.fullmatch(text.strip(_XML_SPACE))
    if match is None:
        return False
    if datatype == _NS + "yearMonthDuration":
        return not re.search("[1-9]", match["day_time"])
    if datatype == _NS + "dayTimeDuration":
        return not re.search("[1-9]", f"{match[1]}{match[2]}")
    return False


def lexical_validity(datatype: str, text: str, *, exact: bool) -> bool | None:
    """Whether ``text`` is in the lexical space of ``datatype``; ``None`` for a datatype this module does not check.

    ``exact`` is as for :func:`ontolint_profile.xsd.is_ill_typed`: whether the text is the author's own.
    """
    if (as_written := _AS_WRITTEN.get(datatype)) is not None:
        return as_written(text)
    check = _CHECKS.get(datatype)
    if check is None:
        return None
    collapsed = text.strip(_XML_SPACE)
    if not exact and (datatype, collapsed) in _WRITTEN_BY_RDFLIB:
        return True
    return check(collapsed)
