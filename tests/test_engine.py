"""Test suite for engine.py. Run:  python3 -m unittest -v test_engine
Scenario tests (EC1-EC5, TRAP1-TRAP9) run the sample data pack end to end;
boundary tests use small synthetic policies."""
import csv
import os
import tempfile
import unittest
from datetime import date
from decimal import Decimal

import engine
from engine import Engine, add_months, complete_months, completed_years

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = lambda s: engine.parse_date(s)


def pol(pid="P", cat="TV", price="80000", prod="2024-03-15", years=3, bought="2024-03-27"):
    return {"policy_id": pid, "customer_id": "C", "category": cat, "product_price": price,
            "product_purchase_date": prod, "plan_years": str(years), "policy_purchase_date": bought}


def clm(cid, pid, d, est, fault="PCB"):
    return {"claim_id": cid, "policy_id": pid, "claim_date": d, "repair_estimate": est, "fault_type": fault}


class HelperTests(unittest.TestCase):
    def test_add_months_clamps(self):
        self.assertEqual(add_months(D("2024-02-29"), 12), D("2025-02-28"))
        self.assertEqual(add_months(D("2025-01-31"), 1), D("2025-02-28"))
        self.assertEqual(add_months(D("2025-11-15"), 3), D("2026-02-15"))

    def test_complete_months(self):
        self.assertEqual(complete_months(D("2025-01-15"), D("2025-02-14")), 0)
        self.assertEqual(complete_months(D("2025-01-15"), D("2025-02-15")), 1)
        self.assertEqual(complete_months(D("2025-03-01"), D("2025-02-01")), 0)

    def test_completed_years(self):
        self.assertEqual(completed_years(D("2024-06-15"), D("2026-08-01")), 2)
        self.assertEqual(completed_years(D("2024-06-15"), D("2026-06-14")), 1)
        self.assertEqual(completed_years(D("2024-06-15"), D("2026-06-15")), 2)

    def test_rounding_half_up(self):
        self.assertEqual(engine.money(Decimal("2.675")), "2.68")
        self.assertEqual(engine.money(Decimal("4424.625")), "4424.63")


class PricingBoundaryTests(unittest.TestCase):
    def band(self, prod, bought):
        return engine.Policy(pol(prod=prod, bought=bought)).band

    def test_30_vs_31_days(self):
        self.assertEqual(self.band("2025-06-01", "2025-07-01"), "STANDARD")      # 30 days
        self.assertEqual(self.band("2025-06-01", "2025-07-02"), "LOADED_1_5X")   # 31 days

    def test_11_months_boundary(self):
        self.assertEqual(self.band("2025-01-20", "2025-12-20"), "LOADED_1_5X")   # exactly 11 months
        self.assertEqual(self.band("2025-01-20", "2025-12-21"), "NOT_SOLD")      # +1 day
        self.assertEqual(self.band("2025-01-31", "2025-12-31"), "LOADED_1_5X")

    def test_cover_dates(self):
        p = engine.Policy(pol(prod="2024-03-15", years=3))
        self.assertEqual(p.cover_start, D("2025-03-16"))
        self.assertEqual(p.cover_end, D("2028-03-15"))

    def test_policy_year_blocks(self):
        p = engine.Policy(pol(prod="2024-03-15", years=3))
        self.assertEqual(p.policy_year(D("2025-03-16")), 1)
        self.assertEqual(p.policy_year(D("2026-03-15")), 1)
        self.assertEqual(p.policy_year(D("2026-03-16")), 2)
        self.assertEqual(p.policy_year(D("2027-03-16")), 3)


