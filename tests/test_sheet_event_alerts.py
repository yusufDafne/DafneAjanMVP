import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from nora.modules.work.sheet_event_alerts import register_sheet_row_alert


SPREADSHEET_ID = "abcdefghijklmnopqrstuvwx1234567890"
RECIPIENT = {
    "status": "resolved",
    "displayName": "Yusuf Akçakaya",
    "email": "yusufakcakaya@dafneconstruction.com",
}


class SheetEventAlertTests(unittest.IsolatedAsyncioTestCase):
    async def test_registers_only_approved_sheet_and_verified_internal_contact(self):
        gas_call = AsyncMock(return_value={
            "subscriptionId": "subscription-1",
            "status": "ACTIVE",
            "duplicate": False,
        })
        with (
            patch(
                "nora.modules.work.sheet_event_alerts.resolve_recipient",
                return_value=RECIPIENT,
            ),
            patch(
                "nora.modules.work.sheet_event_alerts.validate_internal_email",
                return_value={
                    "to": RECIPIENT["email"],
                    "subject": "Nora: yeni tablo verisi eklendi",
                    "body": "İzlenen tabloya yeni bir kayıt eklendi.",
                },
            ),
            patch("nora.modules.work.sheet_event_alerts.gas.call", gas_call),
        ):
            result = await register_sheet_row_alert(
                spreadsheet_id=SPREADSHEET_ID,
                approved_spreadsheet_ids=[SPREADSHEET_ID],
                sheet_name="Data",
                header_row=1,
                completion_header="Status",
                recipient_name="Yusuf",
                subscription_id="subscription-1",
            )

        self.assertEqual(result["status"], "ACTIVE")
        self.assertEqual(result["recipient"], "Yusuf Akçakaya")
        gas_call.assert_awaited_once_with(
            "sheet_event_alert_create",
            {
                "spreadsheetId": SPREADSHEET_ID,
                "sheetName": "Data",
                "headerRow": 1,
                "completionHeader": "Status",
                "recipient": RECIPIENT["email"],
                "subscriptionId": "subscription-1",
                "approvedSpreadsheetIds": [SPREADSHEET_ID],
            },
        )

    async def test_unresolved_contact_does_not_create_trigger(self):
        gas_call = AsyncMock()
        with (
            patch(
                "nora.modules.work.sheet_event_alerts.resolve_recipient",
                return_value={"status": "ambiguous", "options": ["Yusuf 1", "Yusuf 2"]},
            ),
            patch("nora.modules.work.sheet_event_alerts.gas.call", gas_call),
        ):
            result = await register_sheet_row_alert(
                spreadsheet_id=SPREADSHEET_ID,
                approved_spreadsheet_ids=[],
                sheet_name="Data",
                header_row=1,
                completion_header="Status",
                recipient_name="Yusuf",
                subscription_id="subscription-2",
            )

        self.assertEqual(result["status"], "ambiguous")
        gas_call.assert_not_awaited()

    async def test_rejects_mismatched_approved_sheet_before_contact_lookup(self):
        with patch(
            "nora.modules.work.sheet_event_alerts.resolve_recipient"
        ) as resolve:
            with self.assertRaisesRegex(ValueError, "onaylı Spreadsheet ID"):
                await register_sheet_row_alert(
                    spreadsheet_id=SPREADSHEET_ID,
                    approved_spreadsheet_ids=["another-spreadsheet-id"],
                    sheet_name="Data",
                    header_row=1,
                    completion_header="Status",
                    recipient_name="Yusuf",
                    subscription_id="subscription-3",
                )
        resolve.assert_not_called()

    async def test_rejects_invalid_header_row_before_any_google_action(self):
        with patch(
            "nora.modules.work.sheet_event_alerts.resolve_recipient"
        ) as resolve:
            with self.assertRaisesRegex(ValueError, "Başlık satırı"):
                await register_sheet_row_alert(
                    spreadsheet_id=SPREADSHEET_ID,
                    approved_spreadsheet_ids=[],
                    sheet_name="Data",
                    header_row=True,
                    completion_header="Status",
                    recipient_name="Yusuf",
                    subscription_id="subscription-4",
                )
        resolve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
