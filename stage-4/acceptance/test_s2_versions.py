"""Stage 2 versions: grammar per ecosystem (L211, L216, L220-L245), order (L213, L225-L245)
and "the same version" (L213-L215, D21). Expectations come from versions.py, the oracle
written from the ledger."""
from __future__ import annotations

import itertools

import pytest

import versions as V
from helpers import err, ok

# --- grammar ----------------------------------------------------------------------------

GOOD = {
    "plain": ["0.0.0", "1.2.3", "999999999.0.0", "10.20.30"],
    "wren": ["1.4.0", "1.4.0-rc.2", "1.4.0+exp.7", "1.4.0-rc.2+exp.7", "1.0.0-0a", "1.0.0+01",
             "1.0.0-a-b", "1.0.0--", "1.0.0-0", "1.0.0-x.123456789", "1.0.0+-", "0.0.0-Z.9",
             "1.0.0+a.b.c", "999999999.999999999.999999999"],
    "heron": ["2.0", "1.4.2", "1!0.3", "2.0rc1", "2.0.post3", "3.1.dev0", "0", "1.2.3.4.5",
              "2.0a0", "2.0b1", "0!0", "999999999!1", "1.2.3.4.5rc1", "7.post0"],
    "crane": ["1.2", "1.2-3", "2:0.9~rc1-1", "1.10+dfsg.1", "0", "1.0-a", "1.0-~", "01.0",
              "000000001", "1.0~", "1.0.", "1+", "1.0-1.2+b~c", "123456789", "0:0",
              "1A.z~+-0", "007-007"],
}
BAD = {
    "plain": ["1.0", "01.0.0", "1.0.0-rc1", "1.0.0+b", "1!1.0.0", "1:1.0.0", "1.0.0.0",
              "1234567890.0.0", "v1.0.0", " 1.0.0", ""],
    "wren": ["1.0", "1.0.0-", "1.0.0+", "1.0.0-a..b", "1.0.0-01", "1.0.0-1234567890",
             "01.0.0", "1.0.0-rc_1", "1.0.0+a+b", "v1.0.0", "1.0.0-é", "1.0.0 ",
             "1.0.0-.a", "1.0.0-a.", "1.0.0+a.", "1.0.0-00", "1.0.0-rc.01", "1.0.0.0",
             "1.0.0-a+", "1!1.0.0", ""],
    "heron": ["1.2.3.4.5.6", "2.0.rc1", "2.0post1", "2.0rc", "2.0a01", "2.0rc1.post1",
              "2.0.dev", "01.0", "2.0-1", "2.0RC1", "!2.0", "1!", "2.0.post1.dev0", "v2.0",
              "2.0dev0", "1.0.0.0.0.0", "2.", "2..0", "2.0a1b1", "1234567890.0", "01!1.0",
              "2.0c1", "2.0.a1", "1:2.0", "2.0+local", ""],
    "crane": ["a1", "1-2-3", "1.0-", "-1", "1:", "01:1.0", "1.0_1", "1.0 ", "1234567890",
              "1.0-1234567890", "1.0:1", "~1", "1.0-1-1", ".1", "1.0!1", "1.0-1:1",
              "1234567890:1.0", "1.0/1", "1.0-a b", ""],
}
NON_STRINGS = [1, 1.0, None, True, ["1.0.0"], {"v": "1.0.0"}]


def long_versions(eco):
    """(64-character valid version, 65-character text valid in grammar except length)."""
    return {
        "wren": ("1.0.0+" + "a" * 58, "1.0.0+" + "a" * 59),
        "heron": ("123456789!" + ".".join(["123456789"] * 5) + ".dev1",
                  "123456789!" + ".".join(["123456789"] * 5) + ".post1"),
        "crane": ("1" + "a" * 63, "1" + "a" * 64),
    }[eco]


