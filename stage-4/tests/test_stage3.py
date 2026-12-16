"""Stage 3: requirements on releases, `via`, reads of the past (`as_of`), import of a stage-2
(and stage-1) export, and the planner seam with the new rule 3 (L400-L455, D30-D36)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import FEED, OPS, SCANNER, Client, code, fleet_body  # noqa: E402  pylint: disable=wrong-import-position
import earlier  # noqa: E402  pylint: disable=wrong-import-position

from app import planner  # noqa: E402  pylint: disable=wrong-import-position
from app.versions import key as vkey  # noqa: E402  pylint: disable=wrong-import-position


@pytest.fixture
def c(tmp_path):
    """A freshly reset service (fleet: d1 t1 crit 3, d2 t2 crit 5, d3 t1 crit 1)."""
    client = Client(tmp_path / "data")
    client.reset()
    return client


def need(package, introduced=None, fixed=None):
    """One requirement entry."""
    return {"package": package, "range": {"introduced": introduced, "fixed": fixed}}


def rel(c, package, version, day=0, requires=None, ecosystem=None, key=None):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    """POST /releases with optional requires."""
    body = {"package": package, "version": version, "day": day}
    if requires is not None:
        body["requires"] = requires
    if ecosystem is not None:
        body["ecosystem"] = ecosystem
    return c.post("/releases", FEED, body, key)


def wire(answer):
    """An answer as the server sends it."""
    return json.dumps(answer, separators=(",", ":"))


# --- requires (L400-L409, D30) -------------------------------------------------------------

def test_release_record_shows_requires_in_request_order(c):  # L400 L403 L406 L407
    requires = [need("zeta", "1.0.0", None), need("alpha", None, "2.0.0"),
                need("mid", "1.0.0", "1.5.0"), need("open")]
    status, answer = rel(c, "app", "1.0.0", requires=requires, key="r")
    assert status == 201                                        # unknown packages accepted
    assert answer == {"release": {"ecosystem": "plain", "package": "app", "version": "1.0.0",
                                  "day": 0, "requires": requires}}
    assert rel(c, "app", "1.0.0", requires=requires, key="r") == (201, answer)
    c.restart()
    assert rel(c, "app", "1.0.0", requires=requires, key="r") == (201, answer)
    assert rel(c, "app", "1.1.0")[1]["release"]["requires"] == []          # L402 L407
    assert rel(c, "app", "1.2.0", requires=[])[1]["release"]["requires"] == []


def test_release_requires_bounds_as_written_in_ecosystem_order(c):  # L403 L407
    requires = [need("dep", "1.0.0-rc.1+build", "1.0.0")]
    _, answer = rel(c, "app", "1.0.0", requires=requires, ecosystem="wren")
    assert answer["release"]["requires"] == requires
    assert rel(c, "app2", "1.0.0", requires=[need("dep", "1.0.0", "1.0.0-rc.1")],
               ecosystem="wren")[0] == 422                       # introduced not older
    assert rel(c, "app3", "1.0", requires=[need("dep", "1.0", "1.0.0")],
               ecosystem="heron")[0] == 422                      # same version both ends
    assert rel(c, "app4", "1:1.0", requires=[need("dep", "1:1.0", None)],
               ecosystem="crane")[0] == 201


def test_ten_requirements_allowed(c):  # L400
    assert rel(c, "app", "1.0.0", requires=[need(f"d{i}") for i in range(10)])[0] == 201


@pytest.mark.parametrize("requires", [
    None,                                                     # null (D30)
    {"package": "dep"},                                       # not a list
    "dep",
    [need(f"d{i}") for i in range(11)],                       # 11 entries
    [{"package": "dep"}],                                     # missing range
    [{"range": {"introduced": None, "fixed": None}}],         # missing package
    [{**need("dep"), "ecosystem": "plain"}],                  # unnamed field (D30)
    [{**need("dep"), "extra": 1}],
    [need("Dep")],                                            # bad package name
    [need("")],
    [{"package": 7, "range": {"introduced": None, "fixed": None}}],
    [need("app")],                                            # own package (L404)
    [need("dep"), need("dep", "1.0.0")],                      # twice (L405)
    [{"package": "dep", "range": {"introduced": None}}],      # D3 both keys
    [{"package": "dep", "range": {"introduced": None, "fixed": None, "x": 1}}],
    [{"package": "dep", "range": None}],
    [{"package": "dep", "range": [None, None]}],
    [need("dep", "1.0")],                                     # not a plain version
    [need("dep", None, "2.0.0", )] * 1 + [need("other", "2.0.0", "1.0.0")],
    [need("dep", "1.0.0", "1.0.0")],
    [need("dep", "1." + "0" * 70 + ".0")],                    # longer than 64
    ["dep"],
    [None],
])
def test_bad_requires_is_422(c, requires):  # L400-L405 D30
    body = {"package": "app", "version": "1.0.0", "day": 0, "requires": requires}
    status, answer = c.post("/releases", FEED, body)
    assert (status, code(answer)) == (422, "validation_failed")


def test_requires_are_body_checks_before_stale_time_and_conflicts(c):  # D30
    assert rel(c, "app", "1.0.0", day=5)[0] == 201
    bad = [need("app")]
    assert rel(c, "app", "1.0.0", day=5, requires=bad)[0] == 422      # not already_released
    assert rel(c, "app", "2.0.0", day=1, requires=bad)[0] == 422      # not stale_time
    assert rel(c, "app", "1.0.0", day=5, requires=[need("dep")])[0] == 409


def test_yanks_take_no_requires(c):
    rel(c, "app", "1.0.0")
    body = {"package": "app", "version": "1.0.0", "day": 0, "requires": []}
    assert c.post("/yanks", FEED, body)[0] == 422


def test_requires_survive_export_and_import(c, tmp_path):  # L407 L455
    requires = [need("dep", "1.0.0", None)]
    first = rel(c, "app", "1.0.0", requires=requires, key="r")
    _, document = c.call("GET", "/_test/export")
    assert document["version"] == 4
    other = Client(tmp_path / "other")
    assert other.call("POST", "/_test/import", body=document)[0] == 204
    assert rel(other, "app", "1.0.0", requires=requires, key="r") == first
    state = other.service.book.state
    assert state.requires[("plain", "app"), vkey("plain", "1.0.0")] == (
        (("plain", "dep"), (vkey("plain", "1.0.0"), None)),)


# --- via (L410-L416, D31, D32) -------------------------------------------------------------

def advise(c, advisory_id, package, day=0, ranges=None, severity=95, ecosystem=None):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    """Publish an advisory covering every version of `package` unless `ranges` says else."""
    body = {"advisory_id": advisory_id, "package": package,
            "ranges": ranges or [{"introduced": None, "fixed": None}],
            "severity": severity, "likelihood": 10, "day": day}
    if ecosystem is not None:
        body["ecosystem"] = ecosystem
    status, answer = c.post("/advisories", FEED, body)
    assert status == 201, answer
    return answer


def vias(c, token=OPS, query=""):
    """{(deployment, advisory): via} of GET /exposures."""
    return {(r["deployment_id"], r["advisory_id"]): r["via"] for r in c.exposures(token, query)}


def test_via_lists_top_level_packages_that_reach_the_exposure(c):  # L410-L414
    rel(c, "libz", "1.0.0")
    rel(c, "api", "1.0.0", requires=[need("libz", None, "1.1.0")])
    rel(c, "worker", "1.0.0", requires=[need("libz", None, "1.1.0")])
    rel(c, "cli", "1.0.0", requires=[need("api")])
    advise(c, "LZ", "libz")
    advise(c, "API", "api")
    advise(c, "CLI", "cli")
    c.scan("d1", libz="1.0.0", api="1.0.0", worker="1.0.0")
    c.scan("d2", libz="1.0.0", api="1.0.0", worker="1.0.0", cli="1.0.0")
    c.scan("d3", libz="1.0.0")
    assert vias(c) == {
        ("d1", "API"): ["api"], ("d1", "LZ"): ["api", "worker"],
        ("d2", "API"): ["cli"], ("d2", "CLI"): ["cli"], ("d2", "LZ"): ["cli", "worker"],
        ("d3", "LZ"): ["libz"]}                                  # top-level itself (L413)
    assert vias(c, "team-t2") == {k: v for k, v in vias(c).items() if k[0] == "d2"}  # L411


def test_via_edges_whether_or_not_the_requirement_holds(c):  # D32 L410
    rel(c, "libz", "1.0.0")
    rel(c, "libz", "3.0.0")
    rel(c, "api", "1.0.0", requires=[need("libz", None, "2.0.0")])
    advise(c, "LZ", "libz")
    c.scan("d1", libz="3.0.0", api="1.0.0")                       # requirement broken
    assert vias(c) == {("d1", "LZ"): ["api"]}


def test_via_ignores_required_packages_not_run(c):  # L412
    rel(c, "libz", "1.0.0", requires=[need("absent")])
    rel(c, "api", "1.0.0", requires=[need("libz"), need("gone")])
    advise(c, "LZ", "libz")
    c.scan("d1", libz="1.0.0")
    assert vias(c) == {("d1", "LZ"): ["libz"]}
    c.scan("d1", day=1, libz="1.0.0", api="1.0.0")               # a new scan recomputes (L416)
    assert vias(c) == {("d1", "LZ"): ["api"]}


def test_via_of_a_cycle_without_a_top_is_empty(c):  # L415
    rel(c, "aa", "1.0.0", requires=[need("bb")])
    rel(c, "bb", "1.0.0", requires=[need("aa")])
    rel(c, "top", "1.0.0", requires=[need("aa")])
    rel(c, "solo", "1.0.0")
    advise(c, "A", "aa")
    advise(c, "B", "bb")
    c.scan("d1", aa="1.0.0", bb="1.0.0", solo="1.0.0")
    c.scan("d2", aa="1.0.0", bb="1.0.0", top="1.0.0")
    assert vias(c) == {("d1", "A"): [], ("d1", "B"): [],
                       ("d2", "A"): ["top"], ("d2", "B"): ["top"]}


def test_via_names_sorted_without_repeats(c):  # L414
    rel(c, "base", "1.0.0")
    rel(c, "mid", "1.0.0", requires=[need("base")])
    for top in ("b-two", "a1", "b", "zz"):
        rel(c, top, "1.0.0", requires=[need("mid"), need("base")])
    advise(c, "X", "base")
    c.scan("d1", base="1.0.0", mid="1.0.0", **{"b-two": "1.0.0"}, a1="1.0.0", b="1.0.0",
           zz="1.0.0")
    assert vias(c) == {("d1", "X"): ["a1", "b", "b-two", "zz"]}


def test_via_uses_the_release_that_is_the_same_version_even_yanked(c):  # D31 L408
    for version in ("1.0.0+one", "2.0.0"):
        rel(c, "libz", version, ecosystem="wren")
    rel(c, "api", "1.0.0+exp", ecosystem="wren", requires=[need("libz", None, "2.0.0")])
    rel(c, "api", "1.0.0", ecosystem="plain")                     # another ecosystem: no edges
    c.post("/yanks", FEED, {"ecosystem": "wren", "package": "api", "version": "1.0.0+exp",
                            "day": 0})
    advise(c, "LZ", "libz", ecosystem="wren")
    packages = [{"ecosystem": "wren", "package": "libz", "version": "1.0.0+other"},
                {"ecosystem": "wren", "package": "api", "version": "1.0.0"},
                {"ecosystem": "plain", "package": "api", "version": "1.0.0"}]
    assert c.post("/deployments/d1/scans", SCANNER, {"day": 0, "packages": packages})[0] == 200
    row, = c.exposures()
    assert (row["version"], row["via"]) == ("1.0.0+other", ["api"])


# --- as_of (L430-L444, D33, D35) -----------------------------------------------------------

def history(c):
    """A small quarter on d1 (crit 3, windows [0]) and d2 whose past is read back.

    day 0  libz 1.0.0-1.2.0, app 1.0.0 requires libz, app 2.0.0 requires nothing
    day 1  d1 runs libz 1.0.0 + app 1.0.0
    day 2  A1 (libz [1.0.0, 1.2.0), severity 95) opens d1/A1, fix_by 9
    day 3  d1 criticality 5, then windows [1, 2] the same day
    day 4  d1 runs libz 1.1.0 + app 2.0.0 (same exposure, new version and via)
    day 5  A1 exploited
    day 10 d3 criticality 2 (overdue from now)
    day 11 d1 runs libz 1.2.0 (closes)
    day 12 d1 runs libz 1.0.0 (reopens, fix_by 19); d2 opens and closes it the same day
    day 13 a release (makes day 12 a past day)
    """
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        rel(c, "libz", version)
    rel(c, "app", "1.0.0", requires=[need("libz")])
    rel(c, "app", "2.0.0")
    c.scan("d1", day=1, libz="1.0.0", app="1.0.0")
    c.post("/advisories", FEED, {"advisory_id": "A1", "package": "libz",
                                 "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                                 "severity": 95, "likelihood": 100, "day": 2})
    c.post("/deployments/d1/changes", OPS, {"day": 3, "criticality": 5})
    c.post("/deployments/d1/changes", OPS, {"day": 3, "windows": [2, 1]})
    c.scan("d1", day=4, libz="1.1.0", app="2.0.0")
    c.post("/advisories/A1/exploited", FEED, {"day": 5})
    c.post("/deployments/d3/changes", OPS, {"day": 10, "criticality": 2})
    c.scan("d1", day=11, libz="1.2.0")
    c.scan("d1", day=12, libz="1.0.0")
    c.scan("d2", day=12, libz="1.0.0")
    c.scan("d2", day=12, libz="1.2.0")
    rel(c, "other", "1.0.0", day=13)


def row(version, opened, due, exploited, overdue, via):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    """The d1/A1 exposure row."""
    return {"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain",
            "package": "libz", "version": version, "opened_day": opened, "fix_by": due,
            "exploited": exploited, "overdue": overdue, "via": via, "accepted_until": None}


def at(c, path, day, token=OPS, extra=""):
    """GET `path` with as_of=`day`."""
    return c.get(path, token, f"as_of={day}" + (f"&{extra}" if extra else ""))


def test_exposures_as_of_each_day(c):  # L433-L436
    history(c)
    expected = {0: [], 1: [],
                2: [row("1.0.0", 2, 9, False, False, ["app"])],
                3: [row("1.0.0", 2, 9, False, False, ["app"])],
                4: [row("1.1.0", 2, 9, False, False, ["libz"])],
                5: [row("1.1.0", 2, 9, True, False, ["libz"])],
                9: [row("1.1.0", 2, 9, True, False, ["libz"])],
                10: [row("1.1.0", 2, 9, True, True, ["libz"])],
                11: [],
                12: [row("1.0.0", 12, 19, True, False, ["libz"])],
                13: [row("1.0.0", 12, 19, True, False, ["libz"])]}
    for day, rows in expected.items():
        assert at(c, "/exposures", day) == (200, {"exposures": rows, "has_more": False}), day


def test_summary_as_of_uses_that_days_criticality(c):  # L437
    history(c)
    risks = {0: (0, 0, 0, 0), 1: (0, 0, 0, 0), 2: (1, 0, 0, 3 * 95), 3: (1, 0, 0, 5 * 95),
             4: (1, 0, 0, 5 * 95), 5: (1, 0, 1, 5 * 95 * 10), 10: (1, 1, 1, 5 * 95 * 50),
             11: (0, 0, 0, 0), 12: (1, 0, 1, 5 * 95 * 10), 13: (1, 0, 1, 5 * 95 * 10)}
    for day, (count, overdue, exploited, risk) in risks.items():
        assert at(c, "/summary", day) == (200, {
            "day": day, "open_exposures": count, "overdue": overdue,
            "exploited_open": exploited, "risk": risk}), day


def test_deployment_as_of(c):  # L439-L441
    history(c)

    def record(criticality, windows, packages, last):
        return {"deployment": {"deployment_id": "d1", "team_id": "t1",
                               "criticality": criticality, "windows": windows,
                               "packages": [{"ecosystem": "plain", "package": p, "version": v}
                                            for p, v in packages], "last_scan_day": last}}
    assert at(c, "/deployments/d1", 0) == (200, record(3, [0], [], None))
    assert at(c, "/deployments/d1", 1) == (200, record(3, [0], [("app", "1.0.0"),
                                                                ("libz", "1.0.0")], 1))
    assert at(c, "/deployments/d1", 3) == (200, record(5, [1, 2], [("app", "1.0.0"),
                                                                   ("libz", "1.0.0")], 1))
    assert at(c, "/deployments/d1", 4) == (200, record(5, [1, 2], [("app", "2.0.0"),
                                                                   ("libz", "1.1.0")], 4))
    assert at(c, "/deployments/d1", 11) == (200, record(5, [1, 2], [("libz", "1.2.0")], 11))
    assert at(c, "/deployments/d1", 13) == c.get("/deployments/d1", OPS)
    assert at(c, "/deployments/d2", 12)[1]["deployment"]["packages"][0]["version"] == "1.2.0"
    assert at(c, "/deployments/d3", 9)[1]["deployment"]["criticality"] == 1
    assert at(c, "/deployments/d3", 10)[1]["deployment"]["criticality"] == 2
    assert at(c, "/deployments/d1", 3, "team-t1")[0] == 200


def test_as_of_highest_day_is_the_current_state_and_follows_same_day_writes(c):  # L442 L443
    history(c)
    for path in ("/exposures", "/summary", "/deployments/d1"):
        assert at(c, path, 13) == c.get(path, OPS)
    c.scan("d1", day=13, libz="1.2.0")                            # same day: closes it
    assert at(c, "/exposures", 13)[1]["exposures"] == []
    assert at(c, "/summary", 13)[1]["open_exposures"] == 0
    assert at(c, "/exposures", 12)[1]["exposures"] == [row("1.0.0", 12, 19, True, False,
                                                            ["libz"])]
    assert at(c, "/deployments/d1", 13)[1]["deployment"]["packages"][0]["version"] == "1.2.0"


def test_a_past_day_answers_the_same_after_later_writes(c):  # L433 D35
    history(c)
    before = {day: (at(c, "/exposures", day), at(c, "/summary", day)) for day in range(14)}
    c.post("/advisories/A1/exploited", FEED, {"day": 20})          # refused: already flagged
    c.scan("d1", day=20, libz="1.1.0", app="1.0.0")
    c.post("/deployments/d1/changes", OPS, {"day": 20, "criticality": 1})
    advise(c, "A2", "libz", day=20)
    assert {day: (at(c, "/exposures", day), at(c, "/summary", day))
            for day in range(14)} == before


def test_as_of_pages_filters_and_team_visibility(c):  # L438
    for version in ("1.0.0", "1.2.0"):
        rel(c, "libz", version)
    rel(c, "libw", "1.0", ecosystem="heron")
    for deployment_id in ("d1", "d2", "d3"):
        c.post(f"/deployments/{deployment_id}/scans", SCANNER, {"day": 1, "packages": [
            {"package": "libz", "version": "1.0.0"},
            {"ecosystem": "heron", "package": "libw", "version": "1.0"}]})
    for advisory_id in ("A1", "A2"):
        advise(c, advisory_id, "libz", day=1, ranges=[{"introduced": None, "fixed": "1.2.0"}])
    advise(c, "H1", "libw", day=1, ecosystem="heron")
    for deployment_id in ("d1", "d2", "d3"):
        c.scan(deployment_id, day=2, libz="1.2.0")
    keys = []
    after = ""
    while True:
        _, answer = at(c, "/exposures", 1, extra=f"limit=2{after}")
        keys += [f"{r['deployment_id']}/{r['advisory_id']}" for r in answer["exposures"]]
        if not answer["has_more"]:
            break
        after = f"&after={keys[-1]}"
    assert keys == [f"{d}/{a}" for d in ("d1", "d2", "d3") for a in ("A1", "A2", "H1")]
    assert [r["advisory_id"] for r in at(c, "/exposures", 1, extra="ecosystem=heron")[1][
        "exposures"]] == ["H1"] * 3
    assert [r["deployment_id"] for r in at(c, "/exposures", 1, "team-t1")[1]["exposures"]] \
        == ["d1"] * 3 + ["d3"] * 3
    assert len(at(c, "/exposures", 1, extra="deployment_id=d2")[1]["exposures"]) == 3
    assert at(c, "/exposures", 1, "team-t1", "deployment_id=d2")[0] == 404
    assert at(c, "/exposures", 2)[1]["exposures"] == []
    assert len(at(c, "/exposures", 1, extra="after=d2/A2")[1]["exposures"]) == 4


@pytest.mark.parametrize("value", ["", "-1", "+1", "1.0", "abc", " 1", "1 ", "14", "99999999999",
                                   "1e1", "０", "²", "9" * 5000])
def test_bad_as_of_is_422(c, value):  # L430 L431 D33
    history(c)                                                    # highest day 13
    for path in ("/exposures", "/summary", "/deployments/d1"):
        status, answer = c.get(path, OPS, "as_of=" + value.replace(" ", "%20").replace(
            "+", "%2B"))
        assert (status, code(answer)) == (422, "validation_failed"), (path, value)


def test_as_of_syntax_and_order(c):  # L431 L432 L439 D33
    history(c)
    assert at(c, "/exposures", "013")[0] == 200                   # ASCII digits (as limit)
    for path in ("/exposures", "/summary", "/deployments/d1"):
        assert c.get(path, OPS, "as_of=1&as_of=1")[0] == 422      # repeated
        assert c.get(path, OPS, "as_of")[0] == 422                # empty
    assert c.get("/summary", OPS, "day=1")[0] == 422              # unknown parameters (D33)
    assert c.get("/deployments/d1", OPS, "x=1")[0] == 422
    assert c.get("/summary", OPS, "")[0] == 200
    assert at(c, "/exposures", 99, extra="deployment_id=nope")[0] == 404
    assert at(c, "/exposures", 99, "team-t2", "deployment_id=d1")[0] == 404
    _, answer = at(c, "/exposures", 99, extra="limit=0")
    assert "limit" in answer["error"]["message"]                  # limit first
    _, answer = at(c, "/exposures", 99, extra="after=bad")
    assert "after" in answer["error"]["message"]
    _, answer = at(c, "/exposures", 99, extra="ecosystem=nope")
    assert "ecosystem" in answer["error"]["message"]
    assert at(c, "/summary", 99, "team-t1")[0] == 403
    assert at(c, "/summary", 99, FEED)[0] == 403
    assert at(c, "/deployments/d1", 99, None)[0] == 401
    assert at(c, "/deployments/d1", 99, SCANNER)[0] == 403
    assert at(c, "/deployments/d1", 99, "team-t2")[0] == 404
    assert at(c, "/deployments/nope", 99)[0] == 404


def test_reads_of_the_past_survive_restart_and_transfer(c, tmp_path):  # L444 L455
    history(c)

    def everything(client):
        return [(path, day, at(client, path, day)) for day in range(14)
                for path in ("/exposures", "/summary", "/deployments/d1", "/deployments/d2",
                             "/deployments/d3")]
    before = everything(c)
    c.restart()
    assert everything(c) == before
    _, document = c.call("GET", "/_test/export")
    other = Client(tmp_path / "other")
    assert other.call("POST", "/_test/import", body=document)[0] == 204
    assert everything(other) == before
    other.restart()
    assert everything(other) == before


def test_as_of_before_any_request_is_day_0(c):  # L430
    assert at(c, "/summary", 0) == (200, {"day": 0, "open_exposures": 0, "overdue": 0,
                                          "exploited_open": 0, "risk": 0})
    assert at(c, "/summary", 1)[0] == 422


def test_reads_of_the_past_at_volume_stay_fast(c, monkeypatch):  # L444
    """20 teams, 300 deployments x 30 packages, 3,000 releases, 600 advisories, 180 days."""
    monkeypatch.setattr(c.service.log, "append", lambda line: None)   # speed: no fsync
    body = fleet_body()
    body["teams"] = [{"team_id": f"t{i}", "token": f"team-t{i}"} for i in range(20)]
    body["deployments"] = [{"deployment_id": f"d{i:03}", "team_id": f"t{i % 20}",
                            "criticality": 1 + i % 5, "windows": [i % 7]} for i in range(300)]
    c.reset(body)
    monkeypatch.setattr(c.service.log, "append", lambda line: None)
    names = [f"p{i:03}" for i in range(100)]
    for name in names:
        for minor in range(30):
            rel(c, name, f"1.{minor}.0", requires=[need(names[0])] if name != names[0] else [])
    for i in range(600):
        advise(c, f"A{i:03}", names[i % 100], day=i * 179 // 600,
               ranges=[{"introduced": None, "fixed": f"1.{1 + i % 3}.0"}], severity=i % 101)
        day = i * 179 // 600
        if i % 20 == 0:
            for d in range(300):
                if (d + day) % 3 == 0:
                    c.scan(f"d{d:03}", day=day, **{names[(d + k * 7 + day) % 100]:
                                                   f"1.{(d + day) % 4}.0" for k in range(30)})
    assert c.post("/advisories/A001/amendments", FEED, {"day": 179, "severity": 99})[0] == 200
    for d in range(300):
        assert c.scan(f"d{d:03}", day=165)[0] == 200
    slowest = 0
    for day in range(0, 180, 9):
        for path, token, query in (("/exposures", OPS, "limit=500"), ("/summary", OPS, ""),
                                   ("/deployments/d123", OPS, ""),
                                   ("/exposures", "team-t1", "limit=500"),
                                   ("/exposures", OPS, "limit=500&known=178"),
                                   ("/summary", OPS, "known=178")):
            start = time.perf_counter()
            status, _ = c.get(path, token, f"as_of={day}" + (f"&{query}" if query else ""))
            slowest = max(slowest, time.perf_counter() - start)
            assert status == 200
    assert slowest < 0.5, slowest


# --- import of earlier exports (L450-L455, D34) --------------------------------------------

def _reset_call(stage):
    body = fleet_body()
    return ["POST", "/_test/reset", None, body, None] if stage else None


STAGE_2_CALLS = [
    ["POST", "/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 0}, "r1"],
    ["POST", "/releases", FEED, {"ecosystem": "wren", "package": "libw", "version": "1.0.0",
                                 "day": 0}, "r2"],
    ["POST", "/releases", FEED, {"ecosystem": "wren", "package": "libw", "version": "2.0.0",
                                 "day": 1}, "r3"],
    ["POST", "/releases", FEED, {"package": "libz", "version": "1.2.0", "day": 1}, "r4"],
    ["POST", "/deployments/d1/scans", SCANNER, {"day": 2, "packages": [
        {"package": "libz", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "libw", "version": "1.0.0"}]}, "s1"],
    ["POST", "/advisories", FEED, {"advisory_id": "A1", "ecosystem": "wren", "package": "libw",
                                   "ranges": [{"introduced": None, "fixed": "2.0.0"}],
                                   "severity": 95, "likelihood": 10, "day": 3}, "a1"],
    ["POST", "/advisories", FEED, {"advisory_id": "A2", "package": "libz",
                                   "ranges": [{"introduced": None, "fixed": "1.2.0"}],
                                   "severity": 50, "likelihood": 10, "day": 3}, "a2"],
    ["POST", "/yanks", FEED, {"package": "libz", "version": "1.2.0", "day": 4}, "y1"],
    ["POST", "/freezes", OPS, {"deployment_id": "d2", "from": 5, "until": 6, "day": 4}, "f1"],
    ["POST", "/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 5}, "r5"],
    ["POST", "/releases", FEED, {"package": "libz", "version": "0.9.0", "day": 1}, "r6"],
    ["POST", "/plans", OPS, {"day": 7, "slots": 2}, "p1"],
    ["POST", "/tokens", OPS, {"role": "feed", "token": "feed-2", "day": 7}, "t1"],
]


@pytest.mark.skipif(not earlier.available(2), reason="stage-2 service not in this repository")
def test_stage_2_export_imports_and_replays_byte_identical(c, tmp_path):  # L450-L454
    calls = [["POST", "/_test/reset", None, fleet_body(), None], *STAGE_2_CALLS,
             ["GET", "/_test/export", None, None, None]]
    replies = earlier.play(2, calls, tmp_path / "s2")
    assert [status for status, _ in replies[1:-1]] == \
        [201, 201, 201, 201, 200, 201, 201, 200, 201, 409, 409, 201, 200]
    document = json.loads(replies[-1][1])
    assert document["version"] == 2
    assert c.call("POST", "/_test/import", body=document)[0] == 204

    def replay_all(client):
        for (method, path, token, body, key), (status, text) in zip(STAGE_2_CALLS,
                                                                     replies[1:-1]):
            token = "feed-2" if token == FEED else token
            got = client.call(method, path, token, body, key)
            assert (got[0], wire(got[1])) == (status, text), path   # byte-identical (L453)
    replay_all(c)
    assert '"requires"' not in replies[1][1]
    # the quarter continues (L452): exposures, ecosystems, the yank, the plan, the token
    rows = c.exposures()
    assert [(r["advisory_id"], r["ecosystem"], r["opened_day"], r["fix_by"], r["via"])
            for r in rows] == [("A1", "wren", 3, 10, ["libw"]), ("A2", "plain", 3, 93,
                                                                  ["libz"])]
    assert c.post("/releases", FEED, {"package": "libz", "version": "1.3.0", "day": 7})[0] \
        == 401                                                      # old feed token retired
    assert c.post("/releases", "feed-2", {"package": "libz", "version": "1.3.0", "day": 7,
                                          "requires": [need("dep")]})[1]["release"][
                                              "requires"] == [need("dep")]
    # D34: as_of at least the highest day the document records (7)
    for path in ("/exposures", "/summary", "/deployments/d1"):
        assert at(c, path, 6)[0] == 422
        assert at(c, path, 7) == c.get(path, OPS)
    c.post("/deployments/d1/changes", OPS, {"day": 9, "criticality": 1})
    assert at(c, "/summary", 8)[1]["risk"] == 3 * 95 + 3 * 50
    assert at(c, "/summary", 9)[1]["risk"] == 1 * 95 + 1 * 50
    # restart and a stage 4 round trip keep the floor and the stage 2 replies
    c.restart()
    assert at(c, "/summary", 6)[0] == 422
    replay_all(c)
    _, exported = c.call("GET", "/_test/export")
    assert exported["version"] == 4
    other = Client(tmp_path / "other")
    assert other.call("POST", "/_test/import", body=exported)[0] == 204
    replay_all(other)
    assert at(other, "/summary", 6)[0] == 422
    assert at(other, "/summary", 8) == at(c, "/summary", 8)


@pytest.mark.skipif(not earlier.available(1), reason="stage-1 service not in this repository")
def test_stage_1_export_imports_with_a_floor(c, tmp_path):  # L450 L454 D34
    calls = [["POST", "/_test/reset", None, fleet_body(), None],
             ["POST", "/releases", FEED, {"package": "libz", "version": "1.0.0", "day": 2}, "r1"],
             ["POST", "/deployments/d1/scans", SCANNER, {"day": 4, "packages": [
                 {"package": "libz", "version": "1.0.0"}]}, "s1"],
             ["GET", "/_test/export", None, None, None]]
    replies = earlier.play(1, calls, tmp_path / "s1")
    document = json.loads(replies[-1][1])
    assert document["version"] == 1
    assert c.call("POST", "/_test/import", body=document)[0] == 204
    for (method, path, token, body, key), (status, text) in zip(calls[1:3], replies[1:3]):
        got = c.call(method, path, token, body, key)
        assert (got[0], wire(got[1])) == (status, text)
    assert at(c, "/deployments/d1", 3)[0] == 422
    assert at(c, "/deployments/d1", 4)[1]["deployment"]["last_scan_day"] == 4


def test_imports_refuse_markers_the_document_could_not_have(c, tmp_path):
    rel(c, "libz", "1.0.0")
    _, document = c.call("GET", "/_test/export")
    from app.service import digest  # pylint: disable=import-outside-toplevel
    from app.storage import canonical  # pylint: disable=import-outside-toplevel

    def forged(records, version):
        return {"digest": digest(map(canonical, records), version),
                "format": "exposure-export", "records": records, "version": version}
    other = Client(tmp_path / "other")
    reset, release = document["records"]
    marked = {**release, "s2": True}
    assert other.call("POST", "/_test/import", body=forged([reset, marked], 2))[0] == 422
    # a stage 3 answer (with requires) cannot be a stage 2 one
    assert other.call("POST", "/_test/import", body=forged([reset, release], 2))[0] == 422
    stage2 = {**release, "r": {"release": {k: v for k, v in release["r"]["release"].items()
                                           if k != "requires"}}}
    assert other.call("POST", "/_test/import", body=forged([reset, stage2], 2))[0] == 204
    assert other.call("POST", "/_test/import", body=forged([reset, {**release, "b": {
        **release["b"], "requires": []}, "s2": True}], 3))[0] == 422
    native_then_old = [reset, release, {**stage2, "k": "other", "s2": True,
                                        "b": {**stage2["b"], "version": "2.0.0"}}]
    assert other.call("POST", "/_test/import", body=forged(native_then_old, 3))[0] == 422


# --- the planner seam and rule 3 (D36, L420-L426) ------------------------------------------

def bundle(c):
    """The spec's worked example (L424) on d3, which is in window every day."""
    for version in ("1.0.0", "1.1.0", "2.0.0"):
        rel(c, "libz", version)
    rel(c, "api", "1.0.0", requires=[need("libz", None, "1.1.0")])
    rel(c, "api", "2.0.0", requires=[need("libz", "1.1.0", None)])
    rel(c, "worker", "1.0.0", requires=[need("libz", None, "1.1.0")])
    rel(c, "worker", "2.0.0", requires=[need("libz", "1.1.0", "2.0.0")])
    c.scan("d3", libz="1.0.0", api="1.0.0", worker="1.0.0")
    advise(c, "A1", "libz", ranges=[{"introduced": None, "fixed": "1.1.0"}])
    return c.service.book.state


