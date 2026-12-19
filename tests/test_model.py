"""Checks for the rental payout leakage model. Run with:

    python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import rental_payout_model as m  # noqa: E402


class RentalPayoutModelTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.cfg = m.load_config()
        cls.draws = m.draw_claims(20000, seed=1)
        cls.rows = {name: m.run_scenario(cls.cfg, name, cls.draws) for name in m.ORDER}

    def test_mix_sums_to_one_and_reproduces_observed_overall(self):
        mix = m.derive_mix(self.cfg)
        self.assertAlmostEqual(sum(mix.values()), 1.0, places=9)
        lor = self.cfg["observed_lor_days"]
        blended = sum(mix[t] * lor[t] for t in m.TYPES)
        self.assertAlmostEqual(blended, lor["overall"], places=6)

    def test_baseline_reproduces_observed_lor(self):
        rows = self.rows["industry_baseline"]
        mean_days = sum(r["realized_days"] for r in rows) / len(rows)
        self.assertAlmostEqual(mean_days, self.cfg["observed_lor_days"]["overall"], delta=0.15)

    def test_simulated_leakage_matches_expected_values(self):
        mix = m.derive_mix(self.cfg)
        for name in m.ORDER:
            sc = self.cfg["scenarios"][name]
            exp = m.expected_leakage(sc, self.cfg)
            expected_blended = sum(mix[t] * exp[t] for t in m.TYPES)
            rows = self.rows[name]
            mean_leak = sum(r["leak_days"] for r in rows) / len(rows)
            self.assertAlmostEqual(mean_leak, expected_blended, delta=0.1, msg=name)

    def test_first_party_payout_respects_daily_limit_and_max_benefit(self):
        limit = self.cfg["first_party_daily_limit_usd"]
        max_benefit = self.cfg["first_party_max_benefit_usd"]
        max_days = self.cfg["first_party_max_days"]
        for name in m.ORDER:
            for r in self.rows[name]:
                if r["channel"] != "first_party":
                    continue
                self.assertLessEqual(r["insurer_payout"], max_benefit + 1e-9)
                self.assertLessEqual(r["insurer_payout"], limit * max_days + 1e-9)
                self.assertGreaterEqual(r["customer_gap"], -1e-9)

    def test_third_party_payout_is_uncapped(self):
        for name in m.ORDER:
            for r in self.rows[name]:
                if r["channel"] != "third_party":
                    continue
                self.assertAlmostEqual(r["insurer_payout"], r["daily_rate"] * r["realized_days"], places=6)

    def test_controls_reduce_controllable_days(self):
        def mean_leak(name):
            rows = self.rows[name]
            return sum(r["leak_days"] for r in rows) / len(rows)

        self.assertLess(mean_leak("controlled"), mean_leak("industry_baseline"))
        self.assertLess(mean_leak("industry_baseline"), mean_leak("no_due_diligence"))

    def test_same_seed_gives_same_results(self):
        a, _ = m.run_all(self.cfg, 2000, 9)
        b, _ = m.run_all(self.cfg, 2000, 9)
        self.assertEqual(a, b)

    def test_invalid_probability_is_rejected(self):
        bad = m.set_path(self.cfg, ["scenarios", "controlled", "p_reconciliation"], 1.5)
        with self.assertRaises(ValueError):
            m.validate_config(bad)


if __name__ == "__main__":
    unittest.main()
