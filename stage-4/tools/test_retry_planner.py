"""D50 regression checks. Run in the result repository with 0facc31 in Git."""
import copy
import os
import random
import unittest
from unittest.mock import patch

import model_loss
import policy_trial
from app import planner


class RetryRanking(unittest.TestCase):
    p = ("plain", "pkg")

    def test_invalid_upgrades_reach_checker_without_polluting_attempts(self):
        model = model_loss.Model("improved")
        model.reset({"deployments": [dict(deployment_id="d", team_id="team",
                                          criticality=2, windows=[0])]})
        other = ("plain", "absent")
        model.deps["d"]["packages"] = {self.p: (1, 0, 0)}
        target = (2, 0, 0)
        model.spelling = {(p, target): "2.0.0" for p in (self.p, other)}
        moves = [("d", other, target), ("missing", self.p, target), ("d", self.p, target)]
        with patch.dict(os.environ), patch.object(model, "choose", return_value=moves):
            rows = model.plan(0, 3)
        self.assertEqual([(r["deployment_id"], model_loss.pkey(r)) for r in rows],
                         [(d, p) for d, p, _ in moves])
        self.assertEqual(model.attempts[0], [("d", self.p, (1, 0, 0))])

    def setUp(self):
        self.deployments = {
            d: dict(criticality=c, windows={0}, frozen=False, packages={self.p: 1},
                    team_id=team, last_scan_day=2, recent_attempts={})
            for d, c, team in (("a", 5, "north"), ("b", 1, "north"), ("c", 3, "south"))
        }
        self.advisories = {"a": dict(package=self.p, severity=70, likelihood=0,
                                     exploited_day=None, ranges=[(None, 2)])}
        self.exposures = [dict(deployment_id=d, package=self.p, advisory_id="a",
                               fix_by=30, opened_day=0, accepted=False)
                          for d in self.deployments]

    def order(self, slots=1, policy=planner.improved_policy):
        return [d for d, _, _ in policy(7, slots, self.deployments, self.advisories,
                                        self.exposures, {self.p: [1, 2]})]

    def test_retry_window_and_scan(self):
        dep = self.deployments["a"]
        for when, expected in ((4, "a"), (5, "c"), (6, "c")):
            dep["recent_attempts"] = {self.p: (when, 1)}
            self.assertEqual(self.order(), [expected])
            self.assertEqual(self.order(policy=planner.starting_policy), ["a"])
            self.assertCountEqual(self.order(slots=4), ["a", "b", "c"])
        dep["last_scan_day"] = 7
        self.assertEqual(self.order(), ["a"])
        dep.update(last_scan_day=2, recent_attempts={self.p: (6, 0)})
        self.assertEqual(self.order(), ["a"])

    def test_team_signal_uses_distinct_deployments_and_clears_on_change(self):
        self.deployments["c"]["criticality"] = 2
        self.deployments["a"]["recent_attempts"] = {self.p: (6, 1)}
        self.assertEqual(self.order(), ["a"])
        self.deployments["b"]["recent_attempts"] = {self.p: (6, 1)}
        self.assertEqual(self.order(), ["c"])
        self.deployments["b"]["recent_attempts"] = {self.p: (6, 0)}
        self.assertEqual(self.order(), ["a"])

    def test_without_optional_fields_matches_0facc31(self):
        old = policy_trial.load_reference("0facc31f5b02484910ebb7ef25f3bf399c06d288")
        rng = random.Random(4520)
        for _ in range(150):
            packages = [(eco, name) for eco in ("plain", "wren") for name in ("lib", "client")]
            deps = {str(i): dict(criticality=rng.randint(1, 5), frozen=rng.random() < .1,
                                 windows={rng.randrange(7), 0},
                                 packages={p: rng.choice([1, 2]) for p in packages})
                    for i in range(6)}
            advisories, exposures = {}, []
            for j in range(12):
                p = rng.choice(packages)
                severity = rng.randint(0, 100)
                fixed = rng.randint(2, 5)
                advisories[str(j)] = dict(package=p, severity=severity,
                                          likelihood=rng.randrange(1001), published_day=0,
                                          exploited_day=rng.choice([0, None]), ranges=[(1, fixed)])
                for d, dep in deps.items():
                    if dep["packages"][p] < fixed:
                        exposures.append(dict(deployment_id=d, package=p, advisory_id=str(j),
                                              opened_day=0, fix_by=planner.days_to_fix(severity),
                                              accepted=rng.choice([True, False])))
            requires = {client: {1: ((lib, (None, 3)),), 3: ((lib, (3, None)),)}
                        for lib, client in zip(packages[::2], packages[1::2])}
            args = (35, rng.randint(1, 12), deps, advisories, exposures,
                    {p: [1, 2, 3, 4] for p in packages}, rng.choice([requires, {}]))
            before = copy.deepcopy(args)
            for policy in ("starting", "improved"):
                with patch.dict(os.environ, PLANNER_POLICY=policy):
                    self.assertEqual(planner.make_plan(*args), old.make_plan(*args))
            self.assertEqual(args, before)


if __name__ == "__main__":
    unittest.main()