def p(name):
    """A plain package key."""
    return ("plain", name)


def k(text):
    """A plain version key."""
    return vkey("plain", text)


def test_rule_3_requirements_hold_after_the_upgrades_together(c):  # L420-L422 L424
    state = bundle(c)
    state.check_rule_3(1, 3, [("d3", p("api"), k("2.0.0")), ("d3", p("worker"), k("2.0.0")),
                              ("d3", p("libz"), k("1.1.0"))])
    with pytest.raises(RuntimeError, match="worker"):                      # libz 2.0.0
        state.check_rule_3(1, 3, [("d3", p("api"), k("2.0.0")),
                                  ("d3", p("worker"), k("2.0.0")),
                                  ("d3", p("libz"), k("2.0.0"))])
    with pytest.raises(RuntimeError, match="api"):                         # L425
        state.check_rule_3(1, 3, [("d3", p("libz"), k("1.1.0"))])
    with pytest.raises(RuntimeError, match="requires"):                    # L420
        state.check_rule_3(1, 3, [("d3", p("api"), k("2.0.0"))])


def test_rule_3_ignores_requirements_between_packages_not_upgraded(c):  # L426
    state = bundle(c)
    rel(c, "odd", "1.0.0", requires=[need("libz", "2.0.0", None), need("absent")])
    rel(c, "solo", "1.0.0")
    rel(c, "solo", "1.1.0")
    c.scan("d3", libz="1.0.0", api="1.0.0", worker="1.0.0", odd="1.0.0", solo="1.0.0")
    state.check_rule_3(1, 1, [("d3", p("solo"), k("1.1.0"))])


