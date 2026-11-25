"""Check that history comparisons reuse the exact published schedules and curves."""
import csv
from datetime import date, datetime
from decimal import Decimal
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from economic_capital.case1.dnpv_analysis import saved_direct
from economic_capital.case1.runs import RunStore
from economic_capital.valuation import DiscountCurve
from tests.test_case1_valuation import DEAL, make_csv


MAY = date(2022, 5, 31)
JUNE = date(2022, 6, 30)
JULY = date(2022, 7, 31)


def portfolio(day, principal):
    return make_csv({**DEAL, "report_dttm": day.strftime("%d.%m.%Y"), "deal_dttm": "30.04.2022",
                     "current_principal_amt": str(principal)})


def calculate_cashflows(contents, _url):
    rows = list(csv.DictReader(io.StringIO(contents), delimiter=";"))
    flows = [
        {"deal_id": int(row["deal_id"]), "currency_cd": "RUB", "discriminator": "SIMPLE",
         "report_dttm": datetime.strptime(row["report_dttm"], "%d.%m.%Y").date().isoformat(),
         "payment_dttm": "2023-09-15", "payment_type": "close_payment", "principal_amt": row["current_principal_amt"],
         "interest_amt": 0, "sub_interest_amt": 0, "remaining_balance": 0}
        for row in rows
    ]
    return {"status": "success", "deals_loaded": len(rows), "cashflows_generated": len(flows),
            "errors": 0, "row_errors": 0, "cashflows": flows}


class PortfolioHistoryTests(unittest.TestCase):
    @patch("economic_capital.case1.comparison.request_cashflows", side_effect=calculate_cashflows)
    def test_history_uses_latest_upload_per_date_and_replays_versions(self, calculator):
        curves = (DiscountCurve.flat("base", "Base", Decimal("0.10")),
                  DiscountCurve.flat("stress", "Stress", Decimal("0.20")))
        source = {"mode": "reference", "reference_date": "2022-08-31", "file": "reference.json",
                  "scenarios": {curve.id: curve.name for curve in curves}}

        with TemporaryDirectory() as directory:
            path = Path(directory)
            store = RunStore(path)

            def upload(before, after, amounts):
                run_id = store.start({"input": "uploaded", "valuation": "reference", "portfolio_id": "demo"})
                store.calculate(run_id, valuation="reference", portfolio_id="demo", curve_source=source,
                                before_date=before, after_date=after, count=1, seed=42, discount_rate=Decimal("0.10"),
                                calculator_url="http://calculator", batch_size=1,
                                portfolios=(portfolio(before, amounts[0]), portfolio(after, amounts[1])),
                                curves={curve.id: (curve, curve) for curve in curves})
                self.assertEqual(store.get(run_id)["status"], "completed")
                return run_id

            first = upload(MAY, JUNE, (100, 120))
            second = upload(JUNE, JULY, (150, 200))
            store.start({"input": "uploaded", "valuation": "reference", "portfolio_id": "demo",
                         "before_date": "2022-06-15", "after_date": JUNE.isoformat()})
            store = RunStore(path)
            self.assertEqual(store.portfolio_ids(), ["demo"])
            series, = store.portfolio_history("demo")
            self.assertEqual(series["missing_dates"], ["2022-06-15"])
            may, june, july = series["points"]
            self.assertEqual([point["report_date"] for point in (may, june, july)],
                             [day.isoformat() for day in (MAY, JUNE, JULY)])
            self.assertEqual((june["run"], june["period"]), (second, "before"))

            refs = {"before": {"run": first, "period": "before"}, "after": {"run": second, "period": "after"}}
            count = store.snapshot_deal_count(first, "before", second, "after")
            self.assertEqual(count, 1)
            run_id = store.start({"input": "uploaded", "portfolio_id": "demo", "snapshots": refs})
            self.assertEqual(store.find_comparison(refs), run_id)
            store.calculate(run_id, valuation="reference",
                            saved_sources=(store.get(first), "before", store.get(second), "after"),
                            before_date=MAY, after_date=JULY, count=count, seed=42, discount_rate=Decimal("0.10"),
                            calculator_url="http://calculator", batch_size=1)
            self.assertEqual(calculator.call_count, 4)
            run = store.get(run_id)
            self.assertEqual(run["status"], "completed")
            self.assertEqual(run["summary"]["portfolio"]["pv_before"], may["base"])
            self.assertEqual(run["summary"]["portfolio"]["pv_after"], july["base"])
            self.assertEqual(run["summary"]["dnpv"]["stress"]["before"], may["stresses"]["stress"])
            self.assertEqual(run["summary"]["dnpv"]["stress"]["after"], july["stresses"]["stress"])
            self.assertEqual(store.deal_payments(run_id, 1, "after", 0, 1)["items"][0]["principal"], "200")
            self.assertEqual(store.portfolio_history("demo"), [series])
            result = saved_direct(store, series, 0, 2, "stress", details=True)
            self.assertEqual((result["dnpv_before"], result["dnpv_after"]),
                             (may["stresses"]["stress"], july["stresses"]["stress"]))
            self.assertEqual(result["deals"][0]["deal_id"], "1")
            self.assertEqual(calculator.call_count, 4)
