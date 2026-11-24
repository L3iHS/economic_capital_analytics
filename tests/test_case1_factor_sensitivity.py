"""Exercise the valuation counterfactuals, source consistency and cent attribution."""
import csv
from datetime import date
from decimal import Decimal
import io
import unittest
from unittest.mock import patch

from economic_capital.case1.factor_sensitivity import analyse


REPORT = date(2022, 9, 15)
PORTFOLIO = (
    "deal_id;currency_id;discriminator;report_dttm;deal_dttm;maturity_dttm;current_principal_amt;"
    "rate_type_cd;interest_rate;start_principal_amt;accrued_interest;behavior_model_cd\n"
    "1;RUB;SIMPLE;15.09.2022;15.09.2022;15.09.2023;-1000;FIXED;0.10;-1000;0;\n"
    "2;RUB;RGM;15.09.2022;15.08.2022;15.09.2023;100;FIXED;0.30;200;0;\n"
)
SOURCE = {"mode": "team2", "curve_date": REPORT.isoformat(), "quote_time": "19:00:00",
          "scenario_version": "fixture-v1", "discounting_method": "exact"}


def response(value: str, *, source: dict = SOURCE, ids=("1", "2")) -> dict:
    return {
        "report_date": REPORT.isoformat(), "currency": "RUB", "deal_count": len(ids), "curve_source": source,
        "baseline_scenario": "base", "scenario_labels": {"base": "База", "stress": "Стресс"},
        "deals": [{"deal_id": deal_id} for deal_id in ids],
        "portfolio": {"scenarios": {
            "base": {"npv": "100.00", "dnpv": "0.00"},
            "stress": {"npv": str(Decimal(100) + Decimal(value)), "dnpv": value},
        }},
    }


class Case1FactorSensitivityTests(unittest.TestCase):
    def test_counterfactuals_pin_market_and_shapley_adds_to_kopecks(self):
        with patch("economic_capital.case1.factor_sensitivity._request_valuation",
                   side_effect=[response(value) for value in ("1.00", "2.00", "1.20", "2.21")]) as get_value:
            result = analyse(PORTFOLIO, REPORT, api_url="http://example.test")
        payloads = [call.args[1] for call in get_value.call_args_list]
        self.assertEqual([item.get("scenario_version") for item in payloads], [None] + ["fixture-v1"] * 3)
        self.assertTrue(all(item["report_date"] == REPORT.isoformat() for item in payloads))
        self.assertEqual(payloads[0]["portfolio_csv"], PORTFOLIO)
        changes = [list(csv.DictReader(io.StringIO(item["portfolio_csv"]), delimiter=";")) for item in payloads[1:]]
        self.assertEqual([row[0]["current_principal_amt"] for row in changes], ["-1100.00", "-1000", "-1100.00"])
        self.assertEqual([row[0]["interest_rate"] for row in changes], ["0.10", "0.1100", "0.1100"])
        self.assertEqual([row[0]["start_principal_amt"] for row in changes], ["-1100.00", "-1000", "-1100.00"])
        self.assertTrue(all(row[1]["start_principal_amt"] == "200" for row in changes))
        stress = result["scenarios"]["stress"]
        self.assertEqual(stress["effects"], {"balance": "1.00", "rate": "0.20", "interaction": "0.01", "joint": "1.21"})
        self.assertEqual(stress["shapley_exact"], {"balance": "1.005", "rate": "0.205"})
        self.assertEqual(stress["shapley_rounded"], {"balance": "1.01", "rate": "0.20"})

    def test_changed_snapshot_and_missing_deal_abort_the_analysis(self):
        for changed, message in (
            (response("2.00", source={**SOURCE, "quote_time": "19:15:00"}), "снимок кривых"),
            (response("2.00", ids=("1", "3")), "состав портфеля"),
        ):
            with self.subTest(message=message), \
                 patch("economic_capital.case1.factor_sensitivity._request_valuation",
                       side_effect=[response("1.00"), changed]) as get_value, \
                 self.assertRaisesRegex(ValueError, message):
                analyse(PORTFOLIO, REPORT, api_url="http://example.test")
            self.assertEqual(get_value.call_count, 2)

    def test_ambiguous_features_are_rejected_before_any_request(self):
        portfolio = PORTFOLIO.replace(";200;0;\n", ";200;0;PREPAYMENT_AUTO\n")
        with patch("economic_capital.case1.factor_sensitivity._request_valuation") as get_value, \
             self.assertRaisesRegex(ValueError, "behavior_model_cd"):
            analyse(portfolio, REPORT, api_url="http://example.test")
        get_value.assert_not_called()
