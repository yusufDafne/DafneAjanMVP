import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from fastapi.testclient import TestClient

import main


class AdminAccessTests(unittest.TestCase):
    def client_for(self, address: str) -> TestClient:
        return TestClient(main.app, client=(address, 50000))

    def test_non_admin_cannot_read_system_or_scheduled_mail_data(self):
        client = self.client_for("192.168.1.55")
        for endpoint in (
            "/api/status",
            "/api/development-ideas",
            "/api/development-reviews",
            "/api/agentic-plans",
            "/api/maintenance",
            "/api/gemini/models",
            "/api/directives",
            "/api/escalations",
            "/api/gmail/drafts",
        ):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(client.get(endpoint).status_code, 403)

    def test_non_admin_cannot_change_system_configuration_or_send_scheduled_drafts(self):
        client = self.client_for("192.168.1.55")
        self.assertEqual(
            client.put(
                "/api/directives/CONSTITUTION.md",
                json={"content": "not allowed"},
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                "/api/clasp/deploy",
                json={"approved": True},
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                "/api/gmail/drafts/example/send",
                json={"approval_id": "example", "approved": True},
            ).status_code,
            403,
        )

    def test_forwarded_header_cannot_impersonate_admin(self):
        client = self.client_for("192.168.1.55")
        response = client.get(
            "/api/status",
            headers={"X-Forwarded-For": "192.168.1.54"},
        )
        self.assertEqual(response.status_code, 403)

    def test_public_dashboard_omits_admin_panel_and_shows_mascot(self):
        response = self.client_for("192.168.1.55").get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-admin="false"', response.text)
        self.assertNotIn("id=\"scheduledMailDrafts\"", response.text)
        self.assertNotIn("id=\"trace\"", response.text)
        self.assertIn('id="mascot"', response.text)
        self.assertIn('id="maintenanceNotice"', response.text)
        self.assertEqual(
            self.client_for("192.168.1.55").get(
                "/api/maintenance/status"
            ).status_code,
            200,
        )

    def test_admin_ip_receives_metrics_panel_and_can_read_system_status(self):
        client = self.client_for("192.168.1.54")
        page = client.get("/")
        self.assertIn('data-admin="true"', page.text)
        self.assertIn("id=\"scheduledMailDrafts\"", page.text)
        with patch.object(main.gas, "call", new=AsyncMock(return_value={"ok": True})):
            response = client.get("/api/status")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["gas"]["ok"])
        self.assertIn("usage", response.json())
        self.assertIn("geminiLast24Hours", response.json()["usage"])
        self.assertIn("chatByIp", response.json()["usage"])

    def test_non_admin_chat_response_does_not_include_internal_trace(self):
        client = self.client_for("192.168.1.55")
        with (
            patch.object(
                main.agent,
                "chat",
                new=AsyncMock(
                    return_value={
                        "answer": "C:\\repo\\dosya.xlsx için Merhaba.",
                        "trace": [{"tool": "internal_tool"}],
                    }
                ),
            ),
            patch.object(main.client_usage_store, "record"),
        ):
            response = client.post("/api/chat", json={"message": "Merhaba"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "[dizin gizli] için Merhaba."})


if __name__ == "__main__":
    unittest.main()
