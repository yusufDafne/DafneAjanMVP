import asyncio
import base64
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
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

    def test_mail_template_escapes_body_and_embeds_cid_avatar(self):
        rendered = render_agent_email({
            "to": "yusufakcakaya@dafneconstruction.com",
            "subject": "Durum",
            "body": "Merhaba <script>alert(1)</script> **Önemli**",
        })

        self.assertIn("cid:agentAvatar", rendered["htmlBody"])
        self.assertIn("background-color:#f2f6f4", rendered["htmlBody"])
        self.assertIn("&lt;script&gt;", rendered["htmlBody"])
        self.assertNotIn("<script>", rendered["htmlBody"])
        self.assertIn("<strong>Önemli</strong>", rendered["htmlBody"])
        self.assertNotIn("**Önemli**", rendered["htmlBody"])
        self.assertIn("Önemli", rendered["body"])
        self.assertNotIn("**Önemli**", rendered["body"])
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

    def test_markdown_headings_and_lists_are_rendered_as_safe_html(self):
        rendered = render_agent_email({
            "to": "yusufakcakaya@dafneconstruction.com",
            "subject": "Durum",
            "body": (
                "## Güncel durum\n\n"
                "İlk **önemli** bilgi.\n"
                "- Birinci madde\n"
                "- <script>alert(1)</script>\n\n"
                "[Ayrıntılar](https://example.com/report)"
            ),
        })

        self.assertIn("<h2 ", rendered["htmlBody"])
        self.assertIn("<strong>önemli</strong>", rendered["htmlBody"])
        self.assertIn("<ul ", rendered["htmlBody"])
        self.assertIn("<li ", rendered["htmlBody"])
        self.assertIn("&lt;script&gt;", rendered["htmlBody"])
        self.assertNotIn("<script>", rendered["htmlBody"])
        self.assertIn('href="https://example.com/report"', rendered["htmlBody"])
        self.assertNotIn("## Güncel durum", rendered["htmlBody"])
        self.assertIn("Güncel durum", rendered["body"])
        self.assertNotIn("##", rendered["body"])
        self.assertNotIn("**", rendered["body"])

    def test_markdown_tables_render_as_responsive_html_tables(self):
        rendered = render_agent_email({
            "to": "user@dafneconstruction.com",
            "subject": "Tablo",
            "body": (
                "Özet\n\n| Kalem | Net |\n|---|---:|\n"
                "| [Çimento](https://example.com/a) | -8 |\n| <b>Kum</b> | 3,5 |\n\nSon satır"
            ),
        })
        html_body = rendered["htmlBody"]
        self.assertIn('<table class="nora-table"', html_body)
        self.assertIn(">Kalem</th>", html_body)
        self.assertIn('<td align="right"', html_body)
        self.assertIn('href="https://example.com/a"', html_body)
        self.assertIn("&lt;b&gt;Kum&lt;/b&gt;", html_body)
        self.assertIn("@media only screen and (max-width:600px)", html_body)
        self.assertIn('name="viewport"', html_body)
        self.assertNotIn("|---|", rendered["body"])
        self.assertIn("| Çimento | -8 |", rendered["body"])
        plain = render_agent_email({"to": "u@dafneconstruction.com", "subject": "s", "body": "a\n---\nb"})
        self.assertNotIn("nora-table\"", plain["htmlBody"].split("</style>", 1)[1])
        self.assertIn("---", plain["body"])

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
        self.assertIn("IdariKadro ve Mesai_Puantaj sekmelerinin aynı matris desenini", instruction)
        self.assertIn("GAS action, allowlist, test ve deploy adımlarını", instruction)
        self.assertIn("üst aklın gece incelemesine", instruction)

    def test_sheet_context_review_sends_data_reality_to_claude(self):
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
        agent.model_router.ensure_claude_available = Mock()
        agent.model_router.generate_content = Mock(
            return_value=(response, "test-model")
        )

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

    def test_sheet_context_review_accepts_nested_and_partial_tabs(self):
        # Gerçek yanıtlarda tabs çoğunlukla sourceNote içinde ve eksik/fazla sekmeyle geliyor.
        response = SimpleNamespace(
            usage_metadata=SimpleNamespace(total_token_count=120),
            text=json.dumps({"sourceNote": {"name": "Workbook", "tabs": [
                {"name": "A"}, {"name": "Katalogdan"}, {"name": "A"},
            ]}}),
        )
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.model_router.ensure_claude_available = Mock()
        agent.model_router.generate_content = Mock(return_value=(response, "test-model"))
        tab = {"headersComplete": True, "columns": [{"index": 1, "header": "X", "type": "text"}]}
        evidence = {
            "displayName": "Workbook",
            "description": "",
            "knownTabCount": 2,
            "tabs": [{"name": "A", **tab}, {"name": "B", **tab}],
        }

        review = asyncio.run(agent.review_sheet_discovery_context(evidence))

        self.assertEqual(review["tabs"], [{"name": "A"}])
        self.assertNotIn("tabs", review["sourceNote"])

    def test_missing_agent_capabilities_are_captured_as_development_ideas(self):
        instruction = AgentEngine().load_system_instruction()

        self.assertIn("henüz mevcut olmadığını", instruction)
        self.assertIn("record_development_idea aracına", instruction)
        self.assertIn("tamamlanmış ya da gece uygulanacağı sözü verme", instruction)


if __name__ == "__main__":
    unittest.main()
