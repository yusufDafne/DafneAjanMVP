import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from nora.modules.planning.autonomous_jobs import detect_procurement_data_quality_findings


def report(future=0, invalid=0):
    return {
        "latestByDateType": {
            "request": {
                "available": True,
                "futureDateRecordCount": future,
                "invalidDateCount": invalid,
            },
            "delivery": {
                "available": True,
                "futureDateRecordCount": 0,
                "invalidDateCount": 0,
            },
            "invoice": {
                "available": False,
                "futureDateRecordCount": 0,
                "invalidDateCount": 0,
            },
        }
    }


class ProcurementQualityFindingTests(unittest.TestCase):
    def test_finds_only_nonzero_invalid_or_future_date_counts(self):
        findings = detect_procurement_data_quality_findings(report(2, 1))

        self.assertEqual(
            {finding["fingerprint"] for finding in findings},
            {"request:future_date", "request:invalid_date"},
        )
        self.assertTrue(
            all(
                finding["detail"]["dateColumn"] == "TALEP TARİHİ"
                for finding in findings
            )
        )

    def test_rejects_an_invalid_quality_summary(self):
        with self.assertRaisesRegex(ValueError, "invalid result"):
            detect_procurement_data_quality_findings({})


if __name__ == "__main__":
    unittest.main()