def test_oracle_lists_are_consistent():
    for eco in V.ECOSYSTEMS:
        for v in GOOD[eco]:
            assert V.valid(eco, v), (eco, v)
        for v in BAD[eco]:
            assert not V.valid(eco, v), (eco, v)
    for eco in ("wren", "heron", "crane"):
        a, b = long_versions(eco)
        assert len(a) == 64 and len(b) == 65 and V.valid(eco, a) and not V.valid(eco, b)


@pytest.mark.parametrize("eco", V.ECOSYSTEMS)
def test_good_versions_accepted_everywhere(w, eco):                 # L211, L220-L242, L215
    for i, v in enumerate(GOOD[eco]):
        pkg = f"p{i}"
        assert ok(w.release(pkg, v, eco=eco), 201) == {
            "release": {"ecosystem": eco, "package": pkg, "version": v, "day": 0, "requires": []}}  # S3: L407
        rng = [{"introduced": v, "fixed": None}]
        body = ok(w.advise(f"A{i}", package=pkg, ranges=rng, eco=eco), 201)["advisory"]
        assert body["ranges"] == rng and body["ecosystem"] == eco
        dep = ok(w.scan("d3", 0, {(eco, pkg): v}))["deployment"]
        assert dep["packages"] == [{"ecosystem": eco, "package": pkg, "version": v}]
    ok(w.yank("p0", GOOD[eco][0], eco=eco))


@pytest.mark.parametrize("eco", V.ECOSYSTEMS)
def test_bad_versions_are_422_everywhere(w, eco):                   # L211, L037, D23
    ok(w.release("libz", GOOD[eco][0], eco=eco), 201)
    for v in BAD[eco] + NON_STRINGS:
        err(w.release("libz", v, eco=eco), 422, "validation_failed")
        if v is not None:                      # null is a valid bound (D3)
            err(w.advise("A1", ranges=[{"introduced": v, "fixed": None}], eco=eco), 422,
                "validation_failed")
            err(w.advise("A1", ranges=[{"introduced": None, "fixed": v}], eco=eco), 422,
                "validation_failed")
        # a bad version is a body error even when the package is unreleased (422 not 409)
        err(w.scan("d1", 0, {(eco, "libz"): v}), 422, "validation_failed")
        err(w.scan("d1", 0, {(eco, "nope"): v}), 422, "validation_failed")
        err(w.yank("libz", v, eco=eco), 422, "validation_failed")
    assert w.deployment("d1")["packages"] == []
    err(w.ops.get("/advisories/A1"), 404, "not_found")


@pytest.mark.parametrize("eco", ["wren", "heron", "crane"])
def test_version_length_limit_64(w, eco):                            # L211
    good, bad = long_versions(eco)
    for call in (lambda v: w.release("libz", v, eco=eco),
                 lambda v: w.advise("A9", ranges=[{"introduced": v, "fixed": None}], eco=eco),
                 lambda v: w.scan("d1", 0, {(eco, "libz"): v}),
                 lambda v: w.yank("libz", v, eco=eco)):
        err(call(bad), 422, "validation_failed")
    ok(w.release("libz", good, eco=eco), 201)
    ok(w.scan("d1", 0, {(eco, "libz"): good}))
    ok(w.advise("A9", ranges=[{"introduced": good, "fixed": None}], eco=eco), 201)
    assert ok(w.yank("libz", good, eco=eco))["yank"]["version"] == good


def test_version_of_another_ecosystem_is_422(w):                    # L211
    for eco, v in [("plain", "2.0"), ("plain", "1.0.0-rc.1"), ("heron", "1.0.0-rc.1"),
                   ("heron", "1:2.0"), ("wren", "2.0"), ("wren", "1!1.0.0"), ("crane", "1!2"),
                   ("crane", "a.1")]:
        err(w.release("libz", v, eco=eco), 422, "validation_failed")


# --- order ------------------------------------------------------------------------------

