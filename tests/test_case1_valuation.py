"""Regression checks for uploaded portfolios and the valuation contract."""
import csv
from datetime import date
from decimal import Decimal
import io
from importlib.util import find_spec
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import URLError

from economic_capital.case1.uploaded import PortfolioInputError, REQUIRED_COLUMNS, validate_portfolio_csv
from economic_capital.valuation import DiscountCurve
from economic_capital.valuation.market_curves import MarketSnapshot


REPORT = date(2022, 9, 15)
REFERENCE = Path(__file__).parent / "fixtures" / "reference_ann.json"
DEAL = {
    "report_dttm": "15.09.2022", "deal_id": "1", "currency_id": "RUB", "discriminator": "SIMPLE",
    "deal_dttm": "31.08.2022", "maturity_dttm": "15.09.2023", "current_principal_amt": "10000",
    "rate_type_cd": "FIXED", "interest_rate": "0.12",
}


def make_csv(*deals):
    header = sorted(REQUIRED_COLUMNS | {key for deal in deals for key in deal})
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=header, delimiter=";")
    writer.writeheader()
    writer.writerows(deals)
    return stream.getvalue()


class UploadedPortfolioTests(unittest.TestCase):
    def test_valid_and_empty_snapshots(self):
        self.assertEqual(validate_portfolio_csv(make_csv(DEAL), REPORT, max_deals=1), {"1"})
        self.assertEqual(validate_portfolio_csv(make_csv(), REPORT, max_deals=1, allow_empty=True), set())
        with self.assertRaises(PortfolioInputError):
            validate_portfolio_csv(make_csv(), REPORT, max_deals=1)

    def test_invalid_snapshot_is_rejected_before_calculation(self):
        for field, value in (
            ("deal_id", "01"), ("deal_id", "9223372036854775808"), ("report_dttm", "16.09.2022"),
            ("maturity_dttm", "2023-09-15"), ("currency_id", "USD"), ("rate_type_cd", "FLOAT"),
            ("current_principal_amt", "NaN"), ("repricing_rule_period_cd", "1M"), ("sub_interest_rate", "0.07"),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(PortfolioInputError):
                validate_portfolio_csv(make_csv({**DEAL, field: value}), REPORT, max_deals=3)
        with self.assertRaisesRegex(PortfolioInputError, "Повторяется"):
            validate_portfolio_csv(make_csv(DEAL, DEAL), REPORT, max_deals=3)
        with self.assertRaisesRegex(PortfolioInputError, "Число полей"):
            validate_portfolio_csv(make_csv(DEAL) + "a;b\n", REPORT, max_deals=3)
        with self.assertRaises(PortfolioInputError) as failure:
            validate_portfolio_csv(make_csv(DEAL, {**DEAL, "deal_id": "2"}), REPORT, max_deals=1)
        self.assertEqual(failure.exception.code, "portfolio_too_large")

    def test_rolled_snapshot_accepts_reconstructed_accrued_interest(self):
        deal = {**DEAL, "discriminator": "RGM", "day_convention_cd": "ACT/365", "accrued_interest": "49.32"}
        for prefix in ("interest_payment_rule", "regular_payment_rule"):
            deal.update({f"{prefix}_start_dttm": "31.08.2022", f"{prefix}_period_cd": "1M"})
        self.assertEqual(validate_portfolio_csv(make_csv(deal), REPORT, max_deals=1), {"1"})
        with self.assertRaisesRegex(PortfolioInputError, "accrued_interest"):
            validate_portfolio_csv(make_csv({**deal, "accrued_interest": "49.31"}), REPORT, max_deals=1)


@unittest.skipUnless(find_spec("fastapi"), "requires dashboard extras")
class PortfolioValuationTests(unittest.TestCase):
    def setUp(self):
        from economic_capital.case1.valuation_api import ValuationRequest, create_valuation_router

        router = create_valuation_router(calculator_url="http://team1", curve_url="http://team2",
                                         curve_timeout=10, reference=json.loads(REFERENCE.read_text(encoding="utf-8")),
                                         reference_source=REFERENCE.name)
        self.endpoint = router.routes[0].endpoint
        self.request = ValuationRequest
        self.snapshot = MarketSnapshot(
            curves=(DiscountCurve.flat("moex-base", "Base", Decimal("0.10")),
                    DiscountCurve.flat("moex-up", "Up", Decimal("0.20"))),
            source={"curve_date": REPORT.isoformat(), "quote_time": "19:00:00", "scenario_version": "test-v1"},
        )
        self.flows = [
            dict(deal_id=1, currency_cd="RUB", discriminator="SIMPLE", report_dttm=REPORT.isoformat(),
                 payment_dttm="2023-09-15", payment_type=event, principal_amt=principal,
                 interest_amt=interest, sub_interest_amt=0, remaining_balance=balance)
            for event, principal, interest, balance in (("interest_payment", 0, 1000, 10000),
                                                         ("close_payment", 10000, 0, 0))
        ]
        self.payload = {"status": "success", "deals_loaded": 1, "cashflows_generated": 2, "errors": 0,
                        "row_errors": 0, "cashflows": self.flows}

    def test_market_and_reference_are_explicit(self):
        portfolio = make_csv(DEAL)
        market_payload = {**self.payload, "npv": {"1": {"moex-base": "9999.52", "moex-up": "9166.21"}}}
        with patch("economic_capital.case1.valuation_api.request_cashflows", return_value=market_payload) as calculator, \
             patch("economic_capital.case1.valuation_api.load_market_snapshot", return_value=self.snapshot) as curves:
            result = self.endpoint(self.request(report_date=REPORT, portfolio_csv=portfolio, scenario_version="test-v1"))
            calculator.assert_called_once_with(portfolio, "http://team1", market=(REPORT, "test-v1"))
            curves.assert_called_once_with("http://team2", REPORT, timeout=10, scenario_version="test-v1")
            self.assertEqual(result.curve_source.scenario_version, "test-v1")
            self.assertEqual(result.portfolio.scenarios["moex-base"].npv, "9999.52")
            self.assertEqual(result.portfolio.scenarios["moex-base"].dnpv, "0.00")
            self.assertEqual(result.deals[0].scenarios["moex-up"].dnpv, "-833.31")
            curves.reset_mock()
            result = self.endpoint(self.request(report_date=REPORT, portfolio_csv=portfolio, valuation="reference"))
            self.assertEqual(result.curve_source.reference_date, date(2022, 8, 31))
            self.assertEqual(result.report_date, REPORT)
            self.assertEqual(set(result.portfolio.scenarios), {"base", "stress"})
            curves.assert_not_called()

    def test_incomplete_calculator_output_is_never_returned(self):
        from fastapi import HTTPException

        request = self.request(report_date=REPORT, portfolio_csv=make_csv(DEAL), valuation="reference")
        for payload in ({**self.payload, "row_errors": 1}, {**self.payload, "errors": None},
                        {**self.payload, "cashflows_generated": 1},
                        {**self.payload, "cashflows": [self.flows[0], {**self.flows[1], "payment_type": "unknown"}]}):
            with patch("economic_capital.case1.valuation_api.request_cashflows", return_value=payload), \
                 self.assertRaises(HTTPException) as failure:
                self.endpoint(request)
            self.assertEqual(failure.exception.status_code, 502)
        with patch("economic_capital.case1.valuation_api.request_cashflows", side_effect=URLError("offline")), \
             self.assertRaises(HTTPException) as failure:
            self.endpoint(request)
        self.assertEqual(failure.exception.status_code, 503)
