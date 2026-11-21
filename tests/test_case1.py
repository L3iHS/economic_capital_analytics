import csv
from datetime import date
from decimal import Decimal
from email import policy
from email.parser import BytesParser
import io
import json
import unittest
from unittest.mock import patch

from economic_capital.case1.client import request_cashflows, schedules_from_response
from economic_capital.case1.synthetic import write_portfolio
from economic_capital.valuation import DiscountCurve, present_value


class Case1Tests(unittest.TestCase):
    def test_seeded_portfolio_matches_csv_contract(self):
        def generate():
            output = io.StringIO()
            write_portfolio(output, count=4, seed=42, report_date=date(2024, 2, 29))
            return output.getvalue()

        portfolio = generate()
        self.assertEqual(portfolio, generate())
        deals = list(csv.DictReader(io.StringIO(portfolio), delimiter=";"))
        self.assertEqual([row["deal_id"] for row in deals], ["1", "2", "3", "4"])
        self.assertEqual([row["discriminator"] for row in deals], ["ANN", "RGM", "SIMPLE", "SIMPLE"])
        self.assertTrue(all(row["report_dttm"] == "29.02.2024" for row in deals))
        self.assertTrue(all(row["currency_id"] == "RUB" and row["rate_type_cd"] == "FIXED" for row in deals))
        self.assertLess(Decimal(deals[-1]["current_principal_amt"]), 0)
        self.assertEqual(deals[-1]["regular_payment_rule_period_cd"], "")

    @patch("economic_capital.case1.client.urlopen")
    def test_upload_uses_calculate_multipart_contract(self, urlopen):
        portfolio = "deal_id;currency_id\n1;RUB\n"
        payload = {"status": "success"}
        urlopen.return_value = io.BytesIO(json.dumps(payload).encode())

        self.assertEqual(request_cashflows(portfolio, "http://localhost:8082/"), payload)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://localhost:8082/calculate")
        self.assertEqual(request.get_method(), "POST")
        header = request.get_header("Content-type")
        mime = BytesParser(policy=policy.default).parsebytes(
            f"Content-Type: {header}\r\n\r\n".encode() + request.data
        )
        file, = mime.iter_parts()
        self.assertEqual(file.get_param("name", header="content-disposition"), "file")
        self.assertEqual(file.get_payload(decode=True), portfolio.encode())

    def test_valuation_keeps_signed_cash_and_ignores_repricing_balances(self):
        csv_text, payload = self.deposit_response()
        (report, schedule), = schedules_from_response(csv_text, payload)
        curve = DiscountCurve.flat("flat", "Flat 0%", "0")

        value = present_value(schedule, report, curve)
        self.assertEqual(report, date(2026, 8, 31))
        self.assertEqual(len(schedule.rows), 4)
        self.assertEqual(value.principal, Decimal("-1000"))
        self.assertEqual(value.interest, Decimal("-14"))
        self.assertEqual(value.total, Decimal("-1014"))

    def test_http_success_does_not_allow_an_incomplete_portfolio(self):
        csv_text, payload = self.deposit_response()
        payload["row_errors"] = 1
        payload["first_row_error"] = "line 3: invalid field count"
        with self.assertRaisesRegex(ValueError, "line 3: invalid field count"):
            schedules_from_response(csv_text, payload)

        csv_text, payload = self.deposit_response()
        payload["cashflows"][0]["principal_amt"] = -700
        with self.assertRaisesRegex(ValueError, "incomplete principal"):
            schedules_from_response(csv_text, payload)

    @staticmethod
    def deposit_response():
        csv_text = (
            "deal_id;discriminator;currency_id;report_dttm;maturity_dttm;current_principal_amt\n"
            "1;SIMPLE;RUB;31.08.2026;31.10.2026;-1000\n"
        )
        events = (
            ("close_payment", "2026-10-31", -800, 0, 0, 0),
            ("interest_payment", "2026-09-30", 0, -12, 0, -1000),
            ("prepayment", "2026-09-30", -200, 0, 0, -800),
            ("sub_interest_payment", "2026-09-30", 0, 0, -2, -800),
            ("repricing", "2026-08-31", 0, 0, 0, -1000),
        )
        flows = [
            {
                "deal_id": 1, "discriminator": "SIMPLE", "currency_cd": "RUB",
                "report_dttm": "2026-08-31T00:00:00Z", "payment_dttm": f"{day}T00:00:00Z",
                "payment_type": kind, "principal_amt": principal, "interest_amt": interest,
                "sub_interest_amt": subsidy, "remaining_balance": balance,
            }
            for kind, day, principal, interest, subsidy, balance in events
        ]
        return csv_text, {"status": "success", "deals_loaded": 1, "cashflows_generated": len(flows),
                          "errors": 0, "row_errors": 0, "cashflows": flows}