def test_rule_3_a_required_package_not_run_breaks(c):  # L409 L420
    state = bundle(c)
    rel(c, "solo", "1.0.0")
    rel(c, "solo", "2.0.0", requires=[need("absent")])
    c.scan("d3", libz="1.0.0", api="1.0.0", worker="1.0.0", solo="1.0.0")
    with pytest.raises(RuntimeError, match="absent"):
        state.check_rule_3(1, 1, [("d3", p("solo"), k("2.0.0"))])


def test_planner_receives_requires_of_every_release(c, monkeypatch):  # D36
    bundle(c)
    rel(c, "worker", "3.0.0", requires=[need("libz", "2.0.0", None)])
    c.post("/yanks", FEED, {"package": "worker", "version": "3.0.0", "day": 0})
    seen = {}

    def make_plan(day, slots, deployments, advisories, exposures, releases, requires):  # pylint: disable=too-many-arguments,too-many-positional-arguments,unused-argument
        seen["requires"], seen["releases"] = requires, releases
        return [("d3", p("api"), k("2.0.0")), ("d3", p("worker"), k("2.0.0")),
                ("d3", p("libz"), k("1.1.0"))]
    monkeypatch.setattr(planner, "make_plan", make_plan)
    status, answer = c.plan(1, 3)
    assert status == 201 and len(answer["plan"]["upgrades"]) == 3
    requires = seen["requires"]
    assert requires[p("worker")] == {
        k("1.0.0"): ((p("libz"), (None, k("1.1.0"))),),
        k("2.0.0"): ((p("libz"), (k("1.1.0"), k("2.0.0"))),),
        k("3.0.0"): ((p("libz"), (k("2.0.0"), None)),)}               # yanked included
    assert requires[p("libz")] == {k("1.0.0"): (), k("1.1.0"): (), k("2.0.0"): ()}
    assert k("3.0.0") not in seen["releases"][p("worker")]


def test_a_plan_breaking_rule_3_is_never_published(c, monkeypatch):  # L420 D36
    bundle(c)
    monkeypatch.setattr(planner, "make_plan",
                        lambda *args: [("d3", p("libz"), k("1.1.0"))])
    with pytest.raises(RuntimeError):
        c.plan(1, 3)
    assert c.service.book.state.plans == {}
