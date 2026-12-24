"""Contract checks for the custom curve editor, isolated from published scenarios."""
from importlib.util import find_spec
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ENDPOINT = "/api/curves/custom"
SCENARIO = "11111111-2222-3333-4444-555555555555"
BUCKET = dict(lower_years="0", upper_years="1", absolute_rate_pct="9.875", shock_bps="12.5")
POINT = dict(**BUCKET, bucket_index=0, tenor_years="1", stressed_rate_pct="10", discount_factor="0.909090909090909091")
GRID = {"buckets": [BUCKET]}
SAVED = dict(**GRID, name="Кривая", version=1, scenario_id=SCENARIO, is_active=True, curve_date="2022-09-30")


@unittest.skipUnless(all(find_spec(p) for p in ("fastapi", "httpx", "dotenv")), "dashboard dependencies missing")
class CustomCurvesTests(unittest.TestCase):
    def setUp(self):
        import httpx
        from fastapi.testclient import TestClient
        from economic_capital.dashboard_api import create_app

        self.enterContext(patch.dict(os.environ, {
            "CASE1_RUNS_DIR": self.enterContext(TemporaryDirectory()), "ECON_CAP_ASSISTANT_BASE_URL": "",
            "ECON_CAP_CURVE_API_URL": "http://relay:8000", "ECON_CAP_CUSTOM_CURVE_API_URL": "http://team2/api/",
        }))
        self.api = self.enterContext(TestClient(create_app()))
        self.requests = []

        def upstream(request):
            self.requests.append(request)
            return httpx.Response(self.status, json=self.result)

        self.status = 200
        self.result = {"methodology_version": "custom_buckets_v1", "points": [POINT]}
        original = httpx.Client
        self.enterContext(patch("economic_capital.valuation.custom_curves.httpx.Client",
                                side_effect=lambda **kw: original(transport=httpx.MockTransport(upstream), **kw)))

    def test_preview_preserves_decimals_and_does_not_store_or_call_calculator(self):
        response = self.api.post(ENDPOINT + "/calculate", json=GRID)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), self.result)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual([str(r.url) for r in self.requests], ["http://team2/api/custom/scenarios/calculate"])
        self.assertEqual(self.api.app.state.store.recent(5, 0), [])

    def test_guardrails_before_network(self):
        for buckets in ([], [dict(BUCKET, lower_years="0.1")], [BUCKET, BUCKET],
                        [dict(BUCKET, upper_years="0.0000001")], [dict(BUCKET, shock_bps=10000)],
                        [dict(BUCKET, absolute_rate_pct=-99, shock_bps=-100)], [BUCKET] * 101):
            with self.subTest(buckets=len(buckets)):
                self.assertEqual(self.api.post(ENDPOINT + "/calculate", json={"buckets": buckets}).status_code, 422)
        self.assertEqual(self.api.post(ENDPOINT, json=dict(**GRID, name="   ")).status_code, 422)
        self.assertEqual(self.api.get(ENDPOINT + "/not-an-id").status_code, 422)
        self.assertEqual(self.requests, [])

    def test_import_only_active_and_save_as_new(self):
        self.result = [SAVED, dict(SAVED, is_active=False)]
        self.assertEqual([item["name"] for item in self.api.get(ENDPOINT).json()], ["Кривая"])
        self.result = SAVED
        self.assertEqual(self.api.get(ENDPOINT + "/" + SCENARIO).json(), SAVED)
        self.status = 201
        created = self.api.post(ENDPOINT, json=dict(**GRID, name=" Кривая ", curve_date=SAVED["curve_date"]))
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json(), SAVED)
        self.assertEqual([r.method for r in self.requests], ["GET", "GET", "POST"])
        self.assertEqual(self.requests[-1].url.path, "/api/custom/scenarios")
        self.assertEqual(self.api.put(ENDPOINT + "/" + SCENARIO, json=SAVED).status_code, 405)

    def test_rejects_mismatched_results_and_does_not_retry_writes(self):
        for key in ("discount_factor", "bucket_index", "upper_years", "stressed_rate_pct"):
            self.result["points"] = [dict(POINT, **{key: -1})]
            self.assertEqual(self.api.post(ENDPOINT + "/calculate", json=GRID).status_code, 502)
        self.requests.clear()
        self.status = 503
        self.result = {"detail": "internal trace"}
        result = self.api.post(ENDPOINT, json=dict(**GRID, name="Кривая"))
        self.assertEqual(result.status_code, 502)
        self.assertNotIn("internal trace", result.text)
        self.assertEqual(len(self.requests), 1)

    def test_revision_is_checked_before_starting_any_work(self):
        ref = {"scenario_id": SCENARIO, "version": 1}
        params = dict(count=1, before_date="2022-08-31", after_date="2022-09-30", custom_scenario=ref)
        self.assertEqual(self.api.post("/api/case1/runs", json=params).status_code, 422)
        self.assertFalse(self.requests)
        for saved in (dict(SAVED, version=2), dict(SAVED, is_active=False)):
            self.result = saved
            response = self.api.post("/api/case1/runs", json=dict(params, valuation="team2"))
            self.assertEqual(response.status_code, 409)
        self.assertEqual(self.api.app.state.store.recent(5, 0), [])
        self.result = SAVED
        with patch.object(self.api.app.state.executor, "submit") as submit:
            response = self.api.post("/api/case1/runs", json=dict(params, valuation="team2"))
            self.assertEqual(response.status_code, 202)
            revision = submit.call_args.kwargs["revision"]
            self.assertEqual(revision.key, "custom-" + SCENARIO + "-v1")
            self.assertEqual(float(revision.wire()["buckets"][0]["stressed_rate_pct"]), 10)
            self.assertEqual(len(self.requests), 3)

    def test_custom_boundaries_and_archived_rates(self):
        from datetime import date, timedelta
        from decimal import Decimal
        from economic_capital.case1.history import curve_record, restore_curve, series_key
        from economic_capital.valuation.custom_curves import Revision
        curve = Revision(**dict(SAVED, buckets=[BUCKET, dict(BUCKET, lower_years="1", upper_years="3",
                                                             absolute_rate_pct="-1", shock_bps=0)])).curve()
        restored = restore_curve(curve_record(curve))
        day = date(2022, 1, 1)
        self.assertEqual(restored.custom_rate(Decimal("0.999")), 10)
        self.assertEqual(restored.custom_rate(Decimal(1)), -1)
        self.assertEqual(restored.custom_rate(Decimal(3)), -1)
        self.assertAlmostEqual(float(restored.factor(day, day + timedelta(days=365))), 1 / 0.99)
        with self.assertRaisesRegex(ValueError, "интервал"):
            restored.factor(day, day + timedelta(days=1096))
        market = {"scenario_version": "v", "valuation_source": "team1"}
        keys = [series_key({"market": dict(market, custom_scenario=dict(SAVED, version=v))}, {}) for v in (1, 2)]
        self.assertNotEqual(*keys)
        self.assertNotIn(series_key({"market": market}, {}), keys)

    def test_calculator_must_return_the_requested_revision_and_difference(self):
        from economic_capital.case1.client import _deal_npv
        from economic_capital.valuation.custom_curves import Revision
        from economic_capital.valuation.market_curves import SCENARIOS
        revision = Revision(**SAVED)
        values = dict.fromkeys(SCENARIOS, 100)
        changes = dict.fromkeys(SCENARIOS.keys() - {"Baseline"}, 0)
        row = dict(npv=values, dnpv=changes)
        with self.assertRaises(ValueError):
            _deal_npv(1, row, revision)
        values[revision.key], changes[revision.key] = 90, -10
        self.assertEqual(_deal_npv(1, row, revision)[revision.key], "90")
        changes[revision.key] = 10
        with self.assertRaises(ValueError):
            _deal_npv(1, row, revision)
