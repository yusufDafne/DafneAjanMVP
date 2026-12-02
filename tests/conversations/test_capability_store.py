import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.conversations.capability_store import AgentCapabilityStore
from nora.modules.administration.admin_registry import AdminRegistryStore


class AgentCapabilityStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "nora.sqlite3"
        self.store = AgentCapabilityStore(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_agent_proposals_require_admin_activation_before_becoming_active(self):
        proposal = self.store.propose(
            "Puantaj anomaly review",
            "puantaj",
            "Compare validated date and overtime fields.",
        )

        self.assertEqual(proposal["status"], "PROPOSED")
        self.assertNotIn(
            proposal["id"],
            [item["id"] for item in self.store.list_capabilities(status="ACTIVE")],
        )
        active = self.store.set_status(proposal["id"], "ACTIVE")
        self.assertEqual(active["status"], "ACTIVE")
        self.assertIn(
            proposal["id"],
            [item["id"] for item in self.store.list_capabilities(status="ACTIVE")],
        )

    def test_default_playbooks_are_persistent_and_can_be_disabled(self):
        first = self.store.list_capabilities(status="ACTIVE")
        self.assertIn("general-tabular-analysis", [item["id"] for item in first])
        self.assertIn("payroll-test-review", [item["id"] for item in first])
        self.assertIn("attendance-date-header-analysis", [item["id"] for item in first])
        self.assertIn(
            "procurement-date-and-column-semantics",
            [item["id"] for item in first],
        )

        self.store.set_status("payroll-test-review", "DISABLED")
        second_store = AgentCapabilityStore(self.db_path)
        self.assertNotIn(
            "payroll-test-review",
            [
                item["id"]
                for item in second_store.list_capabilities(status="ACTIVE")
            ],
        )

    def test_builtin_capability_updates_preserve_admin_status(self):
        self.store.set_status("attendance-date-header-analysis", "DISABLED")
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection:
                connection.execute(
                    "UPDATE agent_capabilities SET instructions = ? WHERE id = ?",
                    (
                        "stale built-in instructions",
                        "attendance-date-header-analysis",
                    ),
                )

        updated_store = AgentCapabilityStore(self.db_path)
        capability = next(
            item
            for item in updated_store.list_capabilities()
            if item["id"] == "attendance-date-header-analysis"
        )

        self.assertIn("Mesai_Puantaj", capability["instructions"])
        self.assertEqual(capability["status"], "DISABLED")

    def test_active_playbooks_are_loaded_and_registered_units_are_dynamic(self):
        registry = AdminRegistryStore(self.db_path)
        registry.register_sheet(
            "abcdefghijklmnopqrstuvwx1234567890",
            "sgh-120 puantaj test sayfası",
            "Puantaj test verisi",
            business_unit="Puantaj",
        )
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = registry
        engine.capability_store = self.store
        test_root = Path(self.temp_dir.name) / "empty-root"

        with (
            patch(
                "nora.modules.conversations.agent_engine.WORKSPACE_DIR",
                test_root / "workspace",
            ),
            patch(
                "nora.modules.conversations.agent_engine.DIRECTIVES_DIR",
                test_root / "directives",
            ),
            patch(
                "nora.modules.conversations.agent_engine.load_agent_identity",
                return_value={
                    "displayName": "Nora",
                    "role": "Ajan",
                    "persona": "Açık",
                },
            ),
            patch(
                "nora.modules.conversations.agent_engine.get_contact_profile",
                return_value={"status": "not_found"},
            ),
        ):
            prompt = engine.load_system_instruction()

        self.assertIn("beyninin ve tekrar kullanılabilir yeteneklerinin genişletilebilir", prompt)
        self.assertIn("Etkin ve Yönetici Onaylı Yetenekler", prompt)
        self.assertIn("Payroll and overtime test review", prompt)
        self.assertIn("Attendance date-header and latest-date analysis", prompt)
        self.assertIn("Procurement date and column semantics", prompt)
        self.assertIn("read only the relevant date column", prompt)
        self.assertIn("Column Y, headed ÖDENECEK TUTAR", prompt)
        self.assertIn("IdariKadro ve Mesai_Puantaj", prompt)
        self.assertIn("matrixLayout.dateHeaderStartColumn", prompt)
        self.assertIn("sheet_get_date_summary", prompt)
        self.assertIn("sum numeric overtime-hour values per employee", prompt)
        self.assertIn("recompute totals for all employees", prompt)
        self.assertIn("find_registered_sources", prompt)
        self.assertIn(
            "kullanıcı sorusu başına GAS metadata çağrısı yapmaz",
            prompt,
        )
        self.assertIn(
            "önceden keşfedilmiş sekme metadata'sını yerelden arar",
            prompt,
        )
        sources = registry.search_sheets("Puantaj")
        self.assertEqual(sources[0]["businessUnit"], "Puantaj")

    def test_capability_proposals_reject_blank_or_oversized_content(self):
        with self.assertRaisesRegex(ValueError, "Yetkinlik başlığı"):
            self.store.propose("", "domain", "instructions")
        with self.assertRaisesRegex(ValueError, "4000 karakteri"):
            self.store.propose("Title", "domain", "x" * 4001)


if __name__ == "__main__":
    unittest.main()
