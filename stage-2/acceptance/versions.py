"""Version grammar and order for the four ecosystems, written from stage-2 LEDGER L210-L245.

`key(eco, text)` returns a sort key (raises ValueError when `text` is not a version of
`eco`); `same`, `older` and `inside` compare with it. Used as the oracle of the suite.
"""
from __future__ import annotations

import functools
import re

ECOSYSTEMS = ("plain", "wren", "heron", "crane")
LONGEST = 64                                        # L211
NUM = r"(?:0|[1-9][0-9]{0,8})"                      # L216: a number
_PLAIN = re.compile(rf"({NUM})\.({NUM})\.({NUM})")
_ID = r"[0-9A-Za-z-]+"
_WREN = re.compile(rf"({NUM})\.({NUM})\.({NUM})(?:-({_ID}(?:\.{_ID})*))?(?:\+({_ID}(?:\.{_ID})*))?")
_HERON = re.compile(rf"(?:({NUM})!)?({NUM}(?:\.{NUM}){{0,4}})(?:(a|b|rc)({NUM})|\.(post|dev)({NUM}))?")
_CRANE = re.compile(rf"(?:({NUM}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?")
_SUFFIX_RANK = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, "post": 5}   # L236


def _plain(text):
    m = _PLAIN.fullmatch(text)
    if not m:
        raise ValueError(text)
    return tuple(int(x) for x in m.groups())


class _WrenKey:
    """L225-L229 as a comparable object."""

    def __init__(self, core, pre):
        self.core, self.pre = core, pre            # pre: None or tuple of (is_num, value)

    def _cmp(self, other):
        if self.core != other.core:
            return -1 if self.core < other.core else 1
        a, b = self.pre, other.pre
        if a is None and b is None:
            return 0
        if a is None:                              # L226: no pre-release is newer
            return 1
        if b is None:
            return -1
        for x, y in zip(a, b):                     # L227
            if x == y:
                continue
            if x[0] and y[0]:
                return -1 if x[1] < y[1] else 1
            if not x[0] and not y[0]:
                return -1 if x[1] < y[1] else 1
            return 1 if x[0] else -1               # numeric newer than alphanumeric
        if len(a) == len(b):
            return 0
        return -1 if len(a) < len(b) else 1        # L228: the shorter prefix is older

    def __lt__(self, o): return self._cmp(o) < 0
    def __le__(self, o): return self._cmp(o) <= 0
    def __gt__(self, o): return self._cmp(o) > 0
    def __ge__(self, o): return self._cmp(o) >= 0
    def __eq__(self, o): return self._cmp(o) == 0
    def __hash__(self): return hash((self.core, self.pre))


def _wren(text):
    m = _WREN.fullmatch(text)
    if not m:
        raise ValueError(text)
    core = tuple(int(x) for x in m.groups()[:3])
    pre = None
    if m[4] is not None:
        ids = []
        for ident in m[4].split("."):
            if ident.isdigit():                    # L224: numeric must be a number
                if not re.fullmatch(NUM, ident):
                    raise ValueError(text)
                ids.append((1, int(ident)))
            else:
                ids.append((0, ident))
        pre = tuple(ids)
    return _WrenKey(core, pre)


def _heron(text):
    m = _HERON.fullmatch(text)
    if not m:
        raise ValueError(text)
    epoch, release, k1, n1, k2, n2 = m.groups()
    nums = [int(x) for x in release.split(".")]
    nums += [0] * (5 - len(nums))                  # L235: shorter taken as followed by zeros
    kind, n = (k1, n1) if k1 else (k2, n2)
    return (int(epoch or 0), tuple(nums), _SUFFIX_RANK[kind], int(n or 0))


def _char_rank(c):
    # L245: '~' < end of run < letters (as strings) < '.' < '+'
    if c == "~":
        return (0, "")
    if c.isalpha():
        return (2, c)
    if c == ".":
        return (3, "")
    if c == "+":
        return (4, "")
    raise ValueError(c)


_END_RANK = (1, "")


def _cmp_nondigit(a, b):
    for i in range(max(len(a), len(b))):
        x = _char_rank(a[i]) if i < len(a) else _END_RANK
        y = _char_rank(b[i]) if i < len(b) else _END_RANK
        if x != y:
            return -1 if x < y else 1
    return 0


def _runs(part):
    out, i = [], 0
    while i < len(part):
        j = i
        while j < len(part) and not part[j].isdigit():
            j += 1
        k = j
        while k < len(part) and part[k].isdigit():
            k += 1
        out.append((part[i:j], int(part[j:k] or 0)))
        i = k
    return out


def _cmp_part(a, b):
    ra, rb = _runs(a), _runs(b)
    for i in range(max(len(ra), len(rb))):
        x = ra[i] if i < len(ra) else ("", 0)
        y = rb[i] if i < len(rb) else ("", 0)
        c = _cmp_nondigit(x[0], y[0])
        if c:
            return c
        if x[1] != y[1]:
            return -1 if x[1] < y[1] else 1
    return 0


class _CraneKey:
    def __init__(self, epoch, upstream, revision):
        self.epoch, self.up, self.rev = epoch, upstream, revision

    def _cmp(self, o):
        if self.epoch != o.epoch:
            return -1 if self.epoch < o.epoch else 1
        return _cmp_part(self.up, o.up) or _cmp_part(self.rev, o.rev)

    def __lt__(self, o): return self._cmp(o) < 0
    def __le__(self, o): return self._cmp(o) <= 0
    def __gt__(self, o): return self._cmp(o) > 0
    def __ge__(self, o): return self._cmp(o) >= 0
    def __eq__(self, o): return self._cmp(o) == 0
    def __hash__(self): return hash(self.epoch)


def _crane(text):
    m = _CRANE.fullmatch(text)
    if not m or re.search(r"[0-9]{10}", text):     # L242: digit runs at most 9 long
        raise ValueError(text)
    epoch, up, rev = m.groups()
    return _CraneKey(int(epoch or 0), up, rev if rev is not None else "0")


_PARSERS = {"plain": _plain, "wren": _wren, "heron": _heron, "crane": _crane}


@functools.lru_cache(maxsize=None)
def key(eco: str, text: str):
    if not isinstance(text, str) or len(text) > LONGEST or not text.isascii():
        raise ValueError(text)
    return _PARSERS[eco](text)


def valid(eco: str, text) -> bool:
    try:
        key(eco, text)
        return True
    except (ValueError, TypeError):
        return False


def older(eco, a, b) -> bool:
    return key(eco, a) < key(eco, b)


def same(eco, a, b) -> bool:
    return key(eco, a) == key(eco, b)


def inside(eco, v, ranges) -> bool:
    x = key(eco, v)
    for r in ranges:
        lo, hi = r["introduced"], r["fixed"]
        if (lo is None or x >= key(eco, lo)) and (hi is None or x < key(eco, hi)):
            return True
    return False


def group(eco, text):
    """A hashable identity of the version (for slot counting and same-version sets)."""
    k = key(eco, text)
    if eco == "crane":
        # canonical text for hashing: compare with every known member instead
        return ("crane", k.epoch, _canon_part(k.up), _canon_part(k.rev))
    if eco == "wren":
        return ("wren", k.core, k.pre)
    return (eco, k)


def _canon_part(part):
    runs = [(nd, n) for nd, n in _runs(part)]
    while runs and runs[-1] == ("", 0):
        runs.pop()
    return tuple(runs)
