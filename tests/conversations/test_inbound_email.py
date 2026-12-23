import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.agent_engine import (
    AgentEngine,
    looks_like_raw_tool_call,
)
from nora.modules.planning.email_capability_plans import EmailCapabilityPlanStore


class InboundEmailProcessingTests(unittest.IsolatedAsyncioTestCase):
    async def test_internal_email_is_processed_as_non_admin_chat_and_formatted_for_mail(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.chat = AsyncMock(return_value={
            "answer": "İstenen kayıtları kontrol ettim.",
            "trace": [],
        })

        result = await agent.process_inbound_email({
            "message_id": "message-123",
            "thread_id": "thread-123",
            "from_name": "Yusuf",
            "from_email": "yusufakcakaya@dafneconstruction.com",
            "subject": "Rapor",
            "body": "Raporu kontrol et.",
            "affiliation": "internal",
            "thread_history": [{
                "from": "Yusuf",
                "subject": "Önceki rapor",
                "date": "2026-06-01T10:00:00Z",
                "body": "Önceki ileti bağlamı.",
            }],
        })

        kwargs = agent.chat.await_args.kwargs
        request = agent.chat.await_args.args[0]
        self.assertIn("Raporu kontrol et.", request)
        self.assertIn("Önceki ileti bağlamı.", request)
        self.assertIn("mevcut Gmail yazışma dizisindeki", request)
        self.assertIn("Komuta Merkezi'nde taslak olduğunu söyleme", request)
        self.assertTrue(kwargs["public_user"])
        self.assertFalse(kwargs["admin_user"])
        self.assertFalse(kwargs["self_patch_enabled"])
        self.assertTrue(kwargs["email_mode"])
        self.assertEqual(kwargs["email_message_id"], "message-123")
        self.assertEqual(result["subject"], "Re: Rapor")
        self.assertIn("Merhaba Yusuf,", result["body"])
        self.assertIn("İstenen kayıtları kontrol ettim.", result["body"])
        self.assertTrue(result["body"].endswith("Saygılarımla,\nNora"))
        self.assertEqual(result["outcome"], "internal_chat_request_processed")

    async def test_internal_email_removes_duplicate_greeting_and_signoff_from_answer(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.chat = AsyncMock(return_value={
            "answer": (
                "Merhaba Yusuf Akçakaya,\n\n"
                "Merhaba Yusuf Akçakaya,\n\n"
                "Kasım toplamlarını yeniden hesapladım.\n\n"
                "Saygılarımla,\nNora\n\nSaygılarımla,\nNora"
            ),
            "trace": [],
        })

        result = await agent.process_inbound_email({
            "message_id": "message-duplicate",
            "from_name": "Yusuf Akçakaya",
            "subject": "Mesai raporu",
            "body": "Tekrar kontrol et.",
            "affiliation": "internal",
        })

        self.assertEqual(result["body"].count("Merhaba Yusuf Akçakaya,"), 1)
        self.assertEqual(result["body"].count("Saygılarımla,"), 1)
        self.assertEqual(result["body"].count("Nora"), 1)
        self.assertIn("Kasım toplamlarını yeniden hesapladım.", result["body"])

    async def test_capability_gap_note_is_added_only_after_plan_save(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.chat = AsyncMock(return_value={
            "answer": "Bu analizi mevcut araçlarımla tamamlayamıyorum.",
            "trace": [{"step": "email_capability_plan_saved"}],
        })

        result = await agent.process_inbound_email({
            "message_id": "message-456",
            "from_name": "Yusuf",
            "subject": "Analiz",
            "body": "Özel bir analiz yap.",
            "affiliation": "internal",
        })

        self.assertIn("Yeteneklerimi geliştirmeye devam ediyorum", result["body"])
        self.assertIn("plan henüz uygulanmış değil", result["body"])
        self.assertNotIn(
            "Bu analizi mevcut araçlarımla tamamlayamıyorum.",
            result["body"],
        )
        self.assertEqual(
            result["outcome"],
            "internal_capability_gap_plan_created",
        )

    async def test_failed_capability_plan_does_not_send_a_success_shaped_reply(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.chat = AsyncMock(return_value={
            "answer": "Plan kaydedildi.",
            "trace": [{"step": "email_capability_plan_failed"}],
        })

        with self.assertRaisesRegex(RuntimeError, "plan could not be saved"):
            await agent.process_inbound_email({
                "message_id": "message-789",
                "from_name": "Yusuf",
                "subject": "İstek",
                "body": "İsteği yerine getir.",
                "affiliation": "internal",
            })

    async def test_raw_tool_call_text_is_never_sent_as_a_reply(self):
        raw_answers = [
            'find_registered_sources(query="puantaj")',
            '```json\n{"action": "find_registered_sources", '
            '"action_input": {"query": "puantaj"}}\n```',
            '```json\n{\n  "search_query": "puantaj"\n}\n```',
        ]
        for raw in raw_answers:
            with self.subTest(raw=raw):
                agent = AgentEngine.__new__(AgentEngine)
                agent.chat = AsyncMock(return_value={"answer": raw, "trace": []})

                with self.assertRaisesRegex(RuntimeError, "raw tool call"):
                    await agent.process_inbound_email({
                        "message_id": "message-raw",
                        "from_name": "Yusuf",
                        "subject": "puantaj",
                        "body": "Bu ay kaç puantaj var?",
                        "affiliation": "internal",
                    })

    def test_normal_answers_are_not_mistaken_for_tool_calls(self):
        for text in (
            "Toplam tutar 7.470,26 TL (KDV dahil).",
            "En son kayıt 30.11.2026 tarihli.",
            "Lütfen kaynağın adını belirtir misiniz? (örn. Puantaj ana veri)",
        ):
            with self.subTest(text=text):
                self.assertFalse(looks_like_raw_tool_call(text))

    async def test_routing_rejects_invented_recipient_and_keeps_body_out_of_audit(self):
        import json
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_claude_available = Mock()
        agent.model_router.generate_content = Mock(return_value=(SimpleNamespace(text=json.dumps({
            "decision": "route", "recipientEmail": "uydurma@dafneconstruction.com",
            "reason": "x", "summary": "Çimento teklifi", "confidence": 0.95,
        })), "test-model"))
        contact = {"displayName": "Ali", "email": "ali@dafneconstruction.com", "title": "Satın alma",
                   "department": "", "workAreas": [], "isTemporary": False}
        with patch("nora.modules.conversations.agent_engine.list_internal_contacts", return_value=[contact]), \
                patch("nora.modules.conversations.agent_engine.get_contact_profile", return_value={}):
            routed = await agent.route_external_email({
                "from_email": "p@example.com", "subject": "Teklif", "body": "GİZLİ-GÖVDE çimento",
            })

        self.assertEqual(routed["decision"], "escalate")
        self.assertEqual(routed["recipientEmail"], "")
        request = agent.model_router.generate_content.call_args.kwargs
        self.assertIn("ali@dafneconstruction.com", request["contents"][0].parts[0].text)
        self.assertNotIn("GİZLİ-GÖVDE", str(agent.audit.call_args_list))

    async def test_external_email_is_routed_not_answered(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.route_external_email = AsyncMock(return_value={"decision": "escalate"})
        agent.draft_inbound_email_reply = AsyncMock()

        result = await agent.process_inbound_email({
            "message_id": "message-external",
            "affiliation": "external",
        })

        agent.route_external_email.assert_awaited_once()
        agent.draft_inbound_email_reply.assert_not_awaited()
        self.assertEqual(result["decision"], "escalate")

    async def test_email_chat_saves_gap_plan_without_auditing_or_persisting_raw_body(self):
        with tempfile.TemporaryDirectory() as temporary:
            agent = AgentEngine.__new__(AgentEngine)
            agent.api_key = "test-key"
            agent._chat_lock = asyncio.Lock()
            agent._chat_email_mode = False
            agent.active_model_name = None
            agent.model_router = Mock()
            agent.model_router.generate_content.side_effect = [
                (
                    SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(
                        parts=[SimpleNamespace(function_call=SimpleNamespace(
                            name="record_email_capability_gap",
                            args={
                                "title": "Eksik rapor yeteneği",
                                "rationale": "Rapor üretilemedi, api_key=private-value.",
                                "boundedScope": "Yalnızca izinli kaynaklarda analizi destekle.",
                                "acceptanceCriteria": ["Sonuç kaynakla doğrulanmalı."],
                            },
                        ))],
                    ))]),
                    "test-model",
                ),
                (
                    SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(
                        parts=[SimpleNamespace(text="Bu isteği tamamlayamadım.")],
                    ))]),
                    "test-model",
                ),
            ]
            agent.load_system_instruction = Mock(return_value="base instructions")
            agent.audit = Mock()
            agent.notify_upper_mind = AsyncMock()
            agent.pending_contact_choices = {}
            agent.conversation_store = Mock()
            agent.email_capability_plans = EmailCapabilityPlanStore(
                Path(temporary) / "agentic_plans"
            )
            agent._maintenance_store = None
            agent._work_queue = None

            result = await agent.chat(
                "Gizli e-posta gövdesi",
                session_id="email-thread",
                public_user=True,
                email_mode=True,
                email_message_id="message-123",
            )

            plan_path = next((Path(temporary) / "agentic_plans").glob("*.md"))
            plan_content = plan_path.read_text(encoding="utf-8")
            chat_request = next(
                call for call in agent.audit.call_args_list
                if call.args[0] == "chat_request"
            )
            self.assertIn("email_capability_plan_saved", str(result["trace"]))
            self.assertIn("Sonuç kaynakla doğrulanmalı", plan_content)
            self.assertNotIn("private-value", plan_content)
            system_instruction = (
                agent.model_router.generate_content.call_args_list[0]
                .kwargs["config"]
                .system_instruction
            )
            self.assertIn("tek ve açık bir netleştirme sorusu", system_instruction)
            self.assertIn("Araç sonuçlarını kontrol etmeden", system_instruction)
            self.assertIn("planın henüz uygulanmadığını belirt", system_instruction)
            self.assertIn("selamlama veya imza kullanma", system_instruction)
            self.assertEqual(chat_request.args[1], {"source": "inbound_email"})
            self.assertNotIn(
                "Gizli e-posta gövdesi",
                str(agent.audit.call_args_list),
            )
            agent.conversation_store.add_turn.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class UngroundedNamesTests(unittest.TestCase):
    def test_names_must_appear_in_tool_results(self):
        from nora.modules.conversations.agent_engine import ungrounded_names

        answer = "En çok mesai: **Zahid Zaim** (112 saat), **Ayşe Çelik** 90 saat."
        sources = ['{"rows": [["ÇELİK AYŞE", 90]]}']
        self.assertEqual(ungrounded_names(answer, sources), ["Zahid Zaim"])
        self.assertEqual(ungrounded_names(answer, []), ["Zahid Zaim", "Ayşe Çelik"])
        self.assertEqual(ungrounded_names("**Not:** `Mesai_Puantaj` okundu", []), [])


