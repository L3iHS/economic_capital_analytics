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

    def test_provider_boundaries_are_inclusive_and_never_lose_tail_or_mix_currencies(self):
        from economic_capital.case1.payment_overview import PaymentOverview
        from economic_capital.valuation.market_curves import market_buckets
        report = date(2024, 1, 31)
        grid = market_buckets(map(Decimal, ("0.002740", "0.008219", "0.019178", "0.083333", "0.25")), report)
        overview = PaymentOverview(report, grid)
        for day in (1, 2, 3, 7, 8, 29):
            overview.add("RUB", date(2024, 2, day), Decimal("0.09"), Decimal("0.01"))
        overview.add("RUB", date(2024, 5, 1), Decimal("-0.01"), Decimal(0))
        overview.add("USD", date(2024, 4, 30), Decimal("1.11"), Decimal(0))
        rub, usd = overview.to_dict("RUB")["currencies"]
        self.assertEqual([row["payment_count"] for row in rub["terms"]], [1, 2, 1, 2, 0, 1])
        self.assertEqual([row["cashflow"] for row in rub["terms"]], ["0.10", "0.20", "0.10", "0.20", "0", "-0.01"])
        self.assertIsNone(rub["terms"][-1]["end"])
        self.assertEqual(usd["terms"][-1]["end"], "2024-04-30")
        self.assertEqual(usd["terms"][-1]["cashflow"], "1.11")

    def test_old_monthly_cache_uses_archived_grid_per_date_without_requesting_new_curves(self):
        dates = {"before": "2022-08-31", "after": "2022-09-30"}
        sources = {
            period: {"curve_date": day, "curves": [{"scenario": "Baseline", "points": [
                {"tenor": "0.083333"}, {"tenor": "0.008219" if period == "before" else "0.019178"},
            ]}]} for period, day in dates.items()
        }
        payments = {
            period: {"currency": "RUB", "payments": [{"date": day, "principal": "10", "interest": "0.13"}]}
            for period, day in (("before", "2022-09-04"), ("after", "2022-10-04"))
        }
        old = {period: {"currencies": [{"currency": "RUB"}]} for period in dates}
        with TemporaryDirectory() as directory, patch("economic_capital.case1.runs.load_market_snapshot") as provider:
            store = RunStore(Path(directory))
            run_id = store.start({f"{period}_date": day for period, day in dates.items()})
            folder = Path(directory) / run_id
            folder.mkdir()
            (folder / "curves.json").write_text(json.dumps(sources), encoding="utf-8")
            with store.connect() as db:
                db.execute("UPDATE runs SET status='completed', summary=? WHERE id=?",
                           (json.dumps({"currency": "RUB", "market": {"valuation_source": "team1"}}), run_id))
                db.execute("INSERT INTO deals VALUES(?,?,?,?)", (run_id, 1, "{}", json.dumps(payments)))
                db.execute("INSERT INTO payment_overviews VALUES (?,?)", (run_id, json.dumps(old)))
            run = store.get(run_id)
            before = store.payment_overview(run, "before")["currencies"][0]["terms"]
            after = store.payment_overview(run, "after")["currencies"][0]["terms"]
            self.assertEqual((before[0]["label"], before[1]["cashflow"]), ("3d", "10.13"))
            self.assertEqual((after[0]["label"], after[0]["cashflow"]), ("7d", "10.13"))
            provider.assert_not_called()
