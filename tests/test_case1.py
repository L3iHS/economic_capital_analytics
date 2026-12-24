import csv
from datetime import date, datetime
from decimal import Decimal
from email import policy
from email.parser import BytesParser
import io
import json
import unittest
from unittest.mock import patch

from economic_capital.case1.client import request_cashflows, schedules_from_response
from economic_capital.valuation.market_curves import SCENARIOS
from economic_capital.case1.comparison import compare_batches, compare_portfolio
from economic_capital.case1.synthetic import PortfolioOptions, write_portfolio
from economic_capital.valuation import DiscountCurve, STANDARD_BUCKETS, present_value
from economic_capital.valuation.market_curves import SCENARIOS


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

    def test_configured_portfolio_has_preview_mix_and_compatible_terms(self):
        options = PortfolioOptions(shares=(20, 10, 40, 30), term_months=(4, 7),
                                   periods=(3,), principal=(200_000, 200_000), rate_bps=(725, 725))
        output = io.StringIO()
        args = dict(count=7, seed=42, report_date=date(2024, 2, 29), options=options)
        write_portfolio(output, **args)
        repeated = io.StringIO()
        write_portfolio(repeated, **args)
        self.assertEqual(output.getvalue(), repeated.getvalue())
        deals = list(csv.DictReader(io.StringIO(output.getvalue()), delimiter=";"))
        kinds = [row["discriminator"] if int(row["current_principal_amt"]) > 0 else "DEPOSIT"
                 for row in deals]
        self.assertEqual({kind: kinds.count(kind) for kind in options.composition(7)}, options.composition(7))
        self.assertEqual({row["interest_payment_rule_period_cd"] for row in deals}, {"3M"})
        self.assertEqual({row["maturity_dttm"] for row in deals}, {"29.08.2024"})
        self.assertEqual({row["interest_rate"] for row in deals}, {"0.0725"})
        self.assertEqual({abs(int(row["current_principal_amt"])) for row in deals}, {200_000})
        with self.assertRaisesRegex(ValueError, "платёжных периодов"):
            PortfolioOptions(term_months=(1, 2), periods=(3,))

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
        file, include_cashflow = mime.iter_parts()
        self.assertEqual(file.get_param("name", header="content-disposition"), "file")
        self.assertEqual(file.get_payload(decode=True), portfolio.encode())
        self.assertEqual(include_cashflow.get_param("name", header="content-disposition"), "include_cashflow")
        self.assertEqual(include_cashflow.get_payload(decode=True), b"true")

    @patch("economic_capital.case1.client.urlopen")
    def test_detailed_response_preserves_payments_and_rejects_skipped_deals(self, urlopen):
        portfolio, legacy = self.deposit_response()
        flows = [{**flow, "scenario": "Baseline"} for flow in legacy["cashflows"]]
        detailed = {"results": [{"deal_id": flows[0]["deal_id"], "cashflow": flows}]}

        def request(result):
            urlopen.return_value = io.BytesIO(json.dumps(result).encode())
            return request_cashflows(portfolio, "http://calculator")

        self.assertEqual(schedules_from_response(portfolio, request(detailed)),
                         schedules_from_response(portfolio, legacy))
        for invalid, message in (
            ({"results": []}, "batch counts"),
            ({**detailed, "deals_loaded": 0}, "batch counts"),
            ({"errors": [{"deal_id": 1, "error": "zero current principal"}]}, "zero current principal"),
            ({"results": detailed["results"] * 2}, "duplicate deal ID"),
            ({"results": [{"deal_id": flows[0]["deal_id"], "cashflow": [{**flows[0], "scenario": "Parallel_Up"}]}]},
             "scenario-dependent"),
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, message):
                request(invalid)

    @patch("economic_capital.case1.client.urlopen")
    def test_detailed_cashflow_requests_respect_calculator_limit(self, urlopen):
        portfolio = "deal_id;currency_id\n" + "".join(f"{i};RUB\n" for i in range(1, 102))
        requested = []
        report, version = date(2022, 8, 31), "test-v1"
        reported_version = version

        def reply(request, **_):
            content_type = request.get_header("Content-type")
            mime = BytesParser(policy=policy.default).parsebytes(
                f"Content-Type: {content_type}\r\n\r\n".encode() + request.data
            )
            file, _, version_field = mime.iter_parts()
            self.assertEqual(version_field.get_payload(decode=True), version.encode())
            rows = csv.DictReader(io.StringIO(file.get_payload(decode=True).decode()), delimiter=";")
            ids = [int(row["deal_id"]) for row in rows]
            requested.append(ids)
            details = {"curve_date": report.isoformat(),
                       "scenario_version": reported_version if len(ids) == 1 else version,
                       "results": [{
                           "deal_id": deal_id,
                           "cashflow": [{"deal_id": deal_id, "scenario": "Baseline"}],
                           "npv": {name: deal_id if name == "Baseline" else deal_id + 1 for name in SCENARIOS},
                           "dnpv": dict.fromkeys(SCENARIOS.keys() - {"Baseline"}, 1),
                       } for deal_id in ids]}
            return io.BytesIO(json.dumps(details).encode())

        urlopen.side_effect = reply
        result = request_cashflows(portfolio, "http://calculator", market=(report, version))
        self.assertEqual([len(batch) for batch in requested], [100, 1])
        self.assertEqual(result["deals_loaded"], 101)
        self.assertEqual([flow["deal_id"] for flow in result["cashflows"]], list(range(1, 102)))
        self.assertEqual(result["npv"]["101"]["moex-parallel-up"], "102")
        self.assertEqual(len(result["npv"]), 101)
        reported_version = "test-v2"
        with self.assertRaisesRegex(ValueError, "test-v1"):
            request_cashflows(portfolio, "http://calculator", market=(report, version))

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

    @patch("economic_capital.case1.comparison.request_cashflows")
    def test_comparison_rolls_balance_and_skips_payments_on_second_report_date(self, request_cashflows):
        before_date = date(2026, 8, 31)
        after_date = date(2026, 9, 30)
        portfolios = []

        def calculate(portfolio_csv, calculator_url):
            deal, = csv.DictReader(io.StringIO(portfolio_csv), delimiter=";")
            portfolios.append(deal)
            report = datetime.strptime(deal["report_dttm"], "%d.%m.%Y").date()
            maturity = datetime.strptime(deal["maturity_dttm"], "%d.%m.%Y").date()
            remaining = int(deal["current_principal_amt"])
            payments = [(maturity, remaining, 2000, 0)]
            if report == before_date:
                payments = [
                    (after_date, 10000, 1000, remaining - 10000),
                    (maturity, remaining - 10000, 2000, 0),
                ]
            flows = [
                {
                    "deal_id": int(deal["deal_id"]), "discriminator": deal["discriminator"],
                    "currency_cd": deal["currency_id"], "report_dttm": report.isoformat(),
                    "payment_dttm": day.isoformat(), "payment_type": "principal_payment",
                    "principal_amt": principal, "interest_amt": interest,
                    "sub_interest_amt": 0, "remaining_balance": balance,
                }
                for day, principal, interest, balance in payments
            ]
            return {"status": "success", "deals_loaded": 1, "cashflows_generated": len(flows),
                    "errors": 0, "row_errors": 0, "cashflows": flows}

        request_cashflows.side_effect = calculate
        _, _, report = compare_portfolio(
            before_date=before_date, after_date=after_date, count=1, seed=42,
            discount_rate=Decimal(0), calculator_url="http://calculator",
        )
        initial, rolled = portfolios
        self.assertEqual(rolled["deal_id"], initial["deal_id"])
        self.assertEqual(rolled["deal_dttm"], initial["deal_dttm"])
        self.assertEqual(rolled["maturity_dttm"], initial["maturity_dttm"])
        self.assertEqual(rolled["interest_rate"], initial["interest_rate"])
        self.assertEqual(int(initial["current_principal_amt"]) - int(rolled["current_principal_amt"]), 10000)
        self.assertEqual(rolled["interest_payment_rule_start_dttm"], "30.09.2026")
        self.assertEqual(rolled["regular_payment_rule_start_dttm"], "30.09.2026")
        self.assertEqual(rolled["accrued_interest"], "0.00")
        self.assertEqual(report["matched_deals"], 1)
        self.assertEqual(report["portfolio"]["delta_pv"], "-11000.00")
        self.assertEqual(report["portfolio"]["settled_cash"], "11000.00")
        self.assertEqual(report["portfolio"]["settled_payments_effect"], "-11000.00")
        self.assertEqual(report["portfolio"]["recalculation_effect"], "0.00")

    @patch("economic_capital.case1.comparison.request_cashflows")
    def test_batch_comparison_preserves_portfolio_and_deal_values(self, request_cashflows):
        sent = []

        def calculate(portfolio_csv, _url):
            deals = list(csv.DictReader(io.StringIO(portfolio_csv), delimiter=";"))
            sent.append([row["deal_id"] for row in deals])
            flows = [
                {
                    "deal_id": int(row["deal_id"]), "discriminator": row["discriminator"],
                    "currency_cd": row["currency_id"], "payment_type": "close_payment",
                    "report_dttm": datetime.strptime(row["report_dttm"], "%d.%m.%Y").date().isoformat(),
                    "payment_dttm": datetime.strptime(row["maturity_dttm"], "%d.%m.%Y").date().isoformat(),
                    "principal_amt": row["current_principal_amt"], "interest_amt": "0.017",
                    "sub_interest_amt": 0, "remaining_balance": 0,
                }
                for row in deals
            ]
            return {"status": "success", "deals_loaded": len(deals), "cashflows_generated": len(flows),
                    "errors": 0, "row_errors": 0, "cashflows": flows}

        request_cashflows.side_effect = calculate
        options = dict(before_date=date(2026, 8, 31), after_date=date(2026, 9, 30),
                       count=5, seed=42, discount_rate=Decimal("0.10"), calculator_url="http://calculator")
        initial, rolled, full = compare_portfolio(**options)
        sent.clear()
        saved = []
        summary = compare_batches(
            **options, batch_size=2,
            save_batch=lambda offset, _before, _after, deals: saved.append((offset, deals)),
        )

        self.assertEqual(sent, [["1", "2"], ["1", "2"], ["3", "4"], ["3", "4"], ["5"], ["5"]])
        self.assertEqual([offset for offset, _ in saved], [0, 2, 4])
        self.assertEqual([deal for _, deals in saved for deal in deals], full.pop("deals"))
        self.assertEqual(summary, full)
        sent.clear()
        curves = {
            key: (DiscountCurve.flat(key, label, Decimal("0.07") + Decimal(index) / 100),
                  DiscountCurve.flat(key, label, Decimal("0.10") + Decimal(index) / 100))
            for index, (key, label, _) in enumerate(SCENARIOS.values())
        }
        market = compare_batches(**options, curves=curves, batch_size=2, save_batch=lambda *_: None)
        self.assertEqual(len(sent), 6)
        self.assertEqual(market["scenarios"].keys(), curves.keys())
        for key, (old, new) in curves.items():
            item = market["scenarios"][key]
            for snapshot, curve, field in ((initial, old, "pv_before"), (rolled, new, "pv_after")):
                pv = sum(present_value(deal, snapshot.report_date, curve).total for deal in snapshot.schedules.values())
                self.assertEqual(Decimal(item[field]), round(pv, 2))
            effects = ("settled_payments_effect", "time_effect", "recalculation_effect", "curve_effect")
            self.assertEqual(sum(Decimal(item[field]) for field in effects), Decimal(item["delta_pv"]))
            self.assertNotEqual(Decimal(item["curve_effect"]), 0)

    @patch("economic_capital.case1.comparison.request_cashflows")
    def test_uploaded_dnpv_separates_new_and_exited_deals_and_joint_effect(self, request_cashflows):
        header = "deal_id;discriminator;currency_id;report_dttm;maturity_dttm;current_principal_amt\n"
        before_csv = header + "2;SIMPLE;RUB;31.08.2026;31.10.2026;50\n1;SIMPLE;RUB;31.08.2026;31.10.2026;100\n"
        after_csv = header + "3;SIMPLE;RUB;30.09.2026;31.10.2026;60\n1;SIMPLE;RUB;30.09.2026;31.10.2026;70\n"

        def calculate(portfolio_csv, _url):
            rows = list(csv.DictReader(io.StringIO(portfolio_csv), delimiter=";"))
            flows = []
            for row in rows:
                report = datetime.strptime(row["report_dttm"], "%d.%m.%Y").date().isoformat()
                principal = int(row["current_principal_amt"])
                payments = [("2026-10-31", principal)]
                if row["deal_id"] == "1" and report == "2026-08-31":
                    payments = [("2026-09-30", 20), ("2026-10-31", 80)]
                flows.extend({
                    "deal_id": int(row["deal_id"]), "discriminator": row["discriminator"],
                    "currency_cd": row["currency_id"], "report_dttm": report,
                    "payment_dttm": day, "payment_type": "principal_payment",
                    "principal_amt": amount, "interest_amt": 0, "sub_interest_amt": 0,
                    "remaining_balance": 0,
                } for day, amount in payments)
            return {"status": "success", "deals_loaded": len(rows), "cashflows_generated": len(flows),
                    "errors": 0, "row_errors": 0, "cashflows": flows}

        request_cashflows.side_effect = calculate
        bucket = STANDARD_BUCKETS[-1:]
        base = DiscountCurve("base", "Base", bucket, (Decimal(1),))
        old = DiscountCurve("stress", "Stress", bucket, (Decimal("0.9"),))
        new = DiscountCurve("stress", "Stress", bucket, (Decimal("0.8"),))
        deals = []
        summary = compare_batches(
            before_date=date(2026, 8, 31), after_date=date(2026, 9, 30), count=3,
            seed=42, discount_rate=Decimal("0.1"), calculator_url="http://calculator",
            batch_size=1, save_batch=lambda _offset, _before, _after, batch: deals.extend(batch),
            curves={"base": (base, base), "stress": (old, new)}, portfolios=(before_csv, after_csv),
        )
        self.assertEqual(summary["matched_deals"], 1)
        self.assertEqual(summary["exited_deals"], 1)
        self.assertEqual(summary["entered_deals"], 1)
        result = summary["dnpv"]["stress"]
        self.assertEqual((result["before"], result["after"], result["delta"]), ("-15.00", "-26.00", "-11.00"))
        self.assertEqual(result["factors"], {
            "settled_payments": "2.00", "time": "0.00", "cashflows": "1.00", "curves": "-8.00",
            "entries": "-12.00", "exits": "5.00",
        })
        joint = {tuple(item["factors"]): item["contribution"] for item in result["interactions"]}
        self.assertEqual(joint[("cashflows", "curves")], "1.00")
        self.assertEqual(joint[("time", "cashflows", "curves")], "0.00")
        self.assertEqual([item["dnpv"]["stress"]["delta"] for item in deals], ["-4.00", "5.00", "-12.00"])
        self.assertEqual(result["rounding_adjustment"], "0.00")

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
