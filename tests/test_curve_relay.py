from importlib.util import find_spec
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec("fastapi") and find_spec("httpx"), "dashboard dependencies missing")
class CurveRelayTests(unittest.TestCase):
    path = "/curves/processed?date=2022-08-31&scenario_version=v1"

    def setUp(self):
        import httpx
        from fastapi.testclient import TestClient

        self.http = httpx
        self.enterContext(patch.dict(os.environ, CURVE_UPSTREAM="http://team2/api"))
        app = runpy.run_path(str(Path(__file__).parents[1] / "docker/curve_relay.py"))["app"]
        self.client = self.enterContext(TestClient(app))
        self.get = self.enterContext(patch.object(app.state.client, "get"))

    def test_retry_preserves_request_and_verbatim_quotes(self):
        raw = b'{"snapshots":[{"factor":0.901230000000000001}]}'
        self.get.side_effect = [self.http.ReadTimeout("timeout"), self.http.Response(502),
                                self.http.Response(200, content=raw)]
        result = self.client.get(self.path + "&load_missing=false")
        self.assertEqual(result.content, raw)
        self.assertEqual(self.get.await_count, 3)
        for request in self.get.await_args_list:
            self.assertEqual(request.args, ("curves/processed",))
            self.assertEqual(request.kwargs["params"], {
                "date": "2022-08-31", "scenario_version": "v1", "load_missing": "false",
            })

    def test_only_calculation_can_load_missing_and_never_retries_that_load(self):
        missing = self.http.Response(200, json={"snapshots": [], "missing_dates": ["2022-08-31"]})
        self.get.side_effect = [missing, missing, self.http.ReadTimeout("slow import")]
        self.assertEqual(self.client.get(self.path + "&load_missing=false").content, missing.content)
        self.get.assert_awaited_once()
        self.assertEqual(self.client.get(self.path).status_code, 504)
        self.assertEqual(self.get.await_count, 3)
        self.assertEqual(self.get.await_args.kwargs["params"], {"date": "2022-08-31", "scenario_version": "v1"})

    def test_bad_calibration_and_unknown_routes_are_not_retried(self):
        self.get.return_value = self.http.Response(422)
        self.assertEqual(self.client.get(self.path).status_code, 422)
        self.assertEqual(self.client.post(self.path).status_code, 405)
        self.assertEqual(self.client.get("/calculate").status_code, 404)
        self.get.assert_awaited_once()

    def test_no_fallback_to_other_dates_or_ingestion_on_transport_failure(self):
        self.get.side_effect = self.http.RemoteProtocolError("unexpected EOF")
        self.assertEqual(self.client.get(self.path).status_code, 503)
        self.assertEqual(self.get.await_count, 7)
        self.assertTrue(all(call.kwargs["params"]["load_missing"] == "false" for call in self.get.await_args_list))

    def test_upstream_overload_is_bounded_and_retry_after_stops_retries(self):
        self.get.return_value = self.http.Response(503)
        self.assertEqual(self.client.get(self.path).status_code, 503)
        self.assertEqual(self.get.await_count, 3)
        self.get.reset_mock()
        self.get.return_value = self.http.Response(503, headers={"Retry-After": "30"})
        self.assertEqual(self.client.get(self.path).status_code, 503)
        self.get.assert_awaited_once()