class ClaimRuleTests(unittest.TestCase):
    def setUp(self):
        self.e = Engine()
        self.e.load_policies([pol()])  # TV 80000, 3y, cover 2025-03-16..2028-03-15

    def claim(self, d, est, fault="PCB", cid="C"):
        self.e.claim(clm(cid, "P", d, est, fault))
        return self.e.claim_rows[-1]

    def test_deductible_from_second_claim(self):
        a = self.claim("2026-04-01", "1000.00")
        b = self.claim("2026-04-02", "1000.00")
        self.assertEqual((a["deductible"], a["payout"]), ("0.00", "1000.00"))
        self.assertEqual((b["deductible"], b["payout"]), ("500.00", "500.00"))

    def test_fourth_claim_rejected_and_reset_next_year(self):
        for i in range(3):
            self.claim("2026-04-0%d" % (i + 1), "1000.00")
        r = self.claim("2026-04-10", "1000.00")
        self.assertEqual((r["decision"], r["reason"], r["claims_remaining_in_year"]), ("REJECTED", "CLAIM_LIMIT", 0))
        r = self.claim("2027-03-19", "1000.00")  # year 3, counters reset, no deductible
        self.assertEqual((r["decision"], r["policy_year"], r["deductible"]), ("REPAIR", 3, "0.00"))

    def test_rejected_claims_do_not_use_up_the_quota(self):
        self.claim("2026-04-01", "1000.00", fault="LIQUID")
        self.claim("2026-04-02", "1000.00", fault="CONSUMABLE")
        r = self.claim("2026-04-03", "1000.00")
        self.assertEqual((r["decision"], r["deductible"], r["claims_remaining_in_year"]), ("REPAIR", "0.00", 2))

    def test_exactly_60_percent_is_repair(self):
        e = Engine()
        e.load_policies([pol(pid="P", cat="AC", price="50000", prod="2024-06-15", years=2, bought="2024-06-25"),
                         pol(pid="Q", cat="AC", price="50000", prod="2024-06-15", years=2, bought="2024-06-25")])
        e.claim(clm("A", "P", "2026-08-01", "24000.00"))
        e.claim(clm("B", "Q", "2026-08-01", "24001.00"))
        a, b = e.claim_rows
        self.assertEqual((a["depreciated_value"], a["decision"], a["payout"]), ("40000.00", "REPAIR", "24000.00"))
        self.assertEqual((b["decision"], b["payout"]), ("REPLACEMENT", "40000.00"))
        self.assertTrue(e.policies["Q"].closed)

    def test_replacement_capped_by_remaining_payout(self):
        e = Engine()
        e.load_policies([pol(cat="AC", price="50000", prod="2024-06-15", years=2, bought="2024-06-25")])
        e.claim(clm("A", "P", "2026-08-01", "24000.00"))
        e.claim(clm("B", "P", "2026-08-02", "24001.00"))
        self.assertEqual(e.claim_rows[1]["payout"], "26000.00")  # 50000 - 24000 already paid

    def test_depreciation_floor_at_zero(self):
        e = Engine()
        e.load_policies([pol(price="1000", prod="2010-01-01", years=3, bought="2010-01-02")])
        # cover long past -> OUT_OF_COVER, but DV must not go negative
        e.claim(clm("A", "P", "2026-01-01", "100.00"))
        self.assertEqual(e.claim_rows[0]["depreciated_value"], "0.00")

    def test_payout_cap_limits_last_claim(self):
        e = Engine()
        e.load_policies([pol(cat="AC", price="48000", prod="2024-03-17", years=3, bought="2024-03-31")])
        for i, d in enumerate(["2026-07-16", "2026-08-20", "2026-09-15"]):
            e.claim(clm("K%d" % i, "P", d, "21120.00"))
        pays = [r["payout"] for r in e.claim_rows]
        self.assertEqual(pays, ["21120.00", "20620.00", "6260.00"])
        self.assertEqual(e.claim_rows[-1]["payout_remaining_in_year"], "0.00")

    def test_day_before_and_first_day_of_cover(self):
        e = Engine()
        e.load_policies([pol(cat="AC", price="45000", prod="2025-04-20", years=2, bought="2025-04-30")])
        e.claim(clm("A", "P", "2026-04-20", "3800.00"))
        e.claim(clm("B", "P", "2026-04-21", "3800.00"))
        self.assertEqual(e.claim_rows[0]["reason"], "OUT_OF_COVER")
        self.assertEqual(e.claim_rows[1]["decision"], "REPAIR")

    def test_claim_after_cover_end(self):
        e = Engine()
        e.load_policies([pol(price="22000", prod="2024-01-15", years=1, bought="2024-01-17")])
        e.claim(clm("A", "P", "2026-01-15", "2500.00"))
        e.claim(clm("B", "P", "2026-01-16", "2500.00"))
        self.assertEqual(e.claim_rows[0]["decision"], "REPAIR")
        self.assertEqual(e.claim_rows[1]["reason"], "OUT_OF_COVER")


