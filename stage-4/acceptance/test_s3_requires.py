"""Stage 3 requirements on releases: validation and the release record (L400-L407, D30)."""
from __future__ import annotations

import pytest

import helpers as h
from helpers import err, ok, req

R = {"introduced": None, "fixed": None}


def body(requires, package="app", version="2.0.0", eco=None, day=0):
    b = {"package": package, "version": version, "day": day, "requires": requires}
    if eco is not None:
        b["ecosystem"] = eco
    return b


def record(requires, package="app", version="2.0.0", eco="plain", day=0):
    return {"release": {"ecosystem": eco, "package": package, "version": version, "day": day,
                        "requires": requires}}


# --- the record (L402, L406, L407) ----------------------------------------------------------

def test_without_requires_record_shows_empty_list(w):                  # L402, L407
    r = ok(w.release("libz", "1.0.0", 0), 201)
    assert r == record([], package="libz", version="1.0.0")


def test_explicit_empty_requires(w):                                    # L400, L407
    assert ok(w.feed.post("/releases", body([])), 201) == record([])


def test_requires_record_in_request_order_as_written(w):               # L407, D30
    reqs = [req("zz", "1.0.0", None), req("libz", None, "2.0.0+b.1"),
            req("aa", "1.0.0-rc.1", "1.0.0")]
    r = ok(w.feed.post("/releases", body(reqs, eco="wren")), 201)
    assert r == record(reqs, eco="wren")


def test_unknown_required_package_is_accepted(w):                       # L406
    r = ok(w.feed.post("/releases", body([req("never-released", "1.0.0")])), 201)
    assert r["release"]["requires"] == [req("never-released", "1.0.0")]


def test_required_name_known_only_in_another_ecosystem_is_accepted(w):  # L401, L406
    ok(w.release("libz", "1.0", 0, eco="heron"), 201)
    r = ok(w.feed.post("/releases", body([req("libz", "1.0", None)], eco="crane")), 201)
    assert r == record([req("libz", "1.0", None)], eco="crane")


def test_ten_requirements_accepted(w):                                  # L400
    reqs = [req(f"p{i}", None, "1.0.0") for i in range(10)]
    assert ok(w.feed.post("/releases", body(reqs)), 201) == record(reqs)


def test_replay_shows_requires(w):                                      # L407, L172
    k = h.new_key()
    b = body([req("libz", "1.0.0", "2.0.0")])
    first = w.feed.post("/releases", b, key=k)
    ok(first, 201)
    again = w.feed.post("/releases", b, key=k)
    assert again.status_code == 201 and again.json() == first.json()
    err(w.feed.post("/releases", {**b, "requires": []}, key=k), 409, "idempotency_key_reuse")


def test_same_version_other_requires_already_released(w):               # L092, L407
    ok(w.feed.post("/releases", body([req("libz", "1.0.0")])), 201)
    err(w.feed.post("/releases", body([])), 409, "already_released")
    err(w.feed.post("/releases", body([req("other")])), 409, "already_released")


def test_heron_bounds_kept_as_written(w):                               # L407, L215
    reqs = [req("libz", "0!1.0", "2.0.0.0")]
    r = ok(w.feed.post("/releases", body(reqs, eco="heron", version="1.0")), 201)
    assert r["release"]["requires"] == reqs


# --- validation (L400, L401, L403-L405) -----------------------------------------------------

BAD_REQUIRES = [
    pytest.param(None, id="null"),
    pytest.param({}, id="object"),
    pytest.param("libz", id="string"),
    pytest.param(1, id="int"),
    pytest.param(True, id="bool"),
    pytest.param([req(f"p{i}") for i in range(11)], id="eleven"),
    pytest.param(["libz"], id="entry-string"),
    pytest.param([None], id="entry-null"),
    pytest.param([[]], id="entry-list"),
    pytest.param([{"package": "libz"}], id="no-range"),
    pytest.param([{"range": R}], id="no-package"),
    pytest.param([{"package": "libz", "range": R, "ecosystem": "plain"}], id="ecosystem-field"),
    pytest.param([{"package": "libz", "range": R, "x": 1}], id="unnamed-field"),
    pytest.param([req("LibZ")], id="upper-name"),
    pytest.param([req("")], id="empty-name"),
    pytest.param([req("-libz")], id="dash-first"),
    pytest.param([req("a" * 65)], id="name-65"),
    pytest.param([req("libz\n")], id="name-newline"),
    pytest.param([{"package": 7, "range": R}], id="name-int"),
    pytest.param([{"package": None, "range": R}], id="name-null"),
    pytest.param([{"package": "libz", "range": None}], id="range-null"),
    pytest.param([{"package": "libz", "range": []}], id="range-list"),
    pytest.param([{"package": "libz", "range": {"introduced": None}}], id="range-no-fixed"),
    pytest.param([{"package": "libz", "range": {"fixed": None}}], id="range-no-introduced"),
    pytest.param([{"package": "libz", "range": {**R, "x": None}}], id="range-extra"),
    pytest.param([req("libz", "1.0")], id="bound-not-plain"),
    pytest.param([req("libz", None, "v1.0.0")], id="fixed-not-plain"),
    pytest.param([{"package": "libz", "range": {"introduced": 1, "fixed": None}}],
                 id="bound-int"),
    pytest.param([req("libz", "2.0.0", "1.0.0")], id="introduced-newer"),
    pytest.param([req("libz", "1.0.0", "1.0.0")], id="introduced-equal"),
    pytest.param([req("app")], id="own-name"),
    pytest.param([req("libz"), req("libz", "1.0.0")], id="repeated"),
    pytest.param([req("libz"), req("zz"), req("libz")], id="repeated-apart"),
]


