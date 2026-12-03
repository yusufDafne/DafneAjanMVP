import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from fastapi.testclient import TestClient

import nora.api.app as main
from nora.modules.administration.maintenance_mode import MaintenanceStore


class MaintenanceStoreTests(unittest.TestCase):
    def test_manual_maintenance_persists_until_disabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "maintenance.sqlite3"
            store = MaintenanceStore(path)

            active = store.set_manual(True, "Nora bakımda.")
            restarted = MaintenanceStore(path).status()

            self.assertTrue(active["active"])
            self.assertEqual(active["source"], "manual")
            self.assertTrue(restarted["active"])
            self.assertEqual(restarted["message"], "Nora bakımda.")
            self.assertFalse(store.set_manual(False)["active"])

    def test_scheduled_window_activates_and_expires_at_its_boundaries(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MaintenanceStore(Path(temporary) / "maintenance.sqlite3")
            start = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
            end = start + timedelta(hours=1)
            store.add_window(start, end, "Planlı bakım.")

            before = store.status(start.timestamp() - 1)
            active = store.status(start.timestamp())
            after = store.status(end.timestamp())

            self.assertFalse(before["active"])
            self.assertTrue(active["active"])
            self.assertEqual(active["source"], "scheduled")
            self.assertEqual(active["message"], "Planlı bakım.")
            self.assertFalse(after["active"])

    def test_scheduled_window_requires_timezone_and_positive_duration(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MaintenanceStore(Path(temporary) / "maintenance.sqlite3")
            start = datetime(2026, 11, 30, 12, 0)

            with self.assertRaisesRegex(ValueError, "timezone"):
                store.add_window(start, start + timedelta(hours=1))
            with self.assertRaisesRegex(ValueError, "after"):
                store.add_window(
                    start.replace(tzinfo=timezone.utc),
                    start.replace(tzinfo=timezone.utc),
                )

    def test_cancelled_window_never_activates(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MaintenanceStore(Path(temporary) / "maintenance.sqlite3")
            start = datetime.now(timezone.utc) - timedelta(minutes=1)
            end = start + timedelta(hours=1)
            window = store.add_window(start, end)

            self.assertTrue(store.cancel_window(window["id"]))
            self.assertFalse(store.status()["active"])
            self.assertFalse(store.cancel_window(window["id"]))

    def test_manual_modes_require_active_maintenance_in_work_hours(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MaintenanceStore(Path(temporary) / "maintenance.sqlite3")
            work_hour = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc).timestamp()

            with self.assertRaisesRegex(ValueError, "maintenance"):
                store.set_mode("discovery", True)

            store.set_manual(True)
            discovery = store.set_mode("discovery", True)
            ideas = store.set_mode("idea", True)
            self.assertTrue(discovery["discoveryEnabled"])
            self.assertTrue(ideas["ideaEnabled"])

            closed = store.set_manual(False)
            self.assertFalse(closed["discoveryEnabled"])
            self.assertFalse(closed["ideaEnabled"])

    def test_off_hours_keeps_discovery_and_idea_active_after_maintenance_closes(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = MaintenanceStore(Path(temporary) / "maintenance.sqlite3")
            night = datetime(2026, 12, 3, 20, 0, tzinfo=timezone.utc).timestamp()

            store.set_manual(True)
            store.set_mode("discovery", True)
            closed = store.set_manual(False)
            night_status = store.status(night)

            self.assertTrue(night_status["offHours"])
            self.assertTrue(night_status["discoveryEnabled"])
            self.assertTrue(night_status["ideaEnabled"])


class MaintenanceAPITests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = MaintenanceStore(Path(self.temporary.name) / "maintenance.sqlite3")
        self.store.set_manual(True, "Nora geçici bakımda.")
        self.services = main.app.state.services
        self.patcher = patch.object(
            self.services,
            "maintenance_store",
            self.store,
        )
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temporary.cleanup()

    @staticmethod
    def client(address):
        return TestClient(main.app, client=(address, 50000))

    def test_public_chat_gets_maintenance_message_without_calling_agent(self):
        client = self.client("192.168.1.55")
        with (
            patch.object(self.services.agent, "chat", new=AsyncMock()) as agent_chat,
            patch.object(self.services.client_usage_store, "record") as record_usage,
        ):
            response = client.post("/api/v1/chat", json={"message": "Merhaba"})

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json(),
            {"maintenance": True, "answer": "Nora geçici bakımda."},
        )
        agent_chat.assert_not_awaited()
        record_usage.assert_called_once_with(
            "192.168.1.55",
            len("Merhaba"),
            len("Nora geçici bakımda."),
        )

    def test_admin_can_still_use_chat_and_manage_maintenance(self):
        client = self.client("192.168.1.54")
        with (
            patch.object(
                self.services.agent,
                "chat",
                new=AsyncMock(return_value={"answer": "Yönetici erişimi."}),
            ) as agent_chat,
            patch.object(self.services.client_usage_store, "record"),
            patch.object(
                type(self.services.agent.model_router),
                "has_enabled_models",
                new_callable=PropertyMock,
                return_value=True,
            ),
        ):
            response = client.post("/api/v1/chat", json={"message": "Durum?"})

        self.assertEqual(response.status_code, 200)
        agent_chat.assert_awaited_once()
        self.assertEqual(client.get("/api/v1/maintenance").status_code, 200)

    def test_chat_is_unavailable_when_no_ai_models_are_enabled(self):
        client = self.client("192.168.1.54")
        with (
            patch.object(self.services.agent, "chat", new=AsyncMock()) as agent_chat,
            patch.object(self.services.client_usage_store, "record") as record_usage,
            patch.object(
                type(self.services.agent.model_router),
                "has_enabled_models",
                new_callable=PropertyMock,
                return_value=False,
            ),
        ):
            response = client.post("/api/v1/chat", json={"message": "Merhaba"})

        self.assertEqual(response.status_code, 503)
        self.assertTrue(response.json()["aiUnavailable"])
        agent_chat.assert_not_awaited()
        record_usage.assert_called_once()

    def test_public_status_reports_maintenance_message(self):
        response = self.client("192.168.1.55").get("/api/v1/maintenance/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"active": True, "message": "Nora geçici bakımda."},
        )

    def test_admin_can_schedule_and_cancel_a_window(self):
        client = self.client("192.168.1.54")
        start = datetime.now(timezone.utc) + timedelta(hours=1)
        end = start + timedelta(hours=1)

        scheduled = client.post(
            "/api/v1/maintenance/windows",
            json={
                "starts_at": start.isoformat(),
                "ends_at": end.isoformat(),
                "message": "Planlı kontrol.",
            },
        )

        self.assertEqual(scheduled.status_code, 201)
        window_id = scheduled.json()["id"]
        self.assertTrue(
            any(
                window["id"] == window_id
                for window in scheduled.json()["windows"]
            )
        )
        cancelled = client.delete(f"/api/v1/maintenance/windows/{window_id}")
        self.assertEqual(cancelled.status_code, 200)
        self.assertFalse(
            any(
                window["id"] == window_id
                for window in cancelled.json()["windows"]
            )
        )

    def test_only_admin_can_schedule_maintenance(self):
        client = self.client("192.168.1.55")
        response = client.put(
            "/api/v1/maintenance/manual",
            json={"enabled": False},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(client.get("/api/v1/maintenance").status_code, 403)
        self.assertEqual(client.get("/api/v1/development-reviews").status_code, 403)

    def test_admin_can_toggle_discovery_and_idea_modes(self):
        client = self.client("192.168.1.54")
        discovery = client.put(
            "/api/v1/maintenance/mode",
            json={"mode": "discovery", "enabled": True},
        )
        idea = client.put(
            "/api/v1/maintenance/mode",
            json={"mode": "idea", "enabled": True},
        )

        self.assertEqual(discovery.status_code, 200)
        self.assertTrue(discovery.json()["manualDiscoveryEnabled"])
        self.assertTrue(discovery.json()["discoveryEnabled"])
        self.assertEqual(idea.status_code, 200)
        self.assertTrue(idea.json()["manualIdeaEnabled"])
        self.assertTrue(idea.json()["ideaEnabled"])


if __name__ == "__main__":
    unittest.main()
