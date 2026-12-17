"""Benchmark harness: promise kept on synthetic data with known error; Omninvent adapter."""
import os
import random
import unittest

from caliper.bench import omninvent, runner
from caliper.trust.gate import calibrate

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "omninvent")
LEVELS = 10
A = 0.5  # P(wrong | score s) = A * (1 - s)**2, scores on a grid of LEVELS + 1 values


def true_error(tau):
    """Exact error among passed for the synthetic population (uniform over the grid)."""
    grid = [j / LEVELS for j in range(LEVELS + 1) if j / LEVELS >= tau - 1e-12]
    return sum(A * (1 - s) ** 2 for s in grid) / len(grid) if grid else 0.0


def draw(rng, n):
    out = []
    for _ in range(n):
        s = rng.randrange(LEVELS + 1) / LEVELS
        out.append((s, rng.random() >= A * (1 - s) ** 2))
    return out


class TestPromiseOnSyntheticData(unittest.TestCase):
    def test_true_error_violations_at_most_delta(self):
        delta, reps = 0.10, 300
        for alpha in (0.05, 0.10):
            viol = feasible = 0
            for k in range(reps):
                g = calibrate(draw(random.Random(k), 400), alpha=alpha, delta=delta)
                if g.feasible:
                    feasible += 1
                    viol += true_error(g.tau) > alpha
            self.assertGreater(feasible, reps // 2, alpha)
            # binomial slack: 3 standard errors above delta
            self.assertLessEqual(viol / reps, delta + 3 * (delta * (1 - delta) / reps) ** 0.5, (alpha, viol))

    def test_runner_shapes_and_baselines(self):
        rng = random.Random(7)
        rows = [{"item_id": str(i), "system": "s", "confidence": s, "correct": c}
                for i, (s, c) in enumerate(draw(rng, 600))]
        res = runner.run(rows, n_splits=40, alphas=(0.05, 0.2))["s"]
        self.assertEqual(res["n_cal"], 300)
        for row in res["alphas"]:
            self.assertLessEqual(row["caliper"]["violation_rate"], 0.25)
            self.assertAlmostEqual(row["pass_all"]["pass_rate"], 1.0)
            self.assertGreater(row["pass_all"]["pooled_error"], row["alpha"] if row["alpha"] < 0.1 else 0)
        tight, loose = res["alphas"]
        self.assertLess(tight["caliper"]["pass_rate"], loose["caliper"]["pass_rate"])
        self.assertIn("promise was broken", runner.sentence(res, 0.2))

    def test_risk_scores_are_flipped(self):
        self.assertAlmostEqual(runner.trust_of({"confidence": 0.3, "confidence_kind": "risk"}), 0.7)
        with self.assertRaises(ValueError):
            runner.trust_of({"confidence": 0.3, "confidence_kind": "maybe"})

    def test_duplicate_rows_rejected(self):
        r = {"item_id": "a", "system": "s", "confidence": 1, "correct": True}
        with self.assertRaises(ValueError):
            runner.validate_rows([r, dict(r)])


class TestOmninventAdapter(unittest.TestCase):
    def test_single_run_uses_prior(self):
        rows = omninvent.build_rows(FIX, run=os.path.join(FIX, "results/run-a/predictions.jsonl"))
        by = {r["item_id"]: r for r in rows}
        self.assertEqual(len(rows), 5)
        self.assertTrue(by["f1"]["correct"])
        self.assertFalse(by["f3"]["correct"])          # missed fault
        self.assertFalse(by["c2"]["correct"])          # false alarm
        self.assertEqual(by["f1"]["confidence"], omninvent.PRIOR[True])
        self.assertEqual(by["c1"]["confidence"], omninvent.PRIOR[False])

    def test_votes_give_agreement(self):
        rows = omninvent.build_rows(FIX, run=os.path.join(FIX, "results/run-a/predictions.jsonl"),
                                    votes=[os.path.join(FIX, "votes-b.jsonl")])
        a = {r["item_id"]: r for r in rows if r["system"] == "run-a"}
        self.assertAlmostEqual(a["f1"]["confidence"], 1.0 + 0.0075)   # both say faulty
        self.assertAlmostEqual(a["f2"]["confidence"], 0.5 + 0.0075)   # split
        self.assertEqual(a["c2"]["basis"], "single-run prior")        # no other vote on c2
        self.assertEqual(len([r for r in rows if r["system"] == "votes-b"]), 4)

    def test_unknown_ids_rejected(self):
        import json, tempfile
        p = os.path.join(tempfile.mkdtemp(), "bad.jsonl")
        with open(p, "w") as f:
            f.write(json.dumps({"id": "nope", "faulty": True}) + "\n")
        with self.assertRaises(ValueError):
            omninvent.build_rows(FIX, run=p)


if __name__ == "__main__":
    unittest.main()
