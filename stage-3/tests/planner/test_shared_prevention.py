"""Paid targets may be used again only at zero marginal cost and zero known risk."""
from app import planner

P = ("wren", "p")
Q = ("wren", "q")
CLIENT = ("wren", "client")
PLAIN = ("plain", "p")


def deployment(packages, *, frozen=False, windows=(0,), criticality=1):
    return {"packages": packages, "criticality": criticality,
            "windows": frozenset(windows), "frozen": frozen}


def advisory(p, lo=2, hi=3, severity=90):
    return {"package": p, "ranges": [(lo, hi)], "severity": severity,
            "exploited_day": None, "likelihood": 0}


def choose(deployments, advisories, requires, slots=1, policy=planner.improved_policy):
    open_rows = [
        {"deployment_id": d, "package": a["package"], "advisory_id": aid, "fix_by": 7}
        for d, row in deployments.items() for aid, a in advisories.items()
        if a["package"] in row["packages"] and
        planner.inside(row["packages"][a["package"]], a["ranges"])
    ]
    return policy(0, slots, deployments, advisories, open_rows,
                  {P: [3], Q: [3], PLAIN: [3]}, requires)


def test_prevention_requires_a_paid_target_and_both_directions_of_compatibility():
    # Only the first deployment has an open exposure. All the others are
    # assessed as potential beneficiaries of a shared slot.
    deps = {"exposed": deployment({P: 2, Q: 1}),
            "eligible": deployment({P: 1, Q: 1}),
            "frozen": deployment({P: 1, Q: 1}, frozen=True),
            "closed": deployment({P: 1, Q: 1}, windows=(1,)),
            "missing": deployment({P: 1}),
            "stale": deployment({P: 1, Q: 1, CLIENT: 1}),
            "newer": deployment({P: 4, Q: 1}),
            "other": deployment({PLAIN: 1})}
    needs = {P: {3: ((Q, (1, 2)),)}, CLIENT: {1: ((P, (None, 3)),)}}
    adv = {"A": advisory(P)}
    assert choose(deps, adv, needs) == [("exposed", P, 3), ("eligible", P, 3)]
    assert choose(deps, adv, needs, policy=planner.starting_policy) == [("exposed", P, 3)]
    assert choose(deps, {}, needs) == []
    # Version 3 would introduce a different advisory. Rule 4 still requires
    # the exposure-closing move, but no additional deployment should join.
    adv["B"] = advisory(P, 3, 4, 10)
    assert choose(deps, adv, needs) == [("exposed", P, 3)]


def test_second_free_move_rechecks_the_first_free_moves_requirement():
    deps = {"first": deployment({P: 2, Q: 1}),
            "second": deployment({Q: 2}),
            "eligible": deployment({P: 1, Q: 1})}
    needs = {P: {3: ((Q, (1, 2)),)}}
    plan = choose(deps, {"A": advisory(P), "B": advisory(Q)}, needs, slots=2)
    assert sorted(plan) == sorted([("first", P, 3), ("second", Q, 3), ("eligible", P, 3)])


def test_plain_priority_still_respects_aggregate_shared_value():
    needs = {P: {3: ((Q, (1, None)),)}}
    deps = {"plain": deployment({PLAIN: 2}), "shared": deployment({P: 2, Q: 1})}
    adv = {"A": advisory(P, severity=99), "B": advisory(PLAIN, severity=90)}
    assert choose(deps, adv, needs) == [("plain", PLAIN, 3)]
    deps["more"] = deployment({P: 2, Q: 1})
    assert sorted(choose(deps, adv, needs)) == [("more", P, 3), ("shared", P, 3)]
