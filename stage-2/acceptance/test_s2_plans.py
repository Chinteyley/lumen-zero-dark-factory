"""Stage 2 plans: slots (L250-L255), yanked targets (L265), frozen deployments (L274, L275,
D24) and the starting policy (L310-L313, D27; run with ACCEPT_STARTING=1 against a service
started with PLANNER_POLICY=starting)."""
from __future__ import annotations

import os

import pytest

import helpers as h
from helpers import err, ok
from model import Model

ALL = [0, 1, 2, 3, 4, 5, 6]
STARTING = os.environ.get("ACCEPT_STARTING") == "1"
FIRST = {"plain": "1.0.0", "wren": "1.0.0", "heron": "1.0", "crane": "1.0"}
SECOND = {"plain": "2.0.0", "wren": "2.0.0", "heron": "2.0", "crane": "2.0"}


def fleet(n, crits=None):
    crits = crits or [1 + i % 5 for i in range(n)]
    return {"teams": [{"team_id": "t1", "token": h.T1}, {"team_id": "t2", "token": h.T2}],
            "deployments": [{"deployment_id": f"d{i + 1}", "team_id": "t1" if i % 2 else "t2",
                             "criticality": crits[i], "windows": ALL} for i in range(n)],
            "feed_token": h.FEED, "scanner_token": h.SCANNER, "ops_token": h.OPS}


class Both:
    """Send each event to the service and to the model."""

    def __init__(self, body):
        self.w = h.World(body)
        self.m = Model(body)

    def close(self):
        self.w.close()

    def release(self, eco, pkg, v, day=0):
        ok(self.w.release(pkg, v, day, eco=eco), 201)
        self.m.release((eco, pkg), v, day)

    def advise(self, aid, eco, pkg, ranges, sev=50, day=0):
        ok(self.w.advise(aid, package=pkg, ranges=ranges, severity=sev, eco=eco, day=day), 201)
        self.m.advise(aid, (eco, pkg), ranges, sev, day)

    def scan(self, dep, running, day=0):
        got = ok(self.w.scan(dep, day, running))["deployment"]
        self.m.scan(dep, running, day)
        assert got == self.m.deployment(dep)

    def yank(self, eco, pkg, v, day=0):
        got = ok(self.w.yank(pkg, v, day, eco=eco))["yank"]
        text = self.m.yank((eco, pkg), v, day)
        assert got == {"ecosystem": eco, "package": pkg, "version": text, "day": day}

    def freeze(self, dep, frm, until, day=0):
        ok(self.w.freeze(dep, frm, until, day), 201)
        self.m.freeze(dep, frm, until, day)

    def flag(self, aid, day):
        ok(self.w.flag(aid, day))
        self.m.flag(aid, day)

    def plan(self, day, slots):
        p = ok(self.w.plan(day, slots), 201)["plan"]
        self.m.check_plan(p, day, slots)
        if STARTING:
            want = self.m.starting_plan(day, slots)
            assert p["upgrades"] == want, f"L310-L313 starting policy:\n got {p['upgrades']}" \
                                          f"\nwant {want}"
        self.m.accept(day)
        return p


@pytest.fixture
def both():
    made = []

    def make(body):
        b = Both(body)
        made.append(b)
        return b
    yield make
    for b in made:
        b.close()


@pytest.mark.parametrize("eco", ["wren", "heron", "crane"])
def test_upgrades_to_one_version_share_a_slot(both, eco):           # L250, L253
    b = both(fleet(3))
    b.release(eco, "libz", FIRST[eco]); b.release(eco, "libz", SECOND[eco])
    b.advise("A1", eco, "libz", [{"introduced": None, "fixed": SECOND[eco]}])
    for d in ("d1", "d2", "d3"):
        b.scan(d, {(eco, "libz"): FIRST[eco]})
    p = b.plan(0, 2)
    # one slot taken, so rule 4 makes the plan upgrade all three
    assert sorted(u["deployment_id"] for u in p["upgrades"]) == ["d1", "d2", "d3"]
    assert {(u["ecosystem"], u["version"]) for u in p["upgrades"]} == {(eco, SECOND[eco])}


def test_plain_upgrades_take_a_slot_each(both):                      # L251, L252
    b = both(fleet(3))
    b.release("plain", "libz", "1.0.0"); b.release("plain", "libz", "2.0.0")
    b.advise("A1", "plain", "libz", [{"introduced": None, "fixed": "2.0.0"}])
    for d in ("d1", "d2", "d3"):
        b.scan(d, {"libz": "1.0.0"})
    p = b.plan(0, 2)
    assert len(p["upgrades"]) == 2
    assert ok(b.w.plan(1, 0), 201)["plan"]["upgrades"] == []          # slots 0


