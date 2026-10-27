import unittest
from datetime import date
from decimal import Decimal as D

from economic_capital.cashflows import (
    PaymentRule, RateCurve, RatePoint, annuity_payment, payment_dates, year_fraction,
)


class CalendarTests(unittest.TestCase):
    def test_month_end_anchor_does_not_drift(self):
        self.assertEqual(payment_dates(PaymentRule(date(2023, 1, 31), "1M"),
                                       date(2023, 1, 31), date(2023, 4, 30)),
                         (date(2023, 2, 28), date(2023, 3, 31), date(2023, 4, 30)))

    def test_explicit_last_day_of_month(self):
        self.assertEqual(payment_dates(PaymentRule(date(2024, 1, 15), "1M", -1),
                                       date(2024, 1, 15), date(2024, 3, 31)),
                         (date(2024, 1, 31), date(2024, 2, 29), date(2024, 3, 31)))

    def test_day_rule_and_short_final_period(self):
        self.assertEqual(payment_dates(PaymentRule(date(2023, 1, 1), "45D"),
                                       date(2023, 1, 31), date(2023, 4, 10)),
                         (date(2023, 2, 15), date(2023, 4, 1), date(2023, 4, 10)))

    def test_enddate_has_only_maturity(self):
        self.assertEqual(payment_dates(PaymentRule(date(2020, 1, 1), "ENDDATE"),
                                       date(2022, 1, 1), date(2023, 1, 1)),
                         (date(2023, 1, 1),))

    def test_nonpositive_period_is_rejected(self):
        with self.assertRaises(ValueError):
            PaymentRule(date(2023, 1, 1), "0M")

    def test_invalid_day_is_rejected(self):
        with self.assertRaises(ValueError):
            PaymentRule(date(2023, 1, 1), "1M", 0)

    def test_act365_keeps_365_in_leap_year(self):
        self.assertAlmostEqual(float(year_fraction(date(2024, 2, 28), date(2024, 3, 1), "ACT/365")), 2 / 365)

    def test_isda_splits_at_new_year(self):
        self.assertAlmostEqual(float(year_fraction(date(2023, 12, 31), date(2024, 1, 2), "ACT/ACT ISDA")), 1 / 365 + 1 / 366)

    def test_reversed_accrual_is_rejected(self):
        with self.assertRaises(ValueError):
            year_fraction(date(2024, 1, 2), date(2024, 1, 1), "ACT/365")

    def test_unknown_day_count_is_rejected(self):
        with self.assertRaises(ValueError):
            year_fraction(date(2024, 1, 1), date(2024, 2, 1), "unknown")


class RateTests(unittest.TestCase):
    def test_zero_rate_annuity(self):
        self.assertEqual(annuity_payment(D("120"), D("0"), 3), D("40"))

    def test_nominal_period_rate_annuity(self):
        self.assertAlmostEqual(float(annuity_payment(D("1000"), D("0.01"), 2)), 507.5124378109453)

    def test_empty_annuity_term_is_rejected(self):
        with self.assertRaises(ValueError):
            annuity_payment(D("1000"), D("0.01"), 0)

    def test_rate_changes_on_effective_date(self):
        curve = RateCurve((RatePoint(date(2022, 1, 1), D("0.1")),
                           RatePoint(date(2022, 2, 1), D("0.2"))))
        self.assertEqual(curve.at(date(2022, 1, 31)), D("0.1"))
        self.assertEqual(curve.at(date(2022, 2, 1)), D("0.2"))

    def test_no_rate_before_first_fixing(self):
        curve = RateCurve((RatePoint(date(2022, 1, 1), D("0.1")),))
        with self.assertRaises(ValueError):
            curve.at(date(2021, 12, 31))

    def test_conflicting_fixings_are_rejected(self):
        with self.assertRaises(ValueError):
            RateCurve((RatePoint(date(2022, 1, 1), D("0.1")),
                       RatePoint(date(2022, 1, 1), D("0.2"))))

    def test_nonfinite_rate_is_rejected(self):
        with self.assertRaises(ValueError):
            RatePoint(date(2022, 1, 1), D("NaN"))
