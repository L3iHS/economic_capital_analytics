import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.test_records import record

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run([sys.executable, "-m", "economic_capital.cashflows", *map(str, args)],
                              cwd=ROOT, capture_output=True, text=True)

    def test_json_calculation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deal.json"
            path.write_text(json.dumps(record()))
            run = self.invoke("calculate", path)
            self.assertEqual(run.returncode, 0, run.stderr)
            data = json.loads(run.stdout)
            self.assertEqual(data["results"][0]["ending_balance"], "0")
            self.assertEqual(data["errors"], [])

    def test_bad_deal_does_not_hide_valid_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deal.json"
            path.write_text(json.dumps([record(), record(deal_id=2, interest_rate="bad")]))
            run = self.invoke("calculate", path)
            self.assertEqual(run.returncode, 2)
            data = json.loads(run.stdout)
            self.assertEqual(len(data["results"]), 1)
            self.assertEqual(data["errors"][0]["deal_id"], "2")

    def test_csv_has_separate_principal_and_interest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deal.json"
            path.write_text(json.dumps(record()))
            run = self.invoke("calculate", path, "--format", "csv")
            self.assertEqual(run.returncode, 0, run.stderr)
            rows = list(csv.DictReader(io.StringIO(run.stdout)))
            self.assertEqual(rows[-1]["principal"], "100")
            self.assertIn("interest", rows[0])

    def test_output_cannot_overwrite_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deal.json"
            original = json.dumps(record())
            path.write_text(original)
            run = self.invoke("calculate", path, "--output", path)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(path.read_text(), original)

    def test_invalid_json_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deal.json"
            path.write_text("broken")
            run = self.invoke("calculate", path)
            self.assertEqual(run.returncode, 2)
            self.assertNotIn("Traceback", run.stderr)

    def test_unknown_deal_type_is_not_silently_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deal.json"
            path.write_text(json.dumps(record(discriminator="OTHER")))
            run = self.invoke("calculate", path)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(len(json.loads(run.stdout)["errors"]), 1)

    def test_malformed_schedule_does_not_discard_valid_deal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deal.json"
            path.write_text(json.dumps([record(deal_id="good"),
                                        record(deal_id="bad", principal_payment=[123])]))
            run = self.invoke("calculate", path)
            self.assertEqual(run.returncode, 2)
            data = json.loads(run.stdout)
            self.assertEqual(data["results"][0]["deal_id"], "good")
            self.assertEqual(data["errors"][0]["deal_id"], "bad")
