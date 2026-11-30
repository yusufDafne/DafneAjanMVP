import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from nora.modules.conversations.conversation_store import ConversationStore
from nora.modules.conversations.agent_engine import build_gemini_contents, sanitize_public_answer


class ConversationStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = ConversationStore(
            Path(self.temp_dir.name) / "conversation.sqlite3"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_contextual_followup_receives_only_its_session_history(self):
        self.store.add_turn(
            "browser-a",
            "En son ne satın aldık?",
            "Son alım jeneratör: 3.950 LYD.",
        )
        self.store.add_turn(
            "browser-b",
            "Önceki konu neydi?",
            "Başka bir oturum.",
        )

        self.assertEqual(
            self.store.recent_context("browser-a", "bunu Yusuf'a mail at"),
            [
                {"role": "user", "content": "En son ne satın aldık?"},
                {"role": "model", "content": "Son alım jeneratör: 3.950 LYD."},
            ],
        )

    def test_unrelated_message_does_not_send_history(self):
        self.store.add_turn("browser-a", "Merhaba", "Merhaba!")

        self.assertEqual(
            self.store.recent_context("browser-a", "Bugün hava nasıl?"),
            [],
        )
        self.assertEqual(
            self.store.recent_context("browser-a", "Konu satırını düzenle"),
            [],
        )

    def test_context_is_bounded_and_uses_most_recent_messages(self):
        self.store.add_turn("browser-a", "x" * 4000, "y" * 4000)
        self.store.add_turn("browser-a", "En son kayıt?", "3.950 LYD.")

        context = self.store.recent_context("browser-a", "bunu Yusuf'a mail at")

        self.assertEqual(sum(len(item["content"]) for item in context), 5000)
        self.assertEqual(context[-1]["content"], "3.950 LYD.")
        self.assertEqual(context[-1]["role"], "model")

    def test_gemini_request_contains_history_only_when_context_is_selected(self):
        class FakeTypes:
            @staticmethod
            def Content(role, parts):
                return {"role": role, "parts": parts}

            @staticmethod
            def Part(text):
                return {"text": text}

        self.store.add_turn(
            "browser-a",
            "En son ne satın aldık?",
            "Jeneratör, 3.950 LYD.",
        )
        followup_context = self.store.recent_context(
            "browser-a",
            "bunu Yusuf'a mail at",
        )
        greeting_context = self.store.recent_context("browser-a", "Merhaba")

        followup_contents = build_gemini_contents(
            FakeTypes,
            followup_context,
            "bunu Yusuf'a mail at",
        )
        greeting_contents = build_gemini_contents(
            FakeTypes,
            greeting_context,
            "Merhaba",
        )

        self.assertEqual(len(followup_contents), 3)
        self.assertEqual(
            followup_contents[1]["parts"][0]["text"],
            "Jeneratör, 3.950 LYD.",
        )
        self.assertEqual(len(greeting_contents), 1)

    def test_ip_memory_is_bounded_and_recalled_for_history_cues(self):
        self.store.add_ip_memory_turn(
            "ip-sha256:test",
            "Yusuf'a kasa durumunu söyleyen bir mail hazırla.",
            "Yusuf'a konu ile ilgili taslak hazırlandı.",
        )

        memory = self.store.recent_ip_memory(
            "ip-sha256:test",
            "Daha önce ona mail atmış mıydım?",
        )

        self.assertEqual(len(memory), 2)
        self.assertIn("Yusuf'a", memory[0]["content"])
        self.assertEqual(
            self.store.recent_ip_memory(
                "ip-sha256:other",
                "Daha önce atmış mıydım?",
            ),
            [],
        )

    def test_access_scope_questions_do_not_reuse_stale_context_or_ip_memory(self):
        old_answer = (
            "KASA_LBY_SHAHAT ve PROCUREMENT_DATA kaynakları erişilebilir."
        )
        self.store.add_turn(
            "browser-a",
            "Hangi dosyalara erişimim var?",
            old_answer,
        )
        self.store.add_ip_memory_turn(
            "ip-sha256:test",
            "Hangi dosyalara erişimim var?",
            old_answer,
        )

        message = "Peki, hangi dosyalara erişimim var?"
        self.assertEqual(self.store.recent_context("browser-a", message), [])
        self.assertEqual(
            self.store.recent_ip_memory("ip-sha256:test", message),
            [],
        )

    def test_public_answer_sanitizes_paths_names_and_internal_terms(self):
        spreadsheet_id = "1Zazv0a2RUIyENmm8SqZ7wRokm6QhEikrDn6isEq9JJo"
        answer = (
            "C:\\Users\\Lenovo\\Documents\\SistemDafne\\dosya.xlsx "
            "KASA_LBY_SHAHAT ve README.md adlı dosya yapısı görünmemeli. "
            + spreadsheet_id
        )

        sanitized = sanitize_public_answer(answer)

        self.assertNotIn("C:\\Users", sanitized)
        self.assertIn("KASA_LBY_SHAHAT", sanitized)
        self.assertNotIn("README.md", sanitized)
        self.assertNotIn(spreadsheet_id, sanitized)
        self.assertIn("[Spreadsheet ID gizli]", sanitized)
        self.assertIn("dizin gizli", sanitized)


if __name__ == "__main__":
    unittest.main()
