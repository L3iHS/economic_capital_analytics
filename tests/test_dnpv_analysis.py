"""Regression checks for the dashboard's two dNPV attribution methods."""
from datetime import date
from decimal import Decimal
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from economic_capital.case1.dnpv_analysis import monthly_steps
from economic_capital.case1.runs import RunStore


@unittest.skipUnless(find_spec("fastapi"), "dashboard test dependencies missing")
class DnpvAnalysisTests(unittest.TestCase):
    def setUp(self):
        from economic_capital.case1.dnpv_analysis_api import create_dnpv_router
        directory = self.enterContext(TemporaryDirectory())
        store = RunStore(Path(directory))
        self.request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(store=store)))
        self.routes = {route.name: route.endpoint for route in create_dnpv_router().routes}

    def result(self, method="direct"):
        from economic_capital.case1.dnpv_demo import PORTFOLIO
        result = self.routes["analyse"](self.request, scenario="up", method=method, portfolio=PORTFOLIO, series_id=PORTFOLIO)
        self.assertEqual(result["method"], method)
        self.assertEqual(len(result["history"]), 11)
        value = result["selected"]
        delta = Decimal(value["dnpv_after"]) - Decimal(value["dnpv_before"])
        self.assertEqual(Decimal(value["delta"]), delta)
        self.assertEqual(sum(map(Decimal, value["contributions"].values())) +
                         Decimal(value["rounding"]) + Decimal(value["residual"]), delta)
        self.assertTrue(value["interactions"])
        self.assertTrue(value["deals"])
        self.assertTrue(value["segments"])
        return value

    def test_direct_runs_without_loading_catboost_and_reconciles_graph(self):
        from fastapi import HTTPException
        from economic_capital.case1.dnpv_demo import PORTFOLIO
        with patch.dict("sys.modules", {"catboost": None}):
            sources = self.routes["sources"](self.request, portfolio=PORTFOLIO)
            self.assertEqual(len(sources["series"][0]["dates"]), 12)
            value = self.result()
        self.assertEqual(Decimal(value["residual"]), 0)
        schedule = value["schedule_drivers"]
        self.assertEqual(sum(map(Decimal, schedule["contributions"].values())) + Decimal(schedule["other"]),
                         Decimal(value["contributions"]["cashflows"]))
        self.assertNotEqual(Decimal(schedule["contributions"]["balance"]), 0)
        self.assertNotEqual(Decimal(schedule["contributions"]["contract_rate"]), 0)
        with self.assertRaises(HTTPException) as invalid:
            self.routes["analyse"](
                self.request, scenario="up", portfolio=PORTFOLIO, series_id=PORTFOLIO,
                before=date(2024, 12, 1), after=date(2024, 11, 1),
            )
        self.assertEqual(invalid.exception.status_code, 422)

    @unittest.skipUnless(find_spec("catboost"), "optional dnpv-model dependencies missing")
    def test_model_uses_same_targets_and_reserves_later_months_for_quality(self):
        direct = self.result()
        model = self.result("model")
        self.assertEqual((model["dnpv_before"], model["dnpv_after"]),
                         (direct["dnpv_before"], direct["dnpv_after"]))
        self.assertEqual(Decimal(model["predicted_delta"]) + Decimal(model["residual"]), Decimal(model["delta"]))
        self.assertTrue(model["holdout"])
        quality = model["quality"]
        self.assertLess(quality["train_through"], quality["test_from"])
        self.assertEqual(quality["test_transitions"], 3)


class MonthlyStepsTests(unittest.TestCase):
    def test_latest_snapshot_of_each_month_and_gaps(self):
        dates = list(map(date.fromisoformat, ("2023-12-01", "2023-12-31", "2024-01-31", "2024-03-01")))
        self.assertEqual(monthly_steps(dates), (
            [(1, 2)], [{"before": "2024-01-31", "after": "2024-03-01"}],
        ))