def test_spec_example_slots(both):                                   # L254, L252, L253
    b = both(fleet(6))
    b.release("heron", "libz", "1.0"); b.release("heron", "libz", "2.0")
    b.release("heron", "libz", "2.1")
    b.release("crane", "libz", "1.0"); b.release("crane", "libz", "2.0")
    b.advise("H1", "heron", "libz", [{"introduced": None, "fixed": "2.0"}], sev=90)
    b.advise("H2", "heron", "libz", [{"introduced": "2.0", "fixed": "2.1"}], sev=80)
    b.advise("C1", "crane", "libz", [{"introduced": None, "fixed": "2.0"}], sev=70)
    for d in ("d1", "d2", "d3"):
        b.scan(d, {("heron", "libz"): "1.0"})
    b.scan("d4", {("heron", "libz"): "2.0"})
    b.scan("d5", {("crane", "libz"): "1.0"})
    p = b.plan(0, 3)                           # rules 3/4 in slots checked by the model
    # three distinct slots exist (heron 2.0, heron 2.1, crane 2.0): leaving crane out would
    # take at most 2 slots with d5 still closable
    assert "d5" in {u["deployment_id"] for u in p["upgrades"]}
    # the model's counting of the spec example itself
    ex = [{"deployment_id": d, "ecosystem": "heron", "package": "libz", "version": "2.0"}
          for d in ("d1", "d2", "d3")]
    ex.append({"deployment_id": "d4", "ecosystem": "heron", "package": "libz", "version": "2.1"})
    assert b.m.slots_used(ex) == 2
    ex.append({"deployment_id": "d5", "ecosystem": "crane", "package": "libz", "version": "2.0"})
    assert b.m.slots_used(ex) == 3


def test_slots_mixed_count(both):                                    # L250-L253
    b = both(fleet(6))
    for eco in ("plain", "wren"):
        b.release(eco, "libz", FIRST[eco]); b.release(eco, "libz", SECOND[eco])
        b.advise(f"A-{eco}", eco, "libz", [{"introduced": None, "fixed": SECOND[eco]}])
    for d in ("d1", "d2", "d3"):
        b.scan(d, {("plain", "libz"): "1.0.0", ("wren", "libz"): "1.0.0"})
    for day, slots in [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]:
        b.plan(day, slots)


def test_plan_writes_the_release_text(both):                         # L255, D20, L215
    b = both(fleet(2))
    b.release("heron", "libz", "1.0"); b.release("heron", "libz", "2.0.0.0")
    b.release("crane", "libz", "1.0"); b.release("crane", "libz", "0:02.0-0")
    b.advise("A1", "heron", "libz", [{"introduced": None, "fixed": "2"}])
    b.advise("A2", "crane", "libz", [{"introduced": None, "fixed": "2.0"}])
    b.scan("d1", {("heron", "libz"): "1.0.0", ("crane", "libz"): "0:1.0"})
    p = b.plan(0, 5)
    assert sorted((u["ecosystem"], u["version"]) for u in p["upgrades"]) == [
        ("crane", "0:02.0-0"), ("heron", "2.0.0.0")]


def test_no_upgrade_to_a_yanked_release(both):                      # L265
    b = both(fleet(2))
    for v in ("1.0.0", "2.0.0", "3.0.0"):
        b.release("plain", "libz", v)
    b.advise("A1", "plain", "libz", [{"introduced": "1.0.0", "fixed": "2.0.0"}])
    b.scan("d1", {"libz": "1.0.0"})
    p0 = b.plan(0, 5)
    assert [u["version"] for u in p0["upgrades"]] in (["2.0.0"], ["3.0.0"])
    b.yank("plain", "libz", "2.0.0", 1)
    p1 = b.plan(1, 5)
    assert [u["version"] for u in p1["upgrades"]] == ["3.0.0"]
    b.yank("plain", "libz", "3.0.0", 2)
    p2 = b.plan(2, 5)
    assert p2["upgrades"] == []                    # nothing allowed closes: fewer slots is fine


def test_yank_in_another_spelling_blocks_plans(both):               # L265, L214
    b = both(fleet(1))
    b.release("heron", "libz", "1.0"); b.release("heron", "libz", "2.0")
    b.release("heron", "libz", "2.1")
    b.advise("A1", "heron", "libz", [{"introduced": None, "fixed": "2.0"}])
    b.scan("d1", {("heron", "libz"): "1.0"})
    b.yank("heron", "libz", "2.0.0.0", 0)
    p = b.plan(0, 1)
    assert [u["version"] for u in p["upgrades"]] == ["2.1"]


