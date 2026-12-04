import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.api.routes import admin
from nora.platform.ai_exchange_log import AgentRunLedger


class SessionActivityTests(unittest.TestCase):
    def test_reports_active_session_and_ignores_other_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "n.db"
            ledger = AgentRunLedger(db)
            ledger.start("knowledge_quality", "queue")
            ledger.start("idea_generation", "queue")
            ledger.finish(ledger.start("idea_generation", "queue", run_id="x"), "ran")
            ledger.start("session_tick", "session")
            with patch.object(admin, "AgentRunLedger", lambda: AgentRunLedger(db)):
                result = asyncio.run(admin.session_activity())
        self.assertEqual(result["active"], ["discovery", "idea"])
        self.assertEqual(len(result["runs"]), 3)  # session_tick dahil değil


if __name__ == "__main__":
    unittest.main()