@pytest.mark.parametrize("requires", BAD_REQUIRES)
def test_bad_requires_422(w, requires):                                 # L400-L405, D30
    err(w.feed.post("/releases", body(requires)), 422, "validation_failed")
    # nothing changed: the release can still be made
    ok(w.feed.post("/releases", body([])), 201)


@pytest.mark.parametrize("eco,version,rng", [
    ("wren", "1.0.0", {"introduced": "1.0", "fixed": None}),           # heron text in wren
    ("wren", "1.0.0", {"introduced": None, "fixed": "1.0.0-01"}),
    ("heron", "1.0", {"introduced": "1.0.0-rc.1", "fixed": None}),
    ("heron", "1.0", {"introduced": "1.0", "fixed": "1.0.0"}),         # same version
    ("crane", "1.0", {"introduced": "a1", "fixed": None}),
    ("crane", "1.0", {"introduced": "1.0", "fixed": "1.0-0"}),          # same version
    ("crane", "1.0", {"introduced": "1.0", "fixed": "1.0~rc1"}),        # fixed older
    ("plain", "1.0.0", {"introduced": None, "fixed": "1.0.0+b"}),
])
def test_bounds_in_the_release_ecosystem(w, eco, version, rng):         # L403, D30
    b = body([{"package": "libz", "range": rng}], eco=eco, version=version)
    err(w.feed.post("/releases", b), 422, "validation_failed")


def test_bound_length_64_ok_65_rejected(w):                             # L403, L211
    ok64 = "1." + "a" * 62
    bad65 = "1." + "a" * 63
    assert len(ok64) == 64 and len(bad65) == 65
    ok(w.feed.post("/releases", body([req("libz", ok64)], eco="crane", version="1.0")), 201)
    err(w.feed.post("/releases", body([req("libz", bad65)], eco="crane", version="2.0")), 422,
        "validation_failed")


def test_same_version_other_spelling_ok_when_ordered(w):               # L403
    r = ok(w.feed.post("/releases", body([req("libz", "1.0", "1.0.1")], eco="heron",
                                         version="3.0")), 201)
    assert r["release"]["requires"] == [req("libz", "1.0", "1.0.1")]


def test_own_name_other_package_case(w):                                # L404
    # the release's own name is refused even in a wren release with ecosystem given
    err(w.feed.post("/releases", body([req("app")], eco="wren")), 422, "validation_failed")


# --- check order: requires errors are body errors (D30, L055) -------------------------------

def test_bad_requires_before_already_released(w):                       # D30, L055
    ok(w.feed.post("/releases", body([])), 201)
    err(w.feed.post("/releases", body([req("app")])), 422, "validation_failed")


def test_bad_requires_before_stale_time(w):                             # D30, L055
    ok(w.release("x", "1.0.0", 5), 201)
    err(w.feed.post("/releases", body([req("libz"), req("libz")], day=1)), 422,
        "validation_failed")


def test_bad_requires_before_key_reuse(w):                              # D30, D6
    k = h.new_key()
    ok(w.feed.post("/releases", body([]), key=k), 201)
    err(w.feed.post("/releases", body([None], version="3.0.0"), key=k), 422,
        "validation_failed")


def test_bad_requires_not_stored(w):                                    # D6, D30
    k = h.new_key()
    err(w.feed.post("/releases", body([req("app")]), key=k), 422, "validation_failed")
    # a body error is not stored: the same key with a good body is a fresh request
    ok(w.feed.post("/releases", body([req("libz")]), key=k), 201)


def test_token_and_permission_before_requires(w):                       # L055
    b = body([req("app")])
    err(w.anon.post("/releases", b), 401, "unauthenticated")
    err(w.scanner.post("/releases", b), 403, "forbidden")
    err(w.ops.post("/releases", b), 403, "forbidden")


def test_missing_key_with_good_requires_422(w):                         # L170
    err(w.feed.post("/releases", body([req("libz")]), key=None), 422, "validation_failed")
