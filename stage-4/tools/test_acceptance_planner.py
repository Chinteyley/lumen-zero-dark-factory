"""Stage 4 planner checks independent of the HTTP service and simulator."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import planner  # noqa: E402


class AcceptedRisk(unittest.TestCase):
    def setUp(self):
        self.p = ("plain", "library")
        self.deployments = {
            did: {"criticality": crit, "windows": {0}, "packages": {self.p: 1}}
            for did, crit in [("first", 5), ("second", 1)]
        }
        self.advisories = {}
        self.rows = []
        self.releases = {self.p: [1, 2, 3]}

    def exposure(self, did, aid, fixed, severity, accepted):
        self.advisories[aid] = dict(package=self.p, ranges=[(None, fixed)],
                                    severity=severity, exploited_day=0, likelihood=0)
        self.rows.append(dict(deployment_id=did, advisory_id=aid, package=self.p,
                              opened_day=0, fix_by=planner.days_to_fix(severity),
                              accepted=accepted))

    def plan(self, policy, slots=1, requires=None):
        return policy(35, slots, self.deployments, self.advisories,
                      self.rows, self.releases, requires)

    def test_deployment_specific_and_expiry(self):
        self.exposure("first", "same", 2, 95, True)
        self.exposure("second", "same", 2, 95, False)
        for policy in (planner.starting_policy, planner.improved_policy):
            self.assertEqual([d for d, _, _ in self.plan(policy, 2)], ["second"])
            self.rows[0]["accepted"] = False
            self.assertEqual(self.plan(policy)[0][0], "first")
            self.rows[0]["accepted"] = True

    def test_zero_severity_is_still_owed(self):
        self.exposure("first", "risk", 3, 100, True)
        self.exposure("first", "zero", 2, 0, False)
        self.assertEqual(self.plan(planner.starting_policy), [("first", self.p, 2)])
        self.assertEqual(len(self.plan(planner.improved_policy)), 1)

    def test_retaining_accepted_pair_has_no_penalty(self):
        self.exposure("first", "accepted", 3, 100, True)
        self.exposure("first", "owed", 2, 20, False)
        self.advisories["new"] = dict(package=self.p, ranges=[(3, None)],
                                       severity=5, exploited_day=None, likelihood=0)
        # Version 2 closes the owed pair. Version 3 opens a new one.
        self.assertEqual(self.plan(planner.improved_policy), [("first", self.p, 2)])

    def test_no_fallback_just_for_accepted_pair(self):
        self.exposure("first", "accepted", 2, 100, True)
        self.exposure("first", "owed", 3, 20, False)
        requires = {self.p: {3: ((("plain", "missing"), (1, None)),)}}
        for policy in (planner.starting_policy, planner.improved_policy):
            self.assertEqual(self.plan(policy, requires=requires), [])

    def test_accepted_companion_can_be_required(self):
        self.exposure("first", "owed", 2, 20, False)
        client = ("plain", "client")
        self.deployments["first"]["packages"][client] = 1
        self.releases[client] = [1, 2]
        self.advisories["accepted"] = dict(package=client, ranges=[(None, 2)],
                                            severity=95, exploited_day=0, likelihood=0)
        self.rows.append(dict(deployment_id="first", advisory_id="accepted", package=client,
                              opened_day=0, fix_by=7, accepted=True))
        requires = {client: {1: ((self.p, (None, 2)),), 2: ((self.p, (2, None)),)}}
        for policy in (planner.starting_policy, planner.improved_policy):
            self.assertEqual(self.plan(policy, 1, requires), [])
            self.assertEqual({p for _, p, _ in self.plan(policy, 2, requires)}, {self.p, client})

    def test_compare_all_targets_to_direct_scoring(self):
        """Check the interval sweep against enumerating releases in mixed cases."""
        rng = random.Random(657)
        versions = self.releases[self.p] = list(range(1, 12))
        for case in range(200):
            self.advisories.clear()
            self.rows.clear()
            owed = {}
            fresh = {}
            for i in range(10):
                ranges = [tuple(sorted(rng.sample(versions, 2))) for _ in range(3)]
                severity = rng.randint(0, 100)
                due = planner.days_to_fix(severity)
                self.advisories[i] = dict(package=self.p, ranges=ranges, severity=severity,
                                          likelihood=0, exploited_day=None)
                if planner.inside(1, ranges):
                    accepted = rng.choice((True, False))
                    self.rows.append(dict(deployment_id="first", advisory_id=i, package=self.p,
                                          opened_day=0, fix_by=due, accepted=accepted))
                    if not accepted:
                        owed[i] = planner.credit(severity, 0, None, due, 35, planner.HORIZON)
                else:
                    fresh[i] = planner.credit(severity, 0, None, 35 + due, 35, planner.HORIZON)
            scores = []
            for v in versions[1:]:
                covered = {i for i, a in self.advisories.items() if planner.inside(v, a["ranges"])}
                closed = owed.keys() - covered
                if closed:
                    scores.append((sum(owed[i] for i in closed)
                                   - sum(fresh[i] for i in fresh.keys() & covered), v))
            expected = [("first", self.p, max(scores)[1])] if scores else []
            self.assertEqual(self.plan(planner.improved_policy), expected, case)


if __name__ == "__main__":
    unittest.main()
