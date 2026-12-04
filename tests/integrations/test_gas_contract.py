import asyncio
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.adapters.google_apps_script.mcp_bridge import GasClient
from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.platform.operation_log import OperationEventStore


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.status_code = 200
        self.text = json.dumps(payload)

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeAsyncClient:
    def __init__(self, response, error=None):
        self.response = response
        self.error = error
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def post(self, url, *, json):
        self.request = {"url": url, "json": json}
        if self.error is not None:
            raise self.error
        return self.response


class GasContractTests(unittest.TestCase):
    def setUp(self):
        # Gerçek .env'deki log anahtarı testleri etkilememeli.
        key_patch = patch(
            "nora.adapters.google_apps_script.mcp_bridge.GAS_LOG_SECRET_KEY", ""
        )
        key_patch.start()
        self.addCleanup(key_patch.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.operation_store = OperationEventStore(
            Path(self.temporary.name) / "operations.sqlite3"
        )

    def tearDown(self):
        self.temporary.cleanup()

    def test_request_uses_versioned_namespaced_envelope(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        client = FakeAsyncClient(
            FakeResponse({
                "version": 1,
                "requestId": "request-1",
                "status": "ok",
                "body": {"result": True},
                "error": None,
            })
        )
        with tempfile.TemporaryDirectory() as temporary:
            registry = AdminRegistryStore(f"{temporary}\\admin.sqlite3")
            registry.register_sheet(spreadsheet_id, "Satın Alma POG", "Test")
            with (
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                    "https://gas.example/exec",
                ),
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.GAS_SECRET_KEY",
                    "secret",
                ),
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                    return_value=SimpleNamespace(hex="request-1"),
                ),
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                    return_value=client,
                ) as async_client_factory,
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.AdminRegistryStore",
                    return_value=registry,
                ),
            ):
                result = asyncio.run(
                    GasClient(self.operation_store).call(
                        "procurement_get_latest",
                        {"spreadsheetId": spreadsheet_id},
                    )
                )

        self.assertEqual(result, {"result": True})
        self.assertEqual(
            async_client_factory.call_args.kwargs["timeout"],
            60.0,
        )
        self.assertEqual(
            client.request["json"],
            {
                "version": 1,
                "action": "sheets.procurement.latest",
                "requestId": "request-1",
                "params": {
                    "spreadsheetId": spreadsheet_id,
                    "approvedSpreadsheetIds": [spreadsheet_id],
                },
                "secret": "secret",
            },
        )

    def test_sheet_content_actions_reject_unregistered_ids(self):
        with tempfile.TemporaryDirectory() as temporary:
            registry = AdminRegistryStore(f"{temporary}\\admin.sqlite3")
            with patch(
                "nora.adapters.google_apps_script.mcp_bridge.AdminRegistryStore",
                return_value=registry,
            ), patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ):
                with self.assertRaisesRegex(ValueError, "allowlist"):
                    asyncio.run(
                        GasClient(self.operation_store).call(
                            "sheet_read_range",
                            {
                                "spreadsheetId": "unregistered-id",
                                "sheetName": "Data",
                                "rangeA1": "A1",
                            },
                        )
                    )

    def test_date_summary_uses_allowlisted_namespaced_action(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        client = FakeAsyncClient(
            FakeResponse({
                "version": 1,
                "requestId": "date-request",
                "status": "ok",
                "data": {"latestDate": "2026-11-24"},
            })
        )
        with tempfile.TemporaryDirectory() as temporary:
            registry = AdminRegistryStore(f"{temporary}\\admin.sqlite3")
            registry.register_sheet(spreadsheet_id, "Puantaj", "Test")
            with (
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                    "https://gas.example/exec",
                ),
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                    return_value=SimpleNamespace(hex="date-request"),
                ),
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                    return_value=client,
                ),
                patch(
                    "nora.adapters.google_apps_script.mcp_bridge.AdminRegistryStore",
                    return_value=registry,
                ),
            ):
                result = asyncio.run(
                    GasClient(self.operation_store).call(
                        "sheet_get_date_summary",
                        {
                            "spreadsheetId": spreadsheet_id,
                            "sheetName": "PUANTAJ",
                            "mode": "column_values",
                            "columnIndex": 1,
                        },
                    )
                )

        self.assertEqual(result["latestDate"], "2026-11-24")
        self.assertEqual(
            client.request["json"]["action"],
            "sheets.date_summary",
        )
        self.assertEqual(
            client.request["json"]["params"]["approvedSpreadsheetIds"],
            [spreadsheet_id],
        )

    def test_rejects_mismatched_response_and_structured_gas_error(self):
        client = FakeAsyncClient(
            FakeResponse({
                "version": 1,
                "requestId": "wrong-id",
                "status": "ok",
                "body": {},
                "error": None,
            })
        )
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                return_value=SimpleNamespace(hex="expected-id"),
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "does not match"):
                asyncio.run(GasClient(self.operation_store).call("ping"))

        client.response = FakeResponse({
            "version": 1,
            "requestId": "expected-id",
            "status": "error",
            "body": None,
            "error": {
                "code": "unknown_action",
                "type": "validation",
                "message": "Unknown action",
            },
        })
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                return_value=SimpleNamespace(hex="expected-id"),
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "Unknown action"):
                asyncio.run(GasClient(self.operation_store).call("ping"))

    def test_unknown_local_action_is_rejected_before_network_call(self):
        with self.assertRaisesRegex(ValueError, "Unsupported GAS action"):
            asyncio.run(GasClient(self.operation_store).call("unregistered_action"))

    def test_sheet_event_alert_action_uses_namespaced_gateway_action(self):
        client = FakeAsyncClient(
            FakeResponse({
                "version": 1,
                "requestId": "request-2",
                "status": "ok",
                "body": {"status": "ACTIVE"},
                "error": None,
            })
        )
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_SECRET_KEY",
                "secret",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                return_value=SimpleNamespace(hex="request-2"),
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ),
        ):
            result = asyncio.run(
                GasClient(self.operation_store).call(
                    "sheet_event_alert_create",
                    {"subscriptionId": "subscription-1"},
                )
            )

        self.assertEqual(result, {"status": "ACTIVE"})
        self.assertEqual(
            client.request["json"]["action"],
            "scheduler.sheet_alert.create",
        )

    def test_records_gas_responses_separately_from_operation_events(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        registry = AdminRegistryStore(
            Path(self.temporary.name) / "registry.sqlite3"
        )
        registry.register_sheet(spreadsheet_id, "Puantaj", "Test")
        client = FakeAsyncClient(FakeResponse({
            "version": 1,
            "requestId": "request-1",
            "status": "ok",
            "body": {"private": "persist for 60 days"},
            "error": None,
        }))
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                return_value=SimpleNamespace(hex="request-1"),
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ) as async_client_factory,
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.AdminRegistryStore",
                return_value=registry,
            ),
        ):
            asyncio.run(
                GasClient(self.operation_store).call(
                    "sheet_get_metadata",
                    {
                        "spreadsheetId": spreadsheet_id,
                        "sensitive": "never persist",
                    },
                )
            )

        timeout = async_client_factory.call_args.kwargs["timeout"]
        self.assertEqual(timeout.read, 180.0)
        self.assertEqual(timeout.connect, 10.0)

        client.response = FakeResponse({
            "version": 1,
            "requestId": "request-1",
            "status": "error",
            "body": None,
            "error": {
                "code": "permission_denied",
                "type": "authorization",
                "message": "private body",
            },
        })
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                return_value=SimpleNamespace(hex="request-1"),
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "private body"):
                asyncio.run(GasClient(self.operation_store).call("ping"))

        events = self.operation_store.recent()
        self.assertEqual(
            {(event["operation"], event["status"]) for event in events},
            {("sheets.metadata", "succeeded"), ("system.ping", "failed")},
        )
        self.assertEqual(
            next(event for event in events if event["status"] == "failed")[
                "errorCode"
            ],
            "permission_denied",
        )
        self.assertEqual(
            next(event for event in events if event["status"] == "failed")[
                "errorType"
            ],
            "authorization",
        )
        self.assertNotIn("never persist", str(events))
        self.assertNotIn("private body", str(events))
        self.assertNotIn("sensitive", str(events))
        with closing(sqlite3.connect(self.operation_store.db_path)) as connection:
            responses = connection.execute(
                """
                SELECT operation, status, response_json
                FROM api_response_logs ORDER BY id
                """
            ).fetchall()
        self.assertEqual(
            [(row[0], row[1]) for row in responses],
            [("sheets.metadata", "succeeded"), ("system.ping", "failed")],
        )
        self.assertIn("persist for 60 days", responses[0][2])
        self.assertIn("private body", responses[1][2])
        self.assertNotIn("never persist", str(responses))
        self.assertNotIn("sensitive", str(responses))
        api_responses = self.operation_store.recent_api_responses(
            limit=10,
            status="failed",
        )
        self.assertEqual(len(api_responses), 1)
        self.assertEqual(api_responses[0]["errorCode"], "permission_denied")
        self.assertEqual(
            api_responses[0]["response"]["error"]["message"],
            "private body",
        )

    def test_gas_response_logs_expire_after_60_days(self):
        response_json = '{"status":"ok","body":{"result":true},"error":null}'
        now = time.time()
        self.operation_store.record_api_response(
            "system.ping",
            "request-old",
            "succeeded",
            response_json,
            occurred_at=now - 60 * 24 * 60 * 60 - 1,
        )
        self.operation_store.record_api_response(
            "system.ping",
            "request-current",
            "succeeded",
            response_json,
            occurred_at=now,
        )

        with closing(sqlite3.connect(self.operation_store.db_path)) as connection:
            request_ids = connection.execute(
                "SELECT request_id FROM api_response_logs"
            ).fetchall()
        self.assertEqual(request_ids, [("request-current",)])

    def test_transport_timeout_is_logged_as_a_standard_error_envelope(self):
        client = FakeAsyncClient(None, httpx.ReadTimeout("upstream timed out"))
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.uuid.uuid4",
                return_value=SimpleNamespace(hex="timeout-request"),
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ),
        ):
            with self.assertRaises(httpx.ReadTimeout):
                asyncio.run(GasClient(self.operation_store).call("ping"))

        with closing(sqlite3.connect(self.operation_store.db_path)) as connection:
            status, error_type, error_code, response_json = connection.execute(
                """
                SELECT status, error_type, error_code, response_json
                FROM api_response_logs WHERE request_id = 'timeout-request'
                """
            ).fetchone()
        self.assertEqual((status, error_type, error_code), (
            "failed",
            "ReadTimeout",
            "transport_error",
        ))
        self.assertIn('"status":"error"', response_json)
        self.assertIn('"code":"transport_error"', response_json)
        with closing(sqlite3.connect(self.operation_store.db_path)) as connection:
            request_json = connection.execute(
                "SELECT request_json FROM api_response_logs "
                "WHERE request_id = 'timeout-request'"
            ).fetchone()[0]
        self.assertIn('"action":"system.ping"', request_json)
        self.assertNotIn("secret", request_json)


    def test_inbox_search_retries_read_timeout_once(self):
        class SequenceClient(FakeAsyncClient):
            def __init__(self):
                super().__init__(None)
                self.calls = 0

            async def post(self, url, *, json):
                self.calls += 1
                if self.calls == 1:
                    raise httpx.ReadTimeout("slow")
                return FakeResponse({
                    "version": 1,
                    "requestId": json["requestId"],
                    "status": "ok",
                    "body": [],
                })

        client = SequenceClient()
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ),
        ):
            result = asyncio.run(GasClient(self.operation_store).call("gmail_search_inbox"))
        self.assertEqual(result, [])
        self.assertEqual(client.calls, 2)


    def test_failed_call_looks_up_the_gas_log_and_records_reachability(self):
        class LogClient(FakeAsyncClient):
            def __init__(self):
                super().__init__(None)
                self.requests = []

            async def post(self, url, *, json):
                self.requests.append(json)
                if json["action"] == "system.logs.read":
                    return FakeResponse({
                        "version": 1,
                        "requestId": json["requestId"],
                        "status": "ok",
                        "body": {"entries": []},
                    })
                raise httpx.ReadTimeout("slow")

        client = LogClient()
        with (
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL",
                "https://gas.example/exec",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.GAS_LOG_SECRET_KEY",
                "log-secret",
            ),
            patch(
                "nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient",
                return_value=client,
            ),
        ):
            with self.assertRaises(httpx.ReadTimeout):
                asyncio.run(GasClient(self.operation_store).call("ping"))

        lookup = client.requests[-1]
        self.assertEqual(lookup["action"], "system.logs.read")
        self.assertEqual(lookup["secret"], "log-secret")
        self.assertEqual(lookup["params"]["requestId"], client.requests[0]["requestId"])
        events = self.operation_store.recent(since_seconds=3600)
        metadata = next(
            event["metadata"] for event in events
            if event["operation"] == "gas_log.lookup"
        )
        self.assertFalse(metadata["reachedGas"])


if __name__ == "__main__":
    unittest.main()
