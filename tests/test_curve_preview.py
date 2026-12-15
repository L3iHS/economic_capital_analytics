"""Read-only curve preview for both portfolio dates."""
from datetime import date
from importlib.util import find_spec
from io import BytesIO
import json
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.test_market_curves import history

DASHBOARD = all(find_spec(name) for name in ("fastapi", "httpx", "dotenv"))


def response(day, *, missing=False, version="irrbb_v1_test"):
    data = history()
    data["date_from"] = data["date_to"] = day
    if missing:
        data.update(snapshots=[], missing_dates=[day])
    for snapshot in data["snapshots"]:
        snapshot["curve_date"] = day
        for curve in snapshot["curves"]:
            if curve["scenario"] != "Baseline":
                curve["scenario_version"] = version
    return BytesIO(json.dumps(data).encode())


@unittest.skipUnless(DASHBOARD, "dashboard dependencies missing")
class CurvePreviewTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from economic_capital.dashboard_api import create_app
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "CASE1_RUNS_DIR": folder, "ECON_CAP_ASSISTANT_BASE_URL": "",
            "ECON_CAP_CURVE_API_URL": "http://team2/api", "ECON_CAP_CURVE_DASHBOARD_URL": "https://monitor.example/",
        }))
        self.client = self.enterContext(TestClient(create_app()))
        self.open = self.enterContext(patch("economic_capital.valuation.market_curves.urlopen"))
        self.path = "/api/curves/preview"
        self.params = {"before_date": "2022-08-31", "after_date": "2022-09-30"}

    def test_pins_version_for_two_dates_without_etl_or_saving_a_run(self):
        self.open.side_effect = [response("2022-09-30"), response("2022-08-31")]
        result = self.client.get(self.path, params=self.params)
        self.assertEqual(result.status_code, 200, result.text[:150])
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.assertEqual([row["date"] for row in result.json()["snapshots"]], list(self.params.values()))
        self.assertNotIn("etl_run_id", result.text)
        self.assertEqual([call.args[0] for call in self.open.call_args_list], [
            "http://team2/api/curves/processed?date=2022-09-30&load_missing=false",
            "http://team2/api/curves/processed?date=2022-08-31&load_missing=false&scenario_version=irrbb_v1_test",
        ])
        self.assertEqual(self.client.app.state.store.recent(5, 0), [])

    def test_invalid_dates_and_redirect_never_make_a_provider_request(self):
        for params in ({}, {"after_date": "2022-08-30", "before_date": "2022-08-31"},
                       {"before_date": date.max.isoformat()}):
            self.assertEqual(self.client.get(self.path, params=params).status_code, 422)
        link = self.client.get("/api/curves/dashboard?portfolio=private", follow_redirects=False)
        self.assertEqual(link.headers["location"], "https://monitor.example/")
        self.open.assert_not_called()

    def test_missing_and_inconsistent_data_do_not_return_a_partial_pair(self):
        self.open.side_effect = [response("2022-09-30", missing=True),
                                 response("2022-09-30"), response("2022-08-31", version="other")]
        missing = self.client.get(self.path, params={"after_date": "2022-09-30"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.client.get(self.path, params=self.params).status_code, 502)