class CancellationTests(unittest.TestCase):
    def test_refund_formula(self):
        e = Engine()
        e.load_policies([pol(cat="AC", price="41000", prod="2025-12-01", years=2, bought="2025-12-16")])
        e.cancel({"cancel_id": "X", "policy_id": "P", "cancel_date": "2026-09-01"})
        r = e.cancel_rows[0]
        self.assertEqual((r["total_months"], r["months_remaining"]), (24, 24))
        self.assertEqual((r["refund_before_admin"], r["admin_charge"], r["refund"]), ("5330.00", "533.00", "4797.00"))
        self.assertEqual(e.policies["P"].status(date(2026, 10, 31)), "CANCELLED")

    def test_final_month_zero_remaining(self):
        e = Engine()
        e.load_policies([pol(price="33000", prod="2024-09-20", years=1, bought="2024-09-27")])
        e.cancel({"cancel_id": "X", "policy_id": "P", "cancel_date": "2026-09-10"})
        r = e.cancel_rows[0]
        self.assertEqual((r["months_remaining"], r["refund"]), (0, "0.00"))

    def test_no_refund_after_admitted_claim(self):
        e = Engine()
        e.load_policies([pol()])
        e.claim(clm("C", "P", "2026-04-01", "1000.00"))
        e.cancel({"cancel_id": "X", "policy_id": "P", "cancel_date": "2026-05-01"})
        r = e.cancel_rows[0]
        self.assertEqual((r["refund"], r["reason"]), ("0.00", "CLAIM_ADMITTED"))

    def test_rejected_claim_does_not_block_refund(self):
        e = Engine()
        e.load_policies([pol()])
        e.claim(clm("C", "P", "2026-04-01", "1000.00", "LIQUID"))
        e.cancel({"cancel_id": "X", "policy_id": "P", "cancel_date": "2026-05-01"})
        self.assertEqual(e.cancel_rows[0]["reason"], "")
        self.assertGreater(Decimal(e.cancel_rows[0]["refund"]), 0)


