import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from fastapi.testclient import TestClient

import nora.modules.contacts.contact_store as contact_store
import nora.api.app as main
import nora.api.routes.admin as admin_routes
import nora.api.routes.chat as chat_routes
from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.conversations.capability_store import AgentCapabilityStore
from nora.modules.planning.development_backlog import DevelopmentIdeaStore


class AdminAccessTests(unittest.TestCase):
    def client_for(self, address: str) -> TestClient:
        return TestClient(main.app, client=(address, 50000))

    @property
    def services(self):
        return main.app.state.services

    def test_non_admin_cannot_read_system_or_scheduled_mail_data(self):
        client = self.client_for("192.168.1.55")
        for endpoint in (
            "/api/v1/status",
            "/api/v1/development-ideas",
            "/api/v1/development-reviews",
            "/api/v1/agentic-plans",
            "/api/v1/review-plan-feed",
            "/api/v1/maintenance",
            "/api/v1/claude/models",
            "/api/v1/directives",
            "/api/v1/escalations",
            "/api/v1/gmail/drafts",
            "/api/v1/gmail/requests",
            "/api/v1/gmail/requests/message-1",
            "/api/v1/admin/plans",
            "/api/v1/admin/sheets",
            "/api/v1/admin/contacts",
            "/api/v1/admin/operations",
            "/api/v1/admin/work-items/development-review/latest",
            "/api/v1/admin/claude/recent-calls",
            "/api/v1/admin/ai/recent-calls",
            "/api/v1/admin/ai-providers",
            "/api/v1/admin/turns",
            "/api/v1/admin/regressions",
        ):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(client.get(endpoint).status_code, 403)

    def test_chat_feedback_is_public_but_session_bound(self):
        client = self.client_for("192.168.1.55")
        store = SimpleNamespace(record_feedback=lambda turn_id, session_id, rating, note: session_id == "mine")
        with patch.object(chat_routes, "TurnSignalStore", return_value=store):
            ok = client.post("/api/v1/chat/feedback", json={"turnId": 3, "sessionId": "mine", "rating": "down"})
            other = client.post("/api/v1/chat/feedback", json={"turnId": 3, "sessionId": "theirs", "rating": "up"})
            bad = client.post("/api/v1/chat/feedback", json={"turnId": 3, "sessionId": "mine", "rating": "meh"})
        self.assertEqual((ok.status_code, other.status_code, bad.status_code), (200, 404, 422))

    def test_feedback_buttons_only_on_model_answers(self):
        script = (Path(main.__file__).resolve().parents[1] / "web" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertEqual(script.count("createFeedbackControls(data.turnId)"), 1)
        self.assertIn("if (data.turnId && !(data.pendingEmails || []).length && !data.pendingChoice)", script)

    def test_admin_review_plan_feed_labels_sources_and_status(self):
        client = self.client_for("192.168.1.54")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = root / "workspace"
            workspace_plans = workspace / "agentic_plans"
            sheet_plans = root / "AgentPlans"
            workspace_plans.mkdir(parents=True)
            sheet_plans.mkdir()
            (workspace_plans / "2026-12-03-email-gap-plan.md").write_text(
                "# Access gap\n\n**Tarih:** 2026-12-03\n"
                "**Kaynak:** Kurum içi gelen e-posta\n",
                encoding="utf-8",
            )
            (sheet_plans / "sheet-finding.md").write_text(
                "# Sheet structure\n\n**Tarih:** 2026-12-02\n",
                encoding="utf-8",
            )
            (sheet_plans / "UygulananPlanlar.md").write_text(
                "# Verified history\n\nImplemented plan.\n",
                encoding="utf-8",
            )
            review = {
                "run_date": "2026-12-01",
                "status": "COMPLETED",
                "report": "Review report",
                "model_name": "test-model",
                "idea_model": "gemini-3.1-flash-lite",
                "idea_count": 1,
                "ideas": [{"id": "2026-12-01-00-review", "title": "Idea"}],
                "source": "ai-generated",
                "idea_status": "OPEN",
                "description": "A generated technical idea.",
                "review_status": "COMPLETED",
                "filename": "2026-12-01-00-review.md",
            }
            with (
                patch.object(admin_routes, "WORKSPACE_DIR", workspace),
                patch.object(
                    admin_routes,
                    "settings",
                    SimpleNamespace(project_root=root),
                ),
                patch.object(
                    self.services.agent.development_ideas,
                    "review_history",
                    return_value=[review],
                ),
            ):
                response = client.get("/api/v1/review-plan-feed")

        self.assertEqual(response.status_code, 200)
        items = response.json()["items"]
        self.assertEqual(len(items), 4)
        by_title = {item["title"]: item for item in items}
        self.assertEqual(
            by_title["Idea"]["type"],
            "review",
        )
        self.assertEqual(by_title["Idea"]["status"], "OPEN")
        self.assertEqual(
            by_title["Idea"]["ideaModel"],
            "gemini-3.1-flash-lite",
        )
        self.assertIn("A generated technical idea.", by_title["Idea"]["content"])
        self.assertEqual(
            by_title["Access gap"]["source"],
            "Kurum içi gelen e-posta",
        )
        self.assertEqual(by_title["Access gap"]["status"], "PENDING_REVIEW")
        self.assertEqual(
            by_title["Sheet structure"]["source"],
            "Sheet keşfi / veri kalitesi",
        )
        self.assertEqual(by_title["UygulananPlanlar.md"]["status"], "ARCHIVE")

    def test_non_admin_cannot_change_system_configuration_or_send_scheduled_drafts(self):
        client = self.client_for("192.168.1.55")
        self.assertEqual(
            client.put(
                "/api/v1/directives/CONSTITUTION.md",
                json={"content": "not allowed"},
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                "/api/v1/clasp/deploy",
                json={"approved": True},
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                "/api/v1/gmail/drafts/example/send",
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                "/api/v1/gmail/requests/message-1/reply",
                json={"subject": "Re: Test", "body": "Yanıt"},
            ).status_code,
            403,
        )
        self.assertEqual(
            client.post(
                "/api/v1/gmail/requests/message-1/dismiss",
            ).status_code,
            403,
        )
        self.assertEqual(client.post("/api/v1/gmail/scan").status_code, 403)
        for endpoint, payload in (
            (
                "/api/v1/admin/plans",
                {
                    "title": "Plan",
                    "rationale": "Amaç",
                    "bounded_scope": "Kapsam",
                    "acceptance_criteria": ["Test"],
                },
            ),
            ("/api/v1/admin/ideas", {"title": "Fikir", "description": "Açıklama"}),
            (
                "/api/v1/admin/sheets",
                {
                    "spreadsheet_id": "abcdefghijklmnopqrstuvwx1234567890",
                    "description": "Amaç",
                },
            ),
            (
                "/api/v1/admin/contacts",
                {
                    "contacts": [
                        {
                            "display_name": "Ayşe Demir",
                            "email": "ayse.demir@dafneconstruction.com",
                        }
                    ]
                },
            ),
        ):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(
                    client.post(endpoint, json=payload).status_code,
                    403,
                )

    def test_forwarded_header_cannot_impersonate_admin(self):
        client = self.client_for("192.168.1.55")
        response = client.get(
            "/api/v1/status",
            headers={"X-Forwarded-For": "192.168.1.54"},
        )
        self.assertEqual(response.status_code, 403)

    def test_api_v1_uses_request_ids_and_has_no_unversioned_routes(self):
        client = self.client_for("192.168.1.55")
        response = client.post(
            "/api/v1/chat",
            json={},
            headers={"X-Request-ID": "contract-test-42"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.headers["X-Request-ID"], "contract-test-42")
        self.assertEqual(response.json()["requestId"], "contract-test-42")
        self.assertEqual(
            response.json()["error"]["code"],
            "validation_error",
        )
        self.assertEqual(client.post("/api/chat", json={}).status_code, 404)

    def test_public_dashboard_omits_admin_panel_and_shows_mascot(self):
        response = self.client_for("192.168.1.55").get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn('data-admin="false"', response.text)
        self.assertIn('src="/static/dafne-logo-mark.jpg"', response.text)
        self.assertNotIn("id=\"scheduledMailDrafts\"", response.text)
        self.assertNotIn("id=\"mailRequestHistory\"", response.text)
        self.assertNotIn("id=\"scanMailNow\"", response.text)
        self.assertNotIn("id=\"trace\"", response.text)
        self.assertIn('id="desktopMascot"', response.text)
        self.assertIn('id="mobileMascot"', response.text)
        self.assertIn('id="maintenanceNotice"', response.text)
        self.assertIn('href="/static/agent-avatar.svg"', response.text)
        logo = self.client_for("192.168.1.55").get("/static/dafne-logo-mark.jpg")
        self.assertEqual(logo.status_code, 200)
        self.assertTrue(logo.headers["content-type"].startswith("image/jpeg"))
        favicon = self.client_for("192.168.1.55").get("/static/agent-avatar.svg")
        self.assertEqual(favicon.status_code, 200)
        self.assertIn("<svg", favicon.text)
        self.assertEqual(
            self.client_for("192.168.1.55").get(
                "/api/v1/maintenance/status"
            ).status_code,
            200,
        )
        self.assertNotIn('id="adminPlanForm"', response.text)
        self.assertNotIn('id="adminSheetForm"', response.text)

    def test_admin_ip_receives_metrics_panel_and_can_read_system_status(self):
        client = self.client_for("192.168.1.54")
        page = client.get("/")
        self.assertIn('data-admin="true"', page.text)
        self.assertIn("id=\"scheduledMailDrafts\"", page.text)
        self.assertIn("id=\"mailRequestHistory\"", page.text)
        self.assertIn("id=\"scanMailNow\"", page.text)
        self.assertIn("id=\"system\"", page.text)
        self.assertIn("İncele", page.text)
        self.assertLess(
            page.text.index("Gelen posta kontrolü ve inceleme"),
            page.text.index("Sistem Özeti"),
        )
        self.assertLess(
            page.text.index("Son 24 saat AI kullanımı"),
            page.text.index("Nora'nın hafızası ve tanıdığı tablolar"),
        )
        self.assertLess(
            page.text.index("Sistem Özeti"),
            page.text.index("İncelemeler ve Öneri Planları"),
        )
        self.assertLess(
            page.text.index("İncelemeler ve Öneri Planları"),
            page.text.index("Nora'yı besle"),
        )
        self.assertLess(
            page.text.index("Son 24 saat AI kullanımı"),
            page.text.index("Son 50 AI API isteği"),
        )
        self.assertIn('id="operationActivityFeed"', page.text)
        self.assertIn("Nora'nın zihni", page.text)
        self.assertIn("id=\"mailDraftCard\"", page.text)
        self.assertIn('id="adminPlanForm"', page.text)
        self.assertIn('id="adminSheetForm"', page.text)
        self.assertIn('id="sheetDiscoveryAiIntensity"', page.text)
        self.assertIn('id="sheetDiscoveryOverview"', page.text)
        self.assertIn('id="aiProviderCard"', page.text)
        self.assertIn('id="claudeModelChoices"', page.text)
        self.assertIn('id="geminiEnabled"', page.text)
        self.assertIn('id="geminiModelChoices"', page.text)
        client_usage = {
            "recent": [{"ip": "192.168.1.54"}, {"ip": "192.168.1.55"}],
            "mostActive": [{"ip": "192.168.1.54"}, {"ip": "192.168.1.55"}],
            "retention": "IP usage only",
        }
        with (
            patch.object(admin_routes.gas, "call", new=AsyncMock(return_value={"ok": True})),
            patch.object(
                self.services.agent.model_router,
                "recent_calls",
                return_value=[{
                    "id": 1,
                    "model": "claude-haiku-5-5",
                    "requestedAt": 1780304400.0,
                    "inputTokens": 12,
                    "outputTokens": 8,
                    "tokens": 20,
                    "clientIp": "192.0.1.10",
                }],
            ) as recent_calls,
            patch.object(
                self.services.client_usage_store,
                "summary",
                return_value=client_usage,
            ),
        ):
            response = client.get("/api/v1/status")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["gas"]["ok"])
        self.assertIn("usage", response.json())
        self.assertIn("aiLast24Hours", response.json()["usage"])
        self.assertIn("aiRecentCalls", response.json()["usage"])
        self.assertIn("claudeLast24Hours", response.json()["usage"])
        self.assertEqual(
            response.json()["usage"]["claudeRecentCalls"][0]["model"],
            "claude-haiku-5-5",
        )
        recent_calls.assert_called_once_with(limit=50)
        self.assertIn("chatByIp", response.json()["usage"])
        self.assertEqual(
            [item["ip"] for item in response.json()["usage"]["chatByIp"]["recent"]],
            ["192.168.1.55"],
        )

    def test_admin_can_read_last_50_claude_calls(self):
        client = self.client_for("192.168.1.54")
        calls = [{
            "id": 1,
            "model": "claude-haiku-5-5",
            "requestedAt": 1780304400.0,
            "inputTokens": 12,
            "outputTokens": 8,
            "tokens": 20,
        }]
        with patch.object(
            self.services.agent.model_router,
            "recent_calls",
            return_value=calls,
        ) as recent_calls:
            response = client.get("/api/v1/admin/claude/recent-calls")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"calls": calls})
        recent_calls.assert_called_once_with(
            limit=50,
            since_seconds=24 * 60 * 60,
            include_response_content=False,
        )

    def test_admin_can_read_and_update_ai_provider_settings(self):
        client = self.client_for("192.168.1.54")
        config = {
            "aiAvailable": True,
            "claude": {"configured": True, "enabled": True, "models": []},
            "gemini": {
                "configured": False,
                "enabled": False,
                "modelIds": [],
                "modelId": None,
                "models": [],
            },
        }
        with (
            patch.object(
                self.services.agent.model_router,
                "provider_configuration",
                return_value=config,
            ) as get_settings,
            patch.object(
                self.services.agent.model_router,
                "update_provider_configuration",
                return_value=config,
            ) as update_settings,
        ):
            response = client.get("/api/v1/admin/ai-providers")
            updated = client.put(
                "/api/v1/admin/ai-providers",
                json={
                    "enabledClaudeModels": ["claude-haiku-5-5"],
                    "geminiEnabled": False,
                    "geminiEnabledModelIds": ["gemini-3.1-flash-lite"],
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), config)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json(), config)
        get_settings.assert_called_once_with()
        update_settings.assert_called_once_with(
            enabled_claude_models=["claude-haiku-5-5"],
            gemini_enabled=False,
            gemini_model_ids=["gemini-3.1-flash-lite"],
            routing=None,
            escalate_on_signal=None,
            escalation_model=None,
        )

    def test_admin_can_select_discovery_intensity_and_invalid_values_are_rejected(self):
        client = self.client_for("192.168.1.54")
        with patch.object(
            self.services.work_queue,
            "enqueue",
            return_value=SimpleNamespace(id="job-1", status="queued"),
        ) as enqueue:
            response = client.post(
                "/api/v1/sheet-discovery/run"
                "?ai_review=true&ai_intensity=high"
            )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(enqueue.call_args.args[1]["aiIntensity"], "high")

        invalid = client.post(
            "/api/v1/sheet-discovery/run?ai_intensity=unbounded"
        )
        self.assertEqual(invalid.status_code, 422)
        status = client.get("/api/v1/sheet-discovery")
        self.assertEqual(status.status_code, 200)
        self.assertIn("discoveryMetrics", status.json())
        self.assertIn("nextManualStrategy", status.json())
        self.assertIn("localUsage", status.json())

    def test_admin_can_read_inbound_mail_request_history(self):
        client = self.client_for("192.168.1.54")
        request = {
            "message_id": "mail-1",
            "from_name": "Yusuf",
            "from_email": "yusufakcakaya@dafneconstruction.com",
            "subject": "Rapor",
            "received_at": "2026-06-01T10:00:00Z",
            "mail_status": "DRAFTED",
            "work_status": "REPLIED",
            "deferred_reason": None,
            "next_process_at": None,
            "acknowledgement_status": "NOT_REQUIRED",
            "acknowledged_at": None,
            "started_at": 1780304400.0,
            "completed_at": 1780304460.0,
            "outcome": "internal_reply_sent",
            "body": "must not be exposed",
        }
        with patch.object(
            self.services.scheduled_mail_store,
            "list_inbound_requests",
            return_value=[request],
        ):
            response = client.get("/api/v1/gmail/requests")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(len(body["requests"]), 1)
        self.assertEqual(body["requests"][0]["status"], "REPLIED")
        self.assertIsNotNone(body["requests"][0]["startedAt"])
        self.assertIsNotNone(body["requests"][0]["completedAt"])
        self.assertNotIn("body", body["requests"][0])

    def test_admin_can_request_manual_mail_scan(self):
        client = self.client_for("192.168.1.54")
        result = {
            "status": "scanned",
            "requestStatus": "started",
            "internal": 1,
            "external": 0,
        }
        with patch.object(
            self.services.morning_mail_worker,
            "request_manual_scan",
            new=AsyncMock(return_value=result),
        ) as scan:
            response = client.post("/api/v1/gmail/scan")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        scan.assert_awaited_once()

    def test_admin_hints_require_registered_source_and_feed_knowledge_list(self):
        client = self.client_for("192.168.1.54")
        spreadsheet_id = "S" * 24
        store = SimpleNamespace(
            add_hint=lambda sid, text, tab=None, review_after_days=None: 7,
            source_depth=lambda sid: 3,
            list_notes=lambda **filters: [{"id": 7, "kind": "hint"}],
        )
        with (
            patch("nora.api.routes.admin.KnowledgeStore", return_value=store),
            patch.object(
                self.services.agent.admin_registry,
                "get_sheet",
                side_effect=lambda sid: {"spreadsheetId": sid} if sid == spreadsheet_id else None,
            ),
        ):
            ok = client.post("/api/v1/admin/hints", json={
                "spreadsheetId": spreadsheet_id, "text": "Önce Puantaj", "tab": "Puantaj",
            })
            missing = client.post("/api/v1/admin/hints", json={
                "spreadsheetId": "X" * 24, "text": "x",
            })
            knowledge = client.get(f"/api/v1/admin/knowledge?spreadsheetId={spreadsheet_id}")
            denied = self.client_for("192.168.1.55").post("/api/v1/admin/hints", json={
                "spreadsheetId": spreadsheet_id, "text": "x",
            })

        self.assertEqual(ok.json(), {"noteId": 7})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(knowledge.json()["depth"], 3)
        self.assertEqual(denied.status_code, 403)

    def test_admin_can_list_agent_runs_and_their_exchanges(self):
        client = self.client_for("192.168.1.54")
        ledger = SimpleNamespace(
            recent=lambda **filters: [{"run_id": "r1", "kind": filters["kind"]}],
            exchanges=lambda run_id: [{"run_id": run_id, "provider": "gemini"}],
        )
        with patch("nora.api.routes.admin.AgentRunLedger", return_value=ledger):
            runs = client.get("/api/v1/admin/runs?kind=idea_generation")
            exchanges = client.get("/api/v1/admin/runs/r1/exchanges")
            denied = self.client_for("192.168.1.55").get("/api/v1/admin/runs")

        self.assertEqual(runs.json()["runs"][0]["kind"], "idea_generation")
        self.assertEqual(exchanges.json()["exchanges"][0]["provider"], "gemini")
        self.assertEqual(denied.status_code, 403)

    def test_admin_can_review_safe_operation_history_and_stale_mail_status(self):
        client = self.client_for("192.168.1.54")
        response_queries = []

        def recent_api_responses(**filters):
            response_queries.append(filters)
            return [{"response": {"status": "error"}}]

        operation_store = SimpleNamespace(
            summary=lambda **_: {
                "total": 5,
                "failed": 1,
                "byOperation": [{
                    "component": "worker",
                    "operation": "heartbeat",
                    "total": 4,
                    "failed": 0,
                    "lastOccurredAt": time.time(),
                }],
            },
            recent=lambda **_: [{
                "occurredAt": 1780304400.0,
                "component": "gas",
                "operation": "sheets.metadata",
                "status": "failed",
                "durationMs": 60000,
                "errorType": "ReadTimeout",
                "errorCode": None,
                "httpStatus": None,
                "correlationId": "request-1",
                "resourceId": "abcdefghijklmnopqrstuvwx1234567890",
            }],
            recent_api_responses=recent_api_responses,
        )
        with (
            patch(
                "nora.api.routes.admin.OperationEventStore",
                return_value=operation_store,
            ),
            patch.object(
                self.services.scheduled_mail_store,
                "stale_processing_summary",
                return_value={
                    "processingCount": 1,
                    "staleCount": 1,
                    "oldestStaleSeconds": 3600,
                    "staleAfterSeconds": 900,
                },
            ),
            patch.object(
                self.services.scheduled_mail_store,
                "status",
                return_value={
                    "processingCounts": {"QUEUED": 2, "FAILED": 1},
                    "retryingRequestCount": 1,
                    "nextRetryAt": 1780304700.0,
                },
            ),
        ):
            response = client.get("/api/v1/admin/operations?hours=12&status=failed")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["events"][0]["errorType"], "ReadTimeout")
        self.assertEqual(body["workerHeartbeat"]["status"], "healthy")
        self.assertEqual(body["inboundMailProcessing"]["staleCount"], 1)
        self.assertEqual(body["mailQueue"]["processingCounts"]["QUEUED"], 2)
        self.assertEqual(body["mailQueue"]["retryingRequestCount"], 1)
        self.assertFalse(body["mailQueue"]["workerRunning"])
        self.assertEqual(body["retentionDays"], 90)
        self.assertEqual(body["apiResponseRetentionDays"], 60)
        self.assertNotIn("apiResponses", body)
        self.assertNotIn("body", body["events"][0])

        with patch(
            "nora.api.routes.admin.OperationEventStore",
            return_value=operation_store,
        ):
            response = client.get(
                "/api/v1/admin/operations?"
                "includeResponses=true&responseHours=48&responseStatus=failed&"
                "responseOperation=sheets.metadata"
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["apiResponses"][0]["response"]["status"], "error")
        self.assertEqual(
            response_queries[-1],
            {
                "limit": 100,
                "since_seconds": 48 * 60 * 60,
                "status": "failed",
                "operation": "sheets.metadata",
            },
        )

    def test_admin_can_opt_in_to_ai_response_history(self):
        client = self.client_for("192.168.1.54")
        with patch.object(
            self.services.agent.model_router,
            "recent_calls",
            return_value=[{"responseContent": '{"content":[]}'}],
        ) as recent_calls:
            response = client.get(
                "/api/v1/admin/ai/recent-calls?"
                "hours=48&includeResponseContent=true"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["calls"][0]["responseContent"],
            '{"content":[]}',
        )
        recent_calls.assert_called_once_with(
            limit=50,
            since_seconds=48 * 60 * 60,
            include_response_content=True,
        )

    def test_admin_sheet_directory_returns_only_the_five_most_recent_entries(self):
        client = self.client_for("192.168.1.54")
        with tempfile.TemporaryDirectory() as temporary:
            registry = AdminRegistryStore(Path(temporary) / "registry.sqlite3")
            with patch(
                "nora.modules.administration.admin_registry.time.time",
                side_effect=range(100, 106),
            ):
                for index in range(6):
                    registry.register_sheet(
                        f"sheet-identifier-{index:012d}",
                        f"Sheet {index}",
                        "Test",
                    )

            with patch.object(self.services.agent, "admin_registry", registry):
                response = client.get("/api/v1/admin/sheets")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [sheet["displayName"] for sheet in response.json()["sheets"]],
            ["Sheet 5", "Sheet 4", "Sheet 3", "Sheet 2", "Sheet 1"],
        )

    def test_non_admin_chat_response_does_not_include_internal_trace(self):
        client = self.client_for("192.168.1.55")
        with (
            patch.object(
                self.services.agent,
                "chat",
                new=AsyncMock(
                    return_value={
                        "answer": "C:\\repo\\dosya.xlsx için Merhaba.",
                        "trace": [{"tool": "internal_tool"}],
                    }
                ),
            ),
            patch.object(self.services.client_usage_store, "record"),
            patch.object(
                type(self.services.agent.model_router),
                "has_enabled_models",
                new_callable=PropertyMock,
                return_value=True,
            ),
        ):
            response = client.post("/api/v1/chat", json={"message": "Merhaba"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "[dizin gizli] için Merhaba.",
                                           "answerHtml": "<p>[dizin gizli] için Merhaba.</p>"})

    def test_admin_management_routes_persist_validated_records(self):
        client = self.client_for("192.168.1.54")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            admin_registry = AdminRegistryStore(root / "admin.sqlite3")
            capabilities = AgentCapabilityStore(root / "admin.sqlite3")
            ideas = DevelopmentIdeaStore(root / "agentic_reviews")
            contacts_db = root / "contacts.sqlite3"
            with (
                patch.object(self.services.agent, "admin_registry", admin_registry),
                patch.object(self.services.agent, "capability_store", capabilities),
                patch.object(self.services.agent, "development_ideas", ideas),
                patch.object(
                    admin_routes,
                    "register_internal_contacts",
                    side_effect=lambda entries: contact_store.register_internal_contacts(
                        entries,
                        contacts_db,
                    ),
                ),
                patch.object(
                    admin_routes,
                    "list_internal_contacts",
                    side_effect=lambda: contact_store.list_internal_contacts(
                        contacts_db,
                    ),
                ),
                patch.object(
                    admin_routes,
                    "remove_internal_contact",
                    side_effect=lambda email: contact_store.remove_internal_contact(
                        email,
                        contacts_db,
                    ),
                ),
                patch.object(
                    admin_routes.gas,
                    "call",
                    new=AsyncMock(
                        return_value={
                            "spreadsheetId": "abcdefghijklmnopqrstuvwx1234567890",
                            "spreadsheetName": "Otomatik bulunan tablo adı",
                            "tabs": [
                                {"name": "Data", "rows": 100, "columns": 10}
                            ],
                        }
                    ),
                ) as gas_call,
            ):
                plan = client.post(
                    "/api/v1/admin/plans",
                    json={
                        "title": "Günlük raporları geliştir",
                        "rationale": "Kontrollerin takibini kolaylaştır.",
                        "bounded_scope": "Yalnızca rapor görünümünü değiştir.",
                        "acceptance_criteria": ["Testler geçer"],
                    },
                )
                self.assertEqual(plan.status_code, 200)
                plan_id = plan.json()["plan"]["id"]
                self.assertEqual(
                    client.get("/api/v1/admin/plans").json()["plans"][0]["id"],
                    plan_id,
                )
                completed = client.post(
                    f"/api/v1/admin/plans/{plan_id}/complete",
                )
                self.assertEqual(completed.json()["plan"]["status"], "DONE")

                idea = client.post(
                    "/api/v1/admin/ideas",
                    json={"title": "Yeni rapor", "description": "Günlük özet ekle."},
                )
                self.assertEqual(idea.status_code, 200)
                self.assertEqual(idea.json()["idea"]["source"], "admin-panel")

                capability = client.post(
                    "/api/v1/admin/capabilities",
                    json={
                        "title": "Puantaj test analizi",
                        "domain": "puantaj",
                        "instructions": "Başlıkları doğrula, test verisini production diye sunma.",
                    },
                )
                self.assertEqual(capability.status_code, 200)
                capability_id = capability.json()["capability"]["id"]
                self.assertEqual(
                    capability.json()["capability"]["status"],
                    "ACTIVE",
                )
                proposal = capabilities.propose(
                    "Yeni rapor kuralı",
                    "puantaj",
                    "Onaydan sonra aktif edilecek.",
                )
                activated = client.post(
                    f"/api/v1/admin/capabilities/{proposal['id']}/activate",
                )
                self.assertEqual(activated.status_code, 200)
                self.assertEqual(
                    activated.json()["capability"]["status"],
                    "ACTIVE",
                )
                self.assertIn(
                    capability_id,
                    [
                        item["id"]
                        for item in client.get(
                            "/api/v1/admin/capabilities"
                        ).json()["capabilities"]
                    ],
                )

                spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
                sheet = client.post(
                    "/api/v1/admin/sheets",
                    json={
                        "spreadsheet_id": spreadsheet_id,
                        "description": "Yönetici analizleri için.",
                        "business_unit": "Puantaj",
                    },
                )
                self.assertEqual(sheet.status_code, 200)
                self.assertEqual(
                    sheet.json()["sheet"]["accessScope"],
                    "all_users",
                )
                self.assertEqual(
                    sheet.json()["sheet"]["displayName"],
                    "Otomatik bulunan tablo adı",
                )
                self.assertEqual(
                    sheet.json()["sheet"]["businessUnit"],
                    "Puantaj",
                )
                gas_call.assert_awaited_once_with(
                    "sheet_inspect_by_id",
                    {
                        "spreadsheetId": spreadsheet_id,
                        "approvedSpreadsheetIds": [spreadsheet_id],
                    },
                )
                gas_call.side_effect = RuntimeError("Sheet erişimi reddedildi")
                rejected_id = "zyxwvutsrqponmlkjihgfedcba987654"
                rejected = client.post(
                    "/api/v1/admin/sheets",
                    json={
                        "spreadsheet_id": rejected_id,
                        "description": "Doğrulama testi.",
                    },
                )
                self.assertEqual(rejected.status_code, 502)
                self.assertIsNone(admin_registry.get_sheet(rejected_id))

                gas_call.side_effect = None
                gas_call.return_value = {
                    "spreadsheetId": "different-id",
                    "spreadsheetName": "Başka dosya",
                    "tabs": [],
                }
                mismatched = client.post(
                    "/api/v1/admin/sheets",
                    json={
                        "spreadsheet_id": rejected_id,
                        "description": "Kimlik eşleşmesi testi.",
                    },
                )
                self.assertEqual(mismatched.status_code, 502)
                self.assertIsNone(admin_registry.get_sheet(rejected_id))

                contacts = client.post(
                    "/api/v1/admin/contacts",
                    json={
                        "contacts": [
                            {
                                "display_name": "Ayşe Demir",
                                "email": "ayse.demir@dafneconstruction.com",
                                "title": "Puantaj Yetkilisi",
                                "department": "Puantaj",
                                "work_areas": ["Mesai", "Puantaj"],
                                "is_temporary": True,
                            }
                        ]
                    },
                )
                self.assertEqual(contacts.status_code, 200)
                self.assertTrue(
                    any(
                        item["email"] == "ayse.demir@dafneconstruction.com"
                        and item["department"] == "Puantaj"
                        and item["isTemporary"] is True
                        for item in contacts.json()["contacts"]
                    )
                )
                removed_contact = client.delete(
                    "/api/v1/admin/contacts/ayse.demir%40dafneconstruction.com",
                )
                self.assertEqual(removed_contact.status_code, 200)

    def test_chat_response_redacts_admin_network_identifier_for_all_users(self):
        for address in ("192.168.1.54", "192.168.1.55"):
            client = self.client_for(address)
            with (
                patch.object(
                    self.services.agent,
                    "chat",
                    new=AsyncMock(
                        return_value={
                            "answer": "Erişim adresi 192.168.1.54",
                            "trace": [{"detail": "192.168.1.54"}],
                            "pendingEmails": [{"body": "192.168.1.54"}],
                        }
                    ),
                ),
                patch.object(self.services.client_usage_store, "record"),
                patch.object(
                    type(self.services.agent.model_router),
                    "has_enabled_models",
                    new_callable=PropertyMock,
                    return_value=True,
                ),
            ):
                response = client.post("/api/v1/chat", json={"message": "Selam"})
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("192.168.1.54", response.text)
            self.assertIn("[gizli erişim bilgisi]", response.text)


if __name__ == "__main__":
    unittest.main()
