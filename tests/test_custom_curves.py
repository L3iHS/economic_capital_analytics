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