@unittest.skipUnless(
    all(os.path.exists(os.path.join(HERE, name)) for name in
        ("policies.csv", "claims.csv", "cancellations.csv", "commands.txt")),
    "Original E014 sample input files are required for end-to-end scenario tests."
)
class SampleDataScenarioTests(unittest.TestCase):
    """EC1-EC5 / TRAP1-TRAP9 from the README, on the real sample files."""

    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp()
        engine.run(HERE, cls.out, os.path.join(HERE, "commands.txt"))
        rd = lambda n: list(csv.DictReader(open(os.path.join(cls.out, n))))
        cls.reg = {r["policy_id"]: r for r in rd("policy_register.csv")}
        cls.clm = {r["claim_id"]: r for r in rd("claims_report.csv")}
        cls.can = {r["cancel_id"]: r for r in rd("cancellation_report.csv")}

    def test_row_counts_and_order(self):
        self.assertEqual(len(self.reg), 150)
        self.assertEqual(len(self.clm), 90)
        self.assertEqual(len(self.can), 20)
        self.assertEqual(list(self.clm)[:3], ["CLM-001", "CLM-002", "CLM-003"])

    def test_ec1_30_days_and_11_months(self):
        a, b = self.reg["POL-117"], self.reg["POL-145"]
        self.assertEqual((a["days_after_purchase"], a["pricing_band"], a["rate_pct"]), ("30", "STANDARD", "10"))
        self.assertEqual((a["premium_before_gst"], a["gst"], a["premium_total"]), ("4200.00", "756.00", "4956.00"))
        self.assertEqual((b["pricing_band"], b["rate_pct"]), ("LOADED_1_5X", "19.5"))
        self.assertEqual((b["premium_before_gst"], b["gst"], b["premium_total"]), ("7410.00", "1333.80", "8743.80"))

    def test_ec2_first_day_and_day_before_cover(self):
        self.assertEqual(self.reg["POL-104"]["coverage_start"], "2026-03-11")
        self.assertEqual(self.clm["CLM-020"]["decision"], "REPAIR")
        self.assertEqual(self.clm["CLM-029"]["reason"], "OUT_OF_COVER")

    def test_ec3_fourth_claim_in_year(self):
        for cid in ("CLM-054", "CLM-076"):
            r = self.clm[cid]
            self.assertEqual((r["decision"], r["reason"], r["policy_year"], r["claims_remaining_in_year"]),
                             ("REJECTED", "CLAIM_LIMIT", "2", "0"))
        for cid in ("CLM-023", "CLM-034", "CLM-041"):
            self.assertEqual(self.clm[cid]["decision"], "REPAIR")

    def test_ec4_exactly_60_percent(self):
        r = self.clm["CLM-061"]
        self.assertEqual((r["depreciated_value"], r["decision"], r["payout"]), ("40000.00", "REPAIR", "24000.00"))

    def test_ec5_zero_months_remaining(self):
        r = self.can["CAN-019"]
        self.assertEqual((r["months_remaining"], r["refund"]), ("0", "0.00"))

    def test_trap1_31_days_loaded(self):
        r = self.reg["POL-123"]
        self.assertEqual((r["days_after_purchase"], r["pricing_band"], r["rate_pct"], r["premium_before_gst"]),
                         ("31", "LOADED_1_5X", "7.5", "1950.00"))

    def test_trap2_not_sold(self):
        self.assertEqual(self.reg["POL-142"]["pricing_band"], "NOT_SOLD")
        self.assertEqual(self.reg["POL-142"]["status"], "NOT_SOLD")
        self.assertEqual((self.clm["CLM-079"]["decision"], self.clm["CLM-079"]["reason"]), ("REJECTED", "NOT_SOLD"))

    def test_trap3_counters_reset_in_year_2(self):
        r = self.clm["CLM-018"]
        self.assertEqual((r["policy_year"], r["decision"], r["deductible"], r["claims_remaining_in_year"]),
                         ("2", "REPAIR", "0.00", "2"))
        for cid in ("CLM-009", "CLM-013", "CLM-015"):
            self.assertEqual(self.clm[cid]["policy_year"], "1")

    def test_trap4_just_above_60_percent(self):
        r = self.clm["CLM-062"]
        self.assertEqual((r["decision"], r["payout"]), ("REPLACEMENT", "40000.00"))
        self.assertEqual(self.reg["POL-036"]["status"], "CLOSED")

    def test_trap5_closed_policy(self):
        self.assertEqual(self.clm["CLM-043"]["decision"], "REPLACEMENT")
        self.assertEqual(self.clm["CLM-074"]["reason"], "POLICY_CLOSED")

    def test_trap6_one_day_after_cover_end(self):
        self.assertEqual(self.clm["CLM-014"]["reason"], "OUT_OF_COVER")

    def test_trap7_cancel_after_admitted_claim(self):
        r = self.can["CAN-012"]
        self.assertEqual((r["refund"], r["reason"]), ("0.00", "CLAIM_ADMITTED"))

    def test_trap8_cancel_before_cover_starts(self):
        r = self.can["CAN-017"]
        self.assertEqual((r["total_months"], r["months_remaining"], r["refund"]), ("24", "24", "4797.00"))

    def test_trap9_payout_cap(self):
        self.assertEqual(self.clm["CLM-078"]["payout"], "6260.00")
        self.assertEqual(self.clm["CLM-078"]["payout_remaining_in_year"], "0.00")
        self.assertEqual(self.clm["CLM-081"]["payout"], "3380.00")

    def test_brief_sample_totals(self):
        reasons = [r["reason"] for r in self.clm.values()]
        self.assertEqual(reasons.count("EXCLUDED"), 12)                      # brief: 12 exclusions
        capped = [r for r in self.clm.values() if r["decision"] == "REPAIR" and
                  Decimal(r["payout"]) < Decimal(r["repair_estimate"]) - Decimal(r["deductible"])]
        self.assertEqual(reasons.count("CLAIM_LIMIT") + len(capped), 8)      # brief: 8 over-limit

    def test_output_headers(self):
        for name, cols in (("policy_register.csv", engine.REGISTER_COLS),
                           ("claims_report.csv", engine.CLAIM_COLS),
                           ("cancellation_report.csv", engine.CANCEL_COLS)):
            with open(os.path.join(self.out, name)) as f:
                self.assertEqual(f.readline().strip().split(","), cols)


if __name__ == "__main__":
    unittest.main()
