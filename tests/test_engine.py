import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from economic_capital.cashflows import (
    CalculationOptions, Deal, PaymentRule, RateCurve, RatePoint, calculate_schedule,
)


def deal(kind="SIMPLE", **changes):
    base = Deal("toy", kind, date(2023, 1, 1), date(2023, 1, 1), date(2023, 4, 1),
                D("120"), RateCurve((RatePoint(date(2023, 1, 1), D("0.12")),)),
                "ACT/365", PaymentRule(date(2023, 1, 1), "1M"))
    return replace(base, **changes)


class EngineTests(unittest.TestCase):
    def test_zero_annuity_returns_three_equal_parts(self):
        terms = deal("ANN", rates=RateCurve((RatePoint(date(2023, 1, 1), D(0)),)))
        result = calculate_schedule(terms)
        self.assertEqual([r.principal for r in result.rows], [D(40)] * 3)
        self.assertEqual(result.ending_balance, D(0))

    def test_rgm_returns_equal_principal(self):
        result = calculate_schedule(deal("RGM"))
        self.assertEqual([r.principal for r in result.rows], [D(40)] * 3)
        self.assertAlmostEqual(float(result.rows[0].interest), 1.223013698630137)
        self.assertEqual(result.principal_total, D(120))

    def test_simple_keeps_principal_until_maturity(self):
        result = calculate_schedule(deal())
        self.assertEqual([r.principal for r in result.rows], [D(0), D(0), D(120)])
        self.assertEqual([r.balance for r in result.rows], [D(120), D(120), D(0)])

    def test_explicit_simple_principal_schedule_has_priority(self):
        terms = deal(principal=D(100), maturity=date(2023, 2, 1),
                     principal_payments=((date(2023, 1, 15), D(40)), (date(2023, 2, 1), D(60))),
                     interest_dates=(date(2023, 1, 31), date(2023, 2, 1)))
        result = calculate_schedule(terms)
        self.assertEqual([r.date for r in result.rows], [date(2023, 1, 15), date(2023, 1, 31), date(2023, 2, 1)])
        self.assertEqual([r.principal for r in result.rows], [D(40), D(0), D(60)])
        self.assertIsNone(result.rows[0].accrual_start)
        self.assertEqual(result.rows[1].accrual_start, terms.report_date)
        self.assertAlmostEqual(float(result.rows[1].interest), 0.7758904109589041)
        self.assertAlmostEqual(float(result.rows[2].interest), 0.019726027397260273)

    def test_zero_accrued_interest_does_not_trigger_inference(self):
        terms = deal(report_date=date(2023, 1, 15), principal=D(100),
                     rates=RateCurve((RatePoint(date(2023, 1, 1), D("0.365")),)), accrued_interest=D(0))
        result = calculate_schedule(terms)
        self.assertEqual(result.rows[0].interest, D("1.7"))
        self.assertEqual(result.rows[0].accrual_start, terms.report_date)

    def test_missing_accrued_interest_includes_elapsed_coupon_days(self):
        terms = deal(report_date=date(2023, 1, 15), principal=D(100),
                     rates=RateCurve((RatePoint(date(2023, 1, 1), D("0.365")),)))
        self.assertEqual(calculate_schedule(terms).rows[0].interest, D("3.1"))

    def test_supplied_accrued_interest_is_paid_only_once(self):
        terms = deal(principal=D(100), accrued_interest=D(7),
                     rates=RateCurve((RatePoint(date(2023, 1, 1), D(0)),)))
        rows = calculate_schedule(terms).rows
        self.assertEqual([r.interest for r in rows], [D(7), D(0), D(0)])
        self.assertIsNone(rows[0].accrual_start)
        self.assertEqual(rows[1].accrual_start, rows[0].date)

    def test_rate_reset_splits_interest_inside_coupon(self):
        curve = RateCurve((RatePoint(date(2023, 1, 1), D("0.1")),
                           RatePoint(date(2023, 1, 16), D("0.2"))))
        result = calculate_schedule(deal(rates=curve))
        self.assertAlmostEqual(float(result.rows[0].interest), 1.5452054794520549)

    def test_separate_rgm_calendars_reconstruct_accrual_before_report(self):
        terms = deal("RGM", report_date=date(2023, 1, 31), maturity=date(2023, 3, 20),
                     principal=D(100), principal_rule=PaymentRule(date(2023, 1, 1), "1M", 20),
                     interest_rule=PaymentRule(date(2023, 1, 1), "1M", 10),
                     rates=RateCurve((RatePoint(date(2023, 1, 1), D("0.365")),)))
        result = calculate_schedule(terms)
        self.assertEqual(result.rows[0].date, date(2023, 2, 10))
        self.assertEqual(result.rows[0].interest, D("3.6"))

    def test_round_cash_closes_rgm_without_losing_pennies(self):
        terms = deal("RGM", principal=D(100))
        result = calculate_schedule(terms, CalculationOptions(round_cash=True))
        self.assertEqual([r.principal for r in result.rows], [D("33.33"), D("33.33"), D("33.34")])
        self.assertEqual(result.ending_balance, D(0))

    def test_explicit_overpayment_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_schedule(deal(principal_payments=((date(2023, 2, 1), D(121)),)))

    def test_unknown_type_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_schedule(deal("UNKNOWN"))

    def test_opposite_signed_repayment_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_schedule(deal(principal_payments=((date(2023, 4, 1), D(-1)),)))

    def test_principal_zero_is_a_valid_empty_deal(self):
        self.assertEqual(calculate_schedule(deal(principal=D(0))).rows, ())

    def test_annuity_requires_matching_coupon_and_principal_calendars(self):
        with self.assertRaises(ValueError):
            calculate_schedule(deal("ANN", interest_rule=PaymentRule(date(2023, 1, 1), "1M", 15)))

    def test_terminal_settlement_is_explicitly_configurable(self):
        terms = deal("ANN", report_date=date(2023, 3, 15), maturity=date(2023, 5, 1),
                     principal=D(1000))
        reference = calculate_schedule(terms, CalculationOptions(settle_maturity=False))
        closed = calculate_schedule(terms)
        self.assertGreater(reference.ending_balance, D(0))
        self.assertEqual(closed.ending_balance, D(0))
        self.assertAlmostEqual(float(closed.rows[-1].principal - reference.rows[-1].principal),
                               float(reference.ending_balance))

    def test_different_day_basis_is_a_deliberate_option(self):
        terms = deal(report_date=date(2024, 2, 28), start_date=date(2024, 2, 28),
                     maturity=date(2024, 3, 1), principal=D(100),
                     rates=RateCurve((RatePoint(date(2024, 2, 28), D("0.366")),)),
                     day_count="ACT/ACT ISDA", principal_rule=None)
        self.assertEqual(calculate_schedule(terms).rows[-1].interest, D("0.2"))
        self.assertAlmostEqual(float(calculate_schedule(terms, CalculationOptions(day_count_override="ACT/365")).rows[-1].interest), 0.20054794520547944)
