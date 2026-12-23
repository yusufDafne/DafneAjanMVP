import asyncio
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.conversations.turn_signals import need_label
from nora.modules.reports.access_status import source_access_status
from nora.platform import policy


def gas_catalog() -> dict[str, bool]:
    text = (ROOT / "gas_project" / "src" / "modules" / "system" / "health.js").read_text(encoding="utf-8")
    return {name: flag == "true"
            for name, flag in re.findall(r"'([\w.]+)': \['\w+', (true|false),", text)}


class PolicyTests(unittest.TestCase):
    def test_gas_write_actions_are_all_approved(self):
        catalog = gas_catalog()
        self.assertGreater(len(catalog), 30)
        writes = {name for name, read_only in catalog.items() if not read_only}
        self.assertEqual(writes - policy.APPROVED_GAS_WRITE_ACTIONS, set())
        # Onaylı listedeki her aksiyon katalogda gerçekten var (eski kayıt kalmasın).
        self.assertEqual(policy.APPROVED_GAS_WRITE_ACTIONS - set(catalog), set())

    def test_agent_md_table_matches_pilot_relaxations(self):
        text = (ROOT / "AGENT.md").read_text(encoding="utf-8")
        section = text.split("**Yetki politikası", 1)[1].split("**Tablo gerçeği", 1)[0]
        documented = set(re.findall(r"`([a-z_]+)`: ", section))
        self.assertEqual(documented, {item["id"] for item in policy.PILOT_RELAXATIONS})

    def test_pilot_off_closes_all_three_relaxations(self):
        with patch.dict(os.environ, {"NORA_PILOT_MODE": "0"}):
            self.assertFalse(policy.can_read_external_body())
            self.assertFalse(policy.can_check_unregistered_ids())
            self.assertEqual(need_label("en son ödeme kime yapıldı?"), "")
        with patch.dict(os.environ, {"NORA_PILOT_MODE": "1"}):
            self.assertTrue(policy.can_read_external_body())
            self.assertEqual(need_label("en son ödeme kime yapıldı?"), "en son ödeme kime yapıldı?")

    def test_pilot_off_access_check_sends_only_registered_ids(self):
        from nora.adapters.google_apps_script import mcp_bridge

        registered = "r" * 40
        registry = type("Registry", (), {"get_sheet": lambda self, sid: {"id": sid} if sid == registered else None})
        client = mcp_bridge.GasClient()
        with (
            patch.dict(os.environ, {"NORA_PILOT_MODE": "0"}),
            patch.object(mcp_bridge, "AdminRegistryStore", registry),
            patch.object(mcp_bridge, "GAS_WEBAPP_URL", "https://example.invalid"),
            patch.object(mcp_bridge.httpx, "AsyncClient", side_effect=RuntimeError("sent")) as sent,
        ):
            with self.assertRaises(ValueError):
                asyncio.run(client._call("sheet_access_check", {"spreadsheetIds": ["u" * 40]}))
            with self.assertRaises(RuntimeError):  # kayıtlı kimlikle isteğe kadar ilerler
                asyncio.run(client._call("sheet_access_check", {"spreadsheetIds": ["u" * 40, registered]}))
        self.assertEqual(sent.call_count, 1)

    def test_access_status_hides_ids_and_live_check_from_non_admin(self):
        registry = type("Registry", (), {
            "db_path": Path(tempfile.gettempdir()) / "nora-policy-none.sqlite3",
            "list_sheets": lambda self, limit: [{"spreadsheetId": "s" * 40, "displayName": "Kaynak",
                                                 "businessUnit": "Finans"}],
            "cached_sheet_metadata": lambda self, sid: None,
        })()
        sources = type("Sources", (), {"rows": lambda self: []})()
        gas = AsyncMock()
        result = asyncio.run(source_access_status(gas=gas, registry=registry, sources=sources, admin=False, live=True))
        self.assertNotIn("spreadsheetId", result["registeredSources"][0])
        self.assertIsInstance(result["liveCheck"], str)
        gas.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
