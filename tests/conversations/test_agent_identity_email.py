import asyncio
import base64
import json
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.agent_identity import load_agent_identity
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.mail.email_templates import render_agent_email


class AgentIdentityEmailTests(unittest.TestCase):
    def test_identity_is_editable_and_has_a_vector_avatar_source(self):
        identity = load_agent_identity()

        self.assertEqual(identity["displayName"], "Nora")
        self.assertTrue(
            (
                Path(__file__).resolve().parents[2]
                / "server"
                / "src"
                / "nora"
                / "web"
                / "static"
                / "agent-avatar.svg"
            ).is_file()
        )

    def test_outlook_mail_template_escapes_body_and_embeds_cid_avatar(self):
        rendered = render_agent_email({
            "to": "yusufakcakaya@dafneconstruction.com",
            "subject": "Durum",
            "body": "Merhaba <script>alert(1)</script>",
            "approved": True,
        })

        self.assertIn("cid:agentAvatar", rendered["htmlBody"])
        self.assertIn("&lt;script&gt;", rendered["htmlBody"])
        self.assertNotIn("<script>", rendered["htmlBody"])
        self.assertEqual(rendered["senderName"], "Nora")
        self.assertTrue(rendered["inlineImageBase64"])
        self.assertIn("Nora", rendered["body"])
        avatar = (
            Path(__file__).resolve().parents[2]
            / "server"
            / "src"
            / "nora"
            / "web"
            / "static"
            / "agent-avatar.png"
        )
        self.assertEqual(
            base64.b64decode(rendered["inlineImageBase64"]),
            avatar.read_bytes(),
        )

    def test_system_instruction_keeps_personalization_subtle_and_does_not_assume_identity(self):
        with patch(
            "nora.modules.conversations.agent_engine.get_contact_profile",
            return_value={"status": "not_found"},
        ):
            instruction = AgentEngine().load_system_instruction()

        self.assertIn("Adın Nora", instruction)
        self.assertIn("en fazla %10", instruction)
        self.assertIn("Yusuf profilini aktif oturumun sahibi", instruction)
        self.assertIn("e-tablo kaynaklarına veriler elle girilir", instruction)
        self.assertIn("geçici çalışma veya rapor sayfaları olabilir", instruction)
        self.assertIn(
            "Eksik başlık ya da düzensizlik tek başına",
            instruction,
        )
        self.assertIn("sheet_get_date_summary", instruction)
        self.assertIn("ayrıntılı puantaj kaynağının IdariKadro olduğunu", instruction)
        self.assertIn("GAS action, allowlist, test ve deploy adımlarını", instruction)
        self.assertIn("üst aklın gece incelemesine", instruction)

    def test_sheet_context_review_sends_data_reality_to_gemini(self):
        response = SimpleNamespace(
            usage_metadata=SimpleNamespace(total_token_count=120),
            text=json.dumps({
                "sourceNote": {"name": "Workbook"},
                "tabs": [{"name": "Temporary"}],
            }),
        )
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.generate_content = Mock(
            return_value=(response, "test-model")
        )

        fake_types = SimpleNamespace(
            Content=lambda **kwargs: SimpleNamespace(**kwargs),
            Part=lambda **kwargs: SimpleNamespace(**kwargs),
            GenerateContentConfig=lambda **kwargs: SimpleNamespace(**kwargs),
        )
        google_package = ModuleType("google")
        google_package.__path__ = []
        genai_module = ModuleType("google.genai")
        genai_module.Client = Mock(return_value=object())
        genai_module.types = fake_types
        google_package.genai = genai_module
        evidence = {
            "displayName": "Workbook",
            "description": "",
            "knownTabCount": 1,
            "tabs": [{
                "name": "Temporary",
                "headersComplete": False,
                "columns": [{
                    "index": 1,
                    "header": "",
                    "type": "text",
                }],
                "rawRows": [["Private cell text"]],
            }],
        }

        with patch.dict(
            sys.modules,
            {"google": google_package, "google.genai": genai_module},
        ):
            asyncio.run(agent.review_sheet_discovery_context(evidence))

        request = agent.model_router.generate_content.call_args.kwargs
        self.assertIn(
            "e-tablo kaynaklarına veriler elle girilir",
            request["config"].system_instruction,
        )
        self.assertIn(
            "geçici çalışma veya rapor sayfaları olabilir",
            request["config"].system_instruction,
        )
        self.assertNotIn("Private cell text", str(request["contents"]))

    def test_missing_agent_capabilities_are_captured_as_development_ideas(self):
        instruction = AgentEngine().load_system_instruction()

        self.assertIn("henüz mevcut olmadığını", instruction)
        self.assertIn("record_development_idea aracına", instruction)
        self.assertIn("tamamlanmış ya da gece uygulanacağı sözü verme", instruction)


if __name__ == "__main__":
    unittest.main()
