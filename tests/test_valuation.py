import json
import subprocess
import sys
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from economic_capital.cashflows import CalculationOptions, calculate_record
from economic_capital.valuation import STANDARD_BUCKETS, DiscountCurve, analyse, present_value

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures/reference_ann.json"
REPORT = date(2022, 8, 31)


def reference():
    return json.loads(FIXTURE.read_text())


def curve(kind="base"):
    factors = reference()["discount_factors"]
    return DiscountCurve(kind, kind, STANDARD_BUCKETS, tuple(D(factors[b.label][kind]) for b in STANDARD_BUCKETS))


class CurveTests(unittest.TestCase):
    def test_bucket_rule_reproduces_all_workbook_assignments(self):
        base = curve()
        for row in reference()["payments"]:
            when = date.fromisoformat(row["date"])
            self.assertEqual(base.buckets[base.bucket_index(REPORT, when)].label, row["bucket"], row["date"])

    def test_bucket_ends_follow_month_ends(self):
        base = curve()
        self.assertEqual(base.bucket_index(REPORT, date(2022, 9, 30)), 1)  # 1m ends 30.09
        self.assertEqual(base.bucket_index(REPORT, date(2022, 10, 1)), 2)
        self.assertEqual(base.bucket_index(REPORT, date(2024, 2, 29)), 6)  # 1.5y ends 29.02.2024

    def test_payment_beyond_last_bucket_is_rejected(self):
        with self.assertRaises(ValueError):
            curve().factor(REPORT, date(2052, 9, 1))
        with self.assertRaises(ValueError):
            curve().factor(REPORT, REPORT)

    def test_shift_and_flat_curves(self):
        base = curve()
        self.assertEqual(base.shifted("same", "same", D(0)).factors, base.factors)
        up = base.shifted("up", "up", D("0.01"))
        self.assertTrue(all(a < b for a, b in zip(up.factors, base.factors)))
        flat = DiscountCurve.flat("flat", "flat", D("0.08"))
        self.assertAlmostEqual(float(flat.factors[5]), 1.08 ** -0.875, places=12)
        self.assertAlmostEqual(float(flat.zero_rates()[0].exp() - 1), 0.08, places=12)
        self.assertAlmostEqual(float(flat.factor(REPORT, date(2032, 8, 31))), 1.08 ** -(3653 / 365), places=12)

    def test_exact_method_interpolates_zero_rates(self):
        exact = curve().with_method("exact", "exact", "exact")
        rates = exact.zero_rates()
        midpoint = (STANDARD_BUCKETS[4].tenor + STANDARD_BUCKETS[5].tenor) / 2
        self.assertAlmostEqual(float(exact.zero_rate_at(midpoint)), float((rates[4] + rates[5]) / 2), places=12)
        self.assertEqual(exact.zero_rate_at(D(40)), rates[-1])
        with self.assertRaises(ValueError):
            DiscountCurve("x", "x", STANDARD_BUCKETS, exact.factors, method="spline")


class SensitivityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = analyse(reference(), key_rate=D("0.08"))
        cls.curve_ids = [c["id"] for c in cls.data["curves"]]

    def test_base_reproduces_workbook_present_values(self):
        self.assertTrue(all(c["status"] == "passed" for c in self.data["checks"]), self.data["checks"])
        self.assertAlmostEqual(self.data["deal"]["pv"]["base"], 2056999.50, places=2)
        self.assertAlmostEqual(self.data["deal"]["pv"]["stress"], 1892477.08, places=2)

    def test_each_scenario_balances_into_interest_and_principal_legs(self):
        self.assertEqual(len(self.data["scenarios"]), 11)
        for scenario in self.data["scenarios"]:
            for curve_id in self.curve_ids:
                delta = scenario["delta"][curve_id]
                self.assertAlmostEqual(delta["total"], delta["interest"] + delta["principal"], delta=0.02)
                self.assertAlmostEqual(scenario["pv"][curve_id] - self.data["deal"]["pv"][curve_id],
                                       delta["total"], delta=0.02)

    def test_payment_rows_come_from_the_original_and_changed_schedules(self):
        original = self.data["deal"]
        expected = reference()["payments"]
        self.assertEqual([row["date"] for row in original["payments"]], [row["date"] for row in expected])
        for actual, workbook in zip(original["payments"], expected):
            for field in ("principal", "interest", "cashflow", "balance"):
                self.assertAlmostEqual(D(actual[field]), D(workbook[field]), delta=D("0.01"))
        for scenario in self.data["scenarios"]:
            self.assertEqual(len(scenario["payments"]), scenario["flows"]["payments"])
        settled = next(s for s in self.data["scenarios"] if s["id"] == "settle-maturity")
        self.assertEqual(settled["payments"][-1]["balance"], "0.00")

    def test_payment_days_and_curve_details_reproduce_workbook(self):
        original = self.data["deal"]
        first = original["payments"][0]
        self.assertEqual(first["accrual_start"], "2022-08-22")
        self.assertEqual(first["accrual_days"], 31)
        self.assertEqual(first["days_to_payment"], 22)
        self.assertAlmostEqual(first["accrual_fraction"], 31 / 365)
        self.assertEqual(first["opening_balance"], "3646037.89")
        grid = self.data["payment_discounting"]
        expected = reference()
        discount = grid["base"][first["date"]]
        self.assertEqual(discount["bucket"], "1m")
        self.assertEqual(discount["tenor"], 0.0417)
        self.assertAlmostEqual(float(discount["factor"]), float(expected["discount_factors"]["1m"]["base"]))
        exact = grid["base-exact"][first["date"]]
        self.assertAlmostEqual(exact["tenor"], 22 / 365)
        self.assertAlmostEqual(float(exact["factor"]), (1 + exact["rate"]) ** -exact["tenor"])
        self.assertNotEqual(discount["factor"], exact["factor"])
        for row, workbook in zip(original["payments"], expected["payments"], strict=True):
            self.assertEqual(grid["base"][row["date"]]["bucket"], workbook["bucket"])
            for curve_id in ("base", "stress"):
                target = D(workbook["cashflow"]) * D(expected["discount_factors"][workbook["bucket"]][curve_id])
                self.assertAlmostEqual(D(row["pv"][curve_id]), target, delta=D("0.00001"))
        for result in (original, *self.data["scenarios"]):
            for curve_id in self.curve_ids:
                total = sum(D(row["pv"][curve_id]) for row in result["payments"])
                self.assertAlmostEqual(total, D(str(result["pv"][curve_id])), delta=D("0.00501"))

    def test_synthetic_inputs_produce_payments_without_workbook_tables(self):
        fixture = reference()
        inputs = {field: fixture[field] for field in ("record", "discount_factors", "options")}
        inputs["record"]["deal_id"] = "synthetic-example"
        result = analyse(inputs, source="synthetic-reference.json")
        self.assertEqual(result["checks"], [])
        self.assertEqual(result["source"], {"file": "synthetic-reference.json"})
        self.assertEqual(len(result["deal"]["payments"]), result["deal"]["flows"]["payments"])
        self.assertGreater(len(result["scenarios"][0]["payments"]), 0)

    def test_principal_scales_present_value_linearly(self):
        scenario = next(s for s in self.data["scenarios"] if s["id"] == "principal-up")
        for curve_id in self.curve_ids:
            self.assertAlmostEqual(scenario["delta"][curve_id]["total"],
                                   self.data["deal"]["pv"][curve_id] * 0.1, delta=0.05)

    def test_fixed_annuity_day_count_changes_split_not_cash(self):
        scenario = next(s for s in self.data["scenarios"] if s["id"] == "day-count")
        self.assertAlmostEqual(scenario["delta"]["base"]["total"], 0, delta=0.01)
        self.assertLess(scenario["delta"]["base"]["interest"], 0)
        self.assertLess(scenario["flows"]["ending_balance"], self.data["deal"]["flows"]["ending_balance"])

    def test_payment_type_effect_size_depends_on_curve(self):
        scenario = next(s for s in self.data["scenarios"] if s["id"] == "kind-simple")
        values = [scenario["delta"][curve_id]["total"] for curve_id in self.curve_ids]
        self.assertTrue(all(value < 0 for value in values))
        self.assertGreater(max(map(abs, values)) / min(map(abs, values)), 10)
        self.assertTrue(any("взаимодействует" in line for line in scenario["explanation"]))

    def test_bucket_midpoints_hide_timing_inside_a_bucket(self):
        scenario = next(s for s in self.data["scenarios"] if s["id"] == "frequency-quarterly")
        self.assertLess(scenario["delta"]["base"]["total"], 5000)
        self.assertGreater(scenario["delta"]["base-exact"]["total"], 20000)
        self.assertTrue(any("точный срок" in line for line in scenario["explanation"]))

    def test_curve_changes_split_by_term_groups(self):
        for change in self.data["curve_changes"]:
            self.assertAlmostEqual(sum(g["value"] for g in change["groups"]), change["delta"], delta=0.05)
        stress = next(c for c in self.data["curve_changes"] if c["curve"] == "stress")
        self.assertAlmostEqual(stress["delta"], -164522.41, delta=0.02)

    def test_present_value_legs(self):
        ref = reference()
        schedule = calculate_record(ref["record"], options=CalculationOptions(**ref["options"]))
        value = present_value(schedule, REPORT, curve())
        self.assertAlmostEqual(float(value.total), float(value.principal + value.interest), places=6)
        self.assertAlmostEqual(float(sum(value.by_bucket)), float(value.total), places=6)


class CliTests(unittest.TestCase):
    def test_reference_json_with_explicit_key_rate(self):
        run = subprocess.run([sys.executable, "-m", "economic_capital.valuation", "sensitivity", str(FIXTURE),
                              "--key-rate", "0.08"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        data = json.loads(run.stdout)
        self.assertEqual([c["id"] for c in data["curves"]][-1], "flat-key-rate")