class UngroundedValuesTests(unittest.TestCase):
    def test_values_must_appear_in_tool_results(self):
        from nora.modules.conversations.agent_engine import ungrounded_values

        # 2026-12-22 canlı vaka: araç çağrılmadan uydurulan tarih/tutar.
        invented = "*   **Tarih:** 15.12.2026\n*   **Firma:** ÖZDEMİR İNŞAAT\n*   **Ödenen Tutar:** 450.000 TL"
        self.assertEqual(ungrounded_values(invented, ["bu ay kimin hakedişi?"]), ["15.12.2026", "450.000"])
        # Araç sonucu: ISO tarih (saat dilimi kayması ±1 gün) ve ham sayılar TR biçimiyle yazılabilir.
        tool = '{"rows": [["2025-11-09T21:00:00.000Z", 64912.5, 10684473.107520001, 0.05]]}'
        grounded = "10.11.2025 tarihli hakediş 64.912,50 LYD; toplam 10.684.473,11; oran 0,05. 3 kalem, 2026 yılı."
        self.assertEqual(ungrounded_values(grounded, [tool]), [])
        self.assertEqual(ungrounded_values("Tutar: 64.912,51", [tool]), ["64.912,51"])
        # Küçük tam sayılar (adet, gün) denetlenmez.
        self.assertEqual(ungrounded_values("1 adet talep, 15 dakika sonra", []), [])
