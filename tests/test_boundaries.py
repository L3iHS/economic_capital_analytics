import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from economic_capital.cashflows import CalculationOptions, RateCurve, RatePoint, calculate_record, calculate_schedule
from tests.test_engine import deal
from tests.test_records import record


class BoundaryTests(unittest.TestCase):
    def test_negative_balance_returns_signed_payments(self):
        positive = calculate_schedule(deal("ANN", principal=D(100)))
        negative = calculate_schedule(deal("ANN", principal=D(-100)))
        for p, n in zip(positive.rows, negative.rows):
            self.assertEqual(n.principal, p.principal.copy_negate())
            self.assertEqual(n.interest, p.interest.copy_negate())
        self.assertEqual(negative.principal_total, D(-100))
        self.assertEqual(negative.ending_balance, D(0))

    def test_signed_explicit_repayments_follow_balance_direction(self):
        terms = deal(principal=D(-100), principal_payments=((date(2023, 4, 1), D(-100)),))
        self.assertEqual(calculate_schedule(terms).principal_total, D(-100))

    def test_floating_interpretation_must_be_selected(self):
        curve = RateCurve((RatePoint(date(2022, 1, 1), D("0.08")),))
        with self.assertRaisesRegex(ValueError, "floating_rate_mode"):
            calculate_record(record(rate_type_cd="FLOAT", base_indicator="CBKEY1M"),
                             index_curves={"CBKEY1M": curve})

    def test_pre_issue_reset_anchor_is_valid(self):
        curve = RateCurve((RatePoint(date(2022, 1, 1), D("0.08")),))
        result = calculate_record(record(rate_type_cd="FLOAT", base_indicator="CBKEY1M",
                                         repricing_rule_start_dttm="2022-06-01",
                                         repricing_rule_period_cd="2M"),
                                  index_curves={"CBKEY1M": curve},
                                  options=CalculationOptions(floating_rate_mode="spread_plus_index"))
        self.assertEqual(result.ending_balance, D(0))

    def test_current_coupon_mode_does_not_add_index_twice(self):
        curve = RateCurve((RatePoint(date(2022, 1, 1), D("0.08")),))
        result = calculate_record(record(rate_type_cd="FLOAT", interest_rate="0.13",
                                         base_indicator="CBKEY1M"),
                                  index_curves={"CBKEY1M": curve},
                                  options=CalculationOptions(floating_rate_mode="current_coupon"))
        self.assertAlmostEqual(float(result.rows[0].interest), 1.104109589041096)

    def test_zero_principal_does_not_discard_unpaid_interest(self):
        terms = deal(principal=D(0), accrued_interest=D(7))
        result = calculate_schedule(terms)
        self.assertEqual(result.principal_total, D(0))
        self.assertEqual(result.interest_total, D(7))
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.rows[0].date, date(2023, 2, 1))
