"""The involvement budget on synthetic job streams: heterogeneous groups, dependent
stages, drift, and spontaneous questions and interruptions that eat into the budget.

The dial sets b, the share of jobs that may bring the user in. Over time the realised
involvement rate (agent questions + user interruptions + safety rules + Caliper's flags)
must track b, and flags must go to the riskier jobs.
"""
import math
import random
import unittest

from caliper.console.calib import Learner, OnlineLogit, prequential, wilson

AGENTS = ["claude-code", "codex"]
TASKS = ["code", "website", "paper", "data", "infra", "other"]


def stream(n, seed=0, drift=True, ask=0.03, step=0.02, risky=0.01, ask_late=None):
    rng = random.Random(seed)
    base = {(a, t): rng.uniform(0.01, 0.18) for a in AGENTS for t in TASKS}
    out = []
    for i in range(n):
        late = i > n // 2
        a = rng.choice(AGENTS) if not (drift and late) else ("codex" if rng.random() < 0.7 else "claude-code")
        t = rng.choice(TASKS)
        p = base[(a, t)]
        if drift and late and t in ("data", "infra"):
            p = min(0.6, p * 2.5)
        stages = 1 + int(rng.expovariate(1 / 3))
        fails, hazard = 0, 0.08
        for _ in range(stages):                     # an early failure makes later ones likelier
            if rng.random() < hazard:
                fails += 1
                hazard = min(0.6, hazard * 2)
        q = min(0.95, p * (1.8 if fails else 0.8) * (1 + 0.15 * min(stages, 8)))
        wrong = rng.random() < q
        qa = ask_late if (ask_late is not None and late) else ask
        out.append({"id": f"j{i}", "ts": float(i), "agent": a, "task": t, "model": "m",
                    "project": rng.choice(["p1", "p2", "p3"]), "stages": stages, "files": rng.randint(0, 6),
                    "commands": rng.randint(0, 10), "failures": fails,
                    "unfixed": int(fails and wrong and rng.random() < 0.5), "risky": int(rng.random() < risky),
                    "unsure": 0, "asked": int(rng.random() < qa), "stepped": int(rng.random() < step),
                    "minutes": rng.uniform(0.5, 60), "heuristic": min(0.99, 0.05 + 0.2 * fails),
                    "label": "wrong" if wrong else "right"})
    return out


def rate(s):
    return s["all"]["involved"] / s["all"]["jobs"]


class TestBudget(unittest.TestCase):
    def test_tracks_budget_with_drift(self):
        for b in (0.05, 0.10, 0.20, 1 / 3):
            _, s = prequential(stream(6000, seed=1, ask=0.01, step=0.01, risky=0.005), b)
            self.assertLess(abs(rate(s) - b), 0.01, (b, rate(s)))

    def test_questions_and_interruptions_eat_the_budget(self):
        """When the agent asks a lot more in the second half, Caliper flags less."""
        recs = stream(8000, seed=2, ask=0.02, ask_late=0.07)
        L = Learner(budget=0.10)
        flags_early = flags_late = inv_late = 0
        for i, r in enumerate(recs):
            d = L.decide(r)
            kinds = L.observe(r, d)
            if "flagged" in kinds:
                if i < 4000:
                    flags_early += 1
                else:
                    flags_late += 1
            if i >= 5000:
                inv_late += bool(kinds)
        self.assertLess(flags_late, flags_early * 0.75, (flags_early, flags_late))
        self.assertLess(abs(inv_late / 3000 - 0.10), 0.015)

    def test_rules_alone_over_budget_are_reported(self):
        _, s = prequential(stream(3000, seed=3, risky=0.15), 0.05)
        self.assertGreater(s["all"]["rule_only_rate"], 0.05)       # cannot be met by flagging less
        self.assertEqual(s["all"]["kinds"]["flagged"] < 0.02 * 3000, True)

    def test_flags_go_to_riskier_jobs(self):
        _, s = prequential(stream(6000, seed=4), 0.20)
        alone = s["all"]["alone_error"]
        allwrong = sum(1 for r in stream(6000, seed=4) if r["label"] == "wrong") / 6000
        self.assertLess(alone, allwrong)            # what runs alone is safer than average

    def test_every_job(self):
        _, s = prequential(stream(500, seed=5), 1.0)
        self.assertEqual(s["all"]["involved"], 500)


class TestPieces(unittest.TestCase):
    def test_logit_learns(self):
        m = OnlineLogit()
        rng = random.Random(2)
        for _ in range(3000):
            x1 = rng.random()
            y = rng.random() < 1 / (1 + math.exp(-(4 * x1 - 3)))
            m.update({"bias": 1.0, "x": x1}, float(y))
        self.assertGreater(m.predict({"bias": 1.0, "x": 1.0}), m.predict({"bias": 1.0, "x": 0.0}) + 0.3)

    def test_round_trip(self):
        L, _ = prequential(stream(300, seed=6), 0.10)
        L2 = Learner.from_json(L.to_json())
        r = stream(1, seed=7)[0]
        self.assertAlmostEqual(L.score(r), L2.score(r), places=9)
        self.assertEqual(L.decide(r)["flag"], L2.decide(r)["flag"])

    def test_wilson(self):
        lo, hi = wilson(2, 57)
        self.assertTrue(0.005 < lo < 0.035 < hi < 0.11)


if __name__ == "__main__":
    unittest.main()
