"""Request validation: the value rules of spec §3 and §4.

Every helper raises `Invalid` (→ 422 validation_failed) on a value the spec does not allow.
Booleans are never integers here, and floats are never accepted where an integer is expected.
"""
from __future__ import annotations

import re

from . import versions

PACKAGE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


class Invalid(Exception):
    """A request value the spec does not allow: 422 validation_failed."""


def obj(value, required, optional=()):
    """A JSON object holding every `required` field, any `optional` ones, and nothing else."""
    if not isinstance(value, dict):
        raise Invalid("expected a JSON object")
    missing = [name for name in required if name not in value]
    if missing:
        raise Invalid(f"missing field {missing[0]!r}")
    allowed = set(required) | set(optional)
    extra = sorted(name for name in value if name not in allowed)
    if extra:
        raise Invalid(f"unknown field {extra[0]!r}")
    return value


def integer(value, name, low, high=None):
    """An integer (not a boolean) within [low, high]."""
    if type(value) is not int:  # pylint: disable=unidiomatic-typecheck  # bool is excluded
        raise Invalid(f"{name} must be an integer")
    if value < low or (high is not None and value > high):
        raise Invalid(f"{name} out of range")
    return value


def day(value):
    """A request's `day` (spec §3): an integer 0 or more."""
    return integer(value, "day", 0)


def package_key(row):
    """The identity shared by releases, advisories, scans and yanks."""
    ecosystem = row.get("ecosystem", "plain")
    if ecosystem not in versions.ECOSYSTEMS:
        raise Invalid("invalid ecosystem")
    return ecosystem, package(row["package"])


def version(ecosystem, value, name="version"):
    """Validate a version for this ecosystem and return its order key."""
    try:
        return versions.key(ecosystem, value)
    except ValueError as failure:
        raise Invalid(f"{name} is not a {ecosystem} version") from failure


def package(value):
    """A package name (spec §3)."""
    if not isinstance(value, str) or not PACKAGE_RE.fullmatch(value):
        raise Invalid("package is not a package name")
    return value


def ident(value, name):
    """An id (spec §3)."""
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        raise Invalid(f"{name} is not an id")
    return value


def is_ident(value):
    """Whether `value` is a well-formed id."""
    return isinstance(value, str) and ID_RE.fullmatch(value) is not None


def token(value, name="token"):
    """A token: a non-empty string."""
    if not isinstance(value, str) or not value:
        raise Invalid(f"{name} must be a non-empty string")
    return value


def criticality(value):
    """A deployment's criticality (spec §4): 1 to 5."""
    return integer(value, "criticality", 1, 5)


def windows(value):
    """A deployment's windows (spec §4): a non-empty list of distinct integers 0 to 6."""
    if not isinstance(value, list) or not value:
        raise Invalid("windows must be a non-empty list")
    for one in value:
        integer(one, "windows entry", 0, 6)
    if len(set(value)) != len(value):
        raise Invalid("windows must be distinct")
    return frozenset(value)


def ranges(ecosystem, value):
    """An advisory's ranges (spec §3, §7): 1 to 10 ranges, as (introduced, fixed) tuples of
    parsed versions or None. Both keys are required in every range (decision D3)."""
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        raise Invalid("ranges must hold 1 to 10 ranges")
    parsed = []
    for one in value:
        obj(one, ("introduced", "fixed"))
        introduced = (None if one["introduced"] is None else
                      version(ecosystem, one["introduced"], "introduced"))
        fixed = None if one["fixed"] is None else version(ecosystem, one["fixed"], "fixed")
        if introduced is not None and fixed is not None and not introduced < fixed:
            raise Invalid("introduced must be older than fixed")
        parsed.append((introduced, fixed))
    return parsed


MAX_REQUIRES = 10                   # stage 3: "a list of up to 10 requirements"


def requires(ecosystem, own, value):
    """A release's `requires` (stage 3, decision D30): a list of at most 10 entries
    `{"package", "range"}`, each naming a package of the release's ecosystem other than its
    own, at most once, with one range per D3. Returns ((dep package key, (introduced,
    fixed)), ...) in request order."""
    if not isinstance(value, list) or len(value) > MAX_REQUIRES:
        raise Invalid(f"requires must be a list of at most {MAX_REQUIRES} requirements")
    parsed, named = [], set()
    for entry in value:
        obj(entry, ("package", "range"))
        name = package(entry["package"])
        if name == own:
            raise Invalid("a release cannot require its own package")
        if name in named:
            raise Invalid(f"requires names {name} twice")
        named.add(name)
        parsed.append(((ecosystem, name), ranges(ecosystem, [entry["range"]])[0]))
    return tuple(parsed)


def inside(parsed_version, parsed_ranges):
    """Whether a version lies inside any of the ranges (spec §3)."""
    for introduced, fixed in parsed_ranges:
        if (introduced is None or parsed_version >= introduced) and \
                (fixed is None or parsed_version < fixed):
            return True
    return False
