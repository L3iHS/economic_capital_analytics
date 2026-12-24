"""Portfolio assistant answers must agree with the archived calculation and dashboard."""
from datetime import date, timedelta
from decimal import Decimal
from importlib.util import find_spec
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from economic_capital.case1.comparison import Snapshot
from economic_capital.case1.dnpv_demo import PORTFOLIO
from economic_capital.case1.runs import RunStore
from economic_capital.cashflows.models import Payment, ScheduleResult
from economic_capital.valuation.market_curves import _parse_snapshot
from tests.test_market_curves import history

DASHBOARD = find_spec("fastapi")
if DASHBOARD:
    from economic_capital.assistant_contract import Screen
    from economic_capital.assistant_tools import MissingEvidence, portfolio_tool


@unittest.skipUnless(DASHBOARD, "dashboard dependencies missing")
class DemoTests(unittest.TestCase):
    def setUp(self):
        self.ctx = Screen(view="factors", portfolio_id=PORTFOLIO, series_id=PORTFOLIO,
                          before="2024-01-01", after="2024-02-01", scenario="up", method="direct")

    def test_leader_by_sign_is_not_leader_by_magnitude(self):
        top = portfolio_tool(None, self.ctx, "deals")[0]
        self.assertEqual(top.deal_id, "1052")
        self.assertIn("ID 1052", top.text)
        self.assertIn("+179 712,88 RUB", top.text)
        low = portfolio_tool(None, self.ctx, "deals", direction="negative")[0]
        self.assertEqual(low.deal_id, "1023")
        self.assertIn("ID 1023", low.text)
        self.assertIn("-173 172,53 RUB", low.text)
        self.assertIn("scenario=up", low.href)
        own = portfolio_tool(None, self.ctx, "deal_factors", deal_id=low.deal_id)[0]
        self.assertEqual(own.deal_id, "1023")
        self.assertIn("Новые сделки", own.text)
        self.assertIn("-173 172,52 RUB", own.text)
        self.assertIn("округлен", own.text)
        self.assertNotIn("-497 913,22", own.text)
        group = portfolio_tool(None, self.ctx, "factors", direction="negative")[0]
        self.assertIn("Новые сделки", group.text)
        self.assertIn("-497 913,22 RUB", group.text)
        high = portfolio_tool(None, self.ctx, "factors", direction="positive")[0]
        self.assertIn("Течение времени", high.text)
        self.assertIn("+364 396,52", high.text)

    def test_deal_outside_display_limit_and_interactions(self):
        from economic_capital.case1.dnpv_analysis import demo_direct
        self.assertNotIn("1", {d["deal_id"] for d in demo_direct(0, 1, "up", details=True)["deals"]})
        own = portfolio_tool(None, self.ctx, "deal_factors", deal_id="1")[0]
        self.assertIn("Течение времени", own.text)
        self.assertIn("+1 820,25 RUB", own.text)
        self.assertIn("3 485,07 RUB", own.text)
        interactions = portfolio_tool(None, self.ctx, "interactions")[0].text
        self.assertIn("Течение времени × Кривые дисконтирования", interactions)
        self.assertIn("+14 492,72 RUB", interactions)
        for kwargs in ({}, {"deal_id": "99999999"}, {"deal_id": str(2**63)}, {"deal_id": "0"}):
            with self.assertRaises(MissingEvidence):
                portfolio_tool(None, self.ctx, "deal_factors", **kwargs)

    @unittest.skipUnless(find_spec("catboost"), "optional model dependencies missing")
    def test_model_keeps_prediction_and_observation_separate(self):
        ctx = self.ctx.model_copy(update={"method": "model"})
        # A ranking does not need CatBoost interaction tensors.
        with patch("economic_capital.case1.dnpv_model._interactions", side_effect=AssertionError):
            text = portfolio_tool(None, ctx, "factors")[0].text
            deal = portfolio_tool(None, ctx, "deal_factors", deal_id="1")[0]
            ranked = portfolio_tool(None, ctx, "deals", direction="negative", limit=5)[0]
            year = ctx.model_copy(update={"after": date(2024, 12, 1)})
            top = portfolio_tool(None, year, "deals", direction="negative", limit=5)[0]
            self.assertEqual(top.deal_id, "10011")
            ids = [top.text.index(f"ID {key}") for key in ("10011", "11031", "9003", "11035", "5043")]
            self.assertEqual(ids, sorted(ids))
        self.assertIn("TreeSHAP", text)
        self.assertIn("-238 840,51 RUB", text)
        self.assertIn("прогнозом", text)
        self.assertIn("TreeSHAP", deal.text)
        self.assertEqual(deal.deal_id, "1")
        self.assertEqual(ranked.deal_id, "1023")
        self.assertEqual(ranked.text.count("ID "), 5)
        pairs = portfolio_tool(None, ctx, "interactions", direction="negative", limit=5)[0]
        self.assertEqual(pairs.text.count(" × "), 5)


