import base64
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_missing_agent_capabilities_are_captured_as_development_ideas(self):
        instruction = AgentEngine().load_system_instruction()

        self.assertIn("henüz mevcut olmadığını", instruction)
        self.assertIn("record_development_idea aracına", instruction)
        self.assertIn("tamamlanmış ya da gece uygulanacağı sözü verme", instruction)


if __name__ == "__main__":
    unittest.main()
