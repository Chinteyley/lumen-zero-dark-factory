"""Hashable version keys. Compare keys only within one ecosystem.

The key encodes equality and ordering, never the original spelling. The service keeps
release and scan text separately for records.
"""
from functools import lru_cache
import re

_NUMBER = r"(?:0|[1-9][0-9]{0,8})"
_TRIPLE = rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}"
_IDENTIFIERS = r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*"
_PLAIN = re.compile(_TRIPLE)
_WREN = re.compile(rf"({_TRIPLE})(?:-({_IDENTIFIERS}))?(?:\+{_IDENTIFIERS})?")
_HERON = re.compile(rf"(?:({_NUMBER})!)?({_NUMBER}(?:\.{_NUMBER}){{0,4}})"
                    rf"(?:(a|b|rc|\.post|\.dev)({_NUMBER}))?")
_SUFFIXES = (".dev", "a", "b", "rc", None, ".post")
_CRANE = re.compile(rf"(?:({_NUMBER}):)?([0-9][0-9a-zA-Z.+~]*)(?:-([0-9a-zA-Z.+~]+))?")
_CRANE_RUNS = re.compile(r"([^0-9]*)([0-9]*)")
# '~' < end of run < letters (in ASCII order) < '.' < '+'
_TRANSLATE = str.maketrans({"~": "\x00", ".": "{", "+": "|"})
_END = "\x01"
ECOSYSTEMS = ("plain", "wren", "heron", "crane")


def _identifier(text):
    if not text.isdigit():
        return (0, text)
    if len(text) > 9 or (len(text) > 1 and text[0] == "0"):
        raise ValueError("invalid numeric pre-release identifier")
    return (1, int(text))


def _part(text):
    """Compare alternating crane runs, including the empty run past the end.

    Each pair has a non-digit run terminated by an explicit end marker, then a
    number. The final empty pair puts 1~rc before 1, and 1 before 1a.
    """
    pairs = []
    for letters, digits in _CRANE_RUNS.findall(text):
        if len(digits) > 9:
            raise ValueError("crane digit run too long")
        pairs.append((letters.translate(_TRANSLATE) + _END, int(digits or "0")))
    return tuple(pairs)


def key(ecosystem, text):
    """Return the ecosystem's comparable key, raising ValueError on malformed input."""
    if ecosystem not in ECOSYSTEMS or not isinstance(text, str) or len(text) > 64:
        raise ValueError("invalid ecosystem or version")
    return _parse(ecosystem, text)


@lru_cache(maxsize=16384)
def _parse(ecosystem, text):
    if ecosystem == "plain" and _PLAIN.fullmatch(text):
        return tuple(map(int, text.split(".")))
    if ecosystem == "wren" and (match := _WREN.fullmatch(text)):
        triple, pre = match.groups()
        ids = tuple(_identifier(part) for part in pre.split(".")) if pre else ()
        return tuple(map(int, triple.split("."))), pre is None, ids
    if ecosystem == "heron" and (match := _HERON.fullmatch(text)):
        epoch, release, suffix, number = match.groups()
        components = tuple(map(int, release.split(".")))
        padded = components + (0,) * (5 - len(components))
        return int(epoch or "0"), padded, _SUFFIXES.index(suffix), int(number or "0")
    if ecosystem == "crane" and (match := _CRANE.fullmatch(text)):
        epoch, upstream, revision = match.groups()
        return int(epoch or "0"), _part(upstream), _part(revision or "0")
    raise ValueError(f"invalid {ecosystem} version")
