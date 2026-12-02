import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.adapters.google_apps_script.mcp_bridge import GasClient
from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.platform.operation_log import OperationEventStore


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeAsyncClient:
    def __init__(self, response):
        self.response = response
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def post(self, url, *, json):
        self.request = {"url": url, "json": json}
        return self.response


class GasContractTests(unittest.TestCase):
    def setUp(self):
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
                "data": {"result": True},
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
                "data": {},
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
            "error": {"code": "unknown_action", "message": "Unknown action"},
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
                "data": {"status": "ACTIVE"},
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

    def test_records_gas_success_and_failure_without_request_or_response_content(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        registry = AdminRegistryStore(
            Path(self.temporary.name) / "registry.sqlite3"
        )
        registry.register_sheet(spreadsheet_id, "Puantaj", "Test")
        client = FakeAsyncClient(FakeResponse({
            "version": 1,
            "requestId": "request-1",
            "status": "ok",
            "data": {"private": "do not persist"},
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
            "error": {"code": "permission_denied", "message": "private body"},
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
        self.assertNotIn("never persist", str(events))
        self.assertNotIn("private body", str(events))
        self.assertNotIn("sensitive", str(events))


if __name__ == "__main__":
    unittest.main()
