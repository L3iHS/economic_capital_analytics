import unittest
from datetime import date
from decimal import Decimal as D

from economic_capital.cashflows import (
    CalculationOptions, RateCurve, RatePoint, calculate_record, deal_from_record,
)


def record(**changes):
    values = dict(deal_id=1, discriminator="SIMPLE", report_dttm="2022-08-31",
                  deal_dttm="2022-08-01", maturity_dttm="2023-01-01",
                  current_principal_amt="100", interest_rate="0.05", rate_type_cd="FIXED",
                  day_convention_cd="ACT/365", interest_payment_rule_start_dttm="2022-08-01",
                  interest_payment_rule_period_cd="1M", interest_payment_rule_day_num=1)
    values.update(changes)
    return values


class RecordTests(unittest.TestCase):
    def test_unsorted_explicit_coupon_dates_are_normalised(self):
        terms = deal_from_record(record(interest_payment="2022-12-01 2022-09-01 2022-09-01"))
        self.assertEqual(terms.interest_dates, (date(2022, 9, 1), date(2022, 12, 1)))

    def test_simple_explicit_principal_is_not_replaced_by_bullet(self):
        terms = deal_from_record(record(principal_payment="2022-10-01,40 2023-01-01,60"))
        rows = calculate_record(record(principal_payment="2022-10-01,40 2023-01-01,60")).rows
        self.assertEqual(terms.principal_payments[0], (date(2022, 10, 1), D(40)))
        self.assertEqual(next(r.principal for r in rows if r.date == date(2022, 10, 1)), D(40))

    def test_accrued_zero_is_preserved(self):
        self.assertEqual(deal_from_record(record(accrued_interest=0)).accrued_interest, D(0))

    def test_missing_floating_index_is_an_error(self):
        with self.assertRaises(ValueError):
            deal_from_record(record(rate_type_cd="FLOAT", base_indicator="CBKEY1M"))

    def test_future_realised_index_values_do_not_leak(self):
        index = RateCurve((RatePoint(date(2022, 1, 1), D("0.08")),
                           RatePoint(date(2022, 9, 1), D("0.4"))))
        terms = deal_from_record(record(rate_type_cd="FLOAT", base_indicator="CBKEY1M",
                                        repricing_rule_start_dttm="2022-08-01",
                                        repricing_rule_period_cd="1M"),
                                 index_curves={"CBKEY1M": index},
                                 options=CalculationOptions(floating_rate_mode="spread_plus_index"))
        self.assertEqual(terms.rates.at(date(2022, 12, 1)), D("0.13"))

    def test_explicit_zero_initial_index_is_preserved(self):
        index = RateCurve((RatePoint(date(2022, 1, 1), D("0.08")),))
        terms = deal_from_record(record(rate_type_cd="FLOAT", base_indicator="CBKEY1M", base_indicator_rate=0),
                                 index_curves={"CBKEY1M": index},
                                 options=CalculationOptions(floating_rate_mode="spread_plus_index"))
        self.assertEqual(terms.rates.at(date(2022, 8, 31)), D("0.05"))

    def test_coupon_rate_limits_are_applied(self):
        index = RateCurve((RatePoint(date(2022, 1, 1), D("0.08")),))
        terms = deal_from_record(record(rate_type_cd="FLOAT", base_indicator="CBKEY1M", cap_limit_interest_rate="0.1"),
                                 index_curves={"CBKEY1M": index},
                                 options=CalculationOptions(floating_rate_mode="spread_plus_index"))
        self.assertEqual(terms.rates.at(date(2022, 8, 31)), D("0.1"))

    def test_inverted_rate_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            deal_from_record(record(cap_limit_interest_rate="0.1", floor_limit_interest_rate="0.2"))

    def test_unknown_subsidy_terms_are_not_silently_ignored(self):
        with self.assertRaises(ValueError):
            calculate_record(record(sub_rate_type_cd="FLOAT", sub_interest_rate="0.03"))

    def test_contract_only_mode_exposes_excluded_subsidy(self):
        result = calculate_record(record(sub_rate_type_cd="FLOAT", sub_interest_rate="0.03"),
                                  options=CalculationOptions(contract_only=True))
        self.assertTrue(any("sub_" in warning for warning in result.warnings))
        self.assertEqual(result.principal_total, D(100))

    def test_fixed_rate_schedule_overrides_coupon_on_effective_date(self):
        terms = deal_from_record(record(repricing_dttm_rate_schedule_fixed="2022-10-01,0"))
        self.assertEqual(terms.rates.at(date(2022, 10, 1)), D(0))

    def test_boolean_interest_rate_is_rejected(self):
        with self.assertRaises(ValueError):
            deal_from_record(record(interest_rate=True))

    def test_invalid_explicit_principal_is_rejected(self):
        with self.assertRaises(ValueError):
            deal_from_record(record(principal_payment="2022-10-01,not-a-number"))

    def test_currency_is_carried_to_output(self):
        self.assertEqual(calculate_record(record(currency_id="USD")).to_dict()["currency"], "USD")
