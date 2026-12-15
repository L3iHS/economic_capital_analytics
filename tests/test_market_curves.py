import copy
from datetime import date
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from economic_capital.valuation.curves import Bucket
from economic_capital.valuation.market_curves import (
    MarketDataError, MarketSnapshotUnavailable, load_market_snapshot,
)
from economic_capital.valuation.sensitivity import analyse_market


MARKET_BUCKETS = tuple(Bucket(label, Decimal(tenor)) for label, tenor in (
    ("1d", "0.002740"), ("1m", "0.083333"), ("3m", "0.25"), ("6m", "0.5"), ("9m", "0.75"),
    ("1y", "1"), ("1.5y", "1.5"), ("2y", "2"), ("3y", "3"), ("4y", "4"), ("5y", "5"),
    ("6y", "6"), ("7y", "7"), ("8y", "8"), ("9y", "9"), ("10y", "10"),
    ("15y", "15"), ("20y", "20"), ("30y", "30"),
))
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

    def test_dynamic_grid_orders_original_factors_and_maps_calendar_terms(self):
        payload = history()
        for curve in payload["snapshots"][0]["curves"]:
            source = curve["points"][-1]
            curve["points"] = [
                dict(source, tenor=t, discount_factor=f, yield_rate=r) for t, f, r in (
                    ("0.250000", "0.95", "0.15"), ("0.008219", "0.998", "0.12"),
                    ("0.002740", "0.999", "0.11"), ("0.019178", "0.997", "0.13"),
                    ("0.083333", "0.99", "0.14"), ("1.5", "0.89", "0.16"),
                )
            ]
        snapshot = load(payload)
        base = snapshot.curves[0]
        self.assertEqual([b.label for b in base.buckets], ["1d", "3d", "7d", "1m", "3m", "1.5y"])
        self.assertEqual(base.buckets[1].tenor, Decimal("0.008219"))
        self.assertEqual(base.bucket_index(REPORT, date(2022, 9, 3)), 1)
        self.assertEqual(base.bucket_index(REPORT, date(2022, 9, 4)), 2)
        preview = snapshot.preview()
        self.assertEqual(preview["terms"][3]["end"], "2022-09-30")
        self.assertEqual(preview["terms"][-1]["end"], "2024-02-29")
        self.assertEqual(preview["curves"][0]["rates"][1], "0.12")
        self.assertEqual(preview["curves"][0]["factors"][1], "0.998")

    def test_invalid_or_ambiguous_grid_rejected_even_when_all_scenarios_match(self):
        for tenor in ("0", "-1", "NaN", "0.002740", "0.002741", "0.082192"):
            with self.subTest(tenor=tenor), self.assertRaises(MarketDataError):
                payload = history()
                for curve in payload["snapshots"][0]["curves"]:
                    curve["points"].append(dict(curve["points"][0], tenor=tenor))
                load(payload)
