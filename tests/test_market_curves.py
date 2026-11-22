import copy
from datetime import date
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from economic_capital.valuation.market_curves import (
    MARKET_BUCKETS, MarketDataError, MarketSnapshotUnavailable, load_market_snapshot,
)
from economic_capital.valuation.sensitivity import analyse_market


REPORT = date(2022, 8, 31)
REFERENCE = Path(__file__).parent / "fixtures" / "reference_ann.json"
SCENARIO_RATES = {
    "Baseline": "0.10", "Parallel_Up": "0.14", "Parallel_Down": "0.06",
    "Short_Up": "0.13", "Short_Down": "0.07", "Steepener": "0.09", "Flattener": "0.11",
}


def history():
    curves = [
        dict(scenario=name, scenario_version=None if name == "Baseline" else "irrbb_v1_test", points=[
            dict(tenor=str(bucket.tenor), yield_rate=rate,
                 discount_factor=str((1 + Decimal(rate)) ** -bucket.tenor),
                 etl_run_id="2520d379-844f-445f-9d1c-c318f6436464",
                 is_interpolated=False, is_extrapolated=index < 2)
            for index, bucket in reversed(tuple(enumerate(MARKET_BUCKETS)))
        ])
        for name, rate in reversed(tuple(SCENARIO_RATES.items()))
    ]
    latest = dict(curve_date=REPORT.isoformat(), quote_time="19:00:00", curves=curves)
    return dict(
        date_from=REPORT.isoformat(), date_to=REPORT.isoformat(), missing_dates=[],
        snapshots=[latest, {**copy.deepcopy(latest), "quote_time": "18:00:00"}],
    )


def load(payload):
    with patch("economic_capital.valuation.market_curves.urlopen",
               return_value=BytesIO(json.dumps(payload).encode())) as request:
        snapshot = load_market_snapshot("http://team2", REPORT, timeout=300)
        request.assert_called_once_with("http://team2/curves/processed?date=2022-08-31", timeout=300)
        return snapshot


class MarketCurvesTests(unittest.TestCase):
    def test_revalues_one_deal_on_latest_snapshot_using_market_tenors(self):
        snapshot = load(history())
        self.assertEqual(snapshot.source["quote_time"], "19:00:00")
        self.assertEqual(snapshot.source["scenario_version"], "irrbb_v1_test")
        self.assertEqual(len(snapshot.curves), 7)
        self.assertEqual(snapshot.curves[0].id, "moex-base")
        self.assertEqual(snapshot.curves[0].buckets[-1].tenor, Decimal(30))
        self.assertEqual(snapshot.curves[0].method, "exact")
        # With a flat 10% curve the ACT/365 factor at exactly one year is 1 / 1.1.
        self.assertAlmostEqual(snapshot.curves[0].factor(REPORT, date(2023, 8, 31)), Decimal(1) / Decimal("1.1"))

        reference = json.loads(REFERENCE.read_text(encoding="utf-8"))
        result = analyse_market(reference, snapshot.curves, market=snapshot.source, source=REFERENCE.name)
        pv = result["deal"]["pv"]
        self.assertLess(pv["moex-parallel-up"], pv["moex-base"])
        self.assertLess(pv["moex-base"], pv["moex-parallel-down"])
        self.assertEqual(len(result["scenarios"]), 11)
        self.assertEqual(len(result["deal"]["payments"]), result["deal"]["flows"]["payments"])
        payment = result["deal"]["payments"][0]
        discount = result["payment_discounting"]["moex-base"][payment["date"]]
        self.assertAlmostEqual(discount["tenor"], payment["days_to_payment"] / 365)
        self.assertAlmostEqual(discount["rate"], 0.1)
        self.assertEqual(payment["accrual_days"], 31)
        for scenario in result["scenarios"]:
            self.assertEqual(len(scenario["payments"]), scenario["flows"]["payments"])
            self.assertEqual(scenario["delta"].keys(), pv.keys())
            self.assertAlmostEqual(
                scenario["curve_interaction"]["moex-parallel-up"],
                scenario["delta"]["moex-parallel-up"]["total"] - scenario["delta"]["moex-base"]["total"],
            )
        self.assertEqual(len(result["curve_changes"]), 6)
        self.assertTrue(all(check["status"] == "passed" for check in result["checks"]), result["checks"])

    def test_a_missing_date_and_a_malformed_snapshot_are_distinct(self):
        absent = {**history(), "snapshots": [], "missing_dates": [REPORT.isoformat()]}
        with self.assertRaises(MarketSnapshotUnavailable):
            load(absent)
        for field, value in (("discount_factor", "0"), ("tenor", "25"), ("etl_run_id", "invalid")):
            payload = history()
            payload["snapshots"][0]["curves"][0]["points"][0][field] = value
            with self.subTest(field=field), self.assertRaises(MarketDataError):
                load(payload)
        mixed = history()
        mixed["snapshots"][0]["curves"][0]["scenario_version"] = "another_calibration"
        with self.assertRaises(MarketDataError):
            load(mixed)