ORDER = {
    "plain": ["1.9.0", "1.10.0", "2.0.0", "0.0.0", "1.9.10", "10.0.0"],
    "wren": ["1.0.0-1", "1.0.0-10", "1.0.0-2", "1.0.0-B", "1.0.0-a", "1.0.0-a-b",
             "1.0.0-a.1", "1.0.0-a.b", "1.0.0-a.1.0", "1.0.0-0a", "1.0.0", "1.0.0+z",
             "1.0.0-rc.1+x", "1.0.0-rc.1", "1.9.0", "1.10.0", "0.9.9", "1.0.0-a.2",
             "1.0.0-a.10", "1.0.0-alpha"],
    "heron": ["2.0", "2.0.0", "0!2.0", "1!0.1", "2.0.dev1", "2.0a1", "2.0a10", "2.0a2",
              "2.0b1", "2.0rc1", "2.0.post1", "2.0.post10", "2.0.1", "2.0.0.0.1", "1.10",
              "1.9", "2.0.dev0", "10.0", "2", "2.0.0rc1", "1!0"],
    "crane": ["1.0", "1.0-0", "0:1.0", "01.0", "1.00", "1.0~rc1", "1.0~", "1.0~~", "1.0a",
              "1.0Z", "1.0z", "1.0.1", "1.0.", "1.0+x", "1.0.x", "1.0-1", "1.0-1~", "1.0-a",
              "1:0.1", "1.10", "1.9", "1.0.0", "1.0~rc1-1", "1.0+", "1.0~a", "1.0~b"],
}


@pytest.mark.parametrize("eco", V.ECOSYSTEMS)
def test_order_through_range_bounds(w, eco):                         # L212, L213, L040, L225-L245
    """A range is valid exactly when `introduced` is older than `fixed` in the advisory's
    ecosystem: probe every ordered pair."""
    wrong, n = [], 0
    for a, b in itertools.product(ORDER[eco], ORDER[eco]):
        n += 1
        r = w.advise(f"O{n}", ranges=[{"introduced": a, "fixed": b}], eco=eco)
        want = 201 if V.older(eco, a, b) else 422
        if r.status_code != want:
            wrong.append(f"{a!r} vs {b!r}: expected {want}, got {r.status_code}")
    assert not wrong, f"{len(wrong)} of {n} {eco} pairs misordered:\n" + "\n".join(wrong[:40])


