import unittest
from economic_capital.cashflows import calculate_record
from economic_capital.cashflows.workbooks import _records
from tests.test_records import record


class FakeSheet:
    def iter_rows(self, values_only=False):
        return iter([
            ("deal_id", "discriminator", "report_dttm"),
            (1, "ANN", "2022-08-31"),
            (2, "BAD", "2022-08-31"),
            (3, "ann", "2022-08-31"),
        ])


class ImportValidationTests(unittest.TestCase):
    def test_conflicting_explicit_rates_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            calculate_record(record(repricing_dttm_rate_schedule_fixed="2022-10-01,0.1 2022-10-01,0.2"))

    def test_unknown_types_are_returned_for_per_deal_diagnostics(self):
        records = list(_records(FakeSheet()))
        self.assertEqual([r["deal_id"] for r in records], [1, 2, 3])