def market(day):
    raw = history()
    raw.update(date_from=str(day), date_to=str(day))
    for snapshot in raw["snapshots"]:
        snapshot["curve_date"] = str(day)
        for curve in snapshot["curves"]:
            for tenor in ("0.008219", "0.019178"):
                curve["points"].append({**curve["points"][-1], "tenor": tenor})
    return _parse_snapshot(raw, day)


def snapshot(day, market_data, shifts):
    schedules, npv = {}, {}
    for key, shift in shifts.items():
        rows = tuple(Payment(day + timedelta(days=n), Decimal(n), Decimal("0.25"), Decimal(0))
                     for n in (1, 3, 5))
        schedules[key] = ScheduleResult(key, Decimal(9), rows)
        npv[key] = {curve.id: str(Decimal(9) + (shift if curve.id != "moex-base" else 0))
                    for curve in market_data.curves}
    return Snapshot(day, "", {"cashflows_generated": 3 * len(shifts)}, schedules, npv)


@unittest.skipUnless(DASHBOARD, "dashboard dependencies missing")
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.store = RunStore(Path(self.enterContext(TemporaryDirectory())))
        before, after = date(2022, 8, 31), date(2022, 9, 30)
        run_id = self.store.start({"input": "uploaded", "portfolio_id": "P", "valuation": "team2",
                                   "before_date": str(before), "after_date": str(after)})
        old, new = market(before), market(after)
        first = snapshot(before, old, {"25": Decimal("-0.01")})
        second = snapshot(after, new, {str(n): -n for n in range(1, 21)})
        with patch("economic_capital.case1.runs.load_market_snapshot", side_effect=[new, old]):
            self.store.calculate(run_id, valuation="team2", portfolio_id="P", before_date=before,
                                 after_date=after, count=21, seed=0, discount_rate=Decimal(0),
                                 calculator_url="", batch_size=21, saved_batches=[(0, first, second)])
        run = self.store.get(run_id)
        self.assertEqual(run["status"], "completed", run.get("error"))
        self.ctx = Screen(view="overview", run_id=run_id, portfolio_id="P", before=before, after=after,
                          series_id=run["summary"]["history_series"], scenario="moex-parallel-up")
        self.enterContext(patch("economic_capital.case1.runs.load_market_snapshot", side_effect=AssertionError))
        self.enterContext(patch("economic_capital.case1.comparison.request_cashflows", side_effect=AssertionError))

    def dashboard(self):
        from fastapi.testclient import TestClient
        from economic_capital.dashboard_api import create_app

        with patch.dict(os.environ, {"CASE1_RUNS_DIR": str(self.store.directory), "ECON_CAP_ASSISTANT_BASE_URL": ""}):
            return self.enterContext(TestClient(create_app()))

    @unittest.skipUnless(find_spec("httpx") and find_spec("dotenv"), "dashboard test client missing")
    def test_dashboard_and_assistant_rank_the_entire_archive(self):
        client = self.dashboard()
        path = f"/api/case1/runs/{self.ctx.run_id}"
        # This archive predates the count parameter. The number of processed deals is saved.
        page = client.get(path + "/deals").json()
        self.assertEqual(page["total"], 21)
        self.assertEqual(page["items"][0]["deal_id"], "1")
        params = {"scenario": self.ctx.scenario}
        leaders = client.get(path + "/leading-deals", params=params).json()["items"]
        self.assertEqual([row["deal_id"] for row in leaders], ["20", "19", "18", "17", "16"])
        self.assertEqual(portfolio_tool(self.store, self.ctx, "deals")[0].deal_id, leaders[0]["deal_id"])
        self.assertEqual(client.get(path + "/leading-deals", params={"scenario": "unknown"}).status_code, 422)
        with self.store.connect() as db:
            db.execute("DELETE FROM deals WHERE deal_id=1")
        self.assertEqual(client.get(path + "/leading-deals", params=params).status_code, 409)

    @unittest.skipUnless(find_spec("httpx") and find_spec("dotenv"), "dashboard test client missing")
    def test_dashboard_deal_factors_stay_in_the_selected_run_and_scenario(self):
        client = self.dashboard()
        path = f"/api/case1/runs/{self.ctx.run_id}/deals"
        params = {"scenario": self.ctx.scenario}
        for deal, expected, factor in ((20, "-20.00", "entries"), (25, "0.01", "exits")):
            response = client.get(f"{path}/{deal}/factors", params=params)
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(result["delta"], expected)
            self.assertEqual(result["contributions"][factor], expected)
            self.assertEqual(sum(map(Decimal, result["contributions"].values())) + Decimal(result["rounding"]),
                             Decimal(expected))
        self.assertEqual(client.get(path + "/24/factors", params=params).status_code, 404)
        self.assertEqual(client.get(path + "/20/factors", params={"scenario": "moex-base"}).status_code, 422)
        with self.store.connect() as db:
            db.execute("""UPDATE deals SET summary=json_set(summary, '$.dnpv."moex-parallel-up".delta', '12.00')
                          WHERE deal_id=20""")
        self.assertEqual(client.get(path + "/20/factors", params=params).status_code, 409)

    def test_all_deals_including_an_exit_below_the_top_fifteen(self):
        factors = self.ctx.model_copy(update={"view": "factors", "method": "direct"})
        for ctx in (self.ctx, factors, factors.model_copy(update={"run_id": None})):
            result = portfolio_tool(self.store, ctx, "deals", direction="positive")[0]
            self.assertEqual(result.deal_id, "25")
            self.assertIn("ID 25", result.text)
            self.assertIn("+0,01 RUB", result.text)
            text = portfolio_tool(self.store, ctx, "deal_factors", deal_id="25")[0].text
            self.assertIn("Выбывшие сделки", text)
            self.assertIn("+0,01", text)
            low = portfolio_tool(self.store, ctx, "deals", direction="negative", limit=2)[0]
            self.assertIn("ID 20 -20,00 RUB\nID 19 -19,00 RUB", low.text)
        selection = portfolio_tool(self.store, self.ctx, "change", deal_id="20")[0]
        self.assertIn("deal=20", selection.href)
        self.assertEqual(selection.deal_id, "20")
        self.assertIn("-20,00 RUB", selection.text)
        self.assertIn("-11,00 RUB", portfolio_tool(self.store, self.ctx, "change", deal_id="20", metric="pv")[0].text)
        self.assertIn("Изменение -209,99 RUB", portfolio_tool(self.store, self.ctx, "change")[0].text)

    def test_term_payment_is_an_interval_and_curve_is_a_point(self):
        ctx = self.ctx.model_copy(update={"view": "deals", "payment_period": "before", "payment_currency": "RUB"})
        with self.store.connect() as db:
            db.execute("DELETE FROM payment_overviews")
        for kwargs in ({}, {"deal_id": "25"}):
            result = portfolio_tool(self.store, ctx, "payments", term="3d", **kwargs)[0]
            self.assertIn("после 2022-09-01 по 2022-09-03", result.text)
            self.assertIn("3,25 RUB", result.text)
        curve = portfolio_tool(self.store, ctx, "curve", term="3d")[0].text
        self.assertIn("2022-08-31", curve)
        self.assertIn("10,0000 %", curve)
        self.assertIn("14,0000 %", curve)
        self.assertNotIn("6,0000 %", curve)
        self.assertIn("105,00 RUB", portfolio_tool(self.store, self.ctx, "payments", term="7d")[0].text)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM payment_overviews").fetchone()[0], 0)
        with self.assertRaises(MissingEvidence):
            portfolio_tool(self.store, self.ctx, "payments", deal_id="25")
        with self.assertRaises(MissingEvidence):
            portfolio_tool(self.store, ctx.model_copy(update={"payment_currency": "EUR"}), "payments")

    def test_inconsistent_context_rejected(self):
        for change in ({"portfolio_id": "unknown"}, {"before": date(2022, 8, 1)}, {"scenario": "absent"},
                       {"series_id": "other"}, {"run_id": "f" * 32}):
            with self.assertRaises(MissingEvidence):
                portfolio_tool(self.store, self.ctx.model_copy(update=change), "change")
        with self.assertRaises(MissingEvidence):
            portfolio_tool(self.store, self.ctx.model_copy(update={"scenario": "moex-base"}), "change", metric="dnpv")
        stale = self.ctx.model_copy(update={"view": "factors", "method": "direct", "after": date(2022, 10, 31)})
        with patch("economic_capital.assistant_tools.selected_period", side_effect=AssertionError):
            with self.assertRaisesRegex(MissingEvidence, "датам"):
                portfolio_tool(self.store, stale, "deals")

    def test_partial_archive_must_not_look_like_a_complete_ranking(self):
        with self.store.connect() as db:
            db.execute("UPDATE deals SET summary='{}' WHERE deal_id=20")
        with self.assertRaises(MissingEvidence):
            portfolio_tool(self.store, self.ctx, "deals", direction="negative")
        with self.store.connect() as db:
            db.execute("DELETE FROM deals WHERE deal_id=20")
        with self.assertRaises(MissingEvidence):
            portfolio_tool(self.store, self.ctx, "deals", direction="negative")
