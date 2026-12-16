"""Temporal behavior, retries, migration and risk in stage 4."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import earlier  # noqa: E402
from helpers import Client, FEED, OPS, SCANNER, code, fleet_body  # noqa: E402

AMEND = "/advisories/A1/amendments"
WITHDRAW = "/advisories/A1/withdrawal"
FLAG = "/advisories/A1/exploited"
ACCEPT = "/acceptances"
PAIR = {"deployment_id": "d1", "advisory_id": "A1"}


@pytest.fixture
def c(tmp_path):
    client = Client(tmp_path / "data")
    client.reset()
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        assert client.release(version)[0] == 201
    assert client.advise(day=1)[0] == 201
    assert client.scan("d1", day=2, libz="1.0.0")[0] == 200
    return client


def at(c, day, known=None):
    query = f"as_of={day}" + ("" if known is None else f"&known={known}")
    return c.exposures(query=query), c.get("/summary", OPS, query)[1]


def test_severity_late_flag_acceptance_and_withdrawal(c):
    before = at(c, 2)
    status, amended = c.post(AMEND, FEED, {"day": 10, "severity": 90}, "rev")
    assert status == 200 and amended["advisory"]["amended_day"] == 10
    rows, total = at(c, 10)
    assert rows[0]["opened_day"] == 2 and rows[0]["fix_by"] == 9
    assert total["overdue"] == 1 and total["risk"] == 3 * 90 * 5
    assert at(c, 2) == before
    assert c.post(FLAG, FEED, {"day": 11, "since": 2})[0] == 200
    assert at(c, 2, 10) == before
    assert at(c, 2)[1]["risk"] == 3 * 75 * 10
    assert at(c, 10, 11)[1]["risk"] == 3 * 90 * 5 * 10
    for until in (12, 14, 13):
        body = {**PAIR, "day": 11, "until": until}
        assert c.post(ACCEPT, "team-t1", body) == (
            201, {"acceptance": {**PAIR, "from": 11, "until": until}})
    rows, total = at(c, 11)
    assert rows[0]["accepted_until"] == 14 and rows[0]["overdue"] is False
    assert total == {"day": 11, "overdue": 0, "risk": 0,
                     "open_exposures": 1, "exploited_open": 1}
    c.scan("d1", day=12)
    c.scan("d1", day=13, libz="1.1.0")
    c.post(WITHDRAW, FEED, {"day": 16})
    assert at(c, 14)[0][0]["accepted_until"] == 14
    assert at(c, 15)[0][0]["accepted_until"] is None
    assert at(c, 15)[1]["risk"] == 3 * 90 * 10
    assert c.get("/advisories/A1", OPS)[1]["advisory"]["withdrawn_day"] == 16
    assert not c.exposures()
    c.restart()
    assert c.post(AMEND, FEED, {"day": 10, "severity": 90}, "rev") == (200, amended)
    assert c.service.book.state.planner_inputs(16)[1:3] == ({}, [])


def test_multiple_corrections_preserve_known_cuts(c, tmp_path):
    # No successful request dated 6..9. Both scans are learned on day 10.
    c.scan("d1", day=5, libz="1.1.0")
    c.release("3.0.0", day=10)
    original = at(c, 5)
    c.scan("d1", day=3)
    response = c.scan("d1", day=4, libz="1.0.0")[1]["deployment"]
    assert response["last_scan_day"] == 5
    assert response["packages"][0]["version"] == "1.1.0"
    assert at(c, 5, 9) == original
    assert at(c, 5, 10)[0][0]["opened_day"] == 4
    assert not at(c, 3, 10)[0]
    c.release("3.1.0", day=11)
    c.scan("d1", day=4)
    c.scan("d1", day=3, libz="1.0.0")
    assert at(c, 5, 9) == original
    assert at(c, 5, 10)[0][0]["opened_day"] == 4
    assert at(c, 5, 11)[0][0]["opened_day"] == 5
    assert not at(c, 4)[0]
    assert at(c, 3)[0][0]["opened_day"] == 3
    assert c.exposures()[0]["opened_day"] == 5
    reads = {(d, k): at(c, d, k) for k in range(12) for d in range(k + 1)}
    c.restart()
    assert all(at(c, d, k) == answer for (d, k), answer in reads.items())
    document = c.call("GET", "/_test/export")[1]
    other = Client(tmp_path / "import")
    assert other.call("POST", "/_test/import", body=document)[0] == 204
    other.restart()
    assert all(at(other, d, k) == answer for (d, k), answer in reads.items())


def test_same_day_amendments_and_scans_in_replayed_tail(c):
    # A scan to 1.1 before narrowing closes the exposure when the range changes.
    # A scan to 1.0 after narrowing opens it again on the same day.
    c.scan("d1", day=6, libz="1.1.0")
    c.post(AMEND, FEED, {"day": 6, "ranges": [{"introduced": None, "fixed": "1.1.0"}]})
    c.scan("d1", day=6, libz="1.0.0")
    c.post(AMEND, FEED, {"day": 6, "ranges": [{"introduced": None, "fixed": None}]})
    c.post(WITHDRAW, FEED, {"day": 7})
    c.scan("d1", day=4, libz="1.1.0")
    assert at(c, 5)[0][0]["opened_day"] == 2
    assert at(c, 6)[0][0]["opened_day"] == 6
    assert not c.exposures()


def test_stale_scan_names_minimum_and_preserves_prior_replies(c):
    from app.service import digest
    from app.storage import canonical

    assert c.release("2.0.0", day=18)[0] == 201
    path, body = "/deployments/d1/scans", {"day": 3, "packages": []}
    status, answer = c.post(path, SCANNER, body, "stale")
    assert status == 409 and code(answer) == "stale_time"
    assert answer["error"]["message"] == "day 3 is before day 4"
    c.restart()
    assert c.post(path, SCANNER, body, "stale") == (status, answer)

    # The previous stage 4 exporter used the highest day in this refusal.
    document = c.call("GET", "/_test/export")[1]
    old = document["records"][-1]["r"]
    old["error"]["message"] = "day 3 is before day 18"
    document["digest"] = digest(map(canonical, document["records"]))
    assert c.call("POST", "/_test/import", body=document)[0] == 204
    c.restart()
    assert c.post(path, SCANNER, body, "stale") == (409, old)
    assert c.post(path, SCANNER, body, "new") == (409, answer)


def test_scan_boundary_separate_from_high_water_mark(c):
    assert c.release("1.3.0", day=18)[0] == 201
    assert code(c.scan("d1", day=3)[1]) == "stale_time"
    assert code(c.scan("d1", day=4, libz="4.0.0")[1]) == "unknown_release"
    assert c.scan("d1", day=4, libz="1.3.0")[0] == 200
    assert c.get("/summary", OPS)[1]["day"] == 18
    assert code(c.post(AMEND, FEED, {"day": 17, "severity": 49})[1]) == "stale_time"
    assert code(c.post(ACCEPT, OPS, {**PAIR, "day": 18, "until": 18})[1]) == "not_exposed"


@pytest.mark.parametrize("bad", [True, False, 1.5, -1, None, "1", 6])
def test_since_validation_and_state_precedence(c, bad):
    assert c.post(FLAG, FEED, {"day": 5, "since": bad})[0] == 422
    assert code(c.post(FLAG, FEED, {"day": 5, "since": 0})[1]) == "before_publication"
    assert c.post(FLAG, FEED, {"day": 5, "since": 1})[0] == 200
    assert code(c.post(FLAG, FEED, {"day": 5, "since": 0})[1]) == "already_exploited"
    c.post(WITHDRAW, FEED, {"day": 5})
    assert code(c.post(FLAG, FEED, {"day": 5, "since": 0})[1]) == "withdrawn"


@pytest.mark.parametrize("query", ["known=2", "as_of=1&known=0", "as_of=1&known=3",
                                   "as_of=0&known=-1", "as_of=0&known=", "as_of=1&known=1.0",
                                   "as_of=0&known=0&known=1", "as_of=0&known=２"])
def test_known_requires_as_of_and_valid_bounds(c, query):
    for path in ("/summary", "/exposures"):
        assert c.get(path, OPS, query)[0] == 422
        assert c.get(path, OPS, "as_of=0&known=000")[0] == 200
    assert c.get("/deployments/d1", OPS, "as_of=2&known=2")[0] == 422


def test_duplicate_known_is_checked_after_path_limit_and_as_of(c):
    bad = "known=2&known=2&as_of=3"
    assert c.get("/exposures", OPS, bad + "&deployment_id=missing")[0] == 404
    assert "limit" in c.get("/exposures", OPS, bad + "&limit=0")[1]["error"]["message"]
    for path in ("/exposures", "/summary"):
        assert "as_of" in c.get(path, OPS, bad)[1]["error"]["message"]


@pytest.mark.skipif(not earlier.available(3), reason="requires the stage 3 service")
def test_real_stage3_export_keeps_history_refusals_and_retries(c, tmp_path):
    calls = [
        ["POST", "/_test/reset", None, fleet_body(), None],
        ["POST", "/releases", FEED, {"package": "p", "version": "1.0.0", "day": 1,
                                     "requires": []}, "rel"],
        ["POST", "/advisories", FEED, {"package": "p", "advisory_id": "A1", "severity": 60,
                                       "likelihood": 7, "day": 1,
                                       "ranges": [{"introduced": None, "fixed": None}]}, "a"],
        ["POST", "/deployments/d1/scans", SCANNER, {"day": 2, "packages": [
            {"package": "p", "version": "1.0.0"}]}, "scan"],
        ["POST", FLAG, FEED, {"day": 9}, "flag"],
        ["POST", "/deployments/d1/scans", SCANNER, {"day": 8, "packages": []}, "refused"],
        ["GET", "/_test/export", None, None, None]]
    replies = earlier.play(3, calls, tmp_path / "stage3")
    assert [s for s, _ in replies] == [204, 201, 201, 200, 200, 409, 200]
    document = json.loads(replies[-1][1])
    for _ in range(2):
        assert c.call("POST", "/_test/import", body=document)[0] == 204
        c.restart()
        for call, expected in zip(calls[1:-1], replies[1:-1]):
            status, answer = c.call(*call)
            assert (status, json.dumps(answer, separators=(",", ":"))) == expected
        assert at(c, 2)[1]["risk"] == 180
        assert at(c, 2, 9) == at(c, 2)
        assert c.get("/summary", OPS, "as_of=2&known=8")[0] == 422
        assert c.post("/deployments/d1/changes", OPS, {"day": 12, "criticality": 3})[0] == 200
        status, refused = c.scan("d1", day=8)
        assert status == 409 and code(refused) == "stale_time"
        assert refused["error"]["message"] == "day 8 is before day 9"
        assert c.get("/advisories/A1", OPS)[1]["advisory"]["amended_day"] is None
        assert c.exposures()[0]["accepted_until"] is None
        document = c.call("GET", "/_test/export")[1]
        assert document["version"] == 4
    assert c.scan("d1", day=9)[0] == 200
