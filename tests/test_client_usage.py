import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from nora.modules.administration.client_usage import ClientUsageStore


class ClientUsageStoreTests(unittest.TestCase):
    def test_tracks_only_ip_counts_character_totals_and_recency(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ClientUsageStore(Path(temporary) / "usage.sqlite3")
            now = time.time()
            store.record("::ffff:192.168.1.54", 12, 8, now=now)
            store.record("192.168.1.54", 4, 4, now=now + 2)
            store.record("192.168.1.55", 10, 2, now=now + 1)

            summary = store.summary()

            self.assertEqual(summary["recent"][0]["ip"], "192.168.1.54")
            self.assertEqual(summary["recent"][0]["requestCount"], 2)
            self.assertEqual(summary["recent"][0]["inputChars"], 16)
            self.assertEqual(summary["recent"][0]["outputChars"], 12)
            self.assertEqual(summary["recent"][0]["approxTokensFromChars"], 7)
            self.assertEqual(summary["mostActive"][0]["ip"], "192.168.1.54")
            self.assertIn("no message text", summary["retention"])


if __name__ == "__main__":
    unittest.main()
