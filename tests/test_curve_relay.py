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
        self.post = self.enterContext(patch.object(app.state.client, "post"))

    def test_scenario_reads_retry_the_same_resource(self):
        source = "custom/scenarios"
        for path in (source, source + "/030ad745-d6d6-45da-bdf8-3aa21b746ec5"):
            self.get.reset_mock()
            self.get.side_effect = [self.http.ConnectTimeout("timeout"), self.http.Response(200, json=[])]
            self.assertEqual(self.client.get("/" + path).json(), [])
            self.assertEqual([call.args for call in self.get.await_args_list], [(path,), (path,)])
        self.get.reset_mock()
        self.assertEqual(self.client.get("/custom/scenarios/other").status_code, 422)
        self.get.assert_not_awaited()

    def test_preview_retries_preserve_bytes_while_creation_is_single_shot(self):
        body = b'{"buckets":[{"absolute_rate_pct":"10.123456"}]}'
        self.post.side_effect = [self.http.ReadTimeout("timeout"), self.http.Response(200, content=body)]
        result = self.client.post("/custom/scenarios/calculate", content=body)
        self.assertEqual(result.content, body)
        self.assertEqual(self.post.await_count, 2)
        for call in self.post.await_args_list:
            self.assertEqual(call.args, ("custom/scenarios/calculate",))
            self.assertEqual(call.kwargs["content"], body)
        for failure, status in [(self.http.ReadTimeout("timeout"), 504), (self.http.Response(503), 503),
                                (self.http.Response(201), 201)]:
            self.post.reset_mock()
            self.post.side_effect = [failure]
            self.assertEqual(self.client.post("/custom/scenarios", content=body).status_code, status)
            self.post.assert_awaited_once()
            self.assertEqual(self.post.await_args.args, ("custom/scenarios",))
            self.assertEqual(self.post.await_args.kwargs["content"], body)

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
