from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from economic_capital.case1.comparison import Snapshot
from economic_capital.case1.runs import RunStore
from economic_capital.cashflows.models import Payment, ScheduleResult


class PaymentOverviewTests(unittest.TestCase):
    def test_saved_overview_matches_legacy_schedules_and_remains_cached(self):
        before_date, after_date = date(2026, 8, 31), date(2026, 9, 30)
        parameters = {"before_date": before_date.isoformat(), "after_date": after_date.isoformat()}

        def schedule(deal_id, rows, currency="RUB"):
            return ScheduleResult(deal_id, Decimal(100), tuple(
                Payment(day, Decimal(principal), Decimal(interest), Decimal(0))
                for day, principal, interest in rows
            ), currency=currency)

        before = Snapshot(before_date, "", {}, {
            "1": schedule("1", [(after_date, "20", "0.03"), (date(2027, 9, 1), "80", "0.04")]),
        })
        after = Snapshot(after_date, "", {}, {
            "1": schedule("1", [(date(2027, 9, 1), "80", "0.04")]),
        })
        deposit = Snapshot(before_date, "", {}, {
            "2": schedule("2", [(after_date, "-30", "-0.06")]),
            "3": schedule("3", [(after_date, "50", "1")], currency="USD"),
        })

        def compare(*, save_batch, **_kwargs):
            save_batch(0, before, after, [{"deal_id": "1"}])
            save_batch(1, deposit, Snapshot(after_date, "", {}, {}), [{"deal_id": "2"}, {"deal_id": "3"}])
            return {"currency": "RUB"}

        with TemporaryDirectory() as directory, patch("economic_capital.case1.runs.compare_batches", side_effect=compare):
            store = RunStore(Path(directory))
            run_id = store.start(parameters)
            store.calculate(run_id, before_date=before_date, after_date=after_date)
            run = store.get(run_id)
            self.assertEqual(run["status"], "completed")
            initial = store.payment_overview(run, "before")
            rub, usd = initial["currencies"]
            self.assertEqual(len(rub["months"]), 12)
            self.assertEqual(rub["months"][0], {"month": "2026-09", "principal": "-10", "interest": "-0.03",
                                                 "cashflow": "-10.03", "payment_count": 2})
            self.assertEqual(rub["later"]["cashflow"], "80.04")
            self.assertEqual(usd["months"][0]["cashflow"], "51")
            rolled = store.payment_overview(run, "after")
            self.assertEqual(rolled["currencies"][0]["months"][-1]["cashflow"], "80.04")
            self.assertEqual(rolled["currencies"][0]["later"]["payment_count"], 0)

            with store.connect() as db:
                db.execute("DELETE FROM payment_overviews WHERE run_id = ?", (run_id,))
            self.assertEqual(store.payment_overview(run, "before"), initial)
            with store.connect() as db:
                saved = db.execute("SELECT overview FROM payment_overviews WHERE run_id = ?", (run_id,)).fetchone()
            self.assertEqual(json.loads(saved["overview"])["after"], rolled)

    def test_payment_page_keeps_duplicate_dates_and_respects_run_and_period(self):
        with TemporaryDirectory() as directory:
            store = RunStore(Path(directory))
            rows = [{"date": "2026-10-31", "principal": str(index)} for index in range(53)]
            schedules = {"before": {"currency": "RUB", "payments": rows}, "after": None}
            with store.connect() as db:
                db.execute("INSERT INTO deals VALUES (?, ?, ?, ?)",
                           ("test", 1, json.dumps({"deal_id": "1"}), json.dumps(schedules)))
            self.assertEqual(store.deal_summary("test", 1), {"deal_id": "1"})
            first = store.deal_payments("test", 1, "before", 0, 50)
            second = store.deal_payments("test", 1, "before", 50, 50)
            self.assertEqual(first["total"], 53)
            self.assertEqual(len(first["items"]), 50)
            self.assertEqual(first["items"] + second["items"], rows)
            closed = store.deal_payments("test", 1, "after", 0, 50)
            self.assertTrue(closed["closed"])
            self.assertEqual(closed["items"], [])
            self.assertIsNone(store.deal_payments("another-run", 1, "before", 0, 50))
