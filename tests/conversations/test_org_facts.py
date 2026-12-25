import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.conversations.root_tools import RootContext, handle_root_tool, root_declarations  # noqa: E402
from nora.modules.conversations.turn_signals import extract_signals  # noqa: E402
from nora.modules.knowledge.org_facts import OrgFactStore  # noqa: E402
from nora.platform import policy  # noqa: E402

URL_FACT = "Kullanıcılar Nora'ya http://192.168.1.54:7000/ adresinden erişir."


class OrgFactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "n.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def tool(self, args, admin=True):
        ctx = RootContext(db_path=self.db, registry=None, gas=None, admin=admin, user=None)
        return asyncio.run(handle_root_tool("admin_org_fact", args, ctx))

    def test_admin_fact_reaches_every_users_prompt_and_same_key_replaces(self):
        saved = self.tool({"action": "add", "text": URL_FACT, "key": "erişim adresi"})
        self.assertTrue(saved["saved"])
        self.assertEqual(saved["key"], "erisim_adresi")
        block = OrgFactStore(self.db).prompt_block()
        self.assertIn("192.168.1.54:7000", block)
        self.assertIn("tüm kullanıcılar için geçerli", block)
        # Adres değişince eskisi kalmaz.
        replaced = self.tool({"action": "add", "text": "Kullanıcılar Nora'ya http://192.168.1.60:7000/ adresinden erişir.",
                              "key": "erisim_adresi"})
        self.assertTrue(replaced["replacedPrevious"])
        block = OrgFactStore(self.db).prompt_block()
        self.assertNotIn("1.54", block)
        self.assertIn("1.60", block)
        self.assertTrue(self.tool({"action": "retire", "factId": replaced["factId"]})["retired"])
        self.assertEqual(OrgFactStore(self.db).prompt_block(), "")

    def test_only_admin_can_write_and_tool_is_admin_only(self):
        self.assertIn("error", self.tool({"action": "add", "text": URL_FACT}, admin=False))
        self.assertIn("admin_org_fact", policy.ADMIN_ONLY_TOOLS)
        self.assertNotIn("admin_org_fact", policy.allowed_tools(["admin_org_fact"], admin=False, user=None))

        class FakeTypes:
            @staticmethod
            def FunctionDeclaration(name, description, parameters):
                return type("D", (), {"name": name})

        self.assertNotIn("admin_org_fact", {d.name for d in root_declarations(FakeTypes, admin=False)})
        self.assertIn("admin_org_fact", {d.name for d in root_declarations(FakeTypes, admin=True)})

    def test_sensitive_values_are_masked(self):
        saved = self.tool({"action": "add", "text": "Muhasebe sorumlusunun T.C. kimlik no 10000000146 dir."})
        self.assertNotIn("10000000146", saved["text"])

    def test_access_url_is_shown_but_bare_admin_ip_stays_masked(self):
        from nora.modules.administration.admin_access import sanitize_admin_access_details
        self.assertEqual(sanitize_admin_access_details("Bana http://192.168.1.54:7000/ adresinden ulaşın."),
                         "Bana http://192.168.1.54:7000/ adresinden ulaşın.")
        self.assertEqual(sanitize_admin_access_details("Admin cihazı 192.168.1.54"),
                         "Admin cihazı [gizli erişim bilgisi]")

    def test_claiming_to_save_without_a_write_tool_is_a_signal(self):
        answer = "Bu detayı operasyonel bağlamımın bir parçası olarak kayıt altına alıyorum."
        self.assertIn("unbacked_save_claim", extract_signals([], answer)["signals"])
        trace = [{"step": "tool_call", "tool": "admin_org_fact"}]
        self.assertNotIn("unbacked_save_claim", extract_signals(trace, answer)["signals"])


if __name__ == "__main__":
    unittest.main()
