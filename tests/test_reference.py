import json
import unittest
from decimal import Decimal as D
from pathlib import Path

from economic_capital.cashflows import CalculationOptions, calculate_record
from economic_capital.cashflows.workbooks import compare_reference

FIXTURE = Path(__file__).parent / "fixtures/reference_ann.json"


class ReferenceTests(unittest.TestCase):
    def test_all_334_cached_payments_and_discount_totals(self):
        reference = json.loads(FIXTURE.read_text())
        result = calculate_record(reference["record"], options=CalculationOptions(**reference["options"]))
        report = compare_reference(result, reference)
        self.assertTrue(report["matches"], report)
        self.assertEqual(report["payment_rows"], 334)
        self.assertEqual(report["compared_money_cells"], 1336)
        self.assertAlmostEqual(float(result.ending_balance), 15420.450153894555, places=6)
        self.assertAlmostEqual(float(D(report["base_pv"])), 2056999.4971249553, places=6)

    def test_reference_check_detects_modified_interest(self):
        reference = json.loads(FIXTURE.read_text())
        result = calculate_record(reference["record"], options=CalculationOptions(**reference["options"]))
        reference["payments"][0]["interest"] = "0"
        report = compare_reference(result, reference)
        self.assertFalse(report["matches"])

    def test_default_settlement_closes_without_rewriting_reference(self):
        reference = json.loads(FIXTURE.read_text())
        result = calculate_record(reference["record"], options=CalculationOptions(day_count_override="ACT/365"))
        self.assertEqual(result.ending_balance, D(0))
        self.assertAlmostEqual(float(result.rows[-1].cashflow), 41457.7721538098, places=5)