def test_frozen_deployment_gets_no_upgrade(both):                   # L274, L275, D24
    b = both(fleet(3))
    b.release("wren", "libz", "1.0.0"); b.release("wren", "libz", "2.0.0")
    b.advise("A1", "wren", "libz", [{"introduced": None, "fixed": "2.0.0"}])
    for d in ("d1", "d2", "d3"):
        b.scan(d, {("wren", "libz"): "1.0.0"})
    b.freeze("d1", 1, 3, 0)
    b.freeze("d2", 2, 2, 0)
    b.freeze("d2", 4, 4, 0)
    plans = {}
    for day in range(0, 6):
        if day == 5:
            b.freeze("d3", 5, 5, 5)            # accepted on the plan's day, before the plan
        plans[day] = {u["deployment_id"] for u in b.plan(day, 10)["upgrades"]}
    assert plans[0] == {"d1", "d2", "d3"}
    assert plans[1] == {"d2", "d3"}
    assert plans[2] == {"d3"}
    assert plans[3] == {"d2", "d3"}
    assert plans[4] == {"d1", "d3"}
    assert plans[5] == {"d1", "d2"}


def test_frozen_whatever_its_windows_and_rule4_ignores_it(both):    # L275, L253
    body = fleet(2)
    body["deployments"][0]["windows"] = [0]
    b = both(body)
    b.release("crane", "libz", "1.0"); b.release("crane", "libz", "1.1")
    b.advise("A1", "crane", "libz", [{"introduced": None, "fixed": "1.1"}], sev=99)
    b.scan("d1", {("crane", "libz"): "1.0"})
    b.freeze("d1", 7, 7, 0)
    assert b.plan(7, 3)["upgrades"] == []
    assert [u["deployment_id"] for u in b.plan(14, 3)["upgrades"]] == ["d1"]


def test_freeze_after_the_plan_does_not_change_it(both):            # D24, L153
    b = both(fleet(1))
    b.release("plain", "libz", "1.0.0"); b.release("plain", "libz", "2.0.0")
    b.advise("A1", "plain", "libz", [{"introduced": None, "fixed": "2.0.0"}])
    b.scan("d1", {"libz": "1.0.0"})
    k = h.new_key()
    r1 = b.w.plan(3, 1, key=k)
    assert len(ok(r1, 201)["plan"]["upgrades"]) == 1
    b.freeze("d1", 3, 3, 3)
    r2 = b.w.plan(3, 1, key=k)
    assert (r2.status_code, r2.json()) == (r1.status_code, r1.json())
    err(b.w.plan(3, 1), 409, "already_planned")


# --- the starting policy (exact plans) ------------------------------------------------------

needs_starting = pytest.mark.skipif(not STARTING, reason="ACCEPT_STARTING=1 not set")


@needs_starting
def test_starting_policy_slots_and_pass_over(both):                 # L310-L313, D27
    b = both(fleet(6, crits=[5, 4, 3, 2, 1, 1]))
    for v in ("1.0", "1.5", "2.0", "2.1"):
        b.release("heron", "libz", v)
    for v in ("1.0", "2.0"):
        b.release("crane", "libq", v)
    for v in ("1.0.0", "2.0.0"):
        b.release("plain", "libp", v)
    b.advise("H1", "heron", "libz", [{"introduced": None, "fixed": "2.0"}], sev=90)
    b.advise("H2", "heron", "libz", [{"introduced": None, "fixed": "2.1"}], sev=95)
    b.advise("C1", "crane", "libq", [{"introduced": None, "fixed": "2.0"}], sev=99)
    b.advise("P1", "plain", "libp", [{"introduced": None, "fixed": "2.0.0"}], sev=10)
    b.scan("d1", {("heron", "libz"): "1.0"})               # H1, H2 (crit 5)
    b.scan("d2", {("crane", "libq"): "1.0"})               # C1 (crit 4)
    b.scan("d3", {("heron", "libz"): "1.5"})               # H1, H2
    b.scan("d4", {("plain", "libp"): "1.0.0"})             # P1
    b.scan("d5", {("heron", "libz"): "1.0", ("plain", "libp"): "1.0.0"})
    b.yank("heron", "libz", "1.5", 0)
    b.freeze("d6", 0, 9, 0)
    for day, slots in [(0, 1), (1, 2), (2, 3)]:
        b.plan(day, slots)


@needs_starting
def test_starting_policy_never_yanked_or_frozen(both):              # L310, L313
    b = both(fleet(3, crits=[1, 2, 3]))
    for v in ("1.0.0", "1.0.1-rc.1", "1.0.1", "1.1.0+b7"):
        b.release("wren", "libz", v)
    b.advise("W1", "wren", "libz", [{"introduced": None, "fixed": "1.0.1-rc.1"}], sev=70)
    for d in ("d1", "d2", "d3"):
        b.scan(d, {("wren", "libz"): "1.0.0"})
    b.yank("wren", "libz", "1.0.1-rc.1", 0)
    b.freeze("d3", 0, 0, 0)
    p = b.plan(0, 1)
    assert {u["version"] for u in p["upgrades"]} == {"1.0.1"}
    b.yank("wren", "libz", "1.0.1+x", 1)
    p = b.plan(1, 1)
    assert {u["version"] for u in p["upgrades"]} == {"1.1.0+b7"}