@pytest.mark.parametrize("eco", V.ECOSYSTEMS)
def test_order_through_exposures(w, eco):                            # L002, L039, L213, L215
    """Exposures follow the ecosystem's order: scan each distinct version and compare."""
    distinct = []
    for v in ORDER[eco]:
        if not any(V.same(eco, v, d) for d in distinct):
            distinct.append(v)
    ok(w.release("libz", distinct[0], eco=eco), 201)
    for v in distinct[1:]:
        ok(w.release("libz", v, eco=eco), 201)
    srt = sorted(distinct, key=lambda v: V.key(eco, v))
    lo, hi = srt[len(srt) // 4], srt[3 * len(srt) // 4]
    ranges = [{"introduced": lo, "fixed": hi}, {"introduced": None, "fixed": srt[1]}]
    ok(w.advise("A1", ranges=ranges, eco=eco), 201)
    wrong = []
    for v in distinct:
        ok(w.scan("d3", 0, {(eco, "libz"): v}))
        got = [e["version"] for e in w.exposures()]
        want = [v] if V.inside(eco, v, ranges) else []
        if got != want:
            wrong.append(f"{v}: exposures {got}, expected {want}")
    assert not wrong, "\n".join(wrong)


# --- the same version -------------------------------------------------------------------

SPELLINGS = {
    "wren": ["1.0.0", "1.0.0+b1", "1.0.0+x.y"],
    "heron": ["2.0", "2.0.0", "0!2", "2.0.0.0.0", "0!2.0.0"],
    "crane": ["1.0", "1.0-0", "0:1.0", "01.0", "1.00", "0:001.000-00"],
}


@pytest.mark.parametrize("eco", ["wren", "heron", "crane"])
def test_release_of_same_version_in_another_spelling_is_409(w, eco):  # L214, D21
    first, *others = SPELLINGS[eco]
    ok(w.release("libz", first, eco=eco), 201)
    for v in others:
        err(w.release("libz", v, eco=eco), 409, "already_released")
    for o in V.ECOSYSTEMS:                     # same text in another ecosystem: a new package
        if o != eco and V.valid(o, first):
            ok(w.release("libz", first, eco=o), 201)


@pytest.mark.parametrize("eco", ["wren", "heron", "crane"])
def test_scan_in_another_spelling_is_accepted_and_kept(w, eco):     # L214, L215, D21, D4
    first, second, *_ = SPELLINGS[eco]
    ok(w.release("libz", first, eco=eco), 201)
    ok(w.advise("A1", ranges=[{"introduced": None, "fixed": None}], severity=95, eco=eco,
                day=1), 201)
    dep = ok(w.scan("d1", 2, {(eco, "libz"): second}))["deployment"]
    assert dep["packages"] == [{"ecosystem": eco, "package": "libz", "version": second}]
    ex = w.exposures()
    assert [(e["version"], e["opened_day"], e["fix_by"]) for e in ex] == [(second, 2, 9)]
    # rescan the same version in the release's spelling: the text follows, exposure continues
    ok(w.scan("d1", 4, {(eco, "libz"): first}))
    ex = w.exposures()
    assert [(e["version"], e["opened_day"], e["fix_by"]) for e in ex] == [(first, 2, 9)]
    assert w.deployment("d1")["packages"][0]["version"] == first


def test_unreleased_in_this_ecosystem_is_unknown_release(w):        # L204, L113
    ok(w.release("libz", "1.0.0", eco="wren"), 201)
    err(w.scan("d1", 0, {("crane", "libz"): "1.0.0"}), 409, "unknown_release")
    err(w.scan("d1", 0, {"libz": "1.0.0"}), 409, "unknown_release")
    err(w.scan("d1", 0, {("heron", "libz"): "1.0.0"}), 409, "unknown_release")
    err(w.scan("d1", 0, {("wren", "libz"): "1.0.1"}), 409, "unknown_release")
    ok(w.scan("d1", 0, {("wren", "libz"): "1.0.0+anything"}))


def test_range_same_version_differently_written_is_422(w):          # L212, L040
    err(w.advise("A1", ranges=[{"introduced": "2.0", "fixed": "2.0.0"}], eco="heron"), 422,
        "validation_failed")
    err(w.advise("A1", ranges=[{"introduced": "1.0-0", "fixed": "1.0"}], eco="crane"), 422,
        "validation_failed")
    err(w.advise("A1", ranges=[{"introduced": "1.0.0+a", "fixed": "1.0.0+b"}], eco="wren"),
        422, "validation_failed")
    rng = [{"introduced": "1.9", "fixed": "1.10"}]
    assert ok(w.advise("A1", ranges=rng, eco="heron"), 201)["advisory"]["ranges"] == rng
    err(w.advise("A2", ranges=rng, eco="plain"), 422, "validation_failed")


def test_release_order_free_and_newer_by_ecosystem_order(w):        # L093, L005, L213
    """Releases arrive in any order; a plan moves to a version newer in the ecosystem order."""
    for v in ["2.0", "2.0rc1", "1.9", "2.0.dev0", "1.10"]:
        ok(w.release("libz", v, eco="heron"), 201)
    ok(w.advise("A1", ranges=[{"introduced": None, "fixed": "2.0rc1"}], severity=90,
                eco="heron"), 201)
    ok(w.scan("d3", 0, {("heron", "libz"): "1.10"}))
    p = ok(w.plan(0, 5), 201)["plan"]
    assert len(p["upgrades"]) == 1
    u = p["upgrades"][0]
    assert u["ecosystem"] == "heron" and u["version"] in ("2.0rc1", "2.0"), u
